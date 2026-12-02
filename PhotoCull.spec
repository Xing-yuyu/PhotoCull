# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置。

环境变量：
- PHOTOCULL_ONEDIR=1       构建 onedir 文件夹版（默认单文件）
- PHOTOCULL_BUNDLE_FFMPEG=1 打包 C:/bin 下的 ffmpeg.exe / ffprobe.exe（默认不含）
"""
import os

from PyInstaller.utils.hooks import collect_all

ONEDIR = os.environ.get("PHOTOCULL_ONEDIR") == "1"
BUNDLE_FFMPEG = os.environ.get("PHOTOCULL_BUNDLE_FFMPEG") == "1"

datas = [("photocull/assets/icon.ico", "photocull/assets")]
binaries = []
hiddenimports = []

for pkg in ("rawpy", "av"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

if BUNDLE_FFMPEG:
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        src = os.path.join("C:/bin", name)
        if os.path.exists(src):
            binaries.append((src, "."))

a = Analysis(
    ["photocull/app.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineQuick", "PySide6.QtPdf", "PySide6.QtQml",
        "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtCharts",
        "PySide6.QtDataVisualization", "PySide6.QtWebSockets",
        "PySide6.QtWebChannel", "PySide6.QtBluetooth", "PySide6.QtNfc",
        "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtSerialPort",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)

if ONEDIR:
    exe = EXE(
        pyz, a.scripts, [], exclude_binaries=True,
        name="PhotoCull", debug=False, bootloader_ignore_signals=False,
        strip=False, upx=False, console=False,
        disable_windowed_traceback=False, argv_emulation=False,
        icon=["photocull/assets/icon.ico"],
    )
    coll = COLLECT(
        exe, a.binaries, a.datas, strip=False, upx=False, name="PhotoCull",
    )
else:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas, [],
        name="PhotoCull", debug=False, bootloader_ignore_signals=False,
        strip=False, upx=False, upx_exclude=[], runtime_tmpdir=None,
        console=False, disable_windowed_traceback=False,
        argv_emulation=False, target_arch=None, codesign_identity=None,
        entitlements_file=None, icon=["photocull/assets/icon.ico"],
    )
