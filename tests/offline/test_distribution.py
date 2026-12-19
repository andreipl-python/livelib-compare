# -*- coding: utf-8 -*-
"""Distribution packaging (LLC-078): portable ZIP contents и installer metadata."""

import re
import zipfile
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
ISS = ROOT / "Base" / "installer.iss"


def test_installer_version_matches_app_version():
    """Нет ручной рассинхронизации: installer AppVersion == config.APP_VERSION."""
    import sys
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        from build import get_app_version
    finally:
        sys.path.pop(0)
    iss = ISS.read_text(encoding="utf-8")
    match = re.search(r'#define AppVersion "([^"]+)"', iss)
    assert match, "AppVersion не найден в installer.iss"
    assert match.group(1) == get_app_version(), (
        f"installer {match.group(1)} != config {get_app_version()}"
    )


def test_installer_user_local_install_and_data_separation():
    """User-local install без админа; uninstall не трёт пользовательские данные."""
    iss = ISS.read_text(encoding="utf-8")
    assert "PrivilegesRequired=lowest" in iss
    assert "{localappdata}" in iss
    assert "Program Files" not in iss.split("[Files]")[0]
    # uninstall удаляет только каталог установки — пользовательские данные
    # в LOCALAPPDATA\LiveLibCompare отсутствуют в UninstallDelete
    uninstall = iss.split("[UninstallDelete]")[-1]
    assert "LiveLibCompare\saved" not in uninstall
    assert "{userappdata}" not in uninstall


def test_installer_references_onedir_layout():
    """Installer упаковывает onedir layout: exe + _internal recursive."""
    iss = ISS.read_text(encoding="utf-8")
    assert "dist\LiveLibCompare\LiveLibCompare.exe" in iss
    assert "_internal" in iss
    assert "recursesubdirs" in iss


def test_packaging_functions_in_build_script():
    """build.py содержит package_zip с non-destructive semantics."""
    src = (ROOT / "Base" / "build.py").read_text(encoding="utf-8")
    assert "def package_zip" in src
    assert "portable.zip" in src
    # zip пересоздаёт только собственный artifact
    assert "rmtree" not in src


@pytest.mark.skipif(
    not (ROOT / "Base" / "dist").exists()
    or not list((ROOT / "Base" / "dist").glob("*-portable.zip")),
    reason="portable zip ещё не собран",
)
def test_portable_zip_contents_complete():
    """Portable ZIP содержит полный runnable onedir layout."""
    zips = sorted((ROOT / "Base" / "dist").glob("*-portable.zip"))
    zf = zipfile.ZipFile(zips[-1])
    names = set(zf.namelist())
    required = {
        "LiveLibCompare/LiveLibCompare.exe",
        "LiveLibCompare/_internal/templates/index.html",
        "LiveLibCompare/_internal/static/js/app.js",
        "LiveLibCompare/_internal/static/js/bindings.js",
        "LiveLibCompare/_internal/static/css/app.css",
        "LiveLibCompare/_internal/build_info.json",
    }
    missing = required - names
    assert not missing, f"zip не содержит: {sorted(missing)}"
    assert any(n.startswith("LiveLibCompare/_internal/playwright/") for n in names)
    assert any(n.startswith("LiveLibCompare/_internal/pymorphy3/") for n in names)
    # ничего не упаковано вне корневой папки дистрибутива
    assert all(n.startswith("LiveLibCompare/") for n in names)
