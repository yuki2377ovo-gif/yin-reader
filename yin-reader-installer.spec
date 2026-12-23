# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path


a = Analysis(
    [str(Path(SPECPATH) / 'installer.py')],
    pathex=[str(Path(SPECPATH))],
    binaries=[],
    datas=[(str(Path(SPECPATH).parent / 'client-v1.1.0' / 'yin-reader-windows-x64.zip'), '.'), (str(Path(SPECPATH) / 'icon.ico'), '.')],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='yin-reader-installer',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(Path(SPECPATH) / 'icon.ico')],
)
