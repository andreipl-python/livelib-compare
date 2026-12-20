"""Offline tests извлечения событий истории изменений серии."""

from pathlib import Path

import pytest

from livelib_compare.infrastructure.parsing_extraction import extract_series_history

pytestmark = pytest.mark.offline

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "parser" / "series_history.html"


@pytest.fixture(scope="module")
def events():
    return extract_series_history(FIXTURE.read_text(encoding="utf-8"))


def test_history_events_count(events):
    assert len(events) == 3


def test_history_edit_event_full_fields(events):
    edit = next(e for e in events if e["operation"] == "редактирование книги")
    assert edit["edition_id"] == "100001"
    assert edit["title"] == "Книга первая"
    assert edit["author"] == "Автор Первый"
    assert edit["user"] == "test_archivist"
    assert "10" in edit["date_text"] and "2026" in edit["date_text"]
    assert edit["number"] == 7


def test_history_add_event_in_second_cell(events):
    """Для «добавления» первая ячейка пуста — событие во второй (diff-подсветка)."""
    add = next(e for e in events if e["operation"] == "добавление книги")
    assert add["edition_id"] == "100002"
    assert add["title"] == "Книга вторая"
    assert add["number"] == 42


def test_history_exclude_event_without_author(events):
    exc = next(e for e in events if e["operation"] == "исключение книги")
    assert exc["edition_id"] == "100003"
    assert exc["title"] == "Книга третья"
    assert exc["user"] == "other_user"
    assert exc["number"] is None


def test_history_empty_html():
    assert extract_series_history("") == []
    assert extract_series_history("<html><body>каркас без контента</body></html>") == []
