"""Offline tests ContentEditorPage read operations на реальных fixtures (LLC-043)."""

import re
from pathlib import Path

import pytest

from livelib_compare.domain.content import ContentRowType
from livelib_compare.infrastructure.content_editor_page import (
    ContentEditorPageReader,
    parse_meta_cell,
    parse_row_ids_html,
    parse_rows_html,
)

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
DUMP_PATH = ROOT / "tests" / "fixtures" / "dumps" / "content_edit_page_dump.html"


@pytest.fixture(scope="module")
def real_dump_html():
    return DUMP_PATH.read_text(encoding="utf-8", errors="replace")


# ── pure parsing на реальном dump ──


def test_parse_real_dump_row_count(real_dump_html):
    rows = parse_rows_html(real_dump_html)
    assert len(rows) == 9  # подтверждено в LLC-031 dump analysis


def test_parse_real_dump_positions_are_dom_order(real_dump_html):
    rows = parse_rows_html(real_dump_html)
    assert [r.position for r in rows] == list(range(9))


def test_separators_distinguished_per_confirmed_model(real_dump_html):
    rows = parse_rows_html(real_dump_html)
    separators = [r for r in rows if r.row_type is ContentRowType.SECTION]
    works = [r for r in rows if r.row_type is ContentRowType.LINKED_WORK]
    assert len(separators) == 2
    assert len(works) == 7
    # реальные separator titles из dump: «Стихотворения», «Поэмы»
    sep_titles = {r.title for r in separators}
    assert sep_titles == {"Стихотворения", "Поэмы"}
    for sep in separators:
        assert sep.work_id == ""
        assert sep.is_section is True


def test_linked_works_have_work_ids_and_titles(real_dump_html):
    rows = parse_rows_html(real_dump_html)
    works = [r for r in rows if r.row_type is ContentRowType.LINKED_WORK]
    for work in works:
        assert work.work_id.isdigit(), work
        assert work.title.strip(), work
    # известный факт из dump analysis: первая work — «Тройка» Некрасова
    assert works[0].title == "Тройка"
    assert works[0].work_id == "1001952024"


def test_content_ids_extracted(real_dump_html):
    ids = parse_row_ids_html(real_dump_html)
    assert ids[0] == "3640045"
    assert all(cid.isdigit() for cid in ids)


def test_pages_empty_when_no_pages_pattern(real_dump_html):
    """В dump нет rows с pages — pages должны быть пустыми, а не угаданными
    из type label («стихотворение»/«поэма»)."""
    rows = parse_rows_html(real_dump_html)
    for row in rows:
        assert row.pages == "", row


# ── meta cell parsing: консервативные pages ──


@pytest.mark.parametrize(
    "text,expected_label,expected_pages",
    [
        ("", "", ""),
        ("рассказ", "рассказ", ""),
        ("стихотворение", "стихотворение", ""),
        ("5-31", "", "5-31"),
        ("с. 120-150", "", "120-150"),
        ("120–150", "", "120–150"),
        ("рассказ, 5-31", "рассказ", "5-31"),
        ("стихотворение, с. 5-31", "стихотворение", "5-31"),
    ],
)
def test_parse_meta_cell_recognized_formats(text, expected_label, expected_pages):
    label, pages, _certain = parse_meta_cell(text)
    assert label == expected_label
    assert pages == expected_pages


def test_parse_meta_cell_unknown_format_not_guessed():
    """Неизвестный формат не разбирается как pages — unknown явен."""
    label, pages, certain = parse_meta_cell("неизвестный формат 12345")
    assert pages == ""
    assert label == "неизвестный формат 12345"


def test_parse_meta_cell_combined_format_marked_uncertain():
    """Комбинированный «тип, pages» правдоподобен, но не подтверждён живыми
    данными — certain=False сигнализирует неопределённость."""
    _label, pages, certain = parse_meta_cell("рассказ, 5-31")
    assert pages == "5-31"
    assert certain is False


def test_parse_empty_or_invalid_html():
    assert parse_rows_html("") == []
    assert parse_rows_html("<html>no table</html>") == []
    assert parse_rows_html(None) == []


# ── browser reader поверх fake page ──


class FakePage:
    def __init__(self, table_html):
        self._table_html = table_html

    def evaluate(self, script):
        if "#content-table" in script and "outerHTML" in script:
            return self._table_html
        return {
            "add_visible": True,
            "popup_open": False,
            "table_visible": True,
        }


def test_reader_returns_typed_rows(real_dump_html):
    reader = ContentEditorPageReader(FakePage(real_dump_html))
    rows = reader.read_rows()
    assert len(rows) == 9
    assert rows[0].content_id == "3640045"


def test_reader_legacy_dicts_compatible(real_dump_html):
    reader = ContentEditorPageReader(FakePage(real_dump_html))
    dicts = reader.read_rows_legacy_dicts()
    first = dicts[0]
    # legacy keys совместимы с текущим read_existing_rows contract
    for key in ("content_id", "work_id", "title", "is_section", "position"):
        assert key in first


def test_reader_current_cids(real_dump_html):
    reader = ContentEditorPageReader(FakePage(real_dump_html))
    assert reader.read_current_cids()[0] == "3640045"


def test_reader_popup_state_readonly():
    reader = ContentEditorPageReader(FakePage(""))
    state = reader.popup_state()
    assert set(state) == {"add_visible", "popup_open", "table_visible"}


def test_contents_url_numeric_canonical():
    url = ContentEditorPageReader.contents_url(
        "https://www.livelib.ru/book/1008005947-some-slug"
    )
    assert url == "https://www.livelib.ru/book/1008005947/contents"
    with pytest.raises(ValueError):
        ContentEditorPageReader.contents_url("https://www.livelib.ru/author/123-x")


def test_reader_has_no_mutation_methods():
    """Read operations only: никаких save/delete/click primitives."""
    for name in dir(ContentEditorPageReader):
        assert not re.match(r"(save|delete|click|fill|submit)", name), name
