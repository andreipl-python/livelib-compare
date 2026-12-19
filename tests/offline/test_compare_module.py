# -*- coding: utf-8 -*-
"""Compare feature module extraction (LLC-068): structural regression."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

COMPARE_FUNCTIONS = [
    "addUrlRow", "removeUrlRow", "renumberUrls", "startParsing", "startBooksParsing",
    "loadResults", "buildHistoryLabel", "updateSaveButton", "populateFilters",
    "applyFilters", "renderFlat", "renderResults", "groupHTML", "ew", "toggleSelect",
    "cardClick", "flatCardClick", "updateFab", "resetSelection", "showDetail",
    "freqClass", "openCompare", "renderCompare", "goBack",
    "initDragDrop", "onColDragMove", "onColDragEnd",
]


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_compare_functions_moved_exactly_once():
    compare = read("compare.js")
    app = read("app.js")
    for fn in COMPARE_FUNCTIONS:
        in_compare = re.search(rf"^function {fn}\(", compare, re.M)
        in_app = re.search(rf"^function {fn}\(", app, re.M)
        assert in_compare, f"{fn} не найдена в compare.js"
        assert not in_app, f"{fn} дублируется в app.js"


def test_all_js_files_syntax_valid():
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    for js_file in sorted(JS_DIR.glob("*.js")):
        result = subprocess.run(
            [node, "--check", str(js_file)], capture_output=True, timeout=15
        )
        assert result.returncode == 0, f"{js_file.name}: {result.stderr!r}"


def test_registered_actions_resolve_to_defined_functions():
    """LLC-075: функции, вызываемые из registered actions, определены глобально."""
    js = "".join(
        (JS_DIR / f.name).read_text(encoding="utf-8") for f in sorted(JS_DIR.glob("*.js"))
    )
    defined = set(re.findall(r"^(?:async )?function (\w+)\(", js, re.M))
    # arrow-tела регистраций: вызовы вида =>fnName( или {fnName(
    called = set(re.findall(r"=>\s*(\w+)\(", js))
    called |= set(re.findall(r"[{;]\s*(\w+)\(", js))
    keywords = {"if", "else", "return", "for", "while", "switch", "function",
                "parseInt", "parseFloat", "String", "Number", "Object", "Promise",
                "setTimeout", "clearTimeout", "fetch", "encodeURIComponent", "escHtml"}
    missing = sorted(
        h for h in called
        if h not in defined and h not in keywords
        and not h[0].isupper()  # конструкторы/классы
    )
    # фильтруем методы и locally-defined — только проверка известных UI handlers
    ui_handlers = {"goBack", "showScreen", "openSettings", "toggleTheme", "closeSettings",
                   "downloadLogs", "downloadDiagnostics", "saveSettings", "switchMode",
                   "showFavsScreen", "startParsing", "addUrlRow", "removeUrlRow",
                   "startBooksParsing", "startAuthorParsing", "selectContentWidget",
                   "normalizeContent", "loadActiveContent", "startCopyContent",
                   "contentBackToInput", "insertContentItem", "startContentSearch",
                   "confirmContentFill", "premodBackToPreview", "premodResearchChanged",
                   "confirmPremodFill", "editContentBack", "editResearchChanged",
                   "editInsertNewRow", "editMarkAllDelete", "confirmEditContent",
                   "stopParsing", "minimizeTerminal", "openSaveDialog", "refreshResults",
                   "goToSaved", "openVizSaveDialog", "vizUndo", "openCompare",
                   "resetSelection", "setVizView", "confirmSave", "renderCompare",
                   "applyFilters", "applyVizFilters", "applyFavFilters",
                   "flatCardClick", "cardClick", "toggleSelect", "setCopyUrl",
                   "editContentItem", "editTranslator", "removeContentItem",
                   "editEditTitle", "editEditTranslator", "editToggleDelete",
                   "editResearchRow", "editInsertRow", "premodEditSearch",
                   "premodEditTranslator", "premodInsertRow", "premodRemoveRow",
                   "premodResearchRow", "loadSaved", "loadVizSaved", "renameSaved",
                   "refreshSaved", "deleteSaved", "deleteVizSaved", "toggleFavorite",
                   "vizDeleteCard", "goToContentWithUrl", "removeFavorite",
                   "disableInputs", "showToast"}
    missing_ui = [h for h in missing if h in ui_handlers]
    assert not missing_ui, f"UI handlers не определены: {missing_ui}"
    # покрытие полноты: все key handlers из registry присутствуют в defined
    for h in ui_handlers:
        assert h in defined, f"{h} не определён ни в одном модуле"


def test_compare_module_load_order():
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    positions = [
        html.index("api-client.js"),
        html.index("task-stream.js"),
        html.index("compare.js"),
        html.index("js/app.js"),
    ]
    assert positions == sorted(positions), "load order нарушен"


def test_shared_state_still_declared():
    """Глобальное состояние compare feature объявлено в app.js (transitional)."""
    app = read("app.js")
    for var in ("allEditions", "selectedSet", "currentMode"):
        assert re.search(rf"^let {var}", app, re.M), f"{var} не объявлен"


def test_compare_feature_smoke_rendered_html():
    """UI smoke: index отдаётся, compare-related DOM ids присутствуют."""
    from livelib_compare.factory import create_app

    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()
    html = client.get("/").get_data(as_text=True)
    for dom_id in ("urls-list", "btn-start", "btn-start-books", "compare-overlay"):
        assert f'id="{dom_id}"' in html, f"#{dom_id} отсутствует в index"
    assert "compare.js" in html
