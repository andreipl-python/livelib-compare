# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec — onedir build (LLC-076).
#
# Принципы:
# - onedir вместо onefile: быстрый запуск, нет распаковки в temp при каждом старте,
#   проще диагностика missing modules по содержимому папки;
# - никаких machine-specific absolute paths: playwright/pymorphy собираются через
#   collect_all (он же покрывает playwright driver binaries — проверено на playwright 1.58);
# - .py модули проекта НЕ копируются как datas: они импортируемы и замораживаются
#   в PYZ автоматически; datas только для реальных data-ресурсов (templates/static);
# - версия exe name управляется через build script (LLC-077), здесь стабильное имя.
from PyInstaller.utils.hooks import collect_all

datas = [('templates', 'templates'), ('static', 'static')]
binaries = []
hiddenimports = [
    'pystray._win32',
    'updater', 'appwindow', 'single_instance', 'tray', 'userbrowser',
    'livelib_compare.interfaces.api.update_routes',
    'livelib_compare', 'livelib_compare.factory',
    'livelib_compare.interfaces.api.routes',
    'livelib_compare.interfaces.api.misc_routes',
    'livelib_compare.interfaces.api.settings_routes',
    'livelib_compare.interfaces.api.parsing_routes',
    'livelib_compare.interfaces.api.content_routes',
    'livelib_compare.interfaces.api.tasks_routes',
    'livelib_compare.interfaces.api.saved_routes',
    'livelib_compare.interfaces.api.viz_routes',
    'livelib_compare.interfaces.api.diagnostics_routes',
    'livelib_compare.interfaces.api.logs_routes',
    'livelib_compare.interfaces.api.schemas',
    'livelib_compare.interfaces.api.dependencies',
    'livelib_compare.interfaces.api.security',
    'livelib_compare.application',
    'livelib_compare.application.ports',
    'livelib_compare.application.use_cases',
    'livelib_compare.application.composition',
    'livelib_compare.application.browser_coordinator',
    'livelib_compare.application.content_workflows',
    'livelib_compare.application.copy_content',
    'livelib_compare.application.merge_executor',
    'livelib_compare.application.preview',
    'livelib_compare.application.settings_service',
    'livelib_compare.domain',
    'livelib_compare.domain.content',
    'livelib_compare.domain.scoring',
    'livelib_compare.domain.normalization',
    'livelib_compare.domain.matching',
    'livelib_compare.domain.policies',
    'livelib_compare.infrastructure',
    'livelib_compare.infrastructure.livelib_selectors',
    'livelib_compare.infrastructure.browser_adapter',
    'livelib_compare.infrastructure.navigation_guard',
    'livelib_compare.infrastructure.content_editor_page',
    'livelib_compare.infrastructure.content_editor_popup',
    'livelib_compare.infrastructure.content_editor_live',
    'livelib_compare.infrastructure.parsing_extraction',
    'livelib_compare.infrastructure.snapshot_store',
    'livelib_compare.infrastructure.secret_storage',
    'livelib_compare.infrastructure.json_store',
]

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
    [],
    exclude_binaries=True,
    name='LiveLibCompare',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='static/icons/app.ico',
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='LiveLibCompare',
)
