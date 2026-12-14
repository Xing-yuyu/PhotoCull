# -*- mode: python ; coding: utf-8 -*-
"""PhotoCull 安装器打包配置（单文件，内嵌 onedir 版应用）。"""
a = Analysis(
    ["installer.py"],
    pathex=[],
    binaries=[],
    datas=[("dist/PhotoCull", "app")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PhotoCull_Setup",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=["photocull/assets/icon.ico"],
)
