# -*- coding: utf-8 -*-
"""Visualization feature module (LLC-069): structural regression + focused tests."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

VIZ_FUNCTIONS = [
    "startAuthorParsing", "loadVizResults", "populateVizFilters", "applyVizFilters",
    "renderVizCards", "setVizView", "vizDeleteCard", "vizUndo", "showUndoBar",
    "hideUndoBar", "initVizDragDrop", "updateVizSaveButton", "openVizSaveDialog",
    "vizConfirmSave", "loadVizSaved", "deleteVizSaved",
]

VIZ_STATE = [
    "vizBooks", "vizFiltered", "vizAuthorName", "vizSourceUrl", "vizSaveId",
    "vizViewMode", "vizUndoStack", "vizUndoTimer", "_vizDrag",
]


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_viz_functions_moved_exactly_once():
    viz = read("viz.js")
    app = read("app.js")
    for fn in VIZ_FUNCTIONS:
        assert re.search(rf"^function {fn}\(", viz, re.M), f"{fn} не в viz.js"
        assert not re.search(rf"^function {fn}\(", app, re.M), f"{fn} дублируется"


def test_viz_state_owned_by_module():
    """DoD: viz state больше не разрозненные переменные app.js — в viz.js."""
    viz = read("viz.js")
    app = read("app.js")
    for var in VIZ_STATE:
        assert re.search(rf"^let {var}=", viz, re.M), f"{var} не в viz.js"
        assert not re.search(rf"^let {var}=", app, re.M), f"{var} дублируется"


def test_viz_uses_typed_api_client():
    """Все backend вызовы viz feature — через LLC.api, прямых fetch нет."""
    viz = read("viz.js")
    assert "fetch(" not in viz
    for method in ("parseAuthor", "saveViz", "loadViz", "deleteViz"):
        assert f"LLC.api.{method}" in viz


def test_viz_undo_node_tests():
    """Focused tests delete/undo roundtrip — риск drag indexes/undo."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "test_viz_undo.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout


def test_viz_module_in_load_order():
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    positions = [
        html.index("api-client.js"),
        html.index("task-stream.js"),
        html.index("compare.js"),
        html.index("viz.js"),
        html.index("js/app.js"),
    ]
    assert positions == sorted(positions)


def test_saved_viz_format_untouched():
    """DoD: save payload формат прежний — старые визуализации открываются."""
    viz = read("viz.js")
    # ключи payload сохранения не изменились
    assert "author_name:vizAuthorName" in viz
    assert "source_url:vizSourceUrl" in viz
    assert "books:vizBooks" in viz
    # load читает те же ключи
    assert "data.books" in viz
    assert "data.author_name" in viz
