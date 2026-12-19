"""Offline tests ContentEditorPopup operations (LLC-044)."""

from pathlib import Path

import pytest

from livelib_compare.infrastructure.content_editor_popup import (
    ContentEditorPopup,
    PopupStateError,
)

pytestmark = pytest.mark.offline


class FakeLocator:
    def __init__(self, count):
        self._count = count
        self.first = self

    def count(self):
        return self._count

    def click(self):
        pass


class FakePage:
    """Scripted page для popup operations."""

    def __init__(self, popup_html="", options=None):
        self.popup_html = popup_html
        self.options = options or []
        self.clicked = []
        self.filled = {}
        self.evaluated_mutation = []

    def evaluate(self, script, *args):
        if "innerHTML.trim()" in script and "#content0" in script and "return Boolean" in script:
            return bool(self.popup_html.strip())
        if "select-option" in script:
            return self.options
        if "уже есть" in script or "дубликат" in script:
            return "уже есть" in self.popup_html
        if "save_content" in script or "content/delete" in script:
            self.evaluated_mutation.append(script)
            return None
        return None

    def click(self, selector):
        self.clicked.append(selector)

    def fill(self, selector, value):
        self.filled[selector] = value

    def wait_for_selector(self, selector, state=None, timeout=None):
        pass

    def wait_for_function(self, script, timeout=None):
        pass

    def locator(self, selector):
        values = {str(o["value"]) for o in self.options}
        for value in values:
            if f"data-value='{value}'" in selector:
                return FakeLocator(1)
        return FakeLocator(0)


OPTIONS = [
    {"value": "0", "label": "Не произведение"},
    {"value": "1010805545", "label": "Шквал — Борис Житков"},
    {"value": "1000934780", "label": "Николай Исаич Пушкин — Борис Житков"},
]


def test_collect_options_returns_typed_models_in_dom_order():
    popup = ContentEditorPopup(FakePage(popup_html="x", options=OPTIONS))
    options = popup.collect_options()
    assert [o.value for o in options] == ["0", "1010805545", "1000934780"]
    assert options[0].is_work is False
    assert options[1].is_work is True
    assert options[1].label.startswith("Шквал")


def test_is_open_reflects_popup_content():
    assert ContentEditorPopup(FakePage(popup_html="form")).is_open() is True
    assert ContentEditorPopup(FakePage(popup_html="")).is_open() is False
    assert ContentEditorPopup(FakePage(popup_html="   ")).is_open() is False


def test_open_state_check_raises_when_popup_missing():
    page = FakePage(popup_html="")  # never открывается
    popup = ContentEditorPopup(page)
    with pytest.raises(PopupStateError):
        popup.open()
    assert "#content-add" in page.clicked


def test_select_option_missing_raises_explicit_error():
    popup = ContentEditorPopup(FakePage(popup_html="x", options=OPTIONS))
    with pytest.raises(PopupStateError) as exc:
        popup.select_option("999")
    assert "999" in str(exc.value)


def test_select_option_existing_does_not_save():
    page = FakePage(popup_html="x", options=OPTIONS)
    popup = ContentEditorPopup(page)
    popup.select_option("1010805545")
    # выбор option не выполняет mutation evaluate
    assert page.evaluated_mutation == []


def test_duplicate_warning_detection():
    popup = ContentEditorPopup(FakePage(popup_html="такая запись уже есть в содержании"))
    assert popup.has_duplicate_warning() is True
    popup2 = ContentEditorPopup(FakePage(popup_html="обычная форма"))
    assert popup2.has_duplicate_warning() is False


def test_type_search_query_fills_search_input():
    page = FakePage(popup_html="x")
    popup = ContentEditorPopup(page)
    popup.type_search_query("Шквал")
    assert page.filled == {"#search-work": "Шквал"}


def test_mutation_primitives_isolated_and_explicitly_named():
    """DoD: save/delete primitives существуют, но изолированы префиксом
    mutate_ и никогда не вызываются из read operations."""
    read_methods = [
        "open", "close", "is_open", "type_search_query", "submit_search",
        "collect_options", "select_option", "has_duplicate_warning",
    ]
    src = (
        Path(__file__).resolve().parents[2]
        / "Base" / "livelib_compare" / "infrastructure" / "content_editor_popup.py"
    )
    source = src.read_text(encoding="utf-8")
    # read methods не содержат вызовов mutation primitives
    import ast

    tree = ast.parse(source)
    methods = {
        node.name: ast.get_source_segment(source, node) or ""
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef)
    }
    for name in read_methods:
        assert "mutate_save(" not in methods.get(name, ""), name
        assert "mutate_delete_row(" not in methods.get(name, ""), name
    # mutation primitives существуют и явно named
    assert "def mutate_save" in source
    assert "def mutate_delete_row" in source
    assert "def mutate_fill_pages" in source


def test_mutation_primitives_reachable_only_explicitly():
    page = FakePage(popup_html="x", options=OPTIONS)
    popup = ContentEditorPopup(page)
    # полный read-only flow не вызывает mutation evaluate
    popup.type_search_query("Шквал")
    popup.collect_options()
    popup.select_option("1010805545")
    popup.has_duplicate_warning()
    assert page.evaluated_mutation == []
    # explicit mutation вызов фиксируется отдельно
    popup.mutate_save("0")
    assert len(page.evaluated_mutation) == 1
