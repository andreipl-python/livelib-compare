"""Offline checks for locked dependency metadata."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def _requirements_text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_python_version_file_matches_project_baseline():
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12.8"


def test_runtime_requirements_pin_key_versions():
    text = _requirements_text("requirements.txt")
    for requirement in (
        "Flask==3.1.2",
        "playwright==1.58.0",
        "beautifulsoup4==4.14.3",
        "pymorphy3==2.0.6",
        "pystray==0.19.5",
        "pillow==12.1.1",
    ):
        assert requirement in text


def test_legacy_or_unused_packages_are_not_target_runtime_dependencies():
    dependency_lines = [
        line.strip()
        for line in _requirements_text("requirements.txt").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    forbidden_prefixes = ("requests", "cloudscraper", "curl_cffi")
    assert not any(line.startswith(forbidden_prefixes) for line in dependency_lines)


def test_dev_requirements_include_runtime_and_locked_test_build_tools():
    text = _requirements_text("requirements-dev.txt")
    assert "-r requirements.txt" in text
    assert "pytest==8.3.4" in text
    assert "pyinstaller==6.18.0" in text
