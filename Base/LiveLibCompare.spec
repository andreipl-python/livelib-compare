# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [('templates', 'templates'),
         ('config.py', '.'), ('browser.py', '.'), ('text_processing.py', '.'),
         ('parsers.py', '.'), ('content_editor.py', '.'), ('tasks.py', '.'),
         ('storage.py', '.'), ('fun_facts.py', '.'), ('tray.py', '.'),
         ('logging_system.py', '.')]
binaries = [('c:\\Users\\Andrei\\CascadeProjects\\windsurf-project\\venv312\\Lib\\site-packages\\playwright\\driver\\node.exe', 'playwright/driver')]
hiddenimports = ['pystray._win32']
tmp_ret = collect_all('playwright')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret2 = collect_all('pymorphy3')
datas += tmp_ret2[0]; binaries += tmp_ret2[1]; hiddenimports += tmp_ret2[2]
tmp_ret3 = collect_all('pymorphy3_dicts_ru')
datas += tmp_ret3[0]; binaries += tmp_ret3[1]; hiddenimports += tmp_ret3[2]


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    name='LiveLibCompare_v3.1.9',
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
)
