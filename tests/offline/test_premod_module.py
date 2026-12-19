# -*- coding: utf-8 -*-
"""Premoderation module и polling infrastructure (LLC-072): structural regression."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

PREMOD_FUNCTIONS = [
    "startContentSearch", "loadSearchResults", "renderPremodResults",
    "initPremodDragDrop", "premodChangeOption", "premodEditSearch",
    "premodSaveSearch", "premodEditTranslator", "premodSaveTranslator",
    "premodChangeType", "premodInsertRow", "premodRemoveRow", "_doResearch",
    "premodResearchRow", "premodResearchChanged", "premodBackToPreview",
    "confirmPremodFill",
]


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_premod_functions_moved_exactly_once():
    premod = read("premod.js")
    app = read("app.js")
    for fn in PREMOD_FUNCTIONS:
        assert re.search(rf"^function {fn}\(", premod, re.M), f"{fn} не в premod.js"
        assert not re.search(rf"^function {fn}\(", app, re.M), f"{fn} дублируется"


def test_premod_state_explicit_in_module():
    """DoD: premod state explicit и принадлежит модулю."""
    premod = read("premod.js")
    app = read("app.js")
    for var in ("premodSearchResults", "premodBookUrl", "premodChangedRows", "premodSearching"):
        assert re.search(rf"^let {var}", premod, re.M), var
        assert not re.search(rf"^let {var}", app, re.M), f"{var} дублируется"


def test_premod_results_contract_llc055():
    """DoD: выбранные варианты передаются в fill как premod_results (LLC-055)."""
    premod = read("premod.js")
    assert "premod_results:premodSearchResults" in premod


def test_premod_uses_typed_api_client():
    premod = read("premod.js")
    assert "fetch(" not in premod
    for method in ("searchContent", "researchItems", "fillContent"):
        assert f"LLC.api.{method}" in premod


def test_polling_404_terminal_transient_retry():
    """Polling semantics: 404 terminal без retry, transient — retry."""
    polling = read("polling.js")
    assert "err.status===404" in polling
    # retry присутствует для transient
    assert polling.count("setTimeout(tick,2000)") >= 2
    assert "fetch(" not in polling


def test_polling_node_tests():
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "test_polling.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout


def test_premod_load_order():
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    positions = [
        html.index("content.js"),
        html.index("polling.js"),
        html.index("premod.js"),
        html.index("js/app.js"),
    ]
    assert positions == sorted(positions)
