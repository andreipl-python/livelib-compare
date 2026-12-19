# -*- coding: utf-8 -*-
"""Settings/saved/favorites/utils modules (LLC-070): structural regression."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

MODULE_FUNCS = {
    "settings.js": [
        "openSettings", "downloadLogs", "closeSettings", "saveSettings",
        "toggleTheme", "updateThemeIcon",
    ],
    "saved.js": [
        "goToSaved", "loadSavedList", "loadSaved", "deleteSaved", "refreshSaved",
        "refreshResults", "autoGenerateName", "openSaveDialog", "confirmSave",
        "renameSaved", "submitRename", "addToHistory", "getHistory",
        "renderHistory", "useHistory",
    ],
    "favorites.js": [
        "getFavorites", "saveFavorites", "isFavorite", "toggleFavorite",
        "removeFavorite", "showFavsScreen", "populateFavFilters",
        "applyFavFilters", "renderFavCards",
    ],
    "utils.js": ["escHtml", "stripAuthor"],
}


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_functions_moved_exactly_once():
    app = read("app.js")
    for module, functions in MODULE_FUNCS.items():
        src = read(module)
        for fn in functions:
            assert re.search(rf"^function {fn}\(", src, re.M), f"{fn} не в {module}"
            assert not re.search(rf"^function {fn}\(", app, re.M), f"{fn} дублируется"


def test_utils_loaded_first():
    """escHtml используется всеми modules — utils.js первый в load order."""
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    positions = [
        html.index("utils.js"),
        html.index("api-client.js"),
        html.index("task-stream.js"),
        html.index("compare.js"),
        html.index("viz.js"),
        html.index("settings.js"),
        html.index("saved.js"),
        html.index("favorites.js"),
        html.index("js/app.js"),
    ]
    assert positions == sorted(positions)


def test_localstorage_keys_preserved():
    """DoD: llc-favs/llc-history/llc-theme форматы не изменены."""
    settings = read("settings.js")
    saved = read("saved.js")
    favorites = read("favorites.js")
    assert "llc-theme" in settings
    assert "llc-history" in saved
    assert "llc-favs" in favorites


def test_settings_password_contract_synced():
    """Settings UI использует masked password contract (LLC-060)."""
    settings = read("settings.js")
    assert "livelib_password_masked" in settings
    # raw password ключ из GET response не отображается в input
    assert ".livelib_password||" not in settings


def test_saved_uses_typed_api_client():
    saved = read("saved.js")
    assert "fetch(" not in saved
    for method in ("listSaved", "listViz", "loadSaved", "deleteSaved",
                   "parseBooks", "parseEditions", "saveComparison", "renameSaved"):
        assert f"LLC.api.{method}" in saved, method


def test_no_orphan_json_chains():
    """После миграции на client нет двойного parsing (.then(r=>r.json()) после LLC.api)."""
    for module in ("saved.js", "compare.js", "viz.js", "settings.js"):
        src = read(module)
        lines = src.split("\n")
        for i, line in enumerate(lines):
            if "LLC.api." in line or (i > 0 and "LLC.api." in lines[i - 1]):
                assert "r=>r.json()" not in line, f"{module}:{i + 1} double parsing"


def test_all_modules_syntax_valid():
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    for js_file in sorted(JS_DIR.glob("*.js")):
        result = subprocess.run(
            [node, "--check", str(js_file)], capture_output=True, timeout=15
        )
        assert result.returncode == 0, f"{js_file.name}: {result.stderr!r}"
