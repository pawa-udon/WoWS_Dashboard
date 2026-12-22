"""WoWsダッシュボード v2 の起動補助。

server.py（FastAPI）を子プロセスでバックグラウンド起動し、準備が
できてから Edge / Chrome / Brave のアプリモード専用ウィンドウで開く。
既に v2 サーバーが起動中なら再利用して窓だけ開く。

- ポート: 8611〜8620（WOWS_V2_PORT があればそれを優先）
- 設定共有: WOWS_DASHBOARD_DATA_DIR 未設定かつ LOCALAPPDATA があれば
  %LOCALAPPDATA%\\WoWsDashboard を子プロセスへ渡し、現行exe版と共有する
- ブラウザプロファイル: %LOCALAPPDATA%\\WoWsDashboard\\browser-profile-v2-{kind}
  （LOCALAPPDATA が無ければこのフォルダ内の .browser-profile-v2-{kind}）
  現行版の browser-profile-{kind} とは分ける
- 終了ボタンは常にサーバーを停止する。専用ウィンドウを閉じたときに
  停止するかは設定で選べる（既定では常駐）。
- Windowsでは通知領域に常駐アイコンを表示し、画面の再表示と終了を行える。

通常は run_v2.bat から起動される（.venv-v2 の python が使われる）。
デバッグ用に --no-browser で窓を開かずサーバーだけ起動できる。

exe版（PyInstaller）では、このファイル自体が WoWsDashboardV2.exe になる。
ダブルクリックで常駐サーバー起動＋専用ウィンドウ表示を行い、
内部的には自分自身を `server --port N` で再実行してサーバーにする
（現行Streamlit版 launcher.py と同じ方式）。コンソールが無いため
起動失敗はエラーダイアログ＋ログ場所で知らせる。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import List, Optional, Tuple

def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _resource_dir() -> Path:
    """同梱リソースの場所。exe版は sys._MEIPASS、開発版はこのフォルダ。

    paths.py を import しないのは data_dir() の都合（下記）と同じ理由で、
    ここでは自己完結させる。
    """
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


APP_DIR = _resource_dir()
PORT_CANDIDATES = range(8611, 8621)
START_TIMEOUT_SECONDS = 60


def dashboard_url(port: int) -> str:
    return f"http://127.0.0.1:{port}"


def _health_payload(port: int) -> Optional[dict]:
    try:
        with urllib.request.urlopen(
            f"{dashboard_url(port)}/api/health", timeout=0.5
        ) as response:
            if response.status != 200:
                return None
            payload = json.loads(response.read().decode("utf-8"))
            return payload if payload.get("ok") is True else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def _source_mtime() -> float:
    """主要ソースの最新更新時刻。サーバー起動後に更新されていたら古い。"""
    candidates = [
        APP_DIR / "server.py",
        APP_DIR / "core.py",
        APP_DIR / "security.py",
        APP_DIR / "frontend" / "dist" / "index.html",
    ]
    mtimes = []
    for path in candidates:
        try:
            mtimes.append(path.stat().st_mtime)
        except OSError:
            continue
    return max(mtimes) if mtimes else 0.0


def _build_fingerprint() -> str:
    """現在の版の指紋。server.py 側の計算方法と一致させること。"""
    digest = hashlib.sha256()
    for path in (APP_DIR / "server.py", APP_DIR / "core.py",
                 APP_DIR / "security.py",
                 APP_DIR / "frontend" / "dist" / "index.html"):
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"")
    return digest.hexdigest()[:16]


def _is_stale(payload: dict) -> bool:
    """起動中サーバーが現在の版より古いか（旧最小版含む）。

    主判定はビルド指紋（server.py/core.py/dist の内容ハッシュ）の
    不一致。指紋を返さない旧サーバーは、従来の起動時刻 vs
    ソース更新時刻で判定する。
    """
    if str(payload.get("version", "")) not in ("v2", "0.10.0", "1.0.0"):
        return True
    running_fingerprint = str((payload.get("build") or {}).get("fingerprint", ""))
    if running_fingerprint:
        return running_fingerprint != _build_fingerprint()
    started = str((payload.get("build") or {}).get("server_started_at", ""))
    if not started:
        return True
    try:
        from datetime import datetime

        started_ts = datetime.fromisoformat(started).timestamp()
    except ValueError:
        return True
    # 上書き解凍でソースが新しくなっていたら再起動する（猶予2秒）。
    return _source_mtime() > started_ts + 2


def _stop_server(port: int) -> None:
    """古いサーバーに終了を依頼し、ポートが空くまで待つ。"""
    headers = {}
    try:
        # 新版サーバーはCSRFトークン必須。同一PCのランチャーなので
        # トークンを取得して付ける。旧版にはこのAPIが無いので失敗したら
        # 無トークンのまま送る（旧版は無トークンで終了できる）。
        with urllib.request.urlopen(
            f"{dashboard_url(port)}/api/csrf-token", timeout=2
        ) as resp:
            token = str(json.loads(resp.read().decode("utf-8")).get("csrf_token", ""))
        if token:
            headers["X-CSRF-Token"] = token
    except (OSError, urllib.error.URLError, ValueError):
        pass
    try:
        request = urllib.request.Request(
            f"{dashboard_url(port)}/api/shutdown", data=b"", method="POST",
            headers=headers,
        )
        urllib.request.urlopen(request, timeout=2).read()
    except (OSError, urllib.error.URLError):
        pass
    deadline = time.time() + 10
    while time.time() < deadline:
        if is_port_free(port):
            return
        time.sleep(0.3)


def is_v2_running(port: int) -> bool:
    """指定ポートで現行ソースの v2 サーバーが応答するか確認する。

    古いサーバー（旧最小版・上書き更新前）が居たら終了させて
    False を返し、新しいサーバーを起動させる。
    """
    payload = _health_payload(port)
    if payload is None:
        return False
    if _is_stale(payload):
        _stop_server(port)
        return False
    return True


def is_port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        # 終了直後のTIME_WAITで「使用中」と誤判定しないよう再利用を許可。
        # 実際にlisten中のポートへのbindはこれでも失敗する。
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def choose_port() -> Tuple[int, bool]:
    """(ポート, 既存サーバー再利用か) を返す。"""
    env_port = os.environ.get("WOWS_V2_PORT", "").strip()
    if env_port:
        try:
            port = int(env_port)
        except ValueError:
            raise RuntimeError(f"WOWS_V2_PORT が不正です: {env_port}")
        return port, is_v2_running(port)
    for port in PORT_CANDIDATES:
        if is_v2_running(port):
            return port, True
    for port in PORT_CANDIDATES:
        if is_port_free(port):
            return port, False
    raise RuntimeError(
        "8611〜8620番ポートがすべて使用中のため、ダッシュボードを起動できません。"
    )


def data_dir() -> Path:
    """設定・ログの保存先（現行exe版と共有）。paths.py は import しない。

    paths.data_dir() は非frozen実行ではこのフォルダを返してしまうため、
    ここでは環境変数と LOCALAPPDATA から直接決める。
    """
    override = os.environ.get("WOWS_DASHBOARD_DATA_DIR", "").strip()
    if override:
        return Path(override).expanduser()
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        return Path(local_app_data) / "WoWsDashboard"
    return APP_DIR


def log_file() -> Path:
    return data_dir() / "dashboard_v2.log"


def _rotate_log(max_bytes: int = 5 * 1024 * 1024, keep_bytes: int = 1024 * 1024) -> None:
    """ログが大きくなりすぎたら末尾だけ残して切り詰める（起動時）。"""
    try:
        path = log_file()
        if path.is_file() and path.stat().st_size > max_bytes:
            tail = path.read_bytes()[-keep_bytes:]
            # 行の途中から始まらないよう最初の改行以降を残す
            nl = tail.find(b"\n")
            if nl >= 0:
                tail = tail[nl + 1:]
            path.write_bytes(tail)
    except OSError:
        pass


# =========================
# ブラウザ検出（現行 launcher.py の簡易版）
# =========================
def _registry_value(root, path: str, name: Optional[str] = None) -> Optional[str]:
    try:
        import winreg

        with winreg.OpenKey(root, path) as key:
            value, _ = winreg.QueryValueEx(key, name)
        return str(value) if value else None
    except Exception:
        return None


def _default_browser_kind() -> Optional[str]:
    """既定ブラウザがChromium系なら、その種類を返す。"""
    try:
        import winreg
    except ImportError:
        return None
    prog_id = _registry_value(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
        "ProgId",
    )
    return {
        "ChromeHTML": "chrome",
        "MSEdgeHTM": "edge",
        "BraveHTML": "brave",
    }.get(prog_id or "")


def _find_chromium(kind: str) -> Optional[Path]:
    exe_names = {
        "edge": "msedge.exe",
        "chrome": "chrome.exe",
        "brave": "brave.exe",
    }
    exe_name = exe_names[kind]

    try:
        import winreg

        app_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe_name}"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            value = _registry_value(root, app_path)
            if value and Path(value).exists():
                return Path(value)
    except ImportError:
        pass

    program_files = [
        os.environ.get("ProgramFiles", r"C:\Program Files"),
        os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        os.environ.get("LOCALAPPDATA", ""),
    ]
    relative_paths = {
        "edge": r"Microsoft\Edge\Application\msedge.exe",
        "chrome": r"Google\Chrome\Application\chrome.exe",
        "brave": r"BraveSoftware\Brave-Browser\Application\brave.exe",
    }
    for base in program_files:
        if not base:
            continue
        candidate = Path(base) / relative_paths[kind]
        if candidate.exists():
            return candidate

    found = shutil.which(exe_name)
    if found:
        return Path(found)
    # 非Windows（開発・検証用）の候補名
    unix_names = {
        "edge": ["microsoft-edge", "microsoft-edge-stable"],
        "chrome": ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
        "brave": ["brave-browser", "brave"],
    }
    for name in unix_names[kind]:
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def open_in_app_window(url: str) -> bool:
    """Chromium系ブラウザのアプリモードで開く。成功したらTrue。"""
    kinds: List[str] = []
    default_kind = _default_browser_kind()
    if default_kind:
        kinds.append(default_kind)
    for kind in ("edge", "chrome", "brave"):
        if kind not in kinds:
            kinds.append(kind)

    for kind in kinds:
        exe = _find_chromium(kind)
        if exe is None:
            continue

        # exe版で APP_DIR（_MEIPASS、一時フォルダ）に作らないよう data_dir 経由
        profile_dir = data_dir() / f"browser-profile-v2-{kind}"
        profile_dir.mkdir(parents=True, exist_ok=True)

        args = [
            str(exe),
            f"--app={url}",
            "--window-size=1600,1000",
            "--window-position=60,40",
            # 終了時にこの窓だけを特定するための目印
            # （server.py の /api/shutdown がコマンドラインで絞り込む）
            "--window-name=WoWsDashboardV2",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-features=Translate",
        ]
        try:
            subprocess.Popen(args, close_fds=True)
            print(f"{exe.name} のアプリモードで開きました。")
            return True
        except OSError as exc:
            print(f"{exe.name} を起動できませんでした: {exc}")

    return False


def open_dashboard(url: str) -> None:
    if not open_in_app_window(url):
        print("アプリモードで開けるブラウザが見つからないため、通常表示で開きます。")
        if not webbrowser.open(url, new=2, autoraise=True):
            print(f"ブラウザを自動で開けませんでした。次のURLを開いてください: {url}")


# =========================
# サーバー起動
# =========================
def _server_python() -> str:
    """Windowsではコンソールを持たないpythonw.exeを優先する。"""
    executable = Path(sys.executable)
    if executable.name.lower() == "python.exe":
        pythonw = executable.with_name("pythonw.exe")
        if pythonw.exists():
            return str(pythonw)
    return sys.executable


def start_server(port: int) -> subprocess.Popen:
    """server.py を、起動用コンソールから切り離してバックグラウンド起動する。"""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["WOWS_V2_PORT"] = str(port)
    if os.name == "nt":
        env["WOWS_ENABLE_TRAY"] = "1"
    if not env.get("WOWS_DASHBOARD_DATA_DIR", "").strip():
        local_app_data = env.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            env["WOWS_DASHBOARD_DATA_DIR"] = str(
                Path(local_app_data) / "WoWsDashboard"
            )

    if _is_frozen():
        # exe版: 自分自身を内部サーバーモードで再実行する
        command = [sys.executable, "server", "--port", str(port)]
    else:
        command = [_server_python(), str(APP_DIR / "server.py")]
    popen_kwargs: dict = {
        "cwd": str(APP_DIR) if not _is_frozen() else str(Path(sys.executable).parent),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        popen_kwargs["start_new_session"] = True

    log_path = log_file()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    _rotate_log()
    with log_path.open("ab") as log:
        return subprocess.Popen(command, stdout=log, **popen_kwargs)


def _log_tail(max_lines: int = 30) -> str:
    try:
        lines = log_file().read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(lines[-max_lines:]).strip()


def wait_until_ready(process: subprocess.Popen, port: int) -> bool:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        if is_v2_running(port):
            return True
        time.sleep(0.5)
    return False


def _show_error_dialog(message: str) -> None:
    """exe版（コンソールなし）向けのエラーダイアログ。現行版踏襲。"""
    if os.name != "nt":
        return
    try:
        import ctypes

        # MB_OK | MB_ICONERROR | MB_SETFOREGROUND
        ctypes.windll.user32.MessageBoxW(
            None, message, "WoWsダッシュボード v2", 0x00000010 | 0x00010000
        )
    except Exception:
        pass


def _fail(message: str) -> int:
    print(f"[ERROR] {message}")
    if _is_frozen():
        _show_error_dialog(
            f"{message}\n\nログ: {log_file()}"
        )
    return 1


def _run_server_mode(port: int) -> int:
    """exe版の内部サーバー。server.py の main() をそのまま動かす。"""
    os.environ["WOWS_V2_PORT"] = str(port)
    if not os.environ.get("WOWS_DASHBOARD_DATA_DIR", "").strip():
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            os.environ["WOWS_DASHBOARD_DATA_DIR"] = str(
                Path(local_app_data) / "WoWsDashboard"
            )
    try:
        import server

        server.main()
    except Exception:
        import traceback

        traceback.print_exc()  # ログファイルへ（stdoutはログにリダイレクト済み）
        return 1
    return 0


def main() -> int:
    # exe版の内部サーバーモード: WoWsDashboardV2.exe server --port N
    if len(sys.argv) > 1 and sys.argv[1] == "server":
        port = 8611
        if "--port" in sys.argv:
            try:
                port = int(sys.argv[sys.argv.index("--port") + 1])
            except (ValueError, IndexError):
                pass
        return _run_server_mode(port)

    parser = argparse.ArgumentParser(description="WoWsダッシュボード v2 を起動します")
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="専用ウィンドウを開かず、サーバーだけ起動する（デバッグ用）",
    )
    args = parser.parse_args()

    if not _is_frozen() and not (APP_DIR / "server.py").exists():
        return _fail("server.py が見つかりません。ZIPを解凍したフォルダから起動してください。")

    try:
        port, already_running = choose_port()
    except RuntimeError as exc:
        return _fail(str(exc))

    url = dashboard_url(port)
    if already_running:
        print(f"v2サーバーはすでにバックグラウンドで起動しています: {url}")
        if not args.no_browser:
            open_dashboard(url)
        print("この起動用ウィンドウは自動で閉じます。")
        return 0

    if not is_port_free(port):
        return _fail(f"ポート {port} は使用中です。WOWS_V2_PORT を変えるか、使用中のアプリを終了してください。")

    print("WoWsダッシュボード v2 をバックグラウンドで起動しています...")
    try:
        process = start_server(port)
    except OSError as exc:
        return _fail(f"サーバーを起動できませんでした: {exc}")

    if not wait_until_ready(process, port):
        if process.poll() is None:
            process.terminate()
            message = "起動がタイムアウトしました。"
        else:
            message = "サーバーが起動に失敗しました。"
        tail = _log_tail()
        if tail:
            print()
            print("--- dashboard_v2.log（末尾） ---")
            print(tail)
        return _fail(message + " dashboard_v2.log を確認してください。")

    print(f"起動しました: {url}")
    if not args.no_browser:
        open_dashboard(url)
    print("サーバーはバックグラウンドで動いています。この起動用ウィンドウは自動で閉じます。")
    print("終了するには画面の終了ボタンか、専用ウィンドウを閉じてください。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
