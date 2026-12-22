# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the WoWs Dashboard v2 Windows onedir build.

Build on Windows with build_exe.bat. The output is:
    dist/WoWsDashboardV2/WoWsDashboardV2.exe
plus the _internal folder. Ship the whole folder (or the ZIP made by
build_exe.bat), not the exe alone.

The exe is launcher_v2.py: double-click starts the FastAPI server in the
background (re-executing itself as `server --port N`) and opens the
dedicated app window. frontend/dist is bundled as data; server.py and
core.py are bundled as data too so the build fingerprint (content hash
used to auto-restart a stale resident server) matches the dev version.
User data (config/DB/logs) goes to %LOCALAPPDATA%\\WoWsDashboard,
shared with the current Streamlit version.
"""

from PyInstaller.utils.hooks import collect_all, copy_metadata

datas = [
    ("frontend/dist", "frontend/dist"),
    ("server.py", "."),
    ("core.py", "."),
    ("security.py", "."),
    ("README_v2.md", "."),
    ("CHANGELOG.md", "."),
]
binaries = []
hiddenimports = [
    "server",
    "core",
    "security",
    "db",
    "paths",
    "replay_utils",
    "wows_api",
    "requests",
    # uvicorn loads loop/protocol/lifespan implementations dynamically
    "uvicorn.logging",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
]

# FastAPI / Starlette / pydantic / uvicorn load submodules and data
# dynamically; collect them wholesale to avoid missing-module errors.
for package in ("fastapi", "starlette", "pydantic", "uvicorn", "pystray", "PIL"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

for package in ("fastapi", "uvicorn", "requests", "pystray", "Pillow"):
    datas += copy_metadata(package)

a = Analysis(
    ["launcher_v2.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # v2 does not use pandas / Streamlit / Plotly (core.py is pure Python).
    excludes=["tkinter", "pandas", "numpy", "streamlit", "plotly", "matplotlib"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="WoWsDashboardV2",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX can increase antivirus false positives; keep it off.
    upx=False,
    # No console window. Errors are shown in a dialog and written to the log.
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version="version_info_v2.txt",
    icon="app_icon.ico",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="WoWsDashboardV2",
)
