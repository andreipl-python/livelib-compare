# -*- coding: utf-8 -*-
"""Edit existing content + Update preview UI module (LLC-073): structural regression."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

EDIT_FUNCTIONS = [
    "loadActiveContent", "loadEditContentResults", "editContentBack",
    "renderEditContent", "editChangeOption", "editEditTitle", "editSaveTitle",
    "editEditTranslator", "editSaveTranslator", "editChangeType", "editToggleDelete",
    "editMarkAllDelete", "editInsertRow", "editInsertNewRow", "_doEditResearch",
    "editResearchRow", "editResearchChanged", "initEditDragDrop",
    "confirmEditContent", "showUpdatePlanConfirmation", "executeUpdateWithPlan",
]


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_edit_functions_moved_exactly_once():
    edit = read("edit-content.js")
    app = read("app.js")
    for fn in EDIT_FUNCTIONS:
        assert re.search(rf"^function {fn}\(", edit, re.M), f"{fn} не в edit-content.js"
        assert not re.search(rf"^function {fn}\(", app, re.M), f"{fn} дублируется"


def test_edit_state_owned_by_module():
    edit = read("edit-content.js")
    app = read("app.js")
    for var in ("editItems", "editSearchResults", "editChangedRows",
                "editDeletedRows", "editBookUrl", "editSearching"):
        assert re.search(rf"^let {var}", edit, re.M), var
        assert not re.search(rf"^let {var}", app, re.M), f"{var} дублируется"


def test_update_destructive_ux_contract():
    """DoD: authoritative update только через preview confirmation."""
    edit = read("edit-content.js")
    # единственный вызов update — executeUpdateWithPlan с confirmed_plan
    assert edit.count("LLC.api.updateContent(") == 1
    assert "confirmed_plan:confirmedPlan" in edit
    # preview precedes execution
    assert "LLC.api.updateContentPreview" in edit
    assert "showUpdatePlanConfirmation" in edit


def test_grouped_plan_categories_rendered():
    """План показывается группами keep/add/change/move/delete."""
    edit = read("edit-content.js")
    # groupStyles object keys + итерация preview.groups
    for group in ("keep", "add", "change", "move", "delete"):
        assert f"{group}:" in edit or f"'{group}'" in edit, f"группа {group} не рендерится"
    assert "preview.groups" in edit


def test_stale_plan_warning_correct():
    """Warning соответствует поведению — не «все пункты удаляются»."""
    edit = read("edit-content.js")
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    ui = edit + template  # warning текст — в widget description template
    assert "будут удалены и заполнены заново" not in ui
    assert "восстановлению не подлежат" in ui


def test_edit_uses_typed_api_client():
    edit = read("edit-content.js")
    assert "fetch(" not in edit
    for method in ("loadActiveContent", "researchItems",
                   "updateContentPreview", "updateContent"):
        assert f"LLC.api.{method}" in edit


def test_edit_module_syntax_and_load_order():
    node = shutil.which("node")
    if node:
        result = subprocess.run(
            [node, "--check", str(JS_DIR / "edit-content.js")],
            capture_output=True, timeout=15,
        )
        assert result.returncode == 0, result.stderr
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    assert html.index("edit-content.js") < html.index("js/app.js")
    assert html.index("premod.js") < html.index("edit-content.js")
