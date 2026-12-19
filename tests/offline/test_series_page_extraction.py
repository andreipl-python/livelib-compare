"""Offline tests извлечения данных страницы издательской серии `/pubseries/<id>`:
метаданные (H1, владелец), карточки книг, пагинация /~N."""

import json
from pathlib import Path

import pytest

from livelib_compare.infrastructure.parsing_extraction import (
    extract_series_cards,
    extract_series_max_page,
    extract_series_page_meta,
)

pytestmark = pytest.mark.offline

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "parser" / "series_page.html"


@pytest.fixture(scope="module")
def html():
    return FIXTURE.read_text(encoding="utf-8")


def test_series_page_meta_extracts_title_count_owner(html):
    meta = extract_series_page_meta(html)
    assert meta["title"] == "Тестовая серия (Пример)"
    assert meta["declared_count"] == 42
    assert meta["owner"] == "test_archivist"


def test_series_page_meta_empty_html():
    meta = extract_series_page_meta("")
    assert meta == {"title": "", "declared_count": None, "owner": ""}
    assert extract_series_page_meta("<html><body>no data</body></html>")["declared_count"] is None


def test_series_cards_full_fields(html):
    cards = extract_series_cards(html)
    assert len(cards) == 3
    first = cards[0]
    assert first["number"] == 1
    assert first["title"] == "Первая книга"
    assert first["author"] == "Тест Тестов"
    assert first["author_href"] == "/author/1111-test-testov"
    assert first["edition_id"] == "1000000001"
    assert first["isbn"] == "978-000-00-0001-1"
    assert first["year"] == "2001"
    assert first["publisher"] == "Пример"
    assert first["series_text"] == "Тестовая серия"
    assert first["language"] == "Русский"
    assert first["row_id"] == "111"


def test_series_cards_missing_optional_fields(html):
    cards = extract_series_cards(html)
    second = cards[1]
    # нет ISBN и текстового имени серии — поля пустые, но карточка извлекается
    assert second["isbn"] == ""
    assert second["series_text"] == ""
    assert second["year"] == "2002"
    third = cards[2]
    # пустой brow-topno — номер None
    assert third["number"] is None
    assert third["publisher"] == "Другой"


def test_series_cards_empty_html():
    assert extract_series_cards("") == []
    assert extract_series_cards("<html><body>no rows</body></html>") == []


def test_series_max_page(html):
    assert extract_series_max_page(html) == 7
    assert extract_series_max_page("") == 1
    assert extract_series_max_page("<html><body>нет пагинации</body></html>") == 1


def test_series_page_fixture_registered_in_manifest():
    manifest = json.loads(
        (FIXTURE.parent / "manifest.json").read_text(encoding="utf-8")
    )
    assert "series_page.html" in manifest["fixtures"]
