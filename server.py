"""WoWsダッシュボード v2 のバックエンド（FastAPI）。

- XVM（現在のマッチ／記録・統計）＋個人戦績（総合／プレイスタイル／
  相関図／艦艇別／履歴／リプレイ）の全画面分API。
- 設定・DB・キャッシュは現行exe版と同じ %LOCALAPPDATA%\\WoWsDashboard を
  共有する（paths を import する前に環境変数を向ける。検証時は
  WOWS_DASHBOARD_DATA_DIR で上書きできる）。
- XVM記録: ランダム戦のみ、現行版と同じ match_key の一意制約で重複防止。
  戦闘終了（tempArenaInfo.json 消失）はサーバー側の監視スレッドが検知し、
  20秒間隔・最大15分APIをポーリングして勝敗を自動記録する
  （フロントのポーリングには依存しない）。
- 127.0.0.1 のみに bind。ポートは WOWS_V2_PORT 優先、無ければ
  8611〜8620 の空きを探す。
- frontend/dist があれば / に配信する（SPAフォールバック付き）。
  静的ファイルには no-cache ヘッダを付ける。

API契約は API_CONTRACT.md を参照。
単体実行: python server.py（通常は launcher_v2.py から起動される）
"""

from __future__ import annotations

import atexit
import csv
import hashlib
import io
import os
import socket
import subprocess
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

# paths / core / db を import する前にデータ保存先を現行exe版と共有させる。
if not os.environ.get("WOWS_DASHBOARD_DATA_DIR", "").strip():
    _local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if _local_app_data:
        os.environ["WOWS_DASHBOARD_DATA_DIR"] = str(
            Path(_local_app_data) / "WoWsDashboard"
        )

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response

import core
import db
import security
from paths import resource_dir
from replay_utils import read_arena_info_safe, scan_replays
from wows_api import WowsApiClient, WowsApiError, load_cached_encyclopedia

# exe版（PyInstaller）では同梱リソースが sys._MEIPASS 配下に展開される。
# 開発版ではこのフォルダ。paths.resource_dir() が両方を吸収する。
APP_DIR = resource_dir()
FRONTEND_DIST = APP_DIR / "frontend" / "dist"
VERSION = "1.0.0"
PORT_CANDIDATES = range(8611, 8621)
REGIONS = ("ASIA", "NA", "EU")
SERVER_STARTED_AT = datetime.now().astimezone()


def _compute_build_fingerprint() -> str:
    """起動中サーバーの版を見分ける指紋（主要ファイル内容のハッシュ）。

    サーバー起動時に一度だけ計算する。開発版で上書き更新した後も
    起動中サーバーは旧指紋を返し続けるため、ランチャーが不一致を
    検出して自動再起動できる。exe版では server.py / core.py /
    frontend/dist を同梱しているので同じ判定が効く。
    """
    digest = hashlib.sha256()
    for path in (APP_DIR / "server.py", APP_DIR / "core.py",
                 APP_DIR / "security.py", FRONTEND_DIST / "index.html"):
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"")
    return digest.hexdigest()[:16]


BUILD_FINGERPRINT = _compute_build_fingerprint()

# 戦闘終了後の勝敗ポーリング（現行版と同じ 20秒間隔・最大15分）
RESULT_POLL_INTERVAL_SEC = 20.0
RESULT_POLL_TIMEOUT_SEC = 900.0
# tempArenaInfo.json の出現/消失を監視する間隔
WATCH_INTERVAL_SEC = 5.0
SHUTDOWN_DELAY_SEC = 1.0
_dashboard_port = 0
_tray_icon: Any = None

BASE_LAST_MATCH_MESSAGE = (
    "戦闘終了 — 直前のマッチ結果を保持しています"
    "（次の戦闘が始まると自動で切り替わります）"
)


def _open_dashboard_from_tray(_icon: Any, _item: Any) -> None:
    url = f"http://127.0.0.1:{_dashboard_port}/"
    if not webbrowser.open(url, new=2, autoraise=True):
        print(
            f"ブラウザーを自動で開けませんでした。次のURLを開いてください: {url}",
            flush=True,
        )


def _exit_from_tray(_icon: Any, _item: Any) -> None:
    _schedule_shutdown()


def _start_system_tray() -> None:
    global _tray_icon
    if os.name != "nt" or os.environ.get("WOWS_ENABLE_TRAY") != "1":
        return
    if _tray_icon is not None:
        return

    import pystray
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (64, 64), (18, 30, 43, 255))
    draw = ImageDraw.Draw(image)
    draw.ellipse((4, 4, 60, 60), outline=(222, 177, 91, 255), width=5)
    draw.polygon(
        ((32, 12), (39, 29), (54, 32), (39, 36), (32, 53), (25, 36), (10, 32), (25, 29)),
        fill=(85, 180, 210, 255),
    )
    menu = pystray.Menu(
        pystray.MenuItem("ダッシュボードを開く", _open_dashboard_from_tray, default=True),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("サーバーを終了", _exit_from_tray),
    )
    _tray_icon = pystray.Icon(
        "WoWsDashboardV2",
        image,
        "WoWs Dashboard v2 — 動作中",
        menu,
    )
    _tray_icon.run_detached()


def _stop_system_tray() -> None:
    global _tray_icon
    if _tray_icon is not None:
        _tray_icon.stop()
        _tray_icon = None


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    _start_watcher()
    try:
        _start_system_tray()
        yield
    finally:
        _watcher_stop.set()
        _stop_system_tray()


app = FastAPI(title="WoWs Dashboard v2", version=VERSION, lifespan=_lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"http://(127\.0\.0\.1|localhost)(:\d+)?",
    allow_methods=["GET", "PUT", "POST"],
    allow_headers=["*"],
)

# 起動ごとに生成するCSRFトークン。同一オリジンの画面だけが
# GET /api/csrf-token で取得できる（外部サイトはCORSで応答を読めない）。
CSRF_TOKEN = security.generate_csrf_token()


@app.middleware("http")
async def _api_security(request: Request, call_next):
    """外部WebサイトからのローカルAPI呼び出しを防ぐ。

    - Hostがローカル以外（DNSリバインディング等）は全APIで拒否
    - Originが付いていてローカル以外なら拒否（ブラウザ経由のCSRF）
    - 状態変更系と秘密を含むGETはCSRFトークン必須
    Origin無しの非ブラウザ（ランチャー）は、トークンを取得して
    付けてくれば通る。旧サーバー停止時はランチャーが無トークンで
    叩くが、それは旧版側の話で新版ではトークン必須のまま。
    """
    path = request.url.path
    if path.startswith("/api/"):
        if not security.is_local_host(request.headers.get("host")):
            return JSONResponse(
                status_code=403,
                content={"detail": "ローカル以外からのアクセスは許可されていません。"},
            )
        origin = request.headers.get("origin")
        if origin and not security.origin_is_local(origin):
            return JSONResponse(
                status_code=403,
                content={"detail": "外部サイトからのアクセスは許可されていません。"},
            )
        if security.requires_csrf_token(request.method, path) and not security.token_matches(
            request.headers.get(security.CSRF_HEADER), CSRF_TOKEN
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "CSRFトークンが不足または不正です。画面を再読み込みしてください。"},
            )
    return await call_next(request)


@app.get("/api/csrf-token")
def get_csrf_token() -> Dict[str, Any]:
    """同一オリジン画面向けCSRFトークン。外部サイトはCORSで読めない。"""
    return {"csrf_token": CSRF_TOKEN}


@app.middleware("http")
async def _no_cache_static(request: Request, call_next):
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        # index.html / ハッシュ付きアセットとも単純に no-cache。
        # 更新後に古い画面が残る事故（終了ボタン等が古いJSのまま）を防ぐ。
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


def _build_info() -> Dict[str, Any]:
    """ビルド日時（主要ファイルの最新mtime）とバージョン。"""
    candidates = [APP_DIR / "server.py", APP_DIR / "core.py",
                  APP_DIR / "security.py", FRONTEND_DIST / "index.html"]
    mtimes = []
    for path in candidates:
        try:
            mtimes.append(path.stat().st_mtime)
        except OSError:
            continue
    built_at = (
        datetime.fromtimestamp(max(mtimes)).astimezone().isoformat(timespec="seconds")
        if mtimes else None
    )
    return {
        "version": VERSION,
        "built_at": built_at,
        "server_started_at": SERVER_STARTED_AT.isoformat(timespec="seconds"),
        "fingerprint": BUILD_FINGERPRINT,
    }


# =========================
# 設定ヘルパー
# =========================
def _settings_payload(cfg: Dict[str, Any]) -> Dict[str, Any]:
    region = str(cfg.get("region", "ASIA") or "ASIA").upper()
    if region not in REGIONS:
        region = "ASIA"
    return {
        "application_id": str(cfg.get("application_id", "") or ""),
        "region": region,
        "replays_dir": str(cfg.get("replays_dir", "") or ""),
        "demo_mode": bool(cfg.get("demo_mode", False)),
        "xvm_font_size": core.clamp_xvm_font_size(cfg.get("xvm_font_size", 13.0)),
        "xvm_height_ratio": core.clamp_xvm_height_ratio(cfg.get("xvm_height_ratio", 60)),
        "last_nickname": str(cfg.get("last_nickname", "") or ""),
        "auto_save_snapshot_on_fetch": bool(
            cfg.get("auto_save_snapshot_on_fetch", False)
        ),
        "shutdown_server_on_close": bool(
            cfg.get("shutdown_server_on_close", False)
        ),
        "wows_toolkit_path": str(cfg.get("wows_toolkit_path", "") or ""),
        "xvm_exclude_unknown": bool(cfg.get("xvm_exclude_unknown", False)),
        "favorite_players": _sanitize_favorites(cfg.get("favorite_players")),
        "combat_power": _sanitize_combat_power(cfg.get("combat_power")),
    }


def _sanitize_favorites(value: Any) -> list:
    """お気に入りプレイヤー名リストを整える（文字列のみ・重複除去・上限50件）。"""
    if not isinstance(value, list):
        return []
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, str):
            continue
        name = item.strip()[:64]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        result.append(name)
        if len(result) >= 50:
            break
    return result


_COMBAT_POWER_DEFAULTS = {
    "overall_weight": 60,
    "wr_weight": 50,
    "overall_reliability_battles": 1000,
    "ship_reliability_battles": 50,
    "gradient": True,
    "anchors": [3000, 4000, 5000, 6000, 7000, 8000, 9000],
    "show_team_avg_wr": True,
    "show_team_avg_power": True,
}


def _sanitize_combat_power(value: Any) -> Dict[str, Any]:
    """戦闘力設定を整える。不正値は既定値に寄せる。"""
    result = dict(_COMBAT_POWER_DEFAULTS)
    result["anchors"] = list(_COMBAT_POWER_DEFAULTS["anchors"])
    if not isinstance(value, dict):
        return result
    for key in ("overall_weight", "wr_weight"):
        v = value.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            result[key] = min(100, max(0, v))
    for key in ("overall_reliability_battles", "ship_reliability_battles"):
        v = value.get(key)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            result[key] = min(100000, max(1, v))
    for key in ("gradient", "show_team_avg_wr", "show_team_avg_power"):
        if isinstance(value.get(key), bool):
            result[key] = value[key]
    anchors = value.get("anchors")
    if isinstance(anchors, list):
        cleaned = []
        for i, v in enumerate(anchors[:7]):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                cleaned.append(min(10000, max(0, v)))
            else:
                cleaned.append(_COMBAT_POWER_DEFAULTS["anchors"][i])
        while len(cleaned) < 7:
            cleaned.append(_COMBAT_POWER_DEFAULTS["anchors"][len(cleaned)])
        result["anchors"] = sorted(cleaned)
    return result


def _breakdown_battles(statistics: Dict[str, Any]) -> tuple:
    """statistics から (ソロ, 2人分艦隊, 3人分艦隊) の戦闘数を取る。

    内訳が含まれていない場合は -1（ソロ/プラ判定不可）。
    """
    values = []
    for key in ("pvp_solo", "pvp_div2", "pvp_div3"):
        sub = (statistics or {}).get(key)
        if isinstance(sub, dict):
            values.append(int(sub.get("battles", 0) or 0))
        else:
            values.append(-1)
    return tuple(values)


def _truthy(value: Any) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _api_error_status(exc: WowsApiError) -> int:
    msg = str(exc)
    if "見つかりませんでした" in msg:
        return 404
    if "非公開" in msg:
        return 403
    if "3文字以上" in msg or "application_id が設定されていません" in msg:
        return 400
    return 502


async def _json_body(request: Request) -> Dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON形式で送信してください。")
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="オブジェクト形式で送信してください。")
    return body


def _parse_int_param(raw: str, name: str, default: int,
                     min_value: int, max_value: int) -> int:
    text = str(raw or "").strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} は整数で指定してください。")
    if not (min_value <= value <= max_value):
        raise HTTPException(
            status_code=400,
            detail=f"{name} は {min_value}〜{max_value} の範囲で指定してください。",
        )
    return value


def _parse_float_param(raw: str, name: str, default: float,
                       min_value: float, max_value: float) -> float:
    text = str(raw or "").strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{name} は数値で指定してください。")
    if not (min_value <= value <= max_value):
        raise HTTPException(
            status_code=400,
            detail=f"{name} は {min_value}〜{max_value} の範囲で指定してください。",
        )
    return value


def _parse_csv_param(raw: str) -> List[str]:
    return [part.strip() for part in str(raw or "").split(",") if part.strip()]


def _validate_mode(mode: str) -> str:
    if mode not in core.MODE_LABELS:
        raise HTTPException(
            status_code=400,
            detail="mode は pvp / pvp_solo / pvp_div / pvp_div2 / pvp_div3 のいずれかで指定してください。",
        )
    return mode


# =========================
# 基本API
# =========================
@app.get("/api/health")
def health() -> Dict[str, Any]:
    info = _build_info()
    return {"ok": True, "version": VERSION, "build": info,
            "built_at": info["built_at"]}


@app.get("/api/settings")
def get_settings() -> Dict[str, Any]:
    return _settings_payload(core.load_config())


@app.put("/api/settings")
async def put_settings(request: Request) -> Dict[str, Any]:
    body = await _json_body(request)
    updates: Dict[str, Any] = {}
    for key, value in body.items():
        if key in ("application_id", "replays_dir", "last_nickname",
                   "wows_toolkit_path"):
            if not isinstance(value, str):
                raise HTTPException(
                    status_code=400, detail=f"{key} は文字列で指定してください。"
                )
            updates[key] = value.strip().strip('"') if key == "wows_toolkit_path" \
                else value.strip()
        elif key == "region":
            region = str(value or "").strip().upper()
            if region not in REGIONS:
                raise HTTPException(
                    status_code=400,
                    detail="region は ASIA / NA / EU のいずれかで指定してください。",
                )
            updates[key] = region
        elif key in ("demo_mode", "auto_save_snapshot_on_fetch",
                     "shutdown_server_on_close", "xvm_exclude_unknown"):
            if not isinstance(value, bool):
                raise HTTPException(
                    status_code=400, detail=f"{key} は true / false で指定してください。"
                )
            updates[key] = value
        elif key == "xvm_font_size":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HTTPException(
                    status_code=400, detail="xvm_font_size は数値で指定してください。"
                )
            updates[key] = core.clamp_xvm_font_size(value)
        elif key == "favorite_players":
            if not isinstance(value, list):
                raise HTTPException(
                    status_code=400,
                    detail="favorite_players は文字列の配列で指定してください。",
                )
            updates[key] = _sanitize_favorites(value)
        elif key == "combat_power":
            if not isinstance(value, dict):
                raise HTTPException(
                    status_code=400,
                    detail="combat_power はオブジェクトで指定してください。",
                )
            updates[key] = _sanitize_combat_power(value)
        elif key == "xvm_height_ratio":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise HTTPException(
                    status_code=400, detail="xvm_height_ratio は数値で指定してください。"
                )
            updates[key] = core.clamp_xvm_height_ratio(value)
        # 未知キーは無視する（設定ファイルの未知キーは core.save_config が保持する）
    cfg = core.save_config(updates)
    return _settings_payload(cfg)


@app.get("/api/search")
def search_players(q: str = "") -> Dict[str, Any]:
    settings = _settings_payload(core.load_config())
    query = q.strip()
    if settings["demo_mode"]:
        base = query or "Admiral_Demo"
        results = [{"nickname": base, "account_id": 999999999}]
        if base != "Admiral_Demo":
            results.append({"nickname": "Admiral_Demo", "account_id": 999999998})
        return {"results": results}
    if not settings["application_id"]:
        raise HTTPException(
            status_code=400,
            detail="先に設定から Wargaming Application ID を入力してください。",
        )
    if len(query) < 3:
        raise HTTPException(status_code=400, detail="プレイヤー検索は3文字以上で入力してください。")
    try:
        client = WowsApiClient(settings["application_id"], settings["region"])
        matches = client.search_players(query)
    except WowsApiError as exc:
        raise HTTPException(status_code=_api_error_status(exc), detail=str(exc))
    return {
        "results": [
            {"nickname": str(m.get("nickname", "")),
             "account_id": int(m.get("account_id", 0) or 0)}
            for m in matches
        ]
    }


# =========================
# 個人戦績の取得（キャッシュ＋勝敗紐付け＋自動スナップショット）
# =========================
_player_cache: Dict[Any, Dict[str, Any]] = {}
_player_lock = threading.Lock()

_auto_save_payload: Dict[str, Any] = {}
_auto_save_registered = False
_auto_saved_keys: set = set()
_auto_save_lock = threading.Lock()


def _save_snapshot_if_changed(payload: Dict[str, Any]) -> bool:
    """現行版と同じ自動保存判定（最新艦艇別スナップショットと戦闘数が同じなら保存しない）。"""
    if not payload:
        return False
    latest = db.load_latest_ship_snapshot(payload["region"], payload["account_id"])
    if latest is not None and int(latest[0].get("battles", 0) or 0) == int(
        payload["pvp_stats"].get("battles", 0) or 0
    ):
        return False
    db.save_snapshot(
        payload["region"], payload["account_id"], payload["nickname"],
        dict(payload["pvp_stats"]),
        ship_stats=core.build_ship_snapshot_rows(
            payload["raw_ships"], payload["encyclopedia"]
        ),
    )
    return True


def _auto_save_on_exit() -> None:
    try:
        _save_snapshot_if_changed(_auto_save_payload)
    except Exception:
        pass


def _maybe_auto_save_snapshot(settings: Dict[str, Any], region: str,
                              loaded: Dict[str, Any]) -> None:
    """取得時自動保存（設定ON時、プレイヤーごとに1日1回まで＋終了時保存の登録）。"""
    global _auto_save_registered
    if not settings.get("auto_save_snapshot_on_fetch"):
        with _auto_save_lock:
            _auto_save_payload.clear()
        return
    player_info = loaded["player_info"]
    pvp = (player_info.get("statistics") or {}).get("pvp") or {}
    account_id = int(player_info.get("account_id", 0) or 0)
    if account_id <= 0 or int(pvp.get("battles", 0) or 0) <= 0:
        return
    payload = {
        "region": region,
        "account_id": account_id,
        "nickname": str(player_info.get("nickname", "Unknown")),
        "pvp_stats": dict(pvp),
        "raw_ships": loaded["raw_ships"],
        "encyclopedia": loaded["encyclopedia"],
    }
    with _auto_save_lock:
        _auto_save_payload.clear()
        _auto_save_payload.update(payload)
        if not _auto_save_registered:
            atexit.register(_auto_save_on_exit)
            _auto_save_registered = True
        session_key = (region, account_id, time.strftime("%Y-%m-%d"))
        if session_key in _auto_saved_keys:
            return
    try:
        _save_snapshot_if_changed(payload)
    except Exception:
        return  # 失敗時は次回取得で再試行する（現行版と同じ）
    with _auto_save_lock:
        _auto_saved_keys.add(session_key)


def _get_player_data(nickname: str, refresh: bool) -> Dict[str, Any]:
    """個人戦績の生データを取得する（デモ含む）。全個人ページ共通。"""
    settings = _settings_payload(core.load_config())
    nick = nickname.strip()
    if not nick:
        raise HTTPException(status_code=400, detail="nickname を指定してください。")
    region = settings["region"]
    if settings["demo_mode"]:
        player_info, raw_ships, encyclopedia, expected_map, _ = (
            core.build_demo_personal_data(nick)
        )
        return {
            "settings": settings, "region": region, "demo": True,
            "player_info": player_info, "raw_ships": raw_ships,
            "encyclopedia": encyclopedia, "expected_map": expected_map,
        }
    app_id = settings["application_id"]
    if not app_id:
        raise HTTPException(
            status_code=400,
            detail="先に設定から Wargaming Application ID を入力してください。",
        )
    fingerprint = hashlib.sha256(app_id.encode("utf-8")).hexdigest()[:12]
    cache_key = (region, nick.casefold(), fingerprint)
    with _player_lock:
        loaded = None if refresh else _player_cache.get(cache_key)
        if loaded is None:
            try:
                loaded = core.load_player_by_nickname(app_id, region, nick)
            except WowsApiError as exc:
                raise HTTPException(
                    status_code=_api_error_status(exc), detail=str(exc)
                )
            _player_cache[cache_key] = loaded
            # 保留中のXVM勝敗をAPI差分で自動紐付け（現行 load_player_by_nickname 相当）
            pvp = (loaded["player_info"].get("statistics") or {}).get("pvp") or {}
            account_id = int(loaded["player_info"].get("account_id", 0) or 0)
            if account_id > 0 and int(pvp.get("battles", 0) or 0) > 0:
                solo_b, div2_b, div3_b = _breakdown_battles(
                    loaded["player_info"].get("statistics") or {}
                )
                try:
                    db.resolve_pending_xvm_results_by_api(
                        region, account_id,
                        int(pvp.get("battles", 0) or 0),
                        int(pvp.get("wins", 0) or 0),
                        current_solo_battles=solo_b,
                        current_div2_battles=div2_b,
                        current_div3_battles=div3_b,
                    )
                except Exception:
                    pass
            canonical = str(
                (loaded.get("player_info") or {}).get("nickname") or nick
            )
            try:
                core.save_config({"last_nickname": canonical})
            except OSError:
                pass
    _maybe_auto_save_snapshot(settings, region, loaded)
    return {
        "settings": settings, "region": region, "demo": False,
        "player_info": loaded["player_info"], "raw_ships": loaded["raw_ships"],
        "encyclopedia": loaded["encyclopedia"],
        "expected_map": loaded["expected_map"],
    }


@app.get("/api/player")
def get_player(nickname: str = "", mode: str = "pvp",
               refresh: str = "0") -> Dict[str, Any]:
    _validate_mode(mode)
    data = _get_player_data(nickname, _truthy(refresh))
    return core.build_personal_payload(
        data["player_info"], data["raw_ships"], data["encyclopedia"],
        data["expected_map"], data["region"], mode_key=mode, demo=data["demo"],
    )


@app.get("/api/player/playstyle")
def get_playstyle(nickname: str = "", mode: str = "pvp", refresh: str = "0",
                  div_min_battles: str = "") -> Dict[str, Any]:
    _validate_mode(mode)
    min_each = _parse_int_param(div_min_battles, "div_min_battles", 10, 1, 100)
    data = _get_player_data(nickname, _truthy(refresh))
    return core.build_playstyle_payload(
        data["player_info"], data["raw_ships"], data["encyclopedia"],
        data["expected_map"], data["region"], mode_key=mode, demo=data["demo"],
        div_min_battles=min_each,
    )


@app.get("/api/player/correlation")
def get_correlation(nickname: str = "", mode: str = "pvp", refresh: str = "0",
                    min_battles: str = "", types: str = "", tiers: str = "",
                    nations: str = "") -> Dict[str, Any]:
    _validate_mode(mode)
    min_b = _parse_int_param(min_battles, "min_battles", 10, 1, 10000)
    tier_list: List[int] = []
    for part in _parse_csv_param(tiers):
        try:
            tier_list.append(int(part))
        except ValueError:
            raise HTTPException(
                status_code=400, detail="tiers は整数のカンマ区切りで指定してください。"
            )
    data = _get_player_data(nickname, _truthy(refresh))
    return core.build_correlation_payload(
        data["player_info"], data["raw_ships"], data["encyclopedia"],
        data["expected_map"], data["region"], mode_key=mode, demo=data["demo"],
        min_battles=min_b,
        ship_types=_parse_csv_param(types) or None,
        tiers=tier_list or None,
        nations=_parse_csv_param(nations) or None,
    )


@app.get("/api/player/ships")
def get_ships(nickname: str = "", mode: str = "pvp", refresh: str = "0",
              min_battles: str = "", k: str = "") -> Dict[str, Any]:
    _validate_mode(mode)
    rank_min = _parse_int_param(min_battles, "min_battles", 30, 1, 10000)
    shrink_k = _parse_float_param(k, "k", 30.0, 0.0, 1000.0)
    data = _get_player_data(nickname, _truthy(refresh))
    return core.build_ships_payload(
        data["player_info"], data["raw_ships"], data["encyclopedia"],
        data["expected_map"], data["region"], mode_key=mode, demo=data["demo"],
        rank_min_battles=rank_min, shrink_k=shrink_k,
    )


@app.get("/api/player/ships.csv")
def get_ships_csv(nickname: str = "", mode: str = "pvp",
                  refresh: str = "0") -> Response:
    _validate_mode(mode)
    data = _get_player_data(nickname, _truthy(refresh))
    rows = core.transform_ship_stats(
        data["raw_ships"], data["encyclopedia"], mode, data["expected_map"]
    )
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=core.SHIP_CSV_COLUMNS, extrasaction="ignore"
    )
    writer.writeheader()
    writer.writerows(rows)
    nick = str(data["player_info"].get("nickname", "player"))
    filename = f"wows_stats_{nick}_{mode}_{data['region']}.csv"
    return Response(
        content=buffer.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition":
                f"attachment; filename*=UTF-8''{quote(filename)}",
        },
    )


@app.get("/api/player/history")
def get_history(nickname: str = "", mode: str = "pvp",
                refresh: str = "0") -> Dict[str, Any]:
    _validate_mode(mode)
    data = _get_player_data(nickname, _truthy(refresh))
    header = core.player_header(
        data["player_info"], data["raw_ships"], data["encyclopedia"],
        data["expected_map"], data["region"], mode, data["demo"],
    )
    pvp = (data["player_info"].get("statistics") or {}).get("pvp") or {}
    current_battles = int(pvp.get("battles", 0) or 0)
    if data["demo"]:
        snaps, ships_by_snapshot, recent = core.build_demo_history_data(
            str(data["player_info"].get("nickname", "")), data["region"]
        )
        payload = core.build_history_payload(
            header, snaps, ships_by_snapshot, recent, data["raw_ships"],
            data["encyclopedia"], data["expected_map"], current_battles,
        )
        payload["notes"] = ["デモモードのためサンプル履歴を表示しています。"] + payload["notes"]
        return payload
    account_id = int(data["player_info"].get("account_id", 0) or 0)
    snaps = db.load_snapshots(data["region"], account_id)
    ships_by_snapshot = db.load_ship_snapshots_by_id(data["region"], account_id)
    recent = db.load_recent_ship_snapshots(data["region"], account_id, limit=5)
    return core.build_history_payload(
        header, snaps, ships_by_snapshot, recent, data["raw_ships"],
        data["encyclopedia"], data["expected_map"], current_battles,
    )


@app.post("/api/player/snapshot")
async def post_snapshot(request: Request) -> Dict[str, Any]:
    body = await _json_body(request)
    nickname = str(body.get("nickname", "") or "").strip()
    if not nickname:
        raise HTTPException(status_code=400, detail="nickname を指定してください。")
    data = _get_player_data(nickname, refresh=False)
    if data["demo"]:
        return {"ok": False, "demo": True, "saved": False,
                "message": "デモモードでは履歴は保存されません。"}
    pvp = (data["player_info"].get("statistics") or {}).get("pvp") or {}
    account_id = int(data["player_info"].get("account_id", 0) or 0)
    if account_id <= 0 or int(pvp.get("battles", 0) or 0) <= 0:
        return {"ok": False, "demo": False, "saved": False,
                "message": "保存できる戦績がありません。"}
    snapshot_id = db.save_snapshot(
        data["region"], account_id,
        str(data["player_info"].get("nickname", nickname)), pvp,
        ship_stats=core.build_ship_snapshot_rows(
            data["raw_ships"], data["encyclopedia"]
        ),
    )
    return {"ok": True, "demo": False, "saved": True,
            "snapshot_id": snapshot_id,
            "message": "保存しました！（艦艇別データも保存済み）"}


# =========================
# XVM（現在のマッチ／記録／戦闘終了検知）
# =========================
_xvm_lock = threading.RLock()
_xvm_state: Dict[str, Any] = {
    "key": None,            # 読み込み済みマッチのキー
    "meta": None,           # {"map","match_group","date_time"}
    "ally": [],
    "enemy": [],
    "local_player": {},
    "region": "",
    "recorded_key": None,   # 記録処理済みキー（DB側でも match_key で重複防止）
    "resolved_key": None,   # 勝敗紐付け処理済みキー
    "arena_present": False,
    "failed_key": None,
    "failed_at": 0.0,
    "restore_checked_at": 0.0,
    "restore_checked_region": "",
    "auto_result": {
        "state": "idle", "result": None, "message": "",
        "map": None, "match_date_time": None,
    },
}
_poll_generation = 0
_poll_thread: Optional[threading.Thread] = None
_poll_match_id: Optional[str] = None
_watcher_stop = threading.Event()
_watcher_thread: Optional[threading.Thread] = None


def _auto_result(state: str, message: str, result: Optional[str] = None,
                 meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "state": state,
        "result": result,
        "message": message,
        "map": (meta or {}).get("map"),
        "match_date_time": (meta or {}).get("date_time"),
    }


def _set_auto_result(state: str, message: str, result: Optional[str] = None) -> None:
    with _xvm_lock:
        _xvm_state["auto_result"] = _auto_result(
            state, message, result, _xvm_state.get("meta")
        )


def _xvm_payload(status: str, message: str, demo: bool,
                 meta: Optional[Dict[str, Any]] = None,
                 ally: Optional[list] = None,
                 enemy: Optional[list] = None,
                 auto_result: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    ally = ally or []
    enemy = enemy or []
    ally_avg = core.team_avg_win_rate(ally)
    enemy_avg = core.team_avg_win_rate(enemy)
    return {
        "status": status,
        "message": message,
        "demo": demo,
        "meta": meta,
        "ally": ally,
        "enemy": enemy,
        "ally_avg_wr": round(ally_avg, 1) if ally_avg is not None else None,
        "enemy_avg_wr": round(enemy_avg, 1) if enemy_avg is not None else None,
        "ally_composition": core.summarize_team_composition(ally),
        "enemy_composition": core.summarize_team_composition(enemy),
        "auto_result": auto_result or _auto_result("idle", "", None, meta),
    }


def _state_payload(status: str, message: str) -> Dict[str, Any]:
    with _xvm_lock:
        return _xvm_payload(
            status, message, demo=False,
            meta=_xvm_state.get("meta"),
            ally=list(_xvm_state.get("ally") or []),
            enemy=list(_xvm_state.get("enemy") or []),
            auto_result=dict(_xvm_state.get("auto_result") or {}),
        )


def _record_and_resolve(region: str, meta: Dict[str, Any],
                        ally: list, enemy: list,
                        local_player: Dict[str, Any]) -> None:
    """現行版と同じ記録処理。両チーム平均が取れた実マッチのみ。

    - まず自プレイヤーの戦闘数差分で保留中マッチの勝敗を紐付ける
      （次戦開始時の解決）。
    - 記録はランダム戦（match_group 正規化後 pvp）のみ。
    - 重複は db.record_xvm_match の match_key UNIQUE（現行版と共通）で防ぐ
      ため、現行版と同時起動しても同一マッチは二重に入らない。
    """
    ally_avg = core.team_avg_win_rate(ally)
    enemy_avg = core.team_avg_win_rate(enemy)
    if ally_avg is None or enemy_avg is None:
        return
    lp_id = int((local_player or {}).get("account_id", 0) or 0)
    lp_b = int((local_player or {}).get("battles", 0) or 0)
    lp_w = int((local_player or {}).get("wins", 0) or 0)
    lp_solo = int((local_player or {}).get("solo_battles", -1))
    lp_div2 = int((local_player or {}).get("div2_battles", -1))
    lp_div3 = int((local_player or {}).get("div3_battles", -1))
    record_key = (
        region, str(meta.get("map", "") or ""),
        str(meta.get("match_group", "") or "").strip().lower(),
        str(meta.get("date_time", "") or ""),
        round(float(ally_avg), 1), round(float(enemy_avg), 1),
    )
    resolve_key = (region, lp_id, lp_b, lp_w, lp_solo, lp_div2, lp_div3)
    try:
        if lp_id > 0 and lp_b > 0 and _xvm_state.get("resolved_key") != resolve_key:
            db.resolve_pending_xvm_results_by_api(
                region, lp_id, lp_b, lp_w,
                current_solo_battles=lp_solo,
                current_div2_battles=lp_div2,
                current_div3_battles=lp_div3,
            )
            _xvm_state["resolved_key"] = resolve_key
        if record_key[2] == "pvp" and _xvm_state.get("recorded_key") != record_key:
            # 全ユーザーの勝率×PR相関係数rを裏で記録する（将来分析用）。
            # XVM取得時に全艦艇戦績から計算済みなので追加API取得はない。
            player_r_rows = []
            for side, team_rows in (("ally", ally), ("enemy", enemy)):
                for row in team_rows:
                    player_r_rows.append({
                        "account_id": row.get("account_id") or 0,
                        "nickname": row.get("player_name", ""),
                        "side": "self" if row.get("is_self") else side,
                        "overall_wr": row.get("overall_wr"),
                        "overall_pr": row.get("overall_pr"),
                        "overall_battles": row.get("overall_battles"),
                        "avg_tier": row.get("avg_tier"),
                        "corr_r": row.get("corr_r"),
                        "corr_r_weighted": row.get("corr_r_weighted"),
                        "corr_ship_count": row.get("corr_ship_count", 0),
                        "corr_slope": row.get("corr_slope"),
                        "corr_intercept": row.get("corr_intercept"),
                        "corr_x_intercept": row.get("corr_x_intercept"),
                    })
            db.record_xvm_match(
                region, record_key[1], "pvp", record_key[3],
                ally_avg, enemy_avg,
                player_account_id=lp_id,
                player_battles_before=lp_b,
                player_wins_before=lp_w,
                player_solo_battles_before=lp_solo,
                player_div2_battles_before=lp_div2,
                player_div3_battles_before=lp_div3,
                # 統計用は固定の初期重みで記録する（表示設定を変えても基準がぶれない）
                ally_avg_power=core.team_avg_combat_power(ally),
                enemy_avg_power=core.team_avg_combat_power(enemy),
                ally_avg_r=core.team_avg_r(ally),
                enemy_avg_r=core.team_avg_r(enemy),
                ally_avg_r_weighted=core.team_avg_r(ally, weighted=True),
                enemy_avg_r_weighted=core.team_avg_r(enemy, weighted=True),
                player_r_rows=player_r_rows,
            )
            _xvm_state["recorded_key"] = record_key
    except Exception:
        pass  # 記録失敗でXVM表示自体は落とさない（現行版と同じ）


def _cancel_result_poll() -> None:
    global _poll_generation, _poll_match_id
    _poll_generation += 1
    _poll_match_id = None


def _load_live_match(settings: Dict[str, Any], arena_path: Path,
                     arena_data: Dict[str, Any], mtime: float,
                     force: bool = False) -> Dict[str, Any]:
    """戦闘中マッチを取得して状態へ反映し、記録まで行う。失敗時は例外。"""
    region = settings["region"]
    app_id = settings["application_id"]
    fingerprint = hashlib.sha256(app_id.encode("utf-8")).hexdigest()[:12]
    match_key = (
        str(arena_path), mtime,
        str(arena_data.get("dateTime", "") or ""), region, fingerprint,
    )
    with _xvm_lock:
        if not force and _xvm_state.get("key") == match_key and _xvm_state.get("meta"):
            _xvm_state["arena_present"] = True
            return _state_payload("live", "戦闘中のマッチを表示中です。")
        meta = {
            "map": str(arena_data.get("mapDisplayName") or "Unknown Map"),
            "match_group": str(arena_data.get("matchGroup", "") or ""),
            "date_time": str(arena_data.get("dateTime", "") or ""),
        }
        try:
            client = WowsApiClient(app_id, region)
            encyclopedia = client.get_encyclopedia_ships()
            expected_map, _ = client.get_expected_values_map()
            ally, enemy, local_player = core.fetch_xvm_match_data(
                client, arena_data, encyclopedia, expected_map
            )
            # ソロ/プラ分類用の内訳戦闘数。バッチ取得に含まれない場合は
            # 自プレイヤー分だけ追加取得する（マッチ読み込み時に1回だけ）。
            if int(local_player.get("account_id", 0) or 0) > 0 and (
                int(local_player.get("solo_battles", -1)) < 0
            ):
                try:
                    info = client.get_player_info(
                        int(local_player["account_id"])
                    )
                    solo_b, div2_b, div3_b = _breakdown_battles(
                        info.get("statistics") or {}
                    )
                    local_player = {
                        **local_player,
                        "solo_battles": solo_b,
                        "div2_battles": div2_b,
                        "div3_battles": div3_b,
                    }
                except Exception:
                    pass  # 分類は「不明」になるだけ。XVM表示は止めない
        except Exception:
            _xvm_state["failed_key"] = match_key
            _xvm_state["failed_at"] = time.time()
            raise
        is_new_match = _xvm_state.get("key") != match_key
        _xvm_state.update({
            "key": match_key, "meta": meta, "ally": ally, "enemy": enemy,
            "local_player": local_player, "region": region,
            "arena_present": True, "failed_key": None,
        })
        if is_new_match:
            # 次戦開始: 前戦のポーリングは止め、勝敗解決は下の記録処理で行う
            _cancel_result_poll()
            _xvm_state["auto_result"] = _auto_result("idle", "", None, meta)
        try:
            db.save_xvm_last_state(
                region,
                {"map": meta["map"], "matchGroup": meta["match_group"],
                 "dateTime": meta["date_time"]},
                ally, enemy,
            )
        except Exception:
            pass
        _record_and_resolve(region, meta, ally, enemy, local_player)
        return _state_payload("live", "戦闘中のマッチを表示中です。")


def _lookup_recorded_match(region: str,
                           meta: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    try:
        matches = db.load_xvm_matches(region)
    except Exception:
        return None
    for m in reversed(matches):
        if (
            str(m.get("match_datetime", "") or "") == str(meta.get("date_time", "") or "")
            and str(m.get("map_name", "") or "") == str(meta.get("map", "") or "")
            and str(m.get("match_group", "") or "").strip().lower() == "pvp"
        ):
            return m
    return None


def _apply_recorded_result_state(region: str, meta: Dict[str, Any]) -> bool:
    """DB上の記録から auto_result を確定させる。確定したら True。"""
    row = _lookup_recorded_match(region, meta)
    if row is None:
        return False
    result = str(row.get("result", "") or "")
    if result in ("win", "loss", "draw"):
        label = {"win": "勝利", "loss": "敗北", "draw": "引分"}[result]
        _set_auto_result(
            "recorded", f"戦闘終了 — 勝敗を自動記録しました（{label}）", result
        )
        return True
    if str(row.get("result_source", "") or "") == "api_diff_unresolvable":
        _set_auto_result(
            "unresolvable",
            "戦闘終了 — 勝敗を自動判定できませんでした（履歴から手動記録してください）",
        )
        return True
    return False


def _restore_last_state(region: str) -> bool:
    """DBの直前マッチ表示を復元する（サーバー再起動後・現行版と共有）。"""
    with _xvm_lock:
        if _xvm_state.get("meta") and _xvm_state.get("region") == region:
            return True
    try:
        restored = db.load_xvm_last_state(region)
    except Exception:
        restored = None
    if not restored:
        return False
    meta_raw, ally, enemy = restored
    meta = {
        "map": str(meta_raw.get("map", "") or ""),
        "match_group": str(
            meta_raw.get("matchGroup", meta_raw.get("match_group", "")) or ""
        ),
        "date_time": str(
            meta_raw.get("dateTime", meta_raw.get("date_time", "")) or ""
        ),
    }
    with _xvm_lock:
        if _xvm_state.get("meta") and _xvm_state.get("region") == region:
            return True
        _xvm_state.update({
            "key": None, "meta": meta, "ally": ally, "enemy": enemy,
            "local_player": {}, "region": region, "arena_present": False,
            "recorded_key": None, "resolved_key": None,
            "auto_result": _auto_result("idle", BASE_LAST_MATCH_MESSAGE, None, meta),
        })
        # 現行版は復元表示時にも記録を試みる（重複はDBの一意キーで防止）
        _record_and_resolve(region, meta, ally, enemy, {})
    _apply_recorded_result_state(region, meta)
    return True


def _poll_result_once(app_id: str, region: str, account_id: int) -> Optional[str]:
    """APIの戦闘数差分で勝敗解決を1回試みる。戻り値は db の判定結果。"""
    info = WowsApiClient(app_id, region).get_player_info(int(account_id))
    pvp = ((info.get("statistics") or {}).get("pvp") or {})
    solo_b, div2_b, div3_b = _breakdown_battles(info.get("statistics") or {})
    return db.resolve_pending_xvm_results_by_api(
        region, int(account_id),
        int(pvp.get("battles", 0) or 0), int(pvp.get("wins", 0) or 0),
        current_solo_battles=solo_b,
        current_div2_battles=div2_b,
        current_div3_battles=div3_b,
    )


def _result_poll_loop(generation: int, app_id: str, region: str,
                      account_id: int) -> None:
    started = time.monotonic()
    while not _watcher_stop.is_set():
        with _xvm_lock:
            if generation != _poll_generation:
                return
        try:
            outcome = _poll_result_once(app_id, region, account_id)
        except Exception:
            outcome = None
        with _xvm_lock:
            if generation != _poll_generation:
                return
        if outcome in ("win", "loss"):
            label = "勝利" if outcome == "win" else "敗北"
            _set_auto_result(
                "recorded", f"戦闘終了 — 勝敗を自動記録しました（{label}）", outcome
            )
            return
        if outcome == "unresolvable":
            _set_auto_result(
                "unresolvable",
                "戦闘終了 — 勝敗を自動判定できませんでした（履歴から手動記録してください）",
            )
            return
        if time.monotonic() - started > RESULT_POLL_TIMEOUT_SEC:
            _set_auto_result(
                "timeout",
                "戦闘終了 — APIへの反映を確認できませんでした"
                "（次の戦闘開始時に自動判定します）",
            )
            return
        # 20秒間隔（キャンセル・終了にすぐ反応できるよう細かく待つ）
        deadline = time.monotonic() + RESULT_POLL_INTERVAL_SEC
        while time.monotonic() < deadline:
            if _watcher_stop.wait(0.2):
                return
            with _xvm_lock:
                if generation != _poll_generation:
                    return


def _maybe_start_result_poll(settings: Dict[str, Any]) -> None:
    """戦闘終了後の勝敗ポーリングを開始する（開始済み・確定済みなら何もしない）。"""
    global _poll_thread, _poll_match_id, _poll_generation
    region = settings["region"]
    with _xvm_lock:
        meta = _xvm_state.get("meta")
        if not meta or _xvm_state.get("region") != region:
            return
        auto_state = (_xvm_state.get("auto_result") or {}).get("state")
        if auto_state in ("recorded", "unresolvable", "timeout"):
            return
        match_id = f"{meta.get('date_time', '')}|{meta.get('map', '')}"
        if _poll_thread is not None and _poll_thread.is_alive() \
                and _poll_match_id == match_id:
            return
        local_player = dict(_xvm_state.get("local_player") or {})
    if str(meta.get("match_group", "") or "").strip().lower() != "pvp":
        _set_auto_result("not_applicable", BASE_LAST_MATCH_MESSAGE)
        return
    if _apply_recorded_result_state(region, meta):
        return
    account_id = int(local_player.get("account_id", 0) or 0)
    if account_id <= 0:
        # 再起動直後などはDBの未確定記録から拾う（現行版と同じ）
        try:
            pending = [
                m for m in db.load_xvm_matches(region)
                if str(m.get("match_group", "") or "").strip().lower() == "pvp"
                and not str(m.get("result", "") or "")
                and int(m.get("player_account_id", 0) or 0) > 0
            ]
        except Exception:
            pending = []
        if pending:
            account_id = int(pending[-1].get("player_account_id", 0) or 0)
    if account_id <= 0 or not settings.get("application_id"):
        _set_auto_result("unavailable", BASE_LAST_MATCH_MESSAGE)
        return
    with _xvm_lock:
        if _poll_thread is not None and _poll_thread.is_alive() \
                and _poll_match_id == match_id:
            return
        _poll_generation += 1
        generation = _poll_generation
        _poll_match_id = match_id
        _xvm_state["auto_result"] = _auto_result(
            "checking", "戦闘終了 — 勝敗をAPIで確認中です", None, meta
        )
        _poll_thread = threading.Thread(
            target=_result_poll_loop,
            args=(generation, settings["application_id"], region, account_id),
            name="wows-result-poll", daemon=True,
        )
        _poll_thread.start()


def _watch_tick() -> None:
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"] or not settings["application_id"]:
        return
    arena_path = Path(settings["replays_dir"]) / "tempArenaInfo.json"
    if arena_path.exists():
        try:
            mtime = arena_path.stat().st_mtime
            arena_data = read_arena_info_safe(arena_path, retries=1, delay=0)
        except Exception:
            return
        fingerprint = hashlib.sha256(
            settings["application_id"].encode("utf-8")
        ).hexdigest()[:12]
        match_key = (
            str(arena_path), mtime,
            str(arena_data.get("dateTime", "") or ""),
            settings["region"], fingerprint,
        )
        with _xvm_lock:
            if _xvm_state.get("key") == match_key:
                _xvm_state["arena_present"] = True
                return
            if _xvm_state.get("failed_key") == match_key and \
                    time.time() - float(_xvm_state.get("failed_at", 0)) < 30:
                return
        try:
            _load_live_match(settings, arena_path, arena_data, mtime)
        except Exception:
            pass  # 次の監視周期で再試行（30秒の失敗クールダウン付き）
        return
    # 戦闘終了（または未開始）
    with _xvm_lock:
        has_state = bool(_xvm_state.get("meta")) and \
            _xvm_state.get("region") == settings["region"]
        _xvm_state["arena_present"] = False
        restore_due = (
            time.time() - float(_xvm_state.get("restore_checked_at", 0)) > 60
            or _xvm_state.get("restore_checked_region") != settings["region"]
        )
    if not has_state and restore_due:
        with _xvm_lock:
            _xvm_state["restore_checked_at"] = time.time()
            _xvm_state["restore_checked_region"] = settings["region"]
        has_state = _restore_last_state(settings["region"])
    if has_state:
        _maybe_start_result_poll(settings)


def _watcher_loop() -> None:
    while not _watcher_stop.wait(WATCH_INTERVAL_SEC):
        try:
            _watch_tick()
        except Exception:
            pass


def _start_watcher() -> None:
    global _watcher_thread
    if _watcher_thread is not None and _watcher_thread.is_alive():
        return
    _watcher_stop.clear()
    _watcher_thread = threading.Thread(
        target=_watcher_loop, name="wows-arena-watcher", daemon=True
    )
    _watcher_thread.start()


@app.get("/api/xvm")
def get_xvm(refresh: str = "0") -> Dict[str, Any]:
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"]:
        ally, enemy, meta = core.build_demo_xvm_tables()
        return _xvm_payload(
            "demo",
            "XVMデモマッチを表示中です（プレイヤー名をクリックすると個人戦績が切り替わります）。",
            demo=True, meta=meta, ally=ally, enemy=enemy,
            auto_result=_auto_result("not_applicable", "", None, meta),
        )
    if not settings["application_id"]:
        return _xvm_payload(
            "no_app_id",
            "設定から Wargaming Application ID を入力してください。",
            demo=False,
        )
    arena_path = Path(settings["replays_dir"]) / "tempArenaInfo.json"
    if arena_path.exists():
        try:
            mtime = arena_path.stat().st_mtime
            arena_data = read_arena_info_safe(arena_path, retries=3, delay=0.2)
            return _load_live_match(
                settings, arena_path, arena_data, mtime,
                force=_truthy(refresh),
            )
        except Exception as exc:  # ポーリング前提のため200で status=error を返す
            with _xvm_lock:
                auto = dict(_xvm_state.get("auto_result") or {})
            return _xvm_payload(
                "error",
                f"マッチングデータの読み込み中にエラーが発生しました: {exc}",
                demo=False, auto_result=auto,
            )
    # 戦闘終了後: 直前マッチを保持表示し、勝敗ポーリングをサーバー側で進める
    with _xvm_lock:
        _xvm_state["arena_present"] = False
    if _restore_last_state(settings["region"]):
        _maybe_start_result_poll(settings)
        with _xvm_lock:
            auto = dict(_xvm_state.get("auto_result") or {})
        message = auto.get("message") or BASE_LAST_MATCH_MESSAGE
        return _state_payload("last_match", message)
    return _xvm_payload(
        "no_match",
        f"現在、戦闘中のマッチデータ（{arena_path}）が見つかりません。"
        "WoWs（WGC版）で戦闘のロードが始まると自動生成されます。"
        "パスが違う場合は設定から変更してください。",
        demo=False,
    )


@app.get("/api/xvm/history")
def get_xvm_history(limit: str = "", play_mode: str = "all",
                    exclude_unknown: str = "") -> Dict[str, Any]:
    settings = _settings_payload(core.load_config())
    max_rows = _parse_int_param(limit, "limit", 500, 1, 5000)
    if play_mode not in ("all", "solo", "div", "div2", "div3"):
        raise HTTPException(
            status_code=400,
            detail="play_mode は all / solo / div2 / div3 のいずれかで指定してください。",
        )
    # exclude_unknown 省略時は保存済み設定（xvm_exclude_unknown）に従う
    raw_exclude = str(exclude_unknown or "").strip().lower()
    if not raw_exclude:
        exclude = bool(settings["xvm_exclude_unknown"])
    elif raw_exclude in ("1", "true", "yes", "on"):
        exclude = True
    elif raw_exclude in ("0", "false", "no", "off"):
        exclude = False
    else:
        raise HTTPException(
            status_code=400,
            detail="exclude_unknown は 1 / 0（true / false）で指定してください。",
        )
    if settings["demo_mode"]:
        return core.build_xvm_history_payload(
            core.build_demo_xvm_matches(settings["region"]),
            settings["region"], demo=True,
            excluded_by_group={"ranked": 2},
            play_mode=play_mode,
            exclude_unknown=exclude,
            player_r_rows=core.build_demo_player_r(settings["region"]),
        )
    matches = db.load_xvm_matches(settings["region"], limit=max_rows)
    try:
        player_r_rows = db.load_xvm_player_r(settings["region"])
    except Exception:
        player_r_rows = []
    return core.build_xvm_history_payload(
        matches, settings["region"], demo=False, play_mode=play_mode,
        exclude_unknown=exclude,
        player_r_rows=player_r_rows,
    )


@app.post("/api/xvm/history/result")
async def post_xvm_result(request: Request) -> Dict[str, Any]:
    body = await _json_body(request)
    match_id = body.get("match_id")
    result = str(body.get("result", "") or "")
    if isinstance(match_id, bool) or not isinstance(match_id, int):
        raise HTTPException(status_code=400, detail="match_id は整数で指定してください。")
    if result not in ("win", "loss", "draw", ""):
        raise HTTPException(
            status_code=400,
            detail='result は "win" / "loss" / "draw" / "" のいずれかで指定してください。',
        )
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"]:
        return {"ok": False, "demo": True, "match_id": match_id,
                "result": result,
                "message": "デモモードでは勝敗は保存されません。"}
    target = None
    for m in db.load_xvm_matches(settings["region"], limit=5000):
        if int(m.get("id", 0) or 0) == match_id:
            target = m
            break
    if target is None or str(
        target.get("match_group", "") or ""
    ).strip().lower() != "pvp":
        raise HTTPException(
            status_code=404, detail="対象のランダム戦記録が見つかりませんでした。"
        )
    updated = db.update_xvm_match_result(match_id, result, "manual")
    label = core.RESULT_LABELS.get(result, "未確定")
    return {
        "ok": bool(updated), "demo": False, "match_id": match_id,
        "result": result, "result_label": label,
        "message": f"勝敗を「{label}」に記録しました。" if updated
        else "勝敗を更新できませんでした。",
    }


@app.post("/api/xvm/history/{match_id}/play_mode")
async def post_xvm_play_mode(match_id: int,
                             request: Request) -> Dict[str, Any]:
    """ソロ/プラ区分の手動分類（'' は不明に戻す）。"""
    body = await _json_body(request)
    play_mode = str(body.get("play_mode", "") or "").strip().lower()
    if play_mode not in ("solo", "div2", "div3", ""):
        raise HTTPException(
            status_code=400,
            detail='play_mode は "solo" / "div2" / "div3" / ""（不明）の'
                   'いずれかで指定してください。',
        )
    settings = _settings_payload(core.load_config())
    label = core.PLAY_MODE_LABELS[play_mode]
    if settings["demo_mode"]:
        return {"ok": False, "demo": True, "match_id": match_id,
                "play_mode": play_mode, "play_mode_label": label,
                "message": "デモモードでは区分は保存されません。"}
    target = None
    for m in db.load_xvm_matches(settings["region"], limit=5000):
        if int(m.get("id", 0) or 0) == match_id:
            target = m
            break
    if target is None or str(
        target.get("match_group", "") or ""
    ).strip().lower() != "pvp":
        raise HTTPException(
            status_code=404, detail="対象のランダム戦記録が見つかりませんでした。"
        )
    updated = db.update_xvm_match_play_mode(match_id, play_mode)
    return {
        "ok": bool(updated), "demo": False, "match_id": match_id,
        "play_mode": play_mode, "play_mode_label": label,
        "message": f"区分を「{label}」に記録しました。" if updated
        else "区分を更新できませんでした。",
    }


# =========================
# リプレイ
# =========================
_replay_cache: Dict[str, Any] = {"key": None, "rows": []}
_replay_lock = threading.Lock()


def _replays_fingerprint(replays_dir: str) -> tuple:
    r_dir = Path(replays_dir)
    try:
        dir_mtime_ns = r_dir.stat().st_mtime_ns
    except OSError:
        return (0, 0, 0)
    count = 0
    newest_mtime_ns = 0
    try:
        for f in r_dir.glob("*.wowsreplay"):
            if f.is_file():
                count += 1
                newest_mtime_ns = max(newest_mtime_ns, f.stat().st_mtime_ns)
    except OSError:
        pass
    return (dir_mtime_ns, count, newest_mtime_ns)


def _scan_replays_cached(settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    """リプレイヘッダーのスキャン（最新500件、フォルダ変化で再スキャン）。"""
    replays_dir = settings["replays_dir"]
    region = settings["region"]
    key = (replays_dir, region, _replays_fingerprint(replays_dir))
    with _replay_lock:
        if _replay_cache.get("key") == key:
            return list(_replay_cache.get("rows") or [])
        encyclopedia: Dict[str, Dict[str, Any]] = {}
        with _player_lock:
            for (cached_region, _nick, _fp), loaded in _player_cache.items():
                if cached_region == region and loaded.get("encyclopedia"):
                    encyclopedia = loaded["encyclopedia"]
                    break
        if not encyclopedia:
            encyclopedia = load_cached_encyclopedia(region)
        rows = scan_replays(replays_dir, encyclopedia, max_files=500)
        _replay_cache["key"] = key
        _replay_cache["rows"] = rows
        return list(rows)


def _toolkit_info(settings: Dict[str, Any]) -> Dict[str, Any]:
    cfg = core.load_config()
    configured = str(cfg.get("wows_toolkit_path", "") or "")
    detected = core.detect_wows_toolkit_path(settings["replays_dir"], cfg)
    return {
        "path": detected,
        "configured_path": configured,
        "exists": bool(detected) and Path(detected).exists(),
    }


def _replay_row_payload(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "file_path": str(row.get("file_path", "") or ""),
        "file_name": str(row.get("file_name", "") or ""),
        "date_time": str(row.get("dateTime", "-") or "-"),
        "map_name": str(row.get("mapDisplayName", "-") or "-"),
        "match_group": str(row.get("matchGroup", "-") or "-"),
        "player_name": str(row.get("playerName", "-") or "-"),
        "ship_name": str(row.get("ship_name", "-") or "-"),
        "tier": int(row.get("tier") or 0),
        "ship_type": str(row.get("ship_type", "-") or "-"),
        "player_vehicle": str(row.get("playerVehicle", "-") or "-"),
        "duration": int(row.get("duration", 0) or 0),
    }


@app.get("/api/replays")
def get_replays() -> Dict[str, Any]:
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"]:
        rows = core.build_demo_replays()
        shown = rows[:100]
        return {
            "demo": True,
            "replays_dir": settings["replays_dir"],
            "dir_exists": True,
            "total_scanned": len(rows),
            "shown_count": len(shown),
            "rows": [_replay_row_payload(r) for r in shown],
            "toolkit": {"path": "", "configured_path": "", "exists": False},
            "message": "デモモードのためサンプルリプレイを表示しています。",
        }
    r_dir = Path(settings["replays_dir"])
    dir_exists = r_dir.exists()
    rows = _scan_replays_cached(settings) if dir_exists else []
    shown = rows[:100]
    message = ""
    if not dir_exists:
        message = (
            f"replays フォルダが見つかりません: {r_dir}"
            "（設定でパスを確認してください）"
        )
    elif not rows:
        message = f"{r_dir} 内に解析可能な .wowsreplay ファイルが見つかりませんでした。"
    return {
        "demo": False,
        "replays_dir": settings["replays_dir"],
        "dir_exists": dir_exists,
        "total_scanned": len(rows),
        "shown_count": len(shown),
        "rows": [_replay_row_payload(r) for r in shown],
        "toolkit": _toolkit_info(settings),
        "message": message,
    }


@app.post("/api/replays/share")
async def post_replay_share(request: Request) -> Dict[str, Any]:
    body = await _json_body(request)
    file_path = str(body.get("file_path", "") or "").strip()
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"]:
        return {"ok": False, "demo": True, "kind": "path",
                "message": "デモモードではリプレイ共有はできません。",
                "file_path": file_path}
    if not file_path:
        raise HTTPException(status_code=400, detail="file_path を指定してください。")
    # 一覧（スキャン結果）に載ったパスだけ許可する（任意パス操作の防止）
    scanned = _scan_replays_cached(settings)
    allowed = {
        str(Path(str(r.get("file_path", ""))).resolve())
        for r in scanned if r.get("file_path")
    }
    try:
        resolved = Path(file_path).resolve()
    except (OSError, RuntimeError):
        resolved = Path(file_path)
    replays_root = Path(settings["replays_dir"]).resolve()
    if str(resolved) not in allowed or resolved.parent != replays_root \
            or resolved.suffix.lower() != ".wowsreplay":
        raise HTTPException(
            status_code=400,
            detail="一覧にないリプレイは共有できません。一覧を再読み込みしてください。",
        )
    kind, message = core.share_replay_file(resolved)
    return {
        "ok": kind != "path", "demo": False, "kind": kind,
        "message": message, "file_path": str(resolved),
    }


@app.post("/api/replays/toolkit/launch")
def post_toolkit_launch() -> Dict[str, Any]:
    """wows-toolkit 起動。パスはクライアントから受け取らず、設定/自動検出のみ使う。"""
    settings = _settings_payload(core.load_config())
    if settings["demo_mode"]:
        return {"ok": False, "demo": True, "path": "",
                "message": "デモモードでは wows-toolkit は起動しません。"}
    info = _toolkit_info(settings)
    exe = str(info["path"] or "").strip().strip('"')
    if not exe or not Path(exe).exists() \
            or Path(exe).name.lower() != "wows_toolkit.exe":
        return {
            "ok": False, "demo": False, "path": exe,
            "message": "wows_toolkit.exe が見つかりません。"
                       "パスを入力して保存してください。",
        }
    try:
        popen_kwargs: Dict[str, Any] = {"cwd": str(Path(exe).parent)}
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        subprocess.Popen([exe], **popen_kwargs)
    except OSError as exc:
        return {"ok": False, "demo": False, "path": exe,
                "message": f"起動に失敗しました: {exc}"}
    return {"ok": True, "demo": False, "path": exe,
            "message": "wows-toolkitを起動しました。"}


# =========================
# 終了
# =========================
_shutting_down = False


def _close_dedicated_window() -> None:
    """専用プロファイル（browser-profile-v2-*）のブラウザだけを終了する。

    通常ブラウザ・現行版（browser-profile-{kind}）は対象にしない。
    絞り込みは「ブラウザのプロセス名」＋「コマンドラインに専用
    プロファイル識別子 browser-profile-v2- を含む」の2条件のみ。
    以前は --window-name=WoWsDashboardV2 も条件にしていたが、Chromium の
    実プロセスのコマンドラインにそのスイッチが残らない場合があり、
    窓が閉じない原因になり得るため外した（プロファイル名だけで
    v2専用窓を一意に特定できる）。
    """
    if os.name != "nt":
        return
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -in @('msedge.exe','chrome.exe','brave.exe') "
        "-and $_.CommandLine -like '*browser-profile-v2-*' } | "
        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
        "-ErrorAction SilentlyContinue }"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, timeout=15, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def _shutdown_everything() -> None:
    print("WoWs Dashboard v2: 終了処理を実行します。", flush=True)
    _watcher_stop.set()
    _stop_system_tray()
    _auto_save_on_exit()
    _close_dedicated_window()
    os._exit(0)


def _schedule_shutdown() -> None:
    global _shutting_down
    if not _shutting_down:
        _shutting_down = True
        threading.Timer(SHUTDOWN_DELAY_SEC, _shutdown_everything).start()


@app.post("/api/shutdown")
def shutdown() -> Dict[str, Any]:
    """応答を返してから約1秒後に、専用ウィンドウとサーバーを終了する。"""
    _schedule_shutdown()
    return {
        "ok": True,
        "message": "サーバーを終了します。",
        "shutdown_in_seconds": SHUTDOWN_DELAY_SEC,
    }


# =========================
# 静的配信（frontend/dist）
# =========================
API_LIST = [
    "GET /api/health",
    "GET /api/csrf-token",
    "GET /api/settings",
    "PUT /api/settings",
    "GET /api/search?q=名前",
    "GET /api/player?nickname=名前&mode=pvp",
    "GET /api/player/playstyle?nickname=名前&mode=pvp",
    "GET /api/player/correlation?nickname=名前&mode=pvp",
    "GET /api/player/ships?nickname=名前&mode=pvp",
    "GET /api/player/ships.csv?nickname=名前&mode=pvp",
    "GET /api/player/history?nickname=名前",
    "POST /api/player/snapshot",
    "GET /api/xvm",
    "GET /api/xvm/history",
    "POST /api/xvm/history/result",
    "GET /api/replays",
    "POST /api/replays/share",
    "POST /api/replays/toolkit/launch",
    "POST /api/shutdown",
]


@app.get("/{full_path:path}")
def serve_frontend(full_path: str):
    if full_path.startswith("api/") or full_path == "api":
        raise HTTPException(status_code=404, detail="Not Found")
    index = FRONTEND_DIST / "index.html"
    if not index.exists():
        info = _build_info()
        return JSONResponse(
            {
                "ok": True,
                "version": VERSION,
                "build": info,
                "message": (
                    "WoWsダッシュボード v2 のAPIサーバーです。"
                    "フロントエンド（frontend/dist）がまだ無いため、画面は表示されません。"
                    "frontend をビルドしてから再読み込みしてください。"
                ),
                "api": API_LIST,
            }
        )
    if full_path:
        candidate = (FRONTEND_DIST / full_path).resolve()
        try:
            candidate.relative_to(FRONTEND_DIST.resolve())
        except ValueError:
            raise HTTPException(status_code=404, detail="Not Found")
        if candidate.is_file():
            return FileResponse(candidate)
    return FileResponse(index)


# =========================
# 起動
# =========================
def _is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_port() -> int:
    env_port = os.environ.get("WOWS_V2_PORT", "").strip()
    if env_port:
        try:
            port = int(env_port)
        except ValueError:
            raise SystemExit(f"WOWS_V2_PORT が不正です: {env_port}")
        if not (1 <= port <= 65535):
            raise SystemExit(f"WOWS_V2_PORT が不正です: {env_port}")
        return port
    for port in PORT_CANDIDATES:
        if _is_port_free(port):
            return port
    raise SystemExit("8611〜8620番ポートがすべて使用中のため、起動できません。")


def main() -> None:
    import uvicorn

    port = choose_port()
    global _dashboard_port
    _dashboard_port = port
    print(f"WoWs Dashboard v2 ({VERSION}): http://127.0.0.1:{port}", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
