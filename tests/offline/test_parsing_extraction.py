"""Structural tests разделения extraction/browser navigation (LLC-045)."""

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
EXTRACTION = ROOT / "Base" / "livelib_compare" / "infrastructure" / "parsing_extraction.py"
PARSERS = ROOT / "Base" / "parsers.py"


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    return imported


def test_extraction_module_has_no_playwright_or_browser_dependencies():
    """DoD: extraction не вызывает Playwright."""
    imported = _imports(EXTRACTION)
    forbidden = {"playwright", "browser", "browser_runtime", "tasks", "flask"}
    assert not (imported & forbidden), imported & forbidden


def test_extraction_module_has_no_browser_object_usage():
    """Extraction functions не принимают sess/page/tab — только HTML/payload."""
    tree = ast.parse(EXTRACTION.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            args = {a.arg for a in node.args.args}
            assert not (args & {"sess", "page", "tab", "pw_page"}), node.name


def test_parsers_reexports_extraction_names():
    """Legacy consumers/test seams сохранены: parsers предоставляет те же имена."""
    import parsers

    from livelib_compare.infrastructure import parsing_extraction

    for name in (
        "_parse_edition_html",
        "classify_editions",
        "parse_author_page_books",
        "merge_parsed_books",
        "_modern_content_items",
    ):
        assert getattr(parsers, name) is getattr(parsing_extraction, name), name


def test_extraction_result_keys_preserved():
    """DoD: result keys не изменились — проверяется против fixture HTML."""
    # реальный локальный dump книги как fixture
    dump = ROOT / "tests" / "fixtures" / "dumps" / "page_book.html"
    assert dump.is_file()
    from livelib_compare.infrastructure.parsing_extraction import _parse_edition_html

    result = _parse_edition_html(
        dump.read_text(encoding="utf-8", errors="replace"),
        "https://www.livelib.ru/book/1",
    )
    # ключи edition result — contract consumers (несколько обязательных)
    for key in ("title", "url"):
        assert key in result, key
