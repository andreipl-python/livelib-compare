# -*- coding: utf-8 -*-
"""Build script и version management (LLC-077): consistency и pre-checks без сборки."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "Base" / "build.py"


def test_version_single_source_of_truth():
    """APP_VERSION живёт только в config.py; template берёт version из backend."""
    import re

    version_hits = []
    # app_old.py — legacy monolith artifact с собственной версией 2.2.0;
    # его архивация/удаление — объём LLC-086, скан исключает осознанно
    legacy_artifacts = {"app_old.py"}
    for f in (ROOT / "Base").rglob("*.py"):
        if "build" in f.parts or "dist" in f.parts or f.name in legacy_artifacts:
            continue
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r'^APP_VERSION\s*=\s*"(\d+\.\d+\.\d+)"', src, re.M):
            version_hits.append((f.name, m.group(1)))
    assert len(version_hits) == 1, f"рассинхронизация версий: {version_hits}"
    assert version_hits[0][0] == "config.py"
    # spec не содержит версии в имени exe
    spec = (ROOT / "Base" / "LiveLibCompare.spec").read_text(encoding="utf-8")
    assert not re.search(r"name='LiveLibCompare_v\d", spec), "версия захардкожена в spec"
    # template рендерит переданную версию, не дублирует
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "{{ version }}" in template
    assert not re.search(r"v\d+\.\d+\.\d+", template), "версия захардкожена в template"


def test_build_script_check_only_passes():
    """build.py --check-only --skip-tests: pre-build проверки зелёные без сборки."""
    py = ROOT / "venv312" / "Scripts" / "python.exe"
    exe = str(py) if py.exists() else sys.executable
    # child-процесс на Windows пишет кириллицу в cp1251 — принудительный
    # utf-8 через env, иначе decode падает в reader thread и stdout=None
    import os

    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    result = subprocess.run(
        [exe, str(BUILD), "--check-only", "--skip-tests"],
        capture_output=True, text=True, timeout=120, env=env,
    )
    assert result.returncode == 0, result.stdout[-1500:] + result.stderr[-1500:]
    assert "check-only" in result.stdout


def test_version_format_valid():
    """APP_VERSION соответствует semver X.Y.Z."""
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        from build import get_app_version, validate_version
    finally:
        sys.path.pop(0)
    validate_version(get_app_version())  # не бросает


def test_build_script_exists_and_has_stages():
    """build.py содержит pre/post проверки и не удаляет старые artifacts."""
    src = BUILD.read_text(encoding="utf-8")
    assert "pre_build_checks" in src
    assert "post_build_checks" in src
    assert "build_info.json" in src
    # явный запрет destructive cleanup — build script не удаляет dist целиком
    assert "rmtree" not in src


def test_compute_version_bump_semver_parts():
    """patch/minor/major инкремент по semver."""
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        from build import compute_version_bump
    finally:
        sys.path.pop(0)

    assert compute_version_bump("3.2.5", "patch") == "3.2.6"
    assert compute_version_bump("3.2.5", "minor") == "3.3.0"
    assert compute_version_bump("3.2.5", "major") == "4.0.0"
    assert compute_version_bump("3.2.9", "patch") == "3.2.10"


def test_bump_version_updates_config_and_installer(tmp_path):
    """bump_version синхронно обновляет config.py и installer.iss (контракт
    test_distribution: версии обязаны совпадать)."""
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        from build import bump_version
    finally:
        sys.path.pop(0)

    config = tmp_path / "config.py"
    config.write_text('APP_VERSION = "3.2.5"\n', encoding="utf-8")
    iss = tmp_path / "installer.iss"
    iss.write_text('#define AppVersion "3.2.5"\n', encoding="utf-8")

    new_version = bump_version("patch", config_path=config, iss_path=iss)

    assert new_version == "3.2.6"
    assert 'APP_VERSION = "3.2.6"' in config.read_text(encoding="utf-8")
    assert '#define AppVersion "3.2.6"' in iss.read_text(encoding="utf-8")
    # LF endings сохранены
    assert b"\r\n" not in config.read_bytes()

