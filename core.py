"""WoWsダッシュボード v2 のコアロジック（pandasなし）。

現行Streamlit版 app.py の計算ロジックを、数値・丸め方・並び順を
変えずに dict / list ベースへ移植したもの。画面表示（Streamlit）や
DB記録そのものは server.py が db.py 経由で行う。

設定ファイルは現行exe版と同じ場所（paths.config_path()）を共有する。
server.py / launcher_v2.py が起動前に WOWS_DASHBOARD_DATA_DIR を
%LOCALAPPDATA%\\WoWsDashboard へ向けるため、ここでは paths の
解決結果をそのまま使う。
"""

from __future__ import annotations

import json
import math
import os
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from paths import config_path
from wows_api import (
    NATION_LABELS,
    SHIP_TYPE_LABELS,
    SHIP_TYPE_SHORT,
    SHIP_TYPE_SHORT,
    WowsApiClient,
    WowsApiError,
    calculate_pr,
    get_expected_values,
    get_pr_rating_label,
)

WGC_DEFAULT_REPLAY_PATHS = [
    r"C:\Games\World_of_Warships_ASIA\replays",
    r"C:\Games\World_of_Warships\replays",
    r"D:\Games\World_of_Warships_ASIA\replays",
    r"D:\Games\World_of_Warships\replays",
]

MODE_LABELS = {
    "pvp": "総合 (ランダム戦)",
    "pvp_solo": "ソロ",
    "pvp_div": "分艦隊 (2〜3人合計)",
    "pvp_div2": "2人分艦隊",
    "pvp_div3": "3人分艦隊",
}

SHIP_TYPE_ORDER = ["Destroyer", "Cruiser", "Battleship", "AirCarrier", "Submarine"]

_config_lock = threading.Lock()


def safe_div(num: float, den: float, default: float = 0.0) -> float:
    return num / den if den > 0 else default


# =========================
# 設定
# =========================
def detect_wgc_replays_path() -> str:
    for p in WGC_DEFAULT_REPLAY_PATHS:
        if Path(p).exists():
            return p
    return WGC_DEFAULT_REPLAY_PATHS[0]


def _default_config() -> Dict[str, Any]:
    """現行版と同じ既定値＋ v2 で追加した demo_mode。"""
    return {
        "region": "ASIA",
        "application_id": "",
        "last_nickname": "",
        "replays_dir": detect_wgc_replays_path(),
        "wows_toolkit_path": "",
        "auto_save_snapshot_on_fetch": False,
        "shutdown_server_on_close": False,
        "xvm_height_ratio": 60,
        "xvm_font_size": 13.0,
        "xvm_exclude_unknown": False,
        "demo_mode": False,
    }


def _read_config_file() -> Dict[str, Any]:
    path = config_path()
    if path.exists():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(cfg, dict):
                return cfg
        except (OSError, ValueError):
            pass
    return {}


def load_config() -> Dict[str, Any]:
    """設定を読み込む。欠けたキーは既定値で補い、未知キーはそのまま保持する。"""
    with _config_lock:
        cfg = _read_config_file()
    merged = _default_config()
    merged.update(cfg)
    return merged


def save_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """設定を保存する。

    既存ファイルの内容に cfg を重ねて書くため、cfg に無いキー
    （現行版だけが使う wows_toolkit_path や将来の未知キーなど）は
    消えずに保持される。保存後の設定全体を返す。
    """
    with _config_lock:
        merged = _read_config_file()
        merged.update(cfg)
        path = config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    result = _default_config()
    result.update(merged)
    return result


def clamp_xvm_font_size(value: Any) -> float:
    """XVM文字サイズを 11〜16px・0.5刻みに丸める（不正値は既定13px）。"""
    try:
        size = float(value)
    except (TypeError, ValueError):
        return 13.0
    size = max(11.0, min(16.0, size))
    return round(size * 2) / 2


def clamp_xvm_height_ratio(value: Any) -> int:
    """XVM高さ比率を現行スライダーと同じ 25〜90% に丸める（不正値は既定60）。"""
    try:
        ratio = int(round(float(value)))
    except (TypeError, ValueError):
        return 60
    return max(25, min(90, ratio))


# =========================
# XVM デモデータ / チーム集計
# =========================
# デモ行のタプル列順は現行 app.py の DataFrame 列順そのまま:
# 艦名, Tier, 艦種, プレイヤー名, 個艦勝率, 個艦PR, 個艦平均ダメ,
# 個艦生存率, 全体勝率, 全体PR, 平均Tier, 個艦戦闘数, 全体戦闘数,
# 全体平均ダメ, 全体K/D, 個艦K/D, 個艦平均撃沈
_DEMO_XVM_ALLIES = [
    ("大和", 10, "BB", "★ pawa_udon", 58.3, 1890, 121500, 46.4, 54.4, 1520, 8.2, 420, 11976, 60370, 1.24, 1.45, 1.14),
    ("島風", 10, "DD", "Torpedo_Ninja", 56.1, 1720, 58400, 48.0, 53.2, 1480, 7.8, 310, 5400, 48200, 1.31, 1.40, 0.95),
    ("Des Moines", 10, "CA", "Radar_Support", 61.5, 2240, 96200, 44.2, 58.9, 1980, 8.9, 520, 8900, 72500, 1.65, 1.82, 1.38),
    ("Montana", 10, "BB", "USN_Heavy", 49.2, 1180, 84500, 35.1, 48.8, 1140, 7.4, 180, 3200, 51200, 0.95, 1.05, 0.88),
    ("Petropavlovsk", 10, "CA", "Petro_Main", 54.0, 1590, 81300, 42.0, 52.1, 1410, 8.1, 140, 4100, 59400, 1.18, 1.25, 1.02),
    ("白龍", 10, "CV", "Sky_Master", 55.4, 1680, 108000, 78.5, 54.0, 1560, 8.4, 210, 6200, 68100, 2.40, 3.10, 1.42),
    ("北風", 9, "DD", "Kita_Enjoyer", 52.8, 1490, 51200, 41.0, 51.4, 1320, 7.1, 260, 4800, 44300, 1.12, 1.28, 1.05),
    ("武蔵", 9, "BB", "Hotel_9", 47.5, 1020, 74200, 31.0, 47.9, 980, 6.9, 95, 2100, 46800, 0.84, 0.90, 0.78),
    ("愛宕", 8, "CA", "Atago_Fan", 51.0, 1340, 54800, 38.2, 50.2, 1210, 6.5, 190, 3600, 42100, 1.05, 1.12, 0.92),
    ("Kidd", 8, "DD", "Cap_Contester", 57.0, 1790, 41200, 51.2, 54.8, 1610, 7.5, 150, 5100, 49500, 1.38, 1.55, 1.08),
    ("Massachusetts", 8, "BB", "Secondary_Go", 50.4, 1260, 68400, 36.8, 49.8, 1190, 6.8, 130, 2800, 47900, 1.02, 1.08, 0.91),
    ("U-2501", 10, "SS", "Silent_Sub", 46.2, 920, 34500, 45.0, 48.1, 1040, 7.2, 65, 1900, 39800, 0.92, 0.88, 0.65),
]
_DEMO_XVM_ENEMIES = [
    ("Kremlin", 10, "BB", "Red_Titan", 62.4, 2380, 131200, 52.1, 60.1, 2150, 9.1, 340, 10500, 81400, 1.88, 2.15, 1.52),
    ("Alaska", 9, "CA", "Super_Cruiser", 56.8, 1760, 84200, 47.2, 55.1, 1690, 8.3, 230, 5900, 63800, 1.44, 1.58, 1.18),
    ("Gearing", 10, "DD", "Smoke_Bot", 48.1, 1110, 38900, 33.4, 48.5, 1080, 7.3, 120, 2900, 38400, 0.89, 0.92, 0.74),
    ("蔵王", 10, "CA", "HE_Spammer", 53.6, 1540, 79500, 43.8, 52.4, 1460, 8.0, 280, 7100, 61200, 1.29, 1.36, 1.04),
    ("Midway", 10, "CV", "Air_Wing", 51.2, 1380, 88400, 72.0, 50.8, 1290, 7.9, 175, 4400, 55800, 1.95, 2.40, 1.15),
    ("大和", 10, "BB", "Yamato_460", 42.1, 680, 52100, 24.5, 43.8, 710, 7.2, 410, 6800, 39100, 0.62, 0.58, 0.52),
    ("北風", 9, "DD", "Gunboat_9", 50.5, 1290, 45600, 36.2, 49.9, 1220, 7.0, 90, 3100, 43200, 1.04, 1.10, 0.94),
    ("Bismarck", 8, "BB", "Bisko_Main", 45.9, 910, 51200, 29.4, 46.8, 940, 6.2, 320, 4200, 41500, 0.82, 0.85, 0.72),
    ("Cleveland", 8, "CA", "Island_Hump", 54.2, 1580, 59800, 41.5, 52.9, 1440, 7.4, 160, 4700, 53400, 1.25, 1.32, 1.01),
    ("Kagero", 8, "DD", "Stealth_Torp", 51.9, 1410, 39400, 44.0, 50.7, 1310, 6.8, 210, 3800, 41900, 1.15, 1.22, 0.89),
    ("愛宕", 8, "CA", "Cruiser_8", 49.0, 1160, 48200, 34.0, 49.1, 1130, 6.7, 110, 2500, 45200, 0.96, 1.01, 0.86),
    ("Gato", 10, "SS", "Deep_Strike", 58.0, 1840, 52400, 55.0, 54.5, 1640, 8.2, 75, 4900, 56100, 1.52, 1.75, 1.10),
]


def _demo_xvm_row(t: Tuple[Any, ...]) -> Dict[str, Any]:
    (ship_name, tier, ship_type, player_name, ship_wr, ship_pr, ship_dmg,
     ship_surv, overall_wr, overall_pr, avg_tier, ship_battles,
     overall_battles, overall_dmg, overall_kd, ship_kd, ship_frags) = t
    is_self = str(player_name).startswith("★ ")
    return {
        "ship_name": ship_name,
        "tier": tier,
        "ship_type": ship_type,
        "player_name": str(player_name).replace("★ ", "").strip(),
        "is_self": is_self,
        "ship_wr": ship_wr,
        "ship_pr": ship_pr,
        "ship_dmg": ship_dmg,
        "ship_surv": ship_surv,
        "ship_battles": ship_battles,
        "ship_kd": ship_kd,
        "ship_frags": ship_frags,
        "overall_wr": overall_wr,
        "overall_pr": overall_pr,
        "avg_tier": avg_tier,
        "overall_battles": overall_battles,
        "overall_dmg": overall_dmg,
        "overall_kd": overall_kd,
        # r記録用（デモ行は記録対象外なので未計算）
        "account_id": None,
        "corr_r": None,
        "corr_r_weighted": None,
        "corr_ship_count": 0,
        "hidden_profile": False,
    }


def build_demo_xvm_tables() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
    """現行 app.py と同一数値のデモXVM表（dictリスト版）。並び順も現行デモ通り。"""
    ally = [_demo_xvm_row(t) for t in _DEMO_XVM_ALLIES]
    enemy = [_demo_xvm_row(t) for t in _DEMO_XVM_ENEMIES]
    meta = {"map": "Hotspot (デモマッチ)", "match_group": "pvp", "date_time": "サンプル表示"}
    return ally, enemy, meta


def team_avg_win_rate(rows: List[Dict[str, Any]]) -> Optional[float]:
    """全体勝率の平均（値のある行だけ）。現行 team_avg_win_rate と同じ。"""
    vals = [
        float(r["overall_wr"])
        for r in rows
        if isinstance(r.get("overall_wr"), (int, float))
    ]
    if not vals:
        return None
    return sum(vals) / len(vals)


# マッチングした全ユーザーの勝率×PR相関係数rの記録定義（固定）。
# 相関図のデフォルト最低戦闘数に合わせ、ランダム戦10戦以上の艦艇を対象にする。
PLAYER_R_MIN_SHIP_BATTLES = 10


def player_correlation_r(
    points: List[Tuple[float, float, int]],
) -> Tuple[Optional[float], Optional[float], int, Optional[float], Optional[float], Optional[float]]:
    """艦艇ごとの (勝率%, PR, 戦闘数) から通常rと戦闘数加重rを計算する。

    戻り値は (r, 加重r, 対象隻数, 傾き, y切片, x切片)。
    傾きは回帰直線 勝率 = 傾き×PR + y切片 の傾き（勝率%/PR）。
    y切片はPR=0のときの勝率、x切片は勝率=0のときのPR（どちらも外挿値）。
    対象2隻未満・分散0は計算不能分を None にする。
    相関図フロント側の計算式と同じPearson相関。
    """
    pts = [(float(wr), float(pr), max(0, int(b))) for wr, pr, b in points]
    n = len(pts)
    if n < 2:
        return None, None, n, None, None, None
    xs = [p[1] for p in pts]  # PR
    ys = [p[0] for p in pts]  # 勝率
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    r = sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else None
    ws = [float(p[2]) for p in pts]
    w_sum = sum(ws)
    r_weighted: Optional[float] = None
    if w_sum > 0:
        wmx = sum(w * x for w, x in zip(ws, xs)) / w_sum
        wmy = sum(w * y for w, y in zip(ws, ys)) / w_sum
        wsxx = sum(w * (x - wmx) ** 2 for w, x in zip(ws, xs))
        wsyy = sum(w * (y - wmy) ** 2 for w, y in zip(ws, ys))
        wsxy = sum(w * (x - wmx) * (y - wmy) for w, x, y in zip(ws, xs, ys))
        if wsxx > 0 and wsyy > 0:
            r_weighted = wsxy / math.sqrt(wsxx * wsyy)
    slope = sxy / sxx if sxx > 0 else None
    intercept = my - slope * mx if slope is not None else None
    x_intercept = (
        -intercept / slope
        if slope is not None and intercept is not None and slope != 0
        else None
    )
    return (
        round(r, 6) if r is not None else None,
        round(r_weighted, 6) if r_weighted is not None else None,
        n,
        round(slope, 8) if slope is not None else None,
        round(intercept, 4) if intercept is not None else None,
        round(x_intercept, 1) if x_intercept is not None else None,
    )


COMBAT_POWER_DEFAULTS = {
    "overall_weight": 60,
    "wr_weight": 50,
    "overall_reliability_battles": 1000,
    "ship_reliability_battles": 50,
}


def _power_component(wr, pr, battles, full_at, wr_weight):
    if wr is None and pr is None:
        return None
    wr_score = (float(wr) - 49) * 250 if wr is not None else None
    pr_score = (float(pr) - 1100) * 2.5 if pr is not None else None
    if wr_score is not None and pr_score is not None:
        w = min(100, max(0, wr_weight)) / 100
        score = wr_score * w + pr_score * (1 - w)
    else:
        score = wr_score if wr_score is not None else pr_score
    reliability = 1 - math.exp(-max(0, battles or 0) / max(1, full_at))
    return score * reliability


def combat_power(row: Dict[str, Any], cfg: Optional[Dict[str, Any]] = None) -> int:
    """戦闘力0〜10000（5000が平均）。フロント lib/combatPower.ts と同式。

    非公開・データなしは平均値5000。
    """
    settings = {**COMBAT_POWER_DEFAULTS, **(cfg or {})}
    if row.get("hidden_profile"):
        return 5000
    overall = _power_component(
        row.get("overall_wr"), row.get("overall_pr"), row.get("overall_battles"),
        settings["overall_reliability_battles"], settings["wr_weight"],
    )
    ship = _power_component(
        row.get("ship_wr"), row.get("ship_pr"), row.get("ship_battles"),
        settings["ship_reliability_battles"], settings["wr_weight"],
    )
    if overall is None and ship is None:
        return 5000
    if overall is not None and ship is not None:
        ow = min(100, max(0, settings["overall_weight"])) / 100
        deviation = overall * ow + ship * (1 - ow)
    else:
        deviation = overall if overall is not None else ship
    return int(round(min(10000, max(0, 5000 + deviation))))


def team_avg_combat_power(
    rows: List[Dict[str, Any]], cfg: Optional[Dict[str, Any]] = None
) -> Optional[float]:
    if not rows:
        return None
    return round(sum(combat_power(r, cfg) for r in rows) / len(rows), 1)


def team_avg_r(rows: List[Dict[str, Any]], weighted: bool = False) -> Optional[float]:
    """チーム内のr平均（計算できた行だけ）。weighted=True で加重rの平均。"""
    key = "corr_r_weighted" if weighted else "corr_r"
    vals = [
        float(r[key]) for r in rows if isinstance(r.get(key), (int, float))
    ]
    if not vals:
        return None
    return round(sum(vals) / len(vals), 6)


def summarize_team_composition(rows: List[Dict[str, Any]]) -> str:
    """艦種内訳・平均PRをコンパクトな文字列で返す（現行と同形式）。

    例: "DD3 / CA3 / BB4 / CV1 / SS1 ｜ 平均PR 1,520"
    艦種の並びは現行通り DD, CA, BB, CV, SS。
    """
    if not rows:
        return ""
    parts = []
    counts: Dict[str, int] = {}
    for r in rows:
        t = str(r.get("ship_type") or "")
        if t:
            counts[t] = counts.get(t, 0) + 1
    type_str = " / ".join(
        f"{t}{counts[t]}" for t in ["DD", "CA", "BB", "CV", "SS"] if t in counts
    )
    if type_str:
        parts.append(type_str)
    pr_vals = [
        float(r["overall_pr"])
        for r in rows
        if isinstance(r.get("overall_pr"), (int, float))
    ]
    if pr_vals:
        parts.append(f"平均PR {int(round(sum(pr_vals) / len(pr_vals))):,}")
    return " ｜ ".join(parts)


# =========================
# XVM 実マッチ取得
# =========================
def fetch_xvm_match_data(
    client: WowsApiClient,
    arena_data: Dict[str, Any],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int]]:
    """tempArenaInfo.json の内容から敵味方の戦績行を作る（現行と同じ計算）。

    並び順: CV, BB, CA, DD, SS → Tier降順 → プレイヤー名
    （自艦は現行通り「★ 名前」で並べ替え判定する）。
    戻り値の3つ目は自プレイヤーの account_id / 戦闘数 / 勝利数。
    """
    vehicles = arena_data.get("vehicles", []) or []
    nicknames = [
        v.get("name", "")
        for v in vehicles
        if isinstance(v, dict) and v.get("name") and not str(v.get("name")).startswith(":")
    ]
    id_map = client.resolve_exact_account_ids(nicknames)

    valid_ids = sorted({aid for aid in id_map.values() if aid is not None})
    batch_info = client.get_batch_player_info(valid_ids)
    batch_ships = client.get_batch_ship_stats_minimal(valid_ids)

    ally_rows: List[Dict[str, Any]] = []
    enemy_rows: List[Dict[str, Any]] = []
    local_player_stats: Dict[str, int] = {
        "account_id": 0, "battles": 0, "wins": 0,
        # ソロ/プラ分類用の内訳戦闘数。-1 は未取得（バッチ取得に含まれない場合）。
        "solo_battles": -1, "div2_battles": -1, "div3_battles": -1,
    }

    for v in vehicles:
        if not isinstance(v, dict):
            continue
        name = str(v.get("name", "Unknown"))
        try:
            relation = int(v.get("relation", 1))
        except (TypeError, ValueError):
            relation = 1
        ship_id = str(v.get("shipId", ""))

        ship_meta = encyclopedia.get(ship_id, {})
        ship_name = ship_meta.get("name") or f"Ship({ship_id})"
        ship_tier = int(ship_meta.get("tier") or 0)
        ship_type_raw = ship_meta.get("type") or "Unknown"
        ship_type = SHIP_TYPE_SHORT.get(ship_type_raw, ship_type_raw)

        row: Dict[str, Any] = {
            "ship_name": ship_name,
            "tier": ship_tier,
            "ship_type": ship_type,
            "player_name": name,
            "is_self": relation == 0,
            "ship_wr": None,
            "ship_pr": None,
            "ship_dmg": None,
            "ship_surv": None,
            "ship_battles": None,
            "ship_kd": None,
            "ship_frags": None,
            "overall_wr": None,
            "overall_pr": None,
            "avg_tier": None,
            "overall_battles": None,
            "overall_dmg": None,
            "overall_kd": None,
            # r記録用。非公開プロフィール・計算不能は corr_r=None のまま記録する
            "account_id": None,
            "corr_r": None,
            "corr_r_weighted": None,
            "corr_ship_count": 0,
            "corr_slope": None,
            "corr_intercept": None,
            "corr_x_intercept": None,
            "hidden_profile": False,
        }

        acc_id = id_map.get(name)
        if acc_id is not None:
            row["account_id"] = int(acc_id)
        if acc_id is not None:
            p_data = batch_info.get(str(acc_id)) or {}
            row["hidden_profile"] = bool(p_data.get("hidden_profile"))
            if not p_data.get("hidden_profile"):
                pvp = (p_data.get("statistics") or {}).get("pvp") or {}
                o_b = int(pvp.get("battles", 0) or 0)
                o_w = int(pvp.get("wins", 0) or 0)
                if relation == 0 and o_b > 0:
                    stats_all = p_data.get("statistics") or {}

                    def _mode_battles(key: str) -> int:
                        sub = stats_all.get(key)
                        if not isinstance(sub, dict):
                            return -1
                        return int(sub.get("battles", 0) or 0)

                    local_player_stats = {
                        "account_id": int(acc_id),
                        "battles": o_b,
                        "wins": o_w,
                        "solo_battles": _mode_battles("pvp_solo"),
                        "div2_battles": _mode_battles("pvp_div2"),
                        "div3_battles": _mode_battles("pvp_div3"),
                    }
                if o_b > 0:
                    o_dmg = int(pvp.get("damage_dealt", 0) or 0)
                    o_frags = int(pvp.get("frags", 0) or 0)
                    o_surv = int(pvp.get("survived_battles", 0) or 0)
                    o_deaths = max(o_b - o_surv, 0)
                    row["overall_battles"] = o_b
                    row["overall_wr"] = round(o_w * 100.0 / o_b, 1)
                    row["overall_dmg"] = round(o_dmg / o_b)
                    row["overall_kd"] = round(safe_div(o_frags, o_deaths, float(o_frags)), 2)

                ships_list = batch_ships.get(str(acc_id), [])
                tier_weight_sum = 0
                total_ship_b = 0
                pr_weight_sum = 0.0
                corr_points: List[Tuple[float, float, int]] = []

                for s in ships_list:
                    spvp = s.get("pvp") or {}
                    sb = int(spvp.get("battles", 0) or 0)
                    if sb <= 0:
                        continue
                    sid_str = str(s.get("ship_id", ""))
                    smeta = encyclopedia.get(sid_str, {})
                    stier = int(smeta.get("tier") or 0)
                    stype = smeta.get("type") or "Unknown"

                    sw = int(spvp.get("wins", 0) or 0)
                    sdmg = int(spvp.get("damage_dealt", 0) or 0)
                    sfrags = int(spvp.get("frags", 0) or 0)
                    ssurv = int(spvp.get("survived_battles", 0) or 0)
                    sdeaths = max(sb - ssurv, 0)

                    s_wr = sw * 100.0 / sb
                    s_avg_dmg = sdmg / sb
                    s_avg_frags = sfrags / sb
                    exp_d, exp_f, exp_w = get_expected_values(sid_str, stype, stier, expected_map)
                    s_pr = calculate_pr(s_avg_dmg, s_avg_frags, s_wr, exp_d, exp_f, exp_w)

                    if stier > 0:
                        tier_weight_sum += stier * sb
                        total_ship_b += sb
                    pr_weight_sum += s_pr * sb
                    if sb >= PLAYER_R_MIN_SHIP_BATTLES:
                        corr_points.append((s_wr, float(s_pr), sb))

                    if sid_str == ship_id:
                        row["ship_battles"] = sb
                        row["ship_wr"] = round(s_wr, 1)
                        row["ship_pr"] = s_pr
                        row["ship_dmg"] = round(s_avg_dmg)
                        row["ship_surv"] = round(ssurv * 100.0 / sb, 1)
                        row["ship_kd"] = round(safe_div(sfrags, sdeaths, float(sfrags)), 2)
                        row["ship_frags"] = round(s_avg_frags, 2)

                if total_ship_b > 0:
                    row["avg_tier"] = round(tier_weight_sum / total_ship_b, 1)
                    row["overall_pr"] = round(pr_weight_sum / total_ship_b)
                (corr_r, corr_r_weighted, corr_ship_count,
                 corr_slope, corr_intercept, corr_x_intercept) = (
                    player_correlation_r(corr_points)
                )
                row["corr_r"] = corr_r
                row["corr_r_weighted"] = corr_r_weighted
                row["corr_ship_count"] = corr_ship_count
                row["corr_slope"] = corr_slope
                row["corr_intercept"] = corr_intercept
                row["corr_x_intercept"] = corr_x_intercept

        if relation in (0, 1):
            ally_rows.append(row)
        else:
            enemy_rows.append(row)

    type_order = {"CV": 0, "BB": 1, "CA": 2, "DD": 3, "SS": 4}
    for lst in (ally_rows, enemy_rows):
        lst.sort(
            key=lambda r: (
                type_order.get(r["ship_type"], 9),
                -r["tier"],
                f"★ {r['player_name']}" if r["is_self"] else r["player_name"],
            )
        )

    return ally_rows, enemy_rows, local_player_stats


# =========================
# 個人戦績ヘルパー
# =========================
def merge_div_stats(div2: Optional[Dict[str, Any]], div3: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    d2 = div2 or {}
    d3 = div3 or {}
    merged: Dict[str, Any] = {}
    for key in ["battles", "wins", "damage_dealt", "frags", "survived_battles", "xp", "planes_killed"]:
        merged[key] = int(d2.get(key, 0) or 0) + int(d3.get(key, 0) or 0)
    merged["max_damage_dealt"] = max(
        int(d2.get("max_damage_dealt", 0) or 0),
        int(d3.get("max_damage_dealt", 0) or 0),
    )
    for sub in ["main_battery", "torpedoes"]:
        s2 = d2.get(sub, {}) or {}
        s3 = d3.get(sub, {}) or {}
        merged[sub] = {
            "shots": int(s2.get("shots", 0) or 0) + int(s3.get("shots", 0) or 0),
            "hits": int(s2.get("hits", 0) or 0) + int(s3.get("hits", 0) or 0),
        }
    return merged


def extract_mode_stats(stats_container: Dict[str, Any], mode_key: str) -> Dict[str, Any]:
    if mode_key == "pvp_div":
        return merge_div_stats(stats_container.get("pvp_div2"), stats_container.get("pvp_div3"))
    return stats_container.get(mode_key) or {}


def build_demo_personal_data(
    custom_nickname: Optional[str] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, float]], bool]:
    """現行 app.py と同一数値のデモ個人戦績生データ。"""
    disp_name = custom_nickname or "Admiral_Demo (サンプル)"
    player_info = {
        "nickname": disp_name,
        "account_id": 999999999,
        "statistics": {
            "pvp": {"battles": 4250, "wins": 2380, "damage_dealt": 318750000, "frags": 4890, "survived_battles": 1785, "xp": 6120000, "planes_killed": 9350},
            "pvp_solo": {"battles": 2850, "wins": 1510, "damage_dealt": 205200000, "frags": 3150, "survived_battles": 1140, "xp": 3990000, "planes_killed": 6100},
            "pvp_div2": {"battles": 950, "wins": 580, "damage_dealt": 76950000, "frags": 1160, "survived_battles": 430, "xp": 1444000, "planes_killed": 2200},
            "pvp_div3": {"battles": 450, "wins": 290, "damage_dealt": 36600000, "frags": 580, "survived_battles": 215, "xp": 686000, "planes_killed": 1050},
        },
    }
    demo_specs = [
        ("1", "大和", 10, "Battleship", "japan", 420, 245, 51240000, 480, 195, 285000, 32.4, 0.0),
        ("2", "島風", 10, "Destroyer", "japan", 380, 210, 19380000, 360, 175, 198000, 28.1, 11.4),
        ("3", "蔵王", 10, "Cruiser", "japan", 260, 152, 22620000, 290, 118, 242000, 36.8, 7.2),
        ("4", "Montana", 10, "Battleship", "usa", 310, 178, 34720000, 340, 140, 261000, 33.9, 0.0),
        ("5", "Des Moines", 10, "Cruiser", "usa", 340, 204, 28900000, 410, 150, 238000, 39.2, 0.0),
        ("6", "Gearing", 10, "Destroyer", "usa", 220, 121, 10560000, 210, 95, 165000, 35.1, 9.8),
        ("7", "Kremlin", 10, "Battleship", "ussr", 190, 112, 22420000, 215, 88, 254000, 31.2, 0.0),
        ("8", "Petropavlovsk", 10, "Cruiser", "ussr", 230, 138, 19780000, 270, 110, 228000, 37.5, 0.0),
        ("9", "北風", 9, "Destroyer", "japan", 290, 174, 17400000, 350, 135, 189000, 38.4, 10.2),
        ("10", "武蔵", 9, "Battleship", "japan", 250, 155, 29500000, 310, 122, 276000, 31.8, 0.0),
        ("11", "Alaska", 9, "Cruiser", "usa", 210, 126, 17850000, 245, 102, 214000, 36.0, 0.0),
        ("12", "愛宕", 8, "Cruiser", "japan", 310, 177, 19840000, 340, 138, 195000, 37.1, 8.6),
        ("13", "Kidd", 8, "Destroyer", "usa", 180, 108, 7200000, 195, 92, 138000, 39.5, 8.1),
        ("14", "Massachusetts", 8, "Battleship", "usa", 240, 142, 21600000, 280, 105, 212000, 30.5, 0.0),
        ("15", "白龍", 10, "AirCarrier", "japan", 160, 96, 19200000, 220, 130, 265000, 0.0, 0.0),
        ("16", "Midway", 10, "AirCarrier", "usa", 140, 77, 14840000, 185, 112, 232000, 0.0, 0.0),
        ("17", "U-2501", 10, "Submarine", "germany", 80, 44, 4160000, 75, 42, 128000, 0.0, 24.5),
    ]
    raw_ships = []
    encyclopedia = {}
    for sid, name, tier, stype, nation, b, w, dmg, f, surv, mdmg, m_acc, t_acc in demo_specs:
        encyclopedia[sid] = {"ship_id": int(sid), "name": name, "tier": tier, "type": stype, "nation": nation}
        solo_b = round(b * 0.67)
        div2_b = round(b * 0.22)
        div3_b = max(b - solo_b - div2_b, 0)
        solo_w = round(w * 0.63)
        div2_w = round(w * 0.24)
        div3_w = max(w - solo_w - div2_w, 0)
        raw_ships.append({
            "ship_id": int(sid),
            "pvp": {"battles": b, "wins": w, "damage_dealt": dmg, "frags": f, "survived_battles": surv, "max_damage_dealt": mdmg, "main_battery": {"shots": 1000, "hits": int(m_acc * 10)}, "torpedoes": {"shots": 1000, "hits": int(t_acc * 10)}},
            "pvp_solo": {"battles": solo_b, "wins": solo_w, "damage_dealt": round(dmg * 0.64), "frags": round(f * 0.64), "survived_battles": round(surv * 0.62), "max_damage_dealt": mdmg, "main_battery": {"shots": 670, "hits": int(m_acc * 6.7)}, "torpedoes": {"shots": 670, "hits": int(t_acc * 6.7)}},
            "pvp_div2": {"battles": div2_b, "wins": div2_w, "damage_dealt": round(dmg * 0.24), "frags": round(f * 0.24), "survived_battles": round(surv * 0.25), "max_damage_dealt": mdmg, "main_battery": {"shots": 220, "hits": int(m_acc * 2.2)}, "torpedoes": {"shots": 220, "hits": int(t_acc * 2.2)}},
            "pvp_div3": {"battles": div3_b, "wins": div3_w, "damage_dealt": round(dmg * 0.12), "frags": max(f - round(f * 0.64) - round(f * 0.24), 0), "survived_battles": max(surv - round(surv * 0.62) - round(surv * 0.25), 0), "max_damage_dealt": mdmg, "main_battery": {"shots": 110, "hits": int(m_acc * 1.1)}, "torpedoes": {"shots": 110, "hits": int(t_acc * 1.1)}},
        })
    return player_info, raw_ships, encyclopedia, {}, False


def transform_ship_stats(
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    mode_key: str = "pvp",
    expected_map: Optional[Dict[str, Dict[str, float]]] = None,
) -> List[Dict[str, Any]]:
    """艦艇別戦績を行dictリストにする（現行 DataFrame と同じ列・丸め・並び順）。"""
    rows = []
    for item in raw_ships:
        stats = extract_mode_stats(item, mode_key)
        battles = int(stats.get("battles", 0) or 0)
        if battles <= 0:
            continue

        sid = str(item.get("ship_id", ""))
        meta = encyclopedia.get(sid, {})
        name = meta.get("name") or f"Unknown ({sid})"
        tier = int(meta.get("tier") or 0)
        stype = meta.get("type") or "Unknown"
        nation = meta.get("nation") or "unknown"

        wins = int(stats.get("wins", 0) or 0)
        dmg = int(stats.get("damage_dealt", 0) or 0)
        frags = int(stats.get("frags", 0) or 0)
        surv = int(stats.get("survived_battles", 0) or 0)
        deaths = max(battles - surv, 0)
        max_dmg = int(stats.get("max_damage_dealt", 0) or 0)

        win_rate = safe_div(wins * 100.0, battles)
        avg_dmg = safe_div(dmg, battles)
        avg_frags = safe_div(frags, battles)

        exp_dmg, exp_frags, exp_wr = get_expected_values(sid, stype, tier, expected_map)
        pr = calculate_pr(avg_dmg, avg_frags, win_rate, exp_dmg, exp_frags, exp_wr)
        pr_rank, _ = get_pr_rating_label(pr)

        main_b = stats.get("main_battery", {}) or {}
        torp = stats.get("torpedoes", {}) or {}

        rows.append(
            {
                "ship_id": sid,
                "艦名": name,
                "Tier": tier,
                "艦種": SHIP_TYPE_LABELS.get(stype, stype),
                "艦種コード": stype,
                "国家": NATION_LABELS.get(nation, nation),
                "戦闘数": battles,
                "勝利数": wins,
                "勝率 (%)": round(win_rate, 2),
                "PR": pr,
                "PRランク": pr_rank,
                "平均与ダメ": round(avg_dmg),
                "総与ダメ": dmg,
                "平均撃沈": round(avg_frags, 2),
                "K/D比": round(safe_div(frags, deaths, float(frags)), 2),
                "生存率 (%)": round(safe_div(surv * 100, battles), 2),
                "最大与ダメ": max_dmg,
                "主砲命中率 (%)": round(safe_div(int(main_b.get("hits", 0) or 0) * 100, int(main_b.get("shots", 0) or 0)), 1),
                "魚雷命中率 (%)": round(safe_div(int(torp.get("hits", 0) or 0) * 100, int(torp.get("shots", 0) or 0)), 1),
            }
        )

    rows.sort(key=lambda r: (-r["戦闘数"], -r["勝率 (%)"]))
    return rows


def compute_weighted_pr(ship_rows: List[Dict[str, Any]]) -> int:
    total = sum(int(r["戦闘数"]) for r in ship_rows)
    if total <= 0:
        return 0
    return round(sum(r["PR"] * r["戦闘数"] for r in ship_rows) / total)


def compute_weighted_avg_tier(ship_rows: List[Dict[str, Any]]) -> float:
    valid = [r for r in ship_rows if r["Tier"] > 0 and r["戦闘数"] > 0]
    total_battles = sum(int(r["戦闘数"]) for r in valid)
    if total_battles <= 0:
        return 0.0
    return float(sum(r["Tier"] * r["戦闘数"] for r in valid) / total_battles)


def build_ship_type_performance(ship_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """艦種別パフォーマンス（現行と同じ集計。平均撃沈・生存率の丸め済み行値から逆算）。"""
    rows = []
    for code in SHIP_TYPE_ORDER:
        label = SHIP_TYPE_LABELS.get(code, code)
        sub = [r for r in ship_rows if r["艦種コード"] == code]
        battles = sum(int(r["戦闘数"]) for r in sub)
        if battles <= 0:
            rows.append({"艦種": label, "戦闘数": 0, "勝率 (%)": None, "PR": None,
                         "平均与ダメ": None, "K/D比": None, "生存率 (%)": None})
            continue
        wins = sum(int(r["勝利数"]) for r in sub)
        frags = float(sum(r["平均撃沈"] * r["戦闘数"] for r in sub))
        survived = float(sum(r["生存率 (%)"] / 100.0 * r["戦闘数"] for r in sub))
        deaths = max(battles - survived, 0.0)
        rows.append({
            "艦種": label,
            "戦闘数": battles,
            "勝率 (%)": round(wins * 100.0 / battles, 2),
            "PR": compute_weighted_pr(sub),
            "平均与ダメ": round(float(sum(r["総与ダメ"] for r in sub)) / battles),
            "K/D比": round(safe_div(frags, deaths, frags), 2),
            "生存率 (%)": round(survived * 100.0 / battles, 1),
        })
    return rows


def build_tier_performance(ship_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Tier別の戦闘数・割合・勝率・PR。戦闘のあるTierだけを昇順に並べる。"""
    valid = [r for r in ship_rows if r["Tier"] > 0 and r["戦闘数"] > 0]
    total = sum(int(r["戦闘数"]) for r in valid)
    if total <= 0:
        return []
    rows = []
    for tier in sorted({int(r["Tier"]) for r in valid}):
        sub = [r for r in valid if int(r["Tier"]) == tier]
        battles = sum(int(r["戦闘数"]) for r in sub)
        wins = sum(int(r["勝利数"]) for r in sub)
        rows.append({
            "Tier": f"T{tier}",
            "戦闘数": battles,
            "割合 (%)": round(battles * 100.0 / total, 1),
            "勝率 (%)": round(wins * 100.0 / battles, 2),
            "PR": compute_weighted_pr(sub),
        })
    return rows


def summarize_mode_kpis(stats: Dict[str, Any]) -> Dict[str, float]:
    battles = int(stats.get("battles", 0) or 0)
    wins = int(stats.get("wins", 0) or 0)
    dmg = int(stats.get("damage_dealt", 0) or 0)
    frags = int(stats.get("frags", 0) or 0)
    surv = int(stats.get("survived_battles", 0) or 0)
    xp = int(stats.get("xp", 0) or 0)
    deaths = max(battles - surv, 0)
    return {
        "battles": battles,
        "win_rate": safe_div(wins * 100.0, battles),
        "avg_dmg": safe_div(dmg, battles),
        "kd": safe_div(frags, deaths, float(frags)),
        "surv_rate": safe_div(surv * 100.0, battles),
        "avg_xp": safe_div(xp, battles),
    }


def load_player_by_nickname(app_id: str, region: str, nickname: str) -> Dict[str, Any]:
    """プレイヤー生データを取得する。

    DBへの勝敗紐付け（resolve_pending_xvm_results_by_api）は
    呼び出し側（server.py）が取得後に行う。
    """
    client = WowsApiClient(app_id, region)
    id_map = client.resolve_exact_account_ids([nickname])
    acc_id = id_map.get(nickname)
    if acc_id is None:
        matches = client.search_players(nickname, limit=1)
        if not matches:
            raise WowsApiError(f"プレイヤー「{nickname}」が見つかりませんでした。")
        acc_id = int(matches[0]["account_id"])
    p_info = client.get_player_info(acc_id)
    r_ships = client.get_ship_stats(acc_id)
    ency = client.get_encyclopedia_ships()
    exp_map, is_official = client.get_expected_values_map()
    return {
        "region": region,
        "player_info": p_info,
        "raw_ships": r_ships,
        "encyclopedia": ency,
        "expected_map": exp_map,
        "using_official_expected": is_official,
    }


# =========================
# 個人戦績「総合」ペイロード
# =========================
def build_personal_payload(
    player_info: Dict[str, Any],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    region: str,
    mode_key: str = "pvp",
    demo: bool = False,
) -> Dict[str, Any]:
    """KPI6＋艦種別＋Tier別＋ソロ/分艦隊内訳（現行「総合」ページと同じ数値）。

    KPIの戦闘数・勝率・総合PR・平均Tierは選択モードの値。
    勝率/PR乖離（プラ−ソロ）とソロ/分艦隊内訳はモードによらず常に
    ソロ vs 分艦隊合計で計算する（現行通り）。
    丸めは現行表示に合わせる（勝率・平均Tier・乖離は小数2桁など）。
    """
    nickname = str(player_info.get("nickname", "Unknown"))
    account_id = int(player_info.get("account_id", 0) or 0)
    stats_all = player_info.get("statistics", {}) or {}

    mode_stats = extract_mode_stats(stats_all, mode_key)
    kpis = summarize_mode_kpis(mode_stats)
    ship_rows = transform_ship_stats(
        raw_ships, encyclopedia, mode_key=mode_key, expected_map=expected_map
    )
    overall_pr = compute_weighted_pr(ship_rows)
    pr_rank_name, _ = get_pr_rating_label(overall_pr)
    avg_tier = compute_weighted_avg_tier(ship_rows)

    solo_k = summarize_mode_kpis(extract_mode_stats(stats_all, "pvp_solo"))
    div_k = summarize_mode_kpis(extract_mode_stats(stats_all, "pvp_div"))
    div2_k = summarize_mode_kpis(extract_mode_stats(stats_all, "pvp_div2"))
    div3_k = summarize_mode_kpis(extract_mode_stats(stats_all, "pvp_div3"))
    solo_pr = compute_weighted_pr(
        transform_ship_stats(raw_ships, encyclopedia, "pvp_solo", expected_map)
    )
    div_pr = compute_weighted_pr(
        transform_ship_stats(raw_ships, encyclopedia, "pvp_div", expected_map)
    )
    div2_pr = compute_weighted_pr(
        transform_ship_stats(raw_ships, encyclopedia, "pvp_div2", expected_map)
    )
    div3_pr = compute_weighted_pr(
        transform_ship_stats(raw_ships, encyclopedia, "pvp_div3", expected_map)
    )

    ship_types = [
        {
            "label": r["艦種"],
            "battles": r["戦闘数"],
            "win_rate": r["勝率 (%)"],
            "pr": r["PR"],
            "avg_dmg": r["平均与ダメ"],
            "kd": r["K/D比"],
            "surv_rate": r["生存率 (%)"],
        }
        for r in build_ship_type_performance(ship_rows)
    ]
    tiers = [
        {
            "tier_label": r["Tier"],
            "battles": r["戦闘数"],
            "share": r["割合 (%)"],
            "win_rate": r["勝率 (%)"],
            "pr": r["PR"],
        }
        for r in build_tier_performance(ship_rows)
    ]

    def _solo_div_row(label: str, k: Dict[str, float], pr: int) -> Dict[str, Any]:
        return {
            "label": label,
            "battles": int(k["battles"]),
            "win_rate": round(k["win_rate"], 2),
            "pr": pr,
            "avg_dmg": round(k["avg_dmg"]),
            "kd": round(k["kd"], 2),
            "surv_rate": round(k["surv_rate"], 1),
        }

    solo_div = [
        _solo_div_row("ソロ", solo_k, solo_pr),
        _solo_div_row("分艦隊 (合計)", div_k, div_pr),
        _solo_div_row("2人分艦隊", div2_k, div2_pr),
        _solo_div_row("3人分艦隊", div3_k, div3_pr),
    ]

    return {
        "nickname": nickname,
        "account_id": account_id,
        "region": region,
        "mode": mode_key,
        "demo": demo,
        "kpi": {
            "battles": int(kpis["battles"]),
            "win_rate": round(kpis["win_rate"], 2),
            "pr": overall_pr,
            "pr_rank": pr_rank_name,
            "avg_tier": round(avg_tier, 2),
            "wr_divergence": round(div_k["win_rate"] - solo_k["win_rate"], 2),
            "wr_solo": round(solo_k["win_rate"], 2),
            "wr_div": round(div_k["win_rate"], 2),
            "pr_divergence": div_pr - solo_pr,
            "pr_solo": solo_pr,
            "pr_div": div_pr,
            # 総合以外のページ見出しKPI（現行版の8指標）用
            "avg_dmg": round(kpis["avg_dmg"]),
            "kd": round(kpis["kd"], 2),
            "surv_rate": round(kpis["surv_rate"], 1),
            "avg_xp": round(kpis["avg_xp"]),
        },
        "ship_types": ship_types,
        "tiers": tiers,
        "solo_div": solo_div,
    }


# =========================
# 全画面移行: 共通ヘルパー
# =========================
def _clamp100(val: float) -> float:
    return max(0.0, min(100.0, val))


def player_header(
    player_info: Dict[str, Any],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    region: str,
    mode_key: str,
    demo: bool,
) -> Dict[str, Any]:
    """各個人戦績ページ共通の見出し情報（KPI含む）。build_personal_payload と同数値。"""
    payload = build_personal_payload(
        player_info, raw_ships, encyclopedia, expected_map, region,
        mode_key=mode_key, demo=demo,
    )
    return {
        "nickname": payload["nickname"],
        "account_id": payload["account_id"],
        "region": payload["region"],
        "mode": payload["mode"],
        "mode_label": MODE_LABELS.get(mode_key, mode_key),
        "demo": payload["demo"],
        "kpi": payload["kpi"],
    }


def _nation_code_of(row: Dict[str, Any], encyclopedia: Dict[str, Dict[str, Any]]) -> str:
    meta = encyclopedia.get(str(row.get("ship_id", "")), {}) if encyclopedia else {}
    return str(meta.get("nation") or "unknown")


def _filter_options(
    ship_rows: List[Dict[str, Any]], encyclopedia: Dict[str, Dict[str, Any]]
) -> Dict[str, Any]:
    types = []
    seen_types = set()
    for code in SHIP_TYPE_ORDER:
        label = SHIP_TYPE_LABELS.get(code, code)
        if any(r["艦種コード"] == code for r in ship_rows):
            types.append({"code": code, "short": SHIP_TYPE_SHORT.get(code, code), "label": label})
            seen_types.add(code)
    for r in ship_rows:
        code = str(r["艦種コード"])
        if code not in seen_types:
            types.append({"code": code, "short": SHIP_TYPE_SHORT.get(code, code), "label": r["艦種"]})
            seen_types.add(code)
    tiers = sorted({int(r["Tier"]) for r in ship_rows if int(r["Tier"]) > 0})
    nations_map: Dict[str, str] = {}
    for r in ship_rows:
        nations_map[_nation_code_of(r, encyclopedia)] = str(r["国家"])
    nations = [
        {"code": code, "label": nations_map[code]}
        for code in sorted(nations_map, key=lambda c: nations_map[c])
    ]
    return {"ship_types": types, "tiers": tiers, "nations": nations}


# =========================
# プレイスタイル診断（純Python実装）
# =========================
def compute_playstyle_profile_rows(
    ship_rows: List[Dict[str, Any]],
    stats_all: Dict[str, Any],
    expected_map: Optional[Dict[str, Dict[str, float]]] = None,
) -> Dict[str, Any]:
    """6軸スコアと診断説明文。タイプ名は表示しない方針のため返さない。"""
    total_b = float(sum(int(r["戦闘数"]) for r in ship_rows))
    if not ship_rows or total_b <= 0:
        return {"scores": [], "summary": "戦闘データがありません。", "raw": {}}

    dmg_ratios, frag_ratios, weights = [], [], []
    for r in ship_rows:
        b = float(r["戦闘数"])
        if b <= 0:
            continue
        exp_d, exp_f, _ = get_expected_values(
            str(r.get("ship_id", "")), str(r.get("艦種コード", "Unknown")),
            int(r.get("Tier", 0)), expected_map,
        )
        dmg_ratios.append(safe_div(float(r["平均与ダメ"]), exp_d, 1.0))
        frag_ratios.append(safe_div(float(r["平均撃沈"]), exp_f, 1.0))
        weights.append(b)
    w_sum = sum(weights) or 1.0
    avg_dmg_ratio = sum(d * w for d, w in zip(dmg_ratios, weights)) / w_sum
    avg_frag_ratio = sum(f * w for f, w in zip(frag_ratios, weights)) / w_sum
    overall_wr = float(sum(r["勝率 (%)"] * r["戦闘数"] for r in ship_rows)) / total_b
    overall_surv = float(sum(r["生存率 (%)"] * r["戦闘数"] for r in ship_rows)) / total_b
    gun_ships = [r for r in ship_rows if float(r["主砲命中率 (%)"]) > 0]
    gun_b = float(sum(int(r["戦闘数"]) for r in gun_ships))
    if gun_ships and gun_b > 0:
        avg_acc = float(sum(r["主砲命中率 (%)"] * r["戦闘数"] for r in gun_ships)) / gun_b
    else:
        avg_acc = 30.0

    solo = stats_all.get("pvp_solo") or {}
    div2 = stats_all.get("pvp_div2") or {}
    div3 = stats_all.get("pvp_div3") or {}
    solo_b = int(solo.get("battles", 0) or 0)
    div_b = int(div2.get("battles", 0) or 0) + int(div3.get("battles", 0) or 0)
    solo_wr = safe_div(int(solo.get("wins", 0) or 0) * 100.0, solo_b, overall_wr)
    div_wr = safe_div(
        (int(div2.get("wins", 0) or 0) + int(div3.get("wins", 0) or 0)) * 100.0,
        div_b, solo_wr,
    )
    div_boost = div_wr - solo_wr if (solo_b >= 10 and div_b >= 10) else 0.0

    s_firepower = _clamp100(50.0 + (avg_dmg_ratio - 1.0) * 100.0)
    s_lethal = _clamp100(50.0 + (avg_frag_ratio - 1.0) * 85.0)
    s_winrate = _clamp100(50.0 + (overall_wr - 50.0) * 4.0)
    s_survival = _clamp100(50.0 + (overall_surv - 38.0) * 2.5)
    s_accuracy = _clamp100(50.0 + (avg_acc - 32.0) * 3.5)
    s_synergy = _clamp100(50.0 + div_boost * 4.5)

    score_items = [
        ("firepower", "火力 (与ダメ比)", round(s_firepower, 1)),
        ("lethal", "決定力 (撃沈比)", round(s_lethal, 1)),
        ("winrate", "勝負強さ (勝率)", round(s_winrate, 1)),
        ("survival", "生存力", round(s_survival, 1)),
        ("accuracy", "命中精度", round(s_accuracy, 1)),
        ("synergy", "艦隊連携 (分艦隊)", round(s_synergy, 1)),
    ]
    scores = {label: val for _k, label, val in score_items}
    sorted_axes = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    top_axis, top_val = sorted_axes[0]
    low_axis, low_val = sorted_axes[-1]
    spread = top_val - low_val

    # 説明文は現行版と一字一句同じ（タイプ名だけ返さない）
    if overall_wr >= 56.0 and s_firepower >= 62.0 and s_lethal >= 62.0:
        summary = "火力・撃沈・勝率のすべてが高水準で、自力で試合を決められるトッププレイヤータイプです。"
    elif spread < 7.0:
        summary = f"6つの指標すべての差が小さく（最大差 {spread:.1f}pt）、どの局面でも破綻しない均整の取れたタイプです。"
    elif top_axis == "火力 (与ダメ比)":
        if s_survival < s_firepower - 10.0:
            summary = "生存力よりもダメージ出力が大きく突出しており、危険を冒してでも火力を叩き込む攻撃的なタイプです。"
        elif s_accuracy >= 56.0:
            summary = "高い火力指数に加えて命中精度も安定しており、効率よく敵のHPを削り取るタイプです。"
        else:
            summary = "6軸の中で与ダメージが最も際立っており、火力で試合を牽引するタイプです。"
    elif top_axis == "決定力 (撃沈比)":
        if s_firepower < s_lethal - 8.0:
            summary = "総ダメージ以上に撃沈数が突出しており、ミリ残りの敵を確実に仕留めて戦力を削ぐタイプです。"
        else:
            summary = "敵艦を沈める決定力が最も高く、交戦を有利に終わらせる力に優れたタイプです。"
    elif top_axis == "生存力":
        if s_firepower >= 55.0:
            summary = "高い生存率を保ちながら火力も維持できる、終盤に強い理想的な堅実タイプです。"
        elif s_winrate >= 55.0:
            summary = "最後まで生き残って影響力を出し続けることで勝率を積み上げるタイプです。"
        else:
            summary = "生存力が突出して高い一方、与ダメや撃沈は控えめです。もう少し踏み込むとさらに戦果が伸びます。"
    elif top_axis == "勝負強さ (勝率)":
        if s_firepower < 52.0:
            summary = "与ダメージ以上に勝率が突出しており、占領・視界・ヘイト管理など勝利に直結する動きが巧みなタイプです。"
        else:
            summary = "数字以上に「勝つための判断」が的確で、接戦をモノにしやすいタイプです。"
    elif top_axis == "命中精度":
        if s_firepower >= 55.0:
            summary = "高い命中精度を武器に遠距離や弱点部位から確実にダメージを稼ぐタイプです。"
        else:
            summary = "主砲命中率が最も突出しており、無駄撃ちの少ない丁寧なエイムが持ち味です。"
    else:
        if div_boost >= 2.0:
            summary = f"分艦隊での勝率がソロより {div_boost:+.1f}% 高く、味方とのフォーカスや役割分担で真価を発揮するタイプです。"
        else:
            summary = "分艦隊での立ち回りが安定しており、チーム戦での協調性が高いタイプです。"
    if div_boost <= -2.0:
        summary += f"（ソロ勝率の方が分艦隊より {-div_boost:.1f}% 高く、単独行動で力を発揮しやすい傾向です）"
    elif spread >= 15.0:
        summary += f"（最も高い「{top_axis}」と「{low_axis}」の差が大きく、個性がはっきり出ています）"

    raw = {
        "avg_dmg_ratio": round(avg_dmg_ratio * 100.0, 1),
        "avg_frag_ratio": round(avg_frag_ratio * 100.0, 1),
        "overall_wr": round(overall_wr, 2),
        "overall_surv": round(overall_surv, 1),
        "avg_acc": round(avg_acc, 1),
        "div_boost": round(div_boost, 2),
    }
    return {
        "scores": [
            {"key": k, "label": label, "score": val} for k, label, val in score_items
        ],
        "summary": summary,
        "raw": raw,
        "metrics": [
            {"key": "avg_dmg_ratio", "label": "与ダメ サーバー平均比", "value": raw["avg_dmg_ratio"], "unit": "%"},
            {"key": "avg_frag_ratio", "label": "撃沈 サーバー平均比", "value": raw["avg_frag_ratio"], "unit": "%"},
            {"key": "avg_acc", "label": "主砲平均命中率", "value": raw["avg_acc"], "unit": "%"},
            {"key": "div_boost", "label": "分艦隊ブースト", "value": raw["div_boost"], "unit": "%"},
        ],
    }


def build_div_vs_solo_delta_rows(
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Optional[Dict[str, Dict[str, float]]] = None,
    min_battles_each: int = 5,
) -> List[Dict[str, Any]]:
    """ソロ・分艦隊両方で min_battles_each 戦以上ある艦の勝率差・PR差（勝率差降順）。"""
    rows = []
    for item in raw_ships:
        solo = item.get("pvp_solo") or {}
        d2 = item.get("pvp_div2") or {}
        d3 = item.get("pvp_div3") or {}
        sb = int(solo.get("battles", 0) or 0)
        db = int(d2.get("battles", 0) or 0) + int(d3.get("battles", 0) or 0)
        if sb < min_battles_each or db < min_battles_each:
            continue
        sw = int(solo.get("wins", 0) or 0)
        dw = int(d2.get("wins", 0) or 0) + int(d3.get("wins", 0) or 0)
        sdmg = int(solo.get("damage_dealt", 0) or 0)
        ddmg = int(d2.get("damage_dealt", 0) or 0) + int(d3.get("damage_dealt", 0) or 0)
        sf = int(solo.get("frags", 0) or 0)
        df_ = int(d2.get("frags", 0) or 0) + int(d3.get("frags", 0) or 0)
        sid = str(item.get("ship_id", ""))
        meta = encyclopedia.get(sid, {})
        name = meta.get("name") or f"Unknown ({sid})"
        tier = int(meta.get("tier") or 0)
        stype = meta.get("type") or "Unknown"
        s_wr = sw * 100.0 / sb
        d_wr = dw * 100.0 / db
        exp_d, exp_f, exp_w = get_expected_values(sid, stype, tier, expected_map)
        s_pr = calculate_pr(sdmg / sb, sf / sb, s_wr, exp_d, exp_f, exp_w)
        d_pr = calculate_pr(ddmg / db, df_ / db, d_wr, exp_d, exp_f, exp_w)
        rows.append({
            "ship_id": sid,
            "ship_name": name,
            "tier": tier,
            "ship_type": SHIP_TYPE_LABELS.get(stype, stype),
            "ship_type_code": stype,
            "ship_type_short": SHIP_TYPE_SHORT.get(stype, stype),
            "nation": NATION_LABELS.get(str(meta.get("nation") or "unknown"), str(meta.get("nation") or "unknown")),
            "nation_code": str(meta.get("nation") or "unknown"),
            "solo_battles": sb,
            "div_battles": db,
            "solo_win_rate": round(s_wr, 1),
            "div_win_rate": round(d_wr, 1),
            "win_rate_diff": round(d_wr - s_wr, 1),
            "solo_pr": s_pr,
            "div_pr": d_pr,
            "pr_diff": d_pr - s_pr,
        })
    rows.sort(key=lambda r: -r["win_rate_diff"])
    return rows


def build_playstyle_payload(
    player_info: Dict[str, Any],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    region: str,
    mode_key: str = "pvp",
    demo: bool = False,
    div_min_battles: int = 10,
) -> Dict[str, Any]:
    ship_rows = transform_ship_stats(raw_ships, encyclopedia, mode_key, expected_map)
    stats_all = player_info.get("statistics", {}) or {}
    delta_rows = build_div_vs_solo_delta_rows(
        raw_ships, encyclopedia, expected_map, min_battles_each=div_min_battles
    )
    payload = player_header(
        player_info, raw_ships, encyclopedia, expected_map, region, mode_key, demo
    )
    payload["profile"] = compute_playstyle_profile_rows(ship_rows, stats_all, expected_map)
    payload["div_delta"] = {
        "min_battles_each": div_min_battles,
        "rows": delta_rows,
        "top_div": delta_rows[:5],
        "top_solo": list(reversed(delta_rows[-5:])) if delta_rows else [],
        "overlap_note": (
            "対象艦艇が10隻未満のため、左右の表に同じ艦が含まれる場合があります。"
            if 0 < len(delta_rows) < 10 else ""
        ),
        "filter_options": {
            "tiers": sorted({int(r["tier"]) for r in delta_rows if int(r["tier"]) > 0})
        },
    }
    return payload


# =========================
# 相関図（4象限）
# =========================
QUADRANTS = [
    {"key": "ace", "label": "エース艦", "full_label": "エース艦 (高PR・高勝率)"},
    {"key": "unlucky", "label": "不運 / ダメ稼ぎ偏重", "full_label": "不運 / ダメ稼ぎ偏重 (高PR・低勝率)"},
    {"key": "upswing", "label": "上振れ", "full_label": "上振れ (低PR・高勝率)"},
    {"key": "weak", "label": "鬼門 / 要練習", "full_label": "鬼門 / 要練習 (低PR・低勝率)"},
]
QUADRANT_PR_THRESHOLD = 1350.0
QUADRANT_WR_THRESHOLD = 50.0


def classify_ship_quadrant(
    pr: float, win_rate: float,
    pr_threshold: float = QUADRANT_PR_THRESHOLD,
    wr_threshold: float = QUADRANT_WR_THRESHOLD,
) -> Dict[str, str]:
    if pr >= pr_threshold and win_rate >= wr_threshold:
        return QUADRANTS[0]
    if pr >= pr_threshold and win_rate < wr_threshold:
        return QUADRANTS[1]
    if pr < pr_threshold and win_rate >= wr_threshold:
        return QUADRANTS[2]
    return QUADRANTS[3]


def _matches_filter(value_options: List[str], selected: Optional[List[str]]) -> bool:
    if not selected:
        return True
    return any(v in selected for v in value_options)


def build_correlation_payload(
    player_info: Dict[str, Any],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    region: str,
    mode_key: str = "pvp",
    demo: bool = False,
    min_battles: int = 10,
    ship_types: Optional[List[str]] = None,
    tiers: Optional[List[int]] = None,
    nations: Optional[List[str]] = None,
) -> Dict[str, Any]:
    ship_rows = transform_ship_stats(raw_ships, encyclopedia, mode_key, expected_map)
    points = []
    for r in ship_rows:
        nation_code = _nation_code_of(r, encyclopedia)
        if int(r["戦闘数"]) < min_battles:
            continue
        if not _matches_filter(
            [str(r["艦種"]), str(r["艦種コード"]), SHIP_TYPE_SHORT.get(str(r["艦種コード"]), "")],
            ship_types,
        ):
            continue
        if tiers and int(r["Tier"]) not in tiers:
            continue
        if not _matches_filter([str(r["国家"]), nation_code], nations):
            continue
        q = classify_ship_quadrant(float(r["PR"]), float(r["勝率 (%)"]))
        points.append({
            "ship_id": str(r["ship_id"]),
            "ship_name": r["艦名"],
            "tier": int(r["Tier"]),
            "ship_type": r["艦種"],
            "ship_type_code": r["艦種コード"],
            "ship_type_short": SHIP_TYPE_SHORT.get(str(r["艦種コード"]), str(r["艦種コード"])),
            "nation": r["国家"],
            "nation_code": nation_code,
            "battles": int(r["戦闘数"]),
            "win_rate": r["勝率 (%)"],
            "pr": int(r["PR"]),
            "pr_rank": r["PRランク"],
            "avg_dmg": int(r["平均与ダメ"]),
            "kd": r["K/D比"],
            "quadrant_key": q["key"],
            "quadrant_label": q["label"],
            "quadrant_full_label": q["full_label"],
        })

    # 相関係数・傾向線（現行版の pandas corr / 最小二乗と同じ）
    correlation_r: Optional[float] = None
    trend: Optional[Dict[str, float]] = None
    if len(points) >= 2:
        xs = [float(p["pr"]) for p in points]
        ys = [float(p["win_rate"]) for p in points]
        mx = sum(xs) / len(xs)
        my = sum(ys) / len(ys)
        sxx = sum((x - mx) ** 2 for x in xs)
        syy = sum((y - my) ** 2 for y in ys)
        sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
        if sxx > 0 and syy > 0:
            correlation_r = round(sxy / math.sqrt(sxx * syy), 3)
        if sxx > 0:
            slope = sxy / sxx
            intercept = my - slope * mx
            trend = {
                "slope": slope,
                "intercept": intercept,
                "x_min": min(xs),
                "x_max": max(xs),
                "y_at_x_min": slope * min(xs) + intercept,
                "y_at_x_max": slope * max(xs) + intercept,
            }

    quadrant_summary = []
    for q in QUADRANTS:
        sub = [p for p in points if p["quadrant_key"] == q["key"]]
        battles = sum(p["battles"] for p in sub)
        quadrant_summary.append({
            "key": q["key"],
            "label": q["label"],
            "full_label": q["full_label"],
            "count": len(sub),
            "battles": battles,
            "win_rate": round(
                sum(p["win_rate"] * p["battles"] for p in sub) / battles, 2
            ) if battles > 0 else None,
            "pr": round(
                sum(p["pr"] * p["battles"] for p in sub) / battles
            ) if battles > 0 else None,
            # 象限リスト表示用（戦闘数降順、現行版の4象限リストと同じ並び）
            "ships": sorted(sub, key=lambda p: -p["battles"]),
        })

    payload = player_header(
        player_info, raw_ships, encyclopedia, expected_map, region, mode_key, demo
    )
    payload.update({
        "thresholds": {"pr": QUADRANT_PR_THRESHOLD, "win_rate": QUADRANT_WR_THRESHOLD},
        "filters": {
            "min_battles": min_battles,
            "ship_types": ship_types or [],
            "tiers": tiers or [],
            "nations": nations or [],
        },
        "filter_options": _filter_options(ship_rows, encyclopedia),
        "points": points,
        "summary": {
            "ship_count": len(points),
            "correlation_r": correlation_r,
            "trend": trend,
            "quadrants": quadrant_summary,
        },
    })
    return payload


# =========================
# 艦艇別詳細（得意/苦手/伸びしろ/もっと乗る価値あり＋ドリルダウン材料）
# =========================
def adjusted_pr(battles: int, pr: float, overall_pr: float, k: float) -> int:
    """調整PR =（戦闘数×PR＋k×総合PR）÷（戦闘数＋k）を四捨五入。"""
    if battles + k <= 0:
        return int(round(pr))
    return int(round((battles * pr + k * overall_pr) / (battles + k)))


def _ranking_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "ship_id": row["ship_id"],
        "ship_name": row["ship_name"],
        "tier": row["tier"],
        "ship_type": row["ship_type"],
        "ship_type_code": row["ship_type_code"],
        "ship_type_short": row["ship_type_short"],
        "nation": row["nation"],
        "nation_code": row["nation_code"],
        "battles": row["battles"],
        "win_rate": row["win_rate"],
        "pr": row["pr"],
        "adjusted_pr": row["adjusted_pr"],
        "avg_dmg": row["avg_dmg"],
        "growth_score": row["growth_score"],
    }


def build_ship_rankings(
    rows: List[Dict[str, Any]], overall_pr: float, min_battles: int = 30, k: float = 30
) -> Dict[str, Any]:
    """得意/苦手（調整PR、最低戦闘数以上）と練習候補（現行基準）を各5隻。

    rows は build_ships_payload の艦艇行（adjusted_pr は k で再計算する）。
    並び順は現行版と同じ:
    - 得意: 調整PR・PR・勝率・戦闘数 すべて降順
    - 苦手: 調整PR・PR・勝率 昇順、戦闘数降順
    - 伸びしろ: 50戦以上かつPR<総合PR、戦闘数×(総合PR-PR) 降順（同点は戦闘数降順）
    - もっと乗る: 20〜100戦かつPR>総合PR、調整PR(k=30)・PR・戦闘数 降順
    """
    enriched = []
    for r in rows:
        e = dict(r)
        e["adjusted_pr"] = adjusted_pr(int(r["battles"]), float(r["pr"]), overall_pr, k)
        e["growth_score"] = int(round(int(r["battles"]) * (overall_pr - float(r["pr"]))))
        enriched.append(e)
    eligible = [r for r in enriched if int(r["battles"]) >= min_battles]
    best = sorted(
        eligible,
        key=lambda r: (-r["adjusted_pr"], -r["pr"], -r["win_rate"], -r["battles"]),
    )[:5]
    worst = sorted(
        eligible,
        key=lambda r: (r["adjusted_pr"], r["pr"], r["win_rate"], -r["battles"]),
    )[:5]
    growth_pool = [
        r for r in enriched if int(r["battles"]) >= 50 and float(r["pr"]) < overall_pr
    ]
    growth = sorted(
        growth_pool, key=lambda r: (-r["growth_score"], -r["battles"])
    )[:5]
    promising_pool = []
    for r in enriched:
        if 20 <= int(r["battles"]) <= 100 and float(r["pr"]) > overall_pr:
            e = dict(r)
            e["adjusted_pr"] = adjusted_pr(int(r["battles"]), float(r["pr"]), overall_pr, 30)
            promising_pool.append(e)
    promising = sorted(
        promising_pool,
        key=lambda r: (-r["adjusted_pr"], -r["pr"], -r["battles"]),
    )[:5]
    return {
        "criteria": {
            "min_battles": min_battles,
            "shrink_k": k,
            "overall_pr": overall_pr,
            "growth_rule": "50戦以上かつPRが総合PR未満、戦闘数×(総合PR-PR)の大きい順",
            "promising_rule": "20〜100戦かつPRが総合PR超、調整PR(k=30)の高い順",
        },
        "best": [_ranking_row(r) for r in best],
        "worst": [_ranking_row(r) for r in worst],
        "growth": [_ranking_row(r) for r in growth],
        "promising": [_ranking_row(r) for r in promising],
        "overlap_note": (
            "対象艦艇が10隻未満のため、得意艦と苦手艦に同じ艦が含まれる場合があります。"
            if 0 < len(eligible) < 10 else ""
        ),
    }


def _ship_mode_breakdown(
    raw_item: Optional[Dict[str, Any]],
    exp_dmg: float, exp_frags: float, exp_wr: float,
) -> Dict[str, Any]:
    """ドリルダウンのソロ/分艦隊別成績（総合/ソロ/分艦隊合計/2人/3人）。"""
    modes: Dict[str, Any] = {}
    labels = {
        "pvp": "総合", "pvp_solo": "ソロ", "pvp_div": "分艦隊(合計)",
        "pvp_div2": "2人分艦隊", "pvp_div3": "3人分艦隊",
    }
    for mk, label in labels.items():
        ms = extract_mode_stats(raw_item or {}, mk)
        mb = int(ms.get("battles", 0) or 0)
        if mb <= 0:
            modes[mk] = None
            continue
        mw = int(ms.get("wins", 0) or 0)
        mdmg = int(ms.get("damage_dealt", 0) or 0)
        mf = int(ms.get("frags", 0) or 0)
        msurv = int(ms.get("survived_battles", 0) or 0)
        mwr = mw * 100.0 / mb
        modes[mk] = {
            "label": label,
            "battles": mb,
            "wins": mw,
            "win_rate": round(mwr, 2),
            "pr": calculate_pr(mdmg / mb, mf / mb, mwr, exp_dmg, exp_frags, exp_wr),
            "avg_dmg": round(mdmg / mb),
            "avg_frags": round(mf / mb, 2),
            "surv_rate": round(msurv * 100.0 / mb, 1),
        }
    return modes


def build_ships_payload(
    player_info: Dict[str, Any],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    region: str,
    mode_key: str = "pvp",
    demo: bool = False,
    rank_min_battles: int = 30,
    shrink_k: float = 30,
) -> Dict[str, Any]:
    ship_rows = transform_ship_stats(raw_ships, encyclopedia, mode_key, expected_map)
    overall_pr = compute_weighted_pr(ship_rows)
    raw_by_id = {str(item.get("ship_id", "")): item for item in raw_ships}
    rows = []
    for r in ship_rows:
        sid = str(r["ship_id"])
        exp_dmg, exp_frags, exp_wr = get_expected_values(
            sid, str(r["艦種コード"]), int(r["Tier"]), expected_map
        )
        q = classify_ship_quadrant(float(r["PR"]), float(r["勝率 (%)"]))
        rows.append({
            "ship_id": sid,
            "ship_name": r["艦名"],
            "tier": int(r["Tier"]),
            "ship_type": r["艦種"],
            "ship_type_code": r["艦種コード"],
            "ship_type_short": SHIP_TYPE_SHORT.get(str(r["艦種コード"]), str(r["艦種コード"])),
            "nation": r["国家"],
            "nation_code": _nation_code_of(r, encyclopedia),
            "battles": int(r["戦闘数"]),
            "wins": int(r["勝利数"]),
            "win_rate": r["勝率 (%)"],
            "pr": int(r["PR"]),
            "pr_rank": r["PRランク"],
            "avg_dmg": int(r["平均与ダメ"]),
            "total_dmg": int(r["総与ダメ"]),
            "avg_frags": r["平均撃沈"],
            "kd": r["K/D比"],
            "surv_rate": r["生存率 (%)"],
            "max_dmg": int(r["最大与ダメ"]),
            "main_battery_accuracy": r["主砲命中率 (%)"],
            "torpedo_accuracy": r["魚雷命中率 (%)"],
            # サーバー平均（旧・期待値）と達成率。達成率は現行ドリルダウンと同じく
            # 丸め済みの実績値から計算する。
            "exp_dmg": round(float(exp_dmg), 2),
            "exp_frags": round(float(exp_frags), 4),
            "exp_wr": round(float(exp_wr), 2),
            "dmg_ratio_pct": round(safe_div(float(r["平均与ダメ"]) * 100.0, exp_dmg), 1),
            "frag_ratio_pct": round(safe_div(float(r["平均撃沈"]) * 100.0, exp_frags), 1),
            "wr_ratio_pct": round(safe_div(float(r["勝率 (%)"]) * 100.0, exp_wr), 1),
            "wr_diff_vs_server": round(float(r["勝率 (%)"]) - float(exp_wr), 1),
            "adjusted_pr": adjusted_pr(int(r["戦闘数"]), float(r["PR"]), overall_pr, shrink_k),
            "growth_score": int(round(int(r["戦闘数"]) * (overall_pr - float(r["PR"])))),
            "quadrant_key": q["key"],
            "quadrant_label": q["label"],
            "modes": _ship_mode_breakdown(raw_by_id.get(sid), exp_dmg, exp_frags, exp_wr),
        })
    payload = player_header(
        player_info, raw_ships, encyclopedia, expected_map, region, mode_key, demo
    )
    payload.update({
        "overall_pr": overall_pr,
        "rows": rows,
        "rankings": build_ship_rankings(rows, overall_pr, rank_min_battles, shrink_k),
        "filter_options": _filter_options(ship_rows, encyclopedia),
    })
    return payload


SHIP_CSV_COLUMNS = [
    "艦名", "Tier", "艦種", "艦種コード", "国家", "戦闘数", "勝利数", "勝率 (%)",
    "PR", "PRランク", "平均与ダメ", "総与ダメ", "平均撃沈", "K/D比", "生存率 (%)",
    "最大与ダメ", "主砲命中率 (%)", "魚雷命中率 (%)",
]


# =========================
# 履歴（スナップショット）
# =========================
def build_ship_snapshot_rows(
    raw_ships: List[Dict[str, Any]], encyclopedia: Dict[str, Dict[str, Any]]
) -> List[Dict[str, Any]]:
    rows = []
    for item in raw_ships:
        stats = item.get("pvp") or {}
        battles = int(stats.get("battles", 0) or 0)
        if battles <= 0:
            continue
        sid = int(item.get("ship_id", 0) or 0)
        meta = encyclopedia.get(str(sid), {})
        rows.append({
            "ship_id": sid,
            "ship_name": meta.get("name") or f"Unknown ({sid})",
            "tier": int(meta.get("tier") or 0),
            "battles": battles,
            "wins": int(stats.get("wins", 0) or 0),
            "damage_dealt": int(stats.get("damage_dealt", 0) or 0),
            "frags": int(stats.get("frags", 0) or 0),
            "survived_battles": int(stats.get("survived_battles", 0) or 0),
        })
    return rows


def build_recent_form_rows(
    snaps: List[Dict[str, Any]],
    ships_by_snapshot: Dict[int, List[Dict[str, Any]]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Optional[Dict[str, Dict[str, float]]] = None,
) -> List[Dict[str, Any]]:
    """連続スナップショット差分の区間成績（古い順）。"""
    rows = []
    ordered = sorted(
        snaps, key=lambda s: (str(s.get("captured_at", "")), int(s.get("id", 0) or 0))
    )
    for prev, cur in zip(ordered, ordered[1:]):
        battles = int(cur.get("battles", 0) or 0) - int(prev.get("battles", 0) or 0)
        if battles <= 0:
            continue
        wins = int(cur.get("wins", 0) or 0) - int(prev.get("wins", 0) or 0)
        wins = max(0, min(battles, wins))
        damage = max(0, int(cur.get("damage_dealt", 0) or 0) - int(prev.get("damage_dealt", 0) or 0))
        interval_pr: Optional[int] = None
        prev_ships = {
            int(r.get("ship_id", 0) or 0): r
            for r in ships_by_snapshot.get(int(prev.get("id", 0) or 0), [])
        }
        cur_ships = {
            int(r.get("ship_id", 0) or 0): r
            for r in ships_by_snapshot.get(int(cur.get("id", 0) or 0), [])
        }
        if prev_ships and cur_ships:
            pr_weighted = 0.0
            pr_battles = 0
            for sid, cur_ship in cur_ships.items():
                base = prev_ships.get(sid, {})
                ship_battles = int(cur_ship.get("battles", 0) or 0) - int(base.get("battles", 0) or 0)
                if ship_battles <= 0:
                    continue
                ship_wins = int(cur_ship.get("wins", 0) or 0) - int(base.get("wins", 0) or 0)
                ship_wins = max(0, min(ship_battles, ship_wins))
                ship_damage = max(0, int(cur_ship.get("damage_dealt", 0) or 0) - int(base.get("damage_dealt", 0) or 0))
                ship_frags = max(0, int(cur_ship.get("frags", 0) or 0) - int(base.get("frags", 0) or 0))
                meta = encyclopedia.get(str(sid), {}) if encyclopedia else {}
                tier = int(meta.get("tier") or cur_ship.get("tier") or 0)
                stype = str(meta.get("type") or "Unknown")
                exp_dmg, exp_frags, exp_wr = get_expected_values(
                    str(sid), stype, tier, expected_map
                )
                ship_pr = calculate_pr(
                    ship_damage / ship_battles, ship_frags / ship_battles,
                    ship_wins * 100.0 / ship_battles, exp_dmg, exp_frags, exp_wr,
                )
                pr_weighted += ship_pr * ship_battles
                pr_battles += ship_battles
            if pr_battles > 0:
                interval_pr = round(pr_weighted / pr_battles)
        rows.append({
            "from_at": str(prev.get("captured_at", "") or ""),
            "to_at": str(cur.get("captured_at", "") or ""),
            "battles": battles,
            "wins": wins,
            "win_rate": round(wins * 100.0 / battles, 2),
            "pr": interval_pr,
            "avg_dmg": round(damage / battles),
        })
    return rows


def build_snapshot_growth(
    snaps: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(累積推移, 区間差分)を返す。"""
    cumulative = []
    for s in snaps:
        battles = max(int(s.get("battles", 0) or 0), 1)
        cumulative.append({
            "id": int(s.get("id", 0) or 0),
            "captured_at": str(s.get("captured_at", "") or ""),
            "battles": int(s.get("battles", 0) or 0),
            "wins": int(s.get("wins", 0) or 0),
            "win_rate": round(int(s.get("wins", 0) or 0) * 100.0 / battles, 2),
            "avg_dmg": round(int(s.get("damage_dealt", 0) or 0) / battles),
            "surv_rate": round(int(s.get("survived_battles", 0) or 0) * 100.0 / battles, 1),
            "frags": int(s.get("frags", 0) or 0),
            "survived_battles": int(s.get("survived_battles", 0) or 0),
            "damage_dealt": int(s.get("damage_dealt", 0) or 0),
            "xp": int(s.get("xp", 0) or 0),
            "planes_killed": int(s.get("planes_killed", 0) or 0),
        })
    intervals = []
    for prev, cur in zip(snaps, snaps[1:]):
        db = int(cur.get("battles", 0) or 0) - int(prev.get("battles", 0) or 0)
        if db <= 0:
            continue
        dw = max(0, min(db, int(cur.get("wins", 0) or 0) - int(prev.get("wins", 0) or 0)))
        ddmg = max(0, int(cur.get("damage_dealt", 0) or 0) - int(prev.get("damage_dealt", 0) or 0))
        intervals.append({
            "from_at": str(prev.get("captured_at", "") or ""),
            "to_at": str(cur.get("captured_at", "") or ""),
            "battles": db,
            "wins": dw,
            "win_rate": round(dw * 100.0 / db, 2),
            "avg_dmg": round(ddmg / db),
        })
    return cumulative, intervals


def build_interval_ship_rows(
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    baseline_ships: List[Dict[str, Any]],
    expected_map: Optional[Dict[str, Dict[str, float]]] = None,
) -> List[Dict[str, Any]]:
    """基準スナップショットとの差分から艦艇別区間成績（区間戦闘数降順）。"""
    current = {r["ship_id"]: r for r in build_ship_snapshot_rows(raw_ships, encyclopedia)}
    baseline = {int(r.get("ship_id", 0) or 0): r for r in baseline_ships}
    rows = []
    for sid in set(current) | set(baseline):
        cur = current.get(sid)
        if cur is None:
            continue
        base = baseline.get(sid, {})
        interval_battles = cur["battles"] - int(base.get("battles", 0) or 0)
        if interval_battles <= 0:
            continue
        interval_wins = min(
            max(cur["wins"] - int(base.get("wins", 0) or 0), 0), interval_battles
        )
        interval_damage = max(cur["damage_dealt"] - int(base.get("damage_dealt", 0) or 0), 0)
        interval_frags = max(cur["frags"] - int(base.get("frags", 0) or 0), 0)
        interval_wr = interval_wins * 100.0 / interval_battles
        meta = encyclopedia.get(str(sid), {})
        stype = meta.get("type") or "Unknown"
        exp_dmg, exp_frags, exp_wr = get_expected_values(
            str(sid), stype, cur["tier"], expected_map
        )
        interval_pr = calculate_pr(
            interval_damage / interval_battles, interval_frags / interval_battles,
            interval_wr, exp_dmg, exp_frags, exp_wr,
        )
        cum_battles = max(cur["battles"], 1)
        cumulative_pr = calculate_pr(
            cur["damage_dealt"] / cum_battles, cur["frags"] / cum_battles,
            cur["wins"] * 100.0 / cum_battles, exp_dmg, exp_frags, exp_wr,
        )
        rows.append({
            "ship_id": str(sid),
            "ship_name": cur["ship_name"],
            "tier": cur["tier"],
            "ship_type": SHIP_TYPE_LABELS.get(stype, stype),
            "ship_type_code": stype,
            "ship_type_short": SHIP_TYPE_SHORT.get(stype, stype),
            "battles": interval_battles,
            "wins": interval_wins,
            "win_rate": round(interval_wr, 2),
            "avg_dmg": round(interval_damage / interval_battles),
            "total_dmg": interval_damage,
            "avg_frags": round(interval_frags / interval_battles, 2),
            "pr": interval_pr,
            "cumulative_pr": cumulative_pr,
            "pr_diff": interval_pr - cumulative_pr,
        })
    rows.sort(key=lambda r: (-r["battles"], -r["win_rate"]))
    return rows


def build_history_payload(
    header: Dict[str, Any],
    snaps: List[Dict[str, Any]],
    ships_by_snapshot: Dict[int, List[Dict[str, Any]]],
    recent_ship_snaps: List[Tuple[Dict[str, Any], List[Dict[str, Any]]]],
    raw_ships: List[Dict[str, Any]],
    encyclopedia: Dict[str, Dict[str, Any]],
    expected_map: Dict[str, Dict[str, float]],
    current_battles: int,
) -> Dict[str, Any]:
    """履歴ページ用ペイロード。recent_ship_snaps は新しい順（最大5件想定）。"""
    intervals = build_recent_form_rows(snaps, ships_by_snapshot, encyclopedia, expected_map)
    cumulative, growth_intervals = build_snapshot_growth(snaps)

    latest_ship_snap = next(
        (item for item in recent_ship_snaps
         if int(item[0].get("battles", 0) or 0) < current_battles),
        recent_ship_snaps[0] if recent_ship_snaps else None,
    )
    interval_ships: Dict[str, Any] = {
        "baseline_captured_at": None,
        "baseline_battles": None,
        "current_battles": current_battles,
        "summary": None,
        "rows": [],
    }
    if latest_ship_snap is not None:
        base_snap, base_ships = latest_ship_snap
        rows = build_interval_ship_rows(raw_ships, encyclopedia, base_ships, expected_map)
        interval_ships["baseline_captured_at"] = str(base_snap.get("captured_at", "") or "")
        interval_ships["baseline_battles"] = int(base_snap.get("battles", 0) or 0)
        interval_ships["rows"] = rows
        if rows:
            total_b = sum(r["battles"] for r in rows)
            total_w = sum(r["wins"] for r in rows)
            interval_ships["summary"] = {
                "battles": total_b,
                "wins": total_w,
                "win_rate": round(total_w * 100.0 / total_b, 2) if total_b else None,
                "avg_dmg": round(sum(r["total_dmg"] for r in rows) / total_b) if total_b else None,
                "pr": round(
                    sum(r["pr"] * r["battles"] for r in rows) / total_b
                ) if total_b else None,
            }

    notes = []
    if len(snaps) < 2:
        notes.append(
            "スナップショットが2件以上貯まると、保存と保存の間の区間勝率・区間PRの推移がここに表示されます。"
            "「履歴保存」や取得時の自動保存で少しずつ貯めていってください。"
        )
    elif not intervals:
        notes.append(
            "スナップショット間に新規戦闘がまだありません。"
            "戦闘後に再取得・保存すると区間成績が表示されます。"
        )
    if not snaps:
        notes.append("「履歴保存」を押すと、ここに長期推移が蓄積されます。")
    if latest_ship_snap is None:
        notes.append(
            "艦艇別データを含む履歴がまだありません。"
            "まず「履歴保存」を押して基準を保存し、戦闘後にこの画面を開くと、"
            "基準保存以降の艦艇別区間成績が表示されます。"
        )
    elif not interval_ships["rows"]:
        notes.append("基準保存以降の新規戦闘はまだありません。戦闘後に再度開くと区間成績が表示されます。")

    payload = dict(header)
    payload.update({
        "snapshot_count": len(snaps),
        "latest_interval": intervals[-1] if intervals else None,
        "intervals": intervals,
        "intervals_recent20": list(reversed(intervals[-20:])),
        "snapshots": cumulative,
        "snapshot_intervals": growth_intervals,
        "interval_ships": interval_ships,
        "notes": notes,
    })
    return payload


# =========================
# XVM記録・統計
# =========================
RESULT_LABELS = {"win": "勝利", "loss": "敗北", "draw": "引分", "": "未確定"}

# ソロ/プラ分類（DBの play_mode）。'' は不明（過去記録・判定不可）。
PLAY_MODE_LABELS = {"solo": "ソロ", "div2": "プラ（2人）", "div3": "プラ（3人）", "": "不明"}


def _play_mode_of(match: Dict[str, Any]) -> str:
    mode = str(match.get("play_mode", "") or "").strip().lower()
    return mode if mode in ("solo", "div2", "div3") else ""


def _result_label(result: str, result_source: str) -> str:
    if result in ("win", "loss", "draw"):
        return RESULT_LABELS[result]
    return "要手動記録" if result_source == "api_diff_unresolvable" else "未確定"


def compute_streaks(matches: List[Dict[str, Any]]) -> Dict[str, Any]:
    results = [
        str(m.get("result", "") or "")
        for m in matches
        if str(m.get("result", "") or "") in ("win", "loss", "draw")
    ]
    longest_win = longest_loss = 0
    run_type = ""
    run_len = 0
    for result in results:
        if result in ("win", "loss") and result == run_type:
            run_len += 1
        elif result in ("win", "loss"):
            run_type = result
            run_len = 1
        else:
            run_type = ""
            run_len = 0
        if run_type == "win":
            longest_win = max(longest_win, run_len)
        elif run_type == "loss":
            longest_loss = max(longest_loss, run_len)
    if run_type == "win":
        current_label = f"{run_len} 連勝中"
    elif run_type == "loss":
        current_label = f"{run_len} 連敗中"
    else:
        current_label = "-"
    return {
        "decided": len(results),
        "current_type": run_type,
        "current_len": run_len,
        "current_label": current_label,
        "longest_win": longest_win,
        "longest_loss": longest_loss,
    }


def _parse_match_datetime(match: Dict[str, Any]) -> Optional[datetime]:
    """captured_at（PCローカル時刻）優先で日時を取り出す。"""
    for raw in (match.get("captured_at"), match.get("match_datetime")):
        text = str(raw or "").strip()
        if not text:
            continue
        for fmt in (
            "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
            "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M",
            "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M",
        ):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
    return None


def _parse_match_hour(match: Dict[str, Any]) -> Optional[int]:
    dt = _parse_match_datetime(match)
    return dt.hour if dt is not None else None


def _winrate_bucket() -> Dict[str, int]:
    return {"battles": 0, "wins": 0, "losses": 0, "draws": 0}


def _finish_bucket(bucket: Dict[str, int]) -> Dict[str, Any]:
    decided = bucket["wins"] + bucket["losses"]
    return {
        **bucket,
        "win_rate": round(bucket["wins"] * 100.0 / decided, 1) if decided > 0 else None,
    }


def build_hourly_winrate(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    buckets = []
    for h in range(0, 24, 2):
        buckets.append({
            "label": f"{h}〜{h + 2}時",
            "hour_from": h,
            "hour_to": h + 1,
            **_winrate_bucket(),
        })
    for match in matches:
        result = str(match.get("result", "") or "")
        if result not in ("win", "loss", "draw"):
            continue
        hour = _parse_match_hour(match)
        if hour is None:
            continue
        bucket = buckets[hour // 2]
        bucket["battles"] += 1
        bucket[{"win": "wins", "loss": "losses", "draw": "draws"}[result]] += 1
    return [
        {"label": b["label"], "hour_from": b["hour_from"], "hour_to": b["hour_to"],
         **_finish_bucket({k: b[k] for k in ("battles", "wins", "losses", "draws")})}
        for b in buckets
    ]


def build_weekday_winrate(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    labels = ["月曜", "火曜", "水曜", "木曜", "金曜", "土曜", "日曜"]
    buckets = [{"label": label, "weekday": i, **_winrate_bucket()}
               for i, label in enumerate(labels)]
    for match in matches:
        result = str(match.get("result", "") or "")
        if result not in ("win", "loss", "draw"):
            continue
        dt = _parse_match_datetime(match)
        if dt is None:
            continue
        bucket = buckets[dt.weekday()]
        bucket["battles"] += 1
        bucket[{"win": "wins", "loss": "losses", "draw": "draws"}[result]] += 1
    return [
        {"label": b["label"], "weekday": b["weekday"],
         **_finish_bucket({k: b[k] for k in ("battles", "wins", "losses", "draws")})}
        for b in buckets
    ]


def build_weekday_hour_winrate(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """曜日(月=0) x 2時間帯(12区分)のマトリクス。"""
    labels = ["月曜", "火曜", "水曜", "木曜", "金曜", "土曜", "日曜"]
    rows = []
    for wd, label in enumerate(labels):
        cells = [{"label": f"{h}〜{h + 2}時", "hour_from": h, **_winrate_bucket()}
                 for h in range(0, 24, 2)]
        rows.append({"label": label, "weekday": wd, "cells": cells})
    for match in matches:
        result = str(match.get("result", "") or "")
        if result not in ("win", "loss", "draw"):
            continue
        dt = _parse_match_datetime(match)
        if dt is None:
            continue
        cell = rows[dt.weekday()]["cells"][dt.hour // 2]
        cell["battles"] += 1
        cell[{"win": "wins", "loss": "losses", "draw": "draws"}[result]] += 1
    for row in rows:
        row["cells"] = [
            {"label": c["label"], "hour_from": c["hour_from"],
             **_finish_bucket({k: c[k] for k in ("battles", "wins", "losses", "draws")})}
            for c in row["cells"]
        ]
    return rows


def build_map_winrate(matches: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    stats: Dict[str, Dict[str, int]] = {}
    for m in matches:
        result = str(m.get("result", "") or "")
        if result not in ("win", "loss", "draw"):
            continue
        key = str(m.get("map_name", "") or "").strip()
        if not key:
            continue
        s = stats.setdefault(key, _winrate_bucket())
        s["battles"] += 1
        s[{"win": "wins", "loss": "losses", "draw": "draws"}[result]] += 1
    rows = [{"map_name": k, **_finish_bucket(v)} for k, v in stats.items()]
    rows.sort(key=lambda r: (-r["battles"], r["map_name"]))
    return rows


def _median(vals: List[float]) -> Optional[float]:
    if not vals:
        return None
    ordered = sorted(vals)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2.0


def build_player_r_stats(
    player_r_rows: Optional[List[Dict[str, Any]]],
    matches: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """収集済みプレイヤーrの集計（記録・統計タブ下部の折りたたみ表示用）。

    - 分布・平均・中央値・帯別平均は「ユニークaccountごとの最新記録」を母集団にする
      （同じ人を何度も引いても分布が偏らないように）。
    - 自分の位置は最新自艦記録のrが、その母集団の中で下から何%か（パーセンタイル）。
    - 味方平均r−敵平均rと実勝率の関係は、表示フィルタ適用後のマッチ
      （matches）から集計する。件数を必ず併記して少数データの誤読を防ぐ。
    """
    rows = list(player_r_rows or [])

    def _f(row: Dict[str, Any], key: str) -> Optional[float]:
        v = row.get(key)
        return float(v) if isinstance(v, (int, float)) else None

    # ユニークaccountごとの最新（id/captured_at が大きい方を後勝ちで残す）
    latest_by_account: Dict[int, Dict[str, Any]] = {}
    for row in rows:
        acc = int(row.get("account_id", 0) or 0)
        if acc <= 0:
            continue
        prev = latest_by_account.get(acc)
        if prev is None or (
            str(row.get("captured_at", "")),
            int(row.get("id", 0) or 0),
        ) >= (
            str(prev.get("captured_at", "")),
            int(prev.get("id", 0) or 0),
        ):
            latest_by_account[acc] = row
    latest = list(latest_by_account.values())
    r_vals = [v for v in (_f(r, "corr_r") for r in latest) if v is not None]
    r_weighted_vals = [
        v for v in (_f(r, "corr_r_weighted") for r in latest) if v is not None
    ]

    # ヒストグラム: -1.0〜1.0 を 0.1 刻み（両端は端の帯に寄せる）
    histogram = []
    for i in range(20):
        lo = round(-1.0 + i * 0.1, 1)
        hi = round(lo + 0.1, 1)
        count = sum(
            1 for v in r_vals
            if (lo <= v < hi) or (i == 19 and v >= hi) or (i == 0 and v < lo)
        )
        histogram.append({
            "label": f"{lo:.1f}",
            "lo": round(lo, 1),
            "hi": round(hi, 1),
            "count": count,
        })

    # 自分の最新rとパーセンタイル
    self_rows = [r for r in rows if str(r.get("side", "")) == "self"]
    self_latest = None
    if self_rows:
        self_latest = max(
            self_rows,
            key=lambda r: (str(r.get("captured_at", "")), int(r.get("id", 0) or 0)),
        )
    slope_vals = [v for v in (_f(r, "corr_slope") for r in latest) if v is not None]
    intercept_vals = [
        v for v in (_f(r, "corr_intercept") for r in latest) if v is not None
    ]
    x_intercept_vals = [
        v for v in (_f(r, "corr_x_intercept") for r in latest) if v is not None
    ]

    def _mean_median(vals: List[float], digits: int) -> Tuple[Optional[float], Optional[float]]:
        if not vals:
            return None, None
        med = _median(vals)
        return round(sum(vals) / len(vals), digits), (
            round(med, digits) if med is not None else None
        )

    # 基準点での予測値（切片の外挿より読みやすい形）
    wr_at_1225_vals = []
    pr_at_50_vals = []
    for row in latest:
        sl = _f(row, "corr_slope")
        ic = _f(row, "corr_intercept")
        if sl is None or ic is None:
            continue
        wr_at_1225_vals.append(sl * 1225 + ic)
        if sl != 0:
            pr_at_50_vals.append((50.0 - ic) / sl)
    mean_wr_at_1225, median_wr_at_1225 = _mean_median(wr_at_1225_vals, 1)
    mean_pr_at_50, median_pr_at_50 = _mean_median(pr_at_50_vals, 0)

    mean_slope, median_slope = _mean_median(slope_vals, 6)
    mean_intercept, median_intercept = _mean_median(intercept_vals, 2)
    mean_x_intercept, median_x_intercept = _mean_median(x_intercept_vals, 0)

    self_r = _f(self_latest, "corr_r") if self_latest else None
    self_r_weighted = _f(self_latest, "corr_r_weighted") if self_latest else None
    self_percentile: Optional[float] = None
    if self_r is not None and r_vals:
        below = sum(1 for v in r_vals if v < self_r)
        equal = sum(1 for v in r_vals if v == self_r)
        self_percentile = round((below + 0.5 * equal) * 100.0 / len(r_vals), 1)

    # 味方平均r−敵平均r の差と実勝率（帯ごと＋符号ごと）
    diff_bands_def = [
        ("-0.10以下", None, -0.10),
        ("-0.10〜-0.05", -0.10, -0.05),
        ("-0.05〜0", -0.05, 0.0),
        ("0〜+0.05", 0.0, 0.05),
        ("+0.05〜+0.10", 0.05, 0.10),
        ("+0.10超", 0.10, None),
    ]
    decided_matches = []
    for m in matches:
        ally_r = _f(m, "ally_avg_r")
        enemy_r = _f(m, "enemy_avg_r")
        result = str(m.get("result", "") or "")
        if ally_r is None or enemy_r is None or result not in ("win", "loss"):
            continue
        decided_matches.append((ally_r - enemy_r, result))

    def _band_stats(label: str, sub: List[Tuple[float, str]]) -> Dict[str, Any]:
        wins = sum(1 for _, res in sub if res == "win")
        battles = len(sub)
        return {
            "label": label,
            "battles": battles,
            "wins": wins,
            "losses": battles - wins,
            "win_rate": round(wins * 100.0 / battles, 1) if battles else None,
        }

    diff_bands = []
    for label, lo, hi in diff_bands_def:
        sub = [
            (d, res) for d, res in decided_matches
            if (lo is None or d > lo or (lo == 0.0 and d >= 0.0))
            and (hi is None or d <= hi)
        ]
        # 境界の二重計上を避ける: 0ちょうどは「0〜+0.05」側のみ
        if hi == 0.0:
            sub = [(d, res) for d, res in sub if d < 0.0]
        diff_bands.append(_band_stats(label, sub))
    diff_sign = [
        _band_stats("味方rが高い（差>0）",
                    [(d, r) for d, r in decided_matches if d > 0]),
        _band_stats("敵rが高い（差<0）",
                    [(d, r) for d, r in decided_matches if d < 0]),
    ]

    # r帯ごとの全体勝率/PR平均（ユニーク最新が母集団）
    r_bands_def = [
        ("0.30未満", None, 0.30),
        ("0.30〜0.50", 0.30, 0.50),
        ("0.50〜0.70", 0.50, 0.70),
        ("0.70〜0.85", 0.70, 0.85),
        ("0.85以上", 0.85, None),
    ]
    r_bands = []
    for label, lo, hi in r_bands_def:
        sub = []
        for row in latest:
            v = _f(row, "corr_r")
            if v is None:
                continue
            if lo is not None and v < lo:
                continue
            if hi is not None and v >= hi:
                continue
            sub.append(row)
        wrs = [v for v in (_f(r, "overall_wr") for r in sub) if v is not None]
        prs = [v for v in (_f(r, "overall_pr") for r in sub) if v is not None]
        r_bands.append({
            "label": label,
            "count": len(sub),
            "avg_overall_wr": round(sum(wrs) / len(wrs), 1) if wrs else None,
            "avg_overall_pr": round(sum(prs) / len(prs)) if prs else None,
        })

    return {
        "total_records": len(rows),
        "unique_accounts": len(latest_by_account),
        "computed_accounts": len(r_vals),
        "mean_r": round(sum(r_vals) / len(r_vals), 3) if r_vals else None,
        "median_r": (
            round(_median(r_vals), 3) if _median(r_vals) is not None else None
        ),
        "mean_r_weighted": (
            round(sum(r_weighted_vals) / len(r_weighted_vals), 3)
            if r_weighted_vals else None
        ),
        "histogram": histogram,
        "self_r": round(self_r, 3) if self_r is not None else None,
        "self_r_weighted": (
            round(self_r_weighted, 3) if self_r_weighted is not None else None
        ),
        "self_percentile": self_percentile,
        "regression_count": len(slope_vals),
        "mean_slope": mean_slope,
        "median_slope": median_slope,
        "mean_intercept": mean_intercept,
        "median_intercept": median_intercept,
        "mean_x_intercept": mean_x_intercept,
        "median_x_intercept": median_x_intercept,
        "self_slope": _f(self_latest, "corr_slope") if self_latest else None,
        "self_intercept": (
            _f(self_latest, "corr_intercept") if self_latest else None
        ),
        "self_x_intercept": (
            _f(self_latest, "corr_x_intercept") if self_latest else None
        ),
        "mean_wr_at_1225": mean_wr_at_1225,
        "median_wr_at_1225": median_wr_at_1225,
        "mean_pr_at_50": mean_pr_at_50,
        "median_pr_at_50": median_pr_at_50,
        "self_wr_at_1225": (
            round(
                _f(self_latest, "corr_slope") * 1225
                + _f(self_latest, "corr_intercept"),
                1,
            )
            if self_latest
            and _f(self_latest, "corr_slope") is not None
            and _f(self_latest, "corr_intercept") is not None
            else None
        ),
        "self_pr_at_50": (
            round(
                (50.0 - _f(self_latest, "corr_intercept"))
                / _f(self_latest, "corr_slope")
            )
            if self_latest
            and _f(self_latest, "corr_slope")
            and _f(self_latest, "corr_intercept") is not None
            else None
        ),
        "diff_decided": len(decided_matches),
        "diff_bands": diff_bands,
        "diff_sign": diff_sign,
        "r_bands": r_bands,
    }


def build_xvm_history_payload(
    all_matches: List[Dict[str, Any]],
    region: str,
    demo: bool = False,
    excluded_by_group: Optional[Dict[str, int]] = None,
    play_mode: str = "all",
    exclude_unknown: bool = False,
    player_r_rows: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """XVM「記録・統計」用。集計はランダム戦（match_group=pvp、正規化後）のみ。

    play_mode: 'all'（総合＝全件、不明含む）/ 'solo'（ソロのみ）/
    'div2'（二人プラのみ）/ 'div3'（三人プラのみ）。
    'div'（プラ合計）も互換のため受け付ける。推移・有利不利・マップ別・
    連勝連敗・時間帯のすべてに適用する。勝敗手動修正の候補だけは
    フィルタによらず全件から出す（不明のままの記録を直せるように）。

    exclude_unknown: True のとき総合（play_mode='all'）から不明記録を
    除外する。ソロ/二人/三人表示では元々不明を含まないため影響しない。
    summary.play_mode_counts は除外前の実件数（all は不明含む総数、
    unknown は不明件数）のまま返し、除外状態は summary.exclude_unknown と
    summary.unknown_excluded（実際に除外した件数）で示す。
    """
    if play_mode not in ("all", "solo", "div", "div2", "div3"):
        play_mode = "all"
    pvp_matches = [
        m for m in all_matches
        if str(m.get("match_group", "") or "").strip().lower() == "pvp"
    ]
    play_mode_counts = {
        "all": len(pvp_matches),
        "solo": sum(1 for m in pvp_matches if _play_mode_of(m) == "solo"),
        "div": sum(1 for m in pvp_matches if _play_mode_of(m) in ("div2", "div3")),
        "div2": sum(1 for m in pvp_matches if _play_mode_of(m) == "div2"),
        "div3": sum(1 for m in pvp_matches if _play_mode_of(m) == "div3"),
        "unknown": sum(1 for m in pvp_matches if _play_mode_of(m) == ""),
    }
    if play_mode == "solo":
        matches = [m for m in pvp_matches if _play_mode_of(m) == "solo"]
    elif play_mode == "div":
        matches = [m for m in pvp_matches if _play_mode_of(m) in ("div2", "div3")]
    elif play_mode in ("div2", "div3"):
        matches = [m for m in pvp_matches if _play_mode_of(m) == play_mode]
    elif exclude_unknown:
        matches = [m for m in pvp_matches if _play_mode_of(m) != ""]
    else:
        matches = pvp_matches
    unknown_excluded = (
        play_mode_counts["unknown"]
        if play_mode == "all" and exclude_unknown else 0
    )
    if excluded_by_group is None:
        excluded_by_group = {}
        for m in all_matches:
            group = str(m.get("match_group", "") or "").strip().lower()
            if group != "pvp":
                label = str(m.get("match_group", "") or "").strip() or "(空)"
                excluded_by_group[label] = excluded_by_group.get(label, 0) + 1
    excluded_count = sum(excluded_by_group.values())

    diffs = []
    for m in matches:
        try:
            diffs.append(float(m.get("diff_wr", 0) or 0))
        except (TypeError, ValueError):
            diffs.append(0.0)
    higher = sum(1 for d in diffs if d > 0)
    lower = sum(1 for d in diffs if d < 0)
    equal = len(diffs) - higher - lower
    win_cnt = sum(1 for m in matches if str(m.get("result", "") or "") == "win")
    loss_cnt = sum(1 for m in matches if str(m.get("result", "") or "") == "loss")
    draw_cnt = sum(1 for m in matches if str(m.get("result", "") or "") == "draw")
    decided_cnt = win_cnt + loss_cnt + draw_cnt
    # 手動記録を促す警告は、フィルタで隠れないよう全件基準で数える
    unresolvable_cnt = sum(
        1 for m in pvp_matches
        if not str(m.get("result", "") or "")
        and str(m.get("result_source", "") or "") == "api_diff_unresolvable"
    )

    def _advantage(sign: int) -> Dict[str, Any]:
        wins = losses = draws = 0
        for m, d in zip(matches, diffs):
            if (sign > 0 and d <= 0) or (sign < 0 and d >= 0):
                continue
            result = str(m.get("result", "") or "")
            if result == "win":
                wins += 1
            elif result == "loss":
                losses += 1
            elif result == "draw":
                draws += 1
        decided = wins + losses
        return {
            "battles": wins + losses + draws,
            "wins": wins,
            "losses": losses,
            "draws": draws,
            "win_rate": round(wins * 100.0 / decided, 1) if decided > 0 else None,
            "label": (
                f"{wins * 100.0 / decided:.1f}% ({wins}勝{losses}敗)"
                if decided > 0 else "-"
            ),
        }

    window = min(10, len(matches)) if len(matches) >= 5 else 0

    def _diff_of(m: Dict[str, Any]) -> float:
        try:
            return float(m.get("diff_wr", 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def _rows(source: List[Dict[str, Any]],
              with_rolling: bool) -> List[Dict[str, Any]]:
        source_diffs = [_diff_of(m) for m in source]
        rows = []
        for i, m in enumerate(source):
            result = str(m.get("result", "") or "")
            source_name = str(m.get("result_source", "") or "")
            rolling = None
            if with_rolling and window:
                segment = source_diffs[max(0, i - window + 1): i + 1]
                rolling = round(sum(segment) / len(segment), 2)
            mode = _play_mode_of(m)
            rows.append({
                "index": i + 1,
                "id": int(m.get("id", 0) or 0),
                "captured_at": str(m.get("captured_at", "") or ""),
                "match_datetime": str(m.get("match_datetime", "") or ""),
                "map_name": str(m.get("map_name", "") or ""),
                "match_group": str(m.get("match_group", "") or ""),
                "ally_avg_wr": round(float(m.get("ally_avg_wr", 0) or 0), 1),
                "enemy_avg_wr": round(float(m.get("enemy_avg_wr", 0) or 0), 1),
                "ally_avg_power": (
                    round(float(m["ally_avg_power"]))
                    if isinstance(m.get("ally_avg_power"), (int, float)) else None
                ),
                "enemy_avg_power": (
                    round(float(m["enemy_avg_power"]))
                    if isinstance(m.get("enemy_avg_power"), (int, float)) else None
                ),
                "diff_power": (
                    round(float(m["ally_avg_power"]) - float(m["enemy_avg_power"]))
                    if isinstance(m.get("ally_avg_power"), (int, float))
                    and isinstance(m.get("enemy_avg_power"), (int, float))
                    else None
                ),
                "diff_wr": round(source_diffs[i], 2),
                "rolling_avg_diff": rolling,
                "result": result,
                "result_label": _result_label(result, source_name),
                "result_source": source_name,
                "player_account_id": int(m.get("player_account_id", 0) or 0),
                "play_mode": mode,
                "play_mode_label": PLAY_MODE_LABELS[mode],
            })
        return rows

    match_rows = _rows(matches, with_rolling=True)
    # 手動修正候補はフィルタによらず全件から出す。直近15件に加えて、
    # それより古い不明記録もすべて含める（手動分類で遡って直せるように）。
    edit_rows = _rows(pvp_matches, with_rolling=False)
    recent_edit = list(reversed(edit_rows[-15:]))
    recent_ids = {r["id"] for r in recent_edit}
    older_unknown = [
        r for r in reversed(edit_rows)
        if r["play_mode"] == "" and r["id"] not in recent_ids
    ]
    edit_candidates = recent_edit + older_unknown

    # 戦闘力差と実勝率（記録開始前のマッチは平均戦闘力がNULLで除外）
    power_diffs = []
    for m in matches:
        ap = m.get("ally_avg_power")
        ep = m.get("enemy_avg_power")
        if isinstance(ap, (int, float)) and isinstance(ep, (int, float)):
            power_diffs.append((float(ap) - float(ep), str(m.get("result", "") or "")))

    def _power_band(label, lo, hi):
        wins = losses = draws = 0
        for d, result in power_diffs:
            if lo is not None and d < lo:
                continue
            if hi is not None and d >= hi:
                continue
            if result == "win":
                wins += 1
            elif result == "loss":
                losses += 1
            elif result == "draw":
                draws += 1
        decided = wins + losses
        return {
            "label": label,
            "battles": wins + losses + draws,
            "wins": wins,
            "losses": losses,
            "draws": draws,
            "win_rate": round(wins * 100.0 / decided, 1) if decided > 0 else None,
        }

    power_stats = {
        "recorded": len(power_diffs),
        "avg_diff": (
            round(sum(d for d, _ in power_diffs) / len(power_diffs))
            if power_diffs else None
        ),
        "ally_higher": sum(1 for d, _ in power_diffs if d > 0),
        "enemy_higher": sum(1 for d, _ in power_diffs if d < 0),
        "bands": [
            _power_band("-500未満", None, -500),
            _power_band("-500〜-200", -500, -200),
            _power_band("-200〜0", -200, 0),
            _power_band("0〜+200", 0, 200),
            _power_band("+200〜+500", 200, 500),
            _power_band("+500以上", 500, None),
        ],
        "advantage": _power_band("味方戦闘力が高い", 0, None),
        "disadvantage": _power_band("敵戦闘力が高い", None, 0),
    }
    # advantage は差0ちょうどを含めない
    adv_wins = sum(1 for d, r in power_diffs if d > 0 and r == "win")
    adv_losses = sum(1 for d, r in power_diffs if d > 0 and r == "loss")
    power_stats["advantage"] = {
        **power_stats["advantage"],
        "wins": adv_wins,
        "losses": adv_losses,
        "battles": sum(1 for d, r in power_diffs if d > 0 and r in ("win", "loss", "draw")),
        "win_rate": (
            round(adv_wins * 100.0 / (adv_wins + adv_losses), 1)
            if (adv_wins + adv_losses) > 0 else None
        ),
    }

    total = len(matches)
    return {
        "region": region,
        "demo": demo,
        "summary": {
            "recorded": total,
            "ally_higher": higher,
            "ally_higher_pct": round(higher * 100.0 / total, 1) if total else None,
            "enemy_higher": lower,
            "enemy_higher_pct": round(lower * 100.0 / total, 1) if total else None,
            "equal": equal,
            "avg_diff": round(sum(diffs) / total, 2) if total else None,
            "decided": decided_cnt,
            "wins": win_cnt,
            "losses": loss_cnt,
            "draws": draw_cnt,
            "decided_win_rate": (
                round(win_cnt * 100.0 / (win_cnt + loss_cnt), 1)
                if (win_cnt + loss_cnt) > 0 else None
            ),
            "advantage": _advantage(1),
            "disadvantage": _advantage(-1),
            "unresolvable_count": unresolvable_cnt,
            "excluded_count": excluded_count,
            "excluded_by_group": excluded_by_group,
            "excluded_note": (
                "ランダム戦以外の記録は集計から除外しています: "
                + " / ".join(f"{k} {v}件" for k, v in excluded_by_group.items())
                if excluded_by_group else ""
            ),
            "rolling_window": window or None,
            "play_mode": play_mode,
            "play_mode_counts": play_mode_counts,
            "exclude_unknown": bool(exclude_unknown),
            "unknown_excluded": unknown_excluded,
        },
        "matches": match_rows,
        "recent": list(reversed(match_rows[-20:])),
        "edit_candidates": edit_candidates,
        "map_stats": build_map_winrate(matches),
        "streaks": compute_streaks(matches),
        "hourly": build_hourly_winrate(matches),
        "weekday": build_weekday_winrate(matches),
        "weekday_hour": build_weekday_hour_winrate(matches),
        "power_stats": power_stats,
        "player_r": build_player_r_stats(player_r_rows, matches),
    }


# =========================
# リプレイ共有 / wows-toolkit（現行 app.py と同ロジック）
# =========================
_CLIPBOARD_PS_SCRIPT = (
    "Add-Type -AssemblyName System.Windows.Forms; "
    "$c = New-Object System.Collections.Specialized.StringCollection; "
    "[void]$c.Add($env:WOWS_SHARE_PATH); "
    "[System.Windows.Forms.Clipboard]::SetFileDropList($c)"
)


def copy_file_to_clipboard(file_path: Path) -> Tuple[bool, str]:
    if os.name != "nt":
        return False, "Windows環境ではないためクリップボードコピーできません"
    env = dict(os.environ)
    env["WOWS_SHARE_PATH"] = str(file_path)
    run_kwargs: Dict[str, Any] = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        run_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-Command", _CLIPBOARD_PS_SCRIPT],
            env=env, capture_output=True, text=True, timeout=15, **run_kwargs,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"PowerShellの実行に失敗しました: {exc}"
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        return False, (
            f"クリップボードコピーに失敗しました（終了コード {proc.returncode}）"
            f"{': ' + detail if detail else ''}"
        )
    return True, ""


def open_in_explorer(file_path: Path) -> Tuple[bool, str]:
    if os.name != "nt":
        return False, "Windows環境ではないためエクスプローラーを開けません"
    try:
        subprocess.Popen(["explorer", f"/select,{file_path}"])
    except OSError as exc:
        return False, f"エクスプローラーの起動に失敗しました: {exc}"
    return True, ""


def share_replay_file(file_path: Path) -> Tuple[str, str]:
    """(種別, メッセージ) 種別: copied / explorer / path"""
    if not file_path.exists():
        return "path", f"ファイルが見つかりません: {file_path}"
    ok, reason = copy_file_to_clipboard(file_path)
    if ok:
        return "copied", "クリップボードにコピーしました。Discord等に貼り付けできます。"
    ok2, _ = open_in_explorer(file_path)
    if ok2:
        return "explorer", (
            f"{reason}。代わりにエクスプローラーでファイルを選択状態で開きました。"
            "そのままコピーして共有してください。"
        )
    return "path", f"{reason}。ファイルパス: {file_path}"


def detect_wows_toolkit_path(replays_dir: str, cfg: Dict[str, Any]) -> str:
    """wows_toolkit.exe の場所を推測する。見つからなければ設定値（空文字含む）。"""
    configured = str(cfg.get("wows_toolkit_path", "") or "").strip().strip('"')
    if configured and Path(configured).exists():
        return configured
    candidates: List[Path] = []
    old_renderer = str(cfg.get("minimap_renderer_path", "") or "").strip().strip('"')
    if old_renderer:
        candidates.append(Path(old_renderer).parent / "wows_toolkit.exe")
    r_dir = Path(replays_dir)
    for base in (r_dir.parent, r_dir.parent.parent):
        candidates.append(base / "wows_toolkit.exe")
        candidates.append(base / "wows-toolkit" / "wows_toolkit.exe")
    for env_name in ("LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        base_env = os.environ.get(env_name, "").strip()
        if base_env:
            candidates.append(Path(base_env) / "Programs" / "wows-toolkit" / "wows_toolkit.exe")
            candidates.append(Path(base_env) / "wows-toolkit" / "wows_toolkit.exe")
    home = Path.home()
    candidates.append(home / "Downloads" / "wows_toolkit.exe")
    candidates.append(home / "Desktop" / "wows_toolkit.exe")
    candidates.append(home / "wows-toolkit" / "wows_toolkit.exe")
    for candidate in candidates:
        try:
            if candidate.exists():
                return str(candidate)
        except OSError:
            continue
    return configured


# =========================
# デモデータ（履歴 / XVM記録 / リプレイ）
# =========================
def build_demo_history_data(
    nickname: Optional[str] = None, region: str = "ASIA"
) -> Tuple[List[Dict[str, Any]], Dict[int, List[Dict[str, Any]]],
           List[Tuple[Dict[str, Any], List[Dict[str, Any]]]]]:
    """デモ個人戦績の累計に一致するスナップショット列を生成する（最新=デモ累計）。"""
    player_info, raw_ships, encyclopedia, _exp, _ = build_demo_personal_data(nickname)
    pvp = player_info["statistics"]["pvp"]
    ship_rows = build_ship_snapshot_rows(raw_ships, encyclopedia)
    # (何日前か, 累計戦闘数の割合, 区間の勝率傾向を出すための勝利数割合)
    plan = [
        (35, 0.86), (28, 0.885), (21, 0.91), (14, 0.935),
        (10, 0.955), (7, 0.972), (3, 0.988), (1, 1.0),
    ]
    now = datetime.now()
    snaps: List[Dict[str, Any]] = []
    ships_by_snapshot: Dict[int, List[Dict[str, Any]]] = {}
    for idx, (days_ago, frac) in enumerate(plan, start=1):
        captured = (now - timedelta(days=days_ago, hours=2)).strftime("%Y-%m-%d %H:%M:%S")
        # 勝利数は少し揺らして区間勝率に変化を付ける（単調増加は保つ）
        win_frac = frac - 0.004 * ((idx % 3) - 1)
        snap = {
            "id": idx,
            "region": region,
            "account_id": int(player_info["account_id"]),
            "nickname": str(player_info["nickname"]),
            "captured_at": captured,
            "battles": int(round(pvp["battles"] * frac)),
            "wins": int(round(pvp["wins"] * win_frac)),
            "damage_dealt": int(round(pvp["damage_dealt"] * frac)),
            "frags": int(round(pvp["frags"] * frac)),
            "survived_battles": int(round(pvp["survived_battles"] * frac)),
            "xp": int(round(pvp["xp"] * frac)),
            "planes_killed": int(round(pvp["planes_killed"] * frac)),
        }
        if idx == len(plan):
            snap.update({
                "battles": pvp["battles"], "wins": pvp["wins"],
                "damage_dealt": pvp["damage_dealt"], "frags": pvp["frags"],
                "survived_battles": pvp["survived_battles"],
                "xp": pvp["xp"], "planes_killed": pvp["planes_killed"],
            })
        snaps.append(snap)
        ships_by_snapshot[idx] = [
            {
                "snapshot_id": idx,
                "ship_id": r["ship_id"],
                "ship_name": r["ship_name"],
                "tier": r["tier"],
                "battles": int(round(r["battles"] * frac)),
                "wins": int(round(r["wins"] * win_frac)),
                "damage_dealt": int(round(r["damage_dealt"] * frac)),
                "frags": int(round(r["frags"] * frac)),
                "survived_battles": int(round(r["survived_battles"] * frac)),
            }
            for r in ship_rows
        ]
    recent = [(s, ships_by_snapshot[int(s["id"])]) for s in reversed(snaps[-5:])]
    return snaps, ships_by_snapshot, recent


def build_demo_xvm_matches(region: str = "ASIA") -> List[Dict[str, Any]]:
    """デモ用XVM記録（ランダム戦のみ、古い順）。"""
    maps = ["Hotspot", "Trap", "North", "Land of Fire", "Mountain Range",
            "Shatter", "Warrior's Path", "Sleeping Giant"]
    # (味方平均, 敵平均, 結果) の繰り返しパターン
    pattern = [
        (53.2, 51.8, "win"), (50.9, 52.4, "loss"), (54.1, 50.6, "win"),
        (51.5, 51.9, "win"), (49.8, 52.1, "loss"), (52.7, 51.2, "win"),
        (53.8, 52.0, "loss"), (50.4, 50.9, "loss"), (55.0, 51.5, "win"),
        (52.2, 50.8, "win"), (51.0, 53.0, "loss"), (53.5, 51.0, "win"),
        (50.6, 51.4, "draw"), (54.4, 52.2, "win"),
    ]
    now = datetime.now()
    rows = []
    total = 42
    for i in range(total):
        ally, enemy, result = pattern[i % len(pattern)]
        # 直近2件は未確定（うち1件は要手動記録）にして表示確認できるようにする
        source = "api_diff"
        if i == total - 1:
            result, source = "", ""
        elif i == total - 2:
            result, source = "", "api_diff_unresolvable"
        captured = now - timedelta(days=(total - i) // 3, hours=(i * 5) % 20)
        # ソロ/プラ分類のデモ分布: 最初の3件は過去記録相当の「不明」、
        # 以降はソロ中心にプラ（2人/3人）を混ぜる。プラは味方平均が
        # 高めに出るよう pattern 側ではなく分類だけ付け替える。
        if i < 3:
            play_mode = ""
        elif i % 7 == 5:
            play_mode = "div3"
        elif i % 5 == 3:
            play_mode = "div2"
        else:
            play_mode = "solo"
        rows.append({
            "id": i + 1,
            "region": region,
            "map_name": maps[i % len(maps)],
            "match_group": "pvp",
            "match_datetime": captured.strftime("%d.%m.%Y %H:%M:%S"),
            "captured_at": captured.strftime("%Y-%m-%d %H:%M:%S"),
            "ally_avg_wr": ally,
            "enemy_avg_wr": enemy,
            "diff_wr": round(ally - enemy, 2),
            # r記録のデモ値（決定的な疑似変動。味方平均が少し高い側に寄せる）
            "ally_avg_r": round(0.60 + 0.05 * math.sin(i * 1.7), 3),
            "enemy_avg_r": round(0.59 + 0.05 * math.cos(i * 2.3), 3),
            "ally_avg_power": round(5000 + (ally - 50) * 260),
            "enemy_avg_power": round(5000 + (enemy - 50) * 260),
            "ally_avg_r_weighted": round(0.62 + 0.05 * math.sin(i * 1.7), 3),
            "enemy_avg_r_weighted": round(0.61 + 0.05 * math.cos(i * 2.3), 3),
            "result": result,
            "result_source": source,
            "player_account_id": 999999999,
            "player_battles_before": 4200 + i,
            "player_wins_before": 2350 + i,
            "division_members": "",
            "play_mode": play_mode,
            "player_solo_battles_before": 2800 + i,
            "player_div2_battles_before": 900 + i // 5,
            "player_div3_battles_before": 500 + i // 7,
        })
    return rows


def build_demo_player_r(region: str = "ASIA") -> List[Dict[str, Any]]:
    """デモ用プレイヤーr記録（xvm_player_r 相当の行）。決定的な疑似分布。

    ユニーク約180人＋自艦の繰り返し記録。rは0.6前後に寄せ、
    全体勝率/PRとは弱い正の関係を持たせる（表示確認用）。
    """
    now = datetime.now()
    rows: List[Dict[str, Any]] = []
    row_id = 0
    for i in range(180):
        row_id += 1
        # 疑似正規分布っぽい形（sin/cosの合成、決定的）
        spread = (
            math.sin(i * 12.9898) * 0.5
            + math.sin(i * 78.233) * 0.3
            + math.cos(i * 37.719) * 0.2
        )
        r = max(-0.2, min(0.97, 0.62 + spread * 0.28))
        overall_wr = round(50.5 + (r - 0.62) * 6.0 + math.sin(i * 3.1) * 2.2, 1)
        overall_pr = int(1150 + (r - 0.62) * 900 + math.cos(i * 2.7) * 260)
        captured = now - timedelta(days=(180 - i) // 12, hours=i % 20)
        rows.append({
            "id": row_id,
            "match_key": f"demo|{i // 24}",
            "region": region,
            "account_id": 2000000000 + i,
            "nickname": f"DemoPlayer_{i:03d}",
            "side": "ally" if i % 2 == 0 else "enemy",
            "overall_wr": overall_wr,
            "overall_pr": overall_pr,
            "overall_battles": 800 + (i * 137) % 9000,
            "avg_tier": round(7.5 + (i % 25) / 10.0, 1),
            "corr_r": round(r, 3),
            "corr_r_weighted": round(max(-0.2, min(0.97, r + 0.02)), 3),
            "corr_slope": round(0.004 + r * 0.006, 6),
            "corr_intercept": round(50.0 - (0.004 + r * 0.006) * 1100, 2),
            "corr_x_intercept": round(
                -(50.0 - (0.004 + r * 0.006) * 1100) / (0.004 + r * 0.006), 0
            ),
            "corr_ship_count": 12 + i % 60,
            "captured_at": captured.strftime("%Y-%m-%d %H:%M:%S"),
        })
    # 自艦（繰り返し記録され、最新が自分の位置表示に使われる）
    for j in range(6):
        row_id += 1
        captured = now - timedelta(days=5 - j, hours=2)
        rows.append({
            "id": row_id,
            "match_key": f"demo|self|{j}",
            "region": region,
            "account_id": 999999999,
            "nickname": "Admiral_Demo",
            "side": "self",
            "overall_wr": 56.0,
            "overall_pr": 1861,
            "overall_battles": 4250 + j,
            "avg_tier": 9.5,
            "corr_r": round(0.70 + j * 0.004, 3),
            "corr_r_weighted": round(0.73 + j * 0.004, 3),
            "corr_slope": round(0.0082 + j * 0.0001, 6),
            "corr_intercept": round(50.0 - (0.0082 + j * 0.0001) * 1150, 2),
            "corr_x_intercept": round(
                -(50.0 - (0.0082 + j * 0.0001) * 1150) / (0.0082 + j * 0.0001), 0
            ),
            "corr_ship_count": 48,
            "captured_at": captured.strftime("%Y-%m-%d %H:%M:%S"),
        })
    return rows


def build_demo_replays() -> List[Dict[str, Any]]:
    """デモ用リプレイ一覧行（scan_replays と同じキー）。"""
    specs = [
        ("大和", 10, "BB", "Hotspot"), ("島風", 10, "DD", "Trap"),
        ("Des Moines", 10, "CA", "North"), ("北風", 9, "DD", "Land of Fire"),
        ("武蔵", 9, "BB", "Mountain Range"), ("愛宕", 8, "CA", "Shatter"),
        ("Kidd", 8, "DD", "Warrior's Path"), ("白龍", 10, "CV", "Sleeping Giant"),
        ("Montana", 10, "BB", "Hotspot"), ("蔵王", 10, "CA", "Trap"),
        ("Alaska", 9, "CA", "North"), ("Massachusetts", 8, "BB", "Shatter"),
    ]
    now = datetime.now()
    rows = []
    for i, (ship, tier, stype, map_name) in enumerate(specs):
        when = now - timedelta(hours=i * 7 + 1)
        rows.append({
            "file_path": "",
            "file_name": f"{when.strftime('%Y%m%d_%H%M%S')}_demo_{ship}.wowsreplay",
            "dateTime": when.strftime("%d.%m.%Y %H:%M:%S"),
            "mapDisplayName": map_name,
            "matchGroup": "pvp",
            "playerName": "Admiral_Demo",
            "ship_name": ship,
            "tier": tier,
            "ship_type": stype,
            "playerVehicle": ship,
            "duration": 720 + i * 35,
        })
    return rows
