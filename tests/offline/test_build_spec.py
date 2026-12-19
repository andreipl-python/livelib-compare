# -*- coding: utf-8 -*-
"""Build spec portability (LLC-076): onedir structure, no machine-specific paths."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
SPEC = ROOT / "Base" / "LiveLibCompare.spec"


def _spec():
    return SPEC.read_text(encoding="utf-8")


def test_spec_has_no_machine_specific_absolute_paths():
    """DoD: spec не содержит абсолютных путей конкретной машины."""
    src = _spec()
    # C:\Users\<name>\… в литерале — machine-specific
    assert ":\\Users\\" not in src, "absolute user path"
    assert ":/Users/" not in src
    assert "CascadeProjects" not in src


def test_spec_is_onedir_not_onefile():
    """Onedir: COLLECT присутствует, EXE без embedded binaries/datas."""
    src = _spec()
    assert "COLLECT(" in src
    assert "exclude_binaries=True" in src
    exe_block = src[src.index("exe = EXE("):src.index("coll = COLLECT(")]
    # в onefile EXE включал a.binaries/a.datas напрямую
    assert "a.binaries" not in exe_block
    assert "a.datas" not in exe_block


def test_spec_includes_required_assets():
    """Templates/static в datas; playwright/pymorphy через collect_all."""
    src = _spec()
    assert "('templates', 'templates')" in src
    assert "('static', 'static')" in src
    for pkg in ("playwright", "pymorphy3", "pymorphy3_dicts_ru"):
        assert f"collect_all('{pkg}')" in src


def test_spec_hiddenimports_cover_package():
    """Ключевые слои livelib_compare в hiddenimports."""
    src = _spec()
    for mod in ("livelib_compare.factory", "livelib_compare.application.composition",
                "livelib_compare.infrastructure.browser_adapter",
                "livelib_compare.interfaces.api.routes",
                "livelib_compare.infrastructure.json_store",
                "livelib_compare.infrastructure.secret_storage"):
        assert mod in src, mod


def test_spec_no_redundant_py_datas():
    """.py модули не копируются как datas — они замораживаются в PYZ."""
    src = _spec()
    assert not re.search(r"\('[a-z_]+\.py',\s*'\.'\)", src), "лишние .py datas"


def test_spec_no_hardcoded_node_exe():
    """playwright driver node.exe приходит из collect_all, не хардкодом."""
    src = _spec()
    assert "node.exe" not in src
