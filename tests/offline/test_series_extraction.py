"""Offline tests извлечения серий: detailed-запрос dehydrated state и
догрузка серий в авторском режиме (mocked tabs, без браузера)."""

import json
import threading
from queue import Queue

import pytest

import parsers
from livelib_compare.infrastructure.parsing_extraction import (
    _parse_edition_html,
    extract_series_from_book_html,
)

pytestmark = pytest.mark.offline


def _flight_html(queries):
    """Синтетический Next.js flight HTML с заданными dehydrated queries."""
    payload = '"queries":' + json.dumps(queries, ensure_ascii=False)
    inner = json.dumps([1, payload], ensure_ascii=False)
    return f"<html><head></head><body><script>self.__next_f.push({inner})</script></body></html>"


def _detailed_query(series_value, art_id=123):
    return {
        "queryHash": "detailed-hash",
        "queryKey": ["artEditions", "detailed", art_id],
        "state": {
            "data": {
                "status": 200,
                "payload": {"data": {"series": series_value}},
            }
        },
    }


def test_extract_series_dict_shape_from_detailed_query():
    """Реальная форма современного LiveLib: series — объект {title, url}."""
    html = _flight_html([
        _detailed_query({"title": "Другая реальность", "url": "/pubseries/1462602-x"})
    ])
    assert extract_series_from_book_html(html) == "Другая реальность"


def test_extract_series_empty_when_no_detailed_query():
    assert extract_series_from_book_html(_flight_html([])) == ""
    assert extract_series_from_book_html("") == ""
    assert extract_series_from_book_html("<html>no scripts</html>") == ""


def test_extract_series_null_series_returns_empty():
    html = _flight_html([_detailed_query(None)])
    assert extract_series_from_book_html(html) == ""


def test_extract_series_list_shape_dedupes():
    """Запасная форма list — собираются все названия без дублей."""
    html = _flight_html([
        _detailed_query([
            {"title": "Серия А"}, {"title": "Серия А"}, {"name": "Серия Б"}, "Серия В",
        ])
    ])
    assert extract_series_from_book_html(html) == "Серия А, Серия Б, Серия В"


def test_extract_series_ignores_detailed_subqueries():
    """Подзапросы detailed/similars/reviews не должны перехватываться как detailed."""
    similar = {
        "queryHash": "similars-hash",
        "queryKey": ["artEditions", "detailed", 123, "similars", "page", 1, 20],
        "state": {
            "data": {
                "status": 200,
                "payload": {"data": {"series": {"title": "Ложная серия"}}},
            }
        },
    }
    html = _flight_html([similar])
    assert extract_series_from_book_html(html) == ""


def test_parse_edition_html_series_from_detailed_query():
    """Полный парсер издания тоже читает серию из detailed-запроса."""
    html = _flight_html([_detailed_query({"title": "Другая реальность"})])
    ed = _parse_edition_html(html, "https://www.livelib.ru/book/123")
    assert ed["series"] == "Другая реальность"


def test_extract_series_from_classic_markup():
    """Классическая разметка книги: серии в блоке bc-edition со ссылками /series/."""
    import os
    fixture = os.path.join(
        os.path.dirname(__file__), "..", "fixtures", "parser", "book_page_classic_series.html"
    )
    with open(fixture, encoding="utf-8") as f:
        html = f.read()
    # номер книги в цикле (", книга №1") в название серии не входит
    assert extract_series_from_book_html(html) == "Волшаны"


def test_extract_series_classic_pubseries():
    """Издательская серия в классической разметке — ссылка /pubseries/."""
    import os
    fixture = os.path.join(
        os.path.dirname(__file__), "..", "fixtures", "parser", "book_page_classic_pubseries.html"
    )
    with open(fixture, encoding="utf-8") as f:
        html = f.read()
    assert extract_series_from_book_html(html) == "Другая реальность"


def test_extract_series_classic_multiple_series():
    """Несколько серий в классической разметке собираются без дублей."""
    html = """
    <ul class="book-page__edition bc-edition">
      <li class="bc-edition__item">
        <span class="bc-edition__heading">Цикл:</span>
        <ul class="bc-edition__links">
          <li class="bc-edition__links-item"><a class="bc-edition__link" href="/series/1-a">Цикл А, книга №2</a></li>
        </ul>
      </li>
      <li class="bc-edition__item">
        <span class="bc-edition__heading">Серия:</span>
        <ul class="bc-edition__links">
          <li class="bc-edition__links-item"><a class="bc-edition__link" href="/series/2-b">Серия Б</a></li>
          <li class="bc-edition__links-item"><a class="bc-edition__link" href="/series/2-b">Серия Б</a></li>
        </ul>
      </li>
    </ul>
    """
    assert extract_series_from_book_html(html) == "Цикл А, Серия Б"


# ── оркестрация догрузки в авторском режиме ──


class FakeTab:
    def __init__(self, html_by_url):
        self.html_by_url = html_by_url
        self.current_url = None
        self.closed = False

    def goto(self, url, timeout=None, wait_until=None):
        self.current_url = url

    def wait_for_load_state(self, state, timeout=None):
        pass

    def wait_for_timeout(self, ms):
        pass

    def content(self):
        return self.html_by_url.get(self.current_url, "")

    def close(self):
        self.closed = True

    def is_closed(self):
        return self.closed


class FakeSession:
    def __init__(self, html_by_url, fail_on=()):
        self.html_by_url = html_by_url
        self.fail_on = set(fail_on)
        self.tabs = []

    def create_tab(self):
        tab = FakeTab(self.html_by_url)
        self.tabs.append(tab)
        return tab

    def close_tab(self, tab):
        tab.close()


def _books_with_series_fixture():
    series_html = _flight_html([
        _detailed_query({"title": "Другая реальность"}, art_id=1)
    ])
    return {
        "https://www.livelib.ru/book/1": series_html,
        "https://www.livelib.ru/book/2": _flight_html([_detailed_query(None, art_id=2)]),
        "https://www.livelib.ru/book/3": "<html>broken</html>",
    }


def test_enrich_fills_series_only_where_present():
    html_by_url = _books_with_series_fixture()
    books = [
        {"url": u, "series": ""}
        for u in html_by_url
    ]
    log_queue = Queue()
    parsers.enrich_author_books_series(
        FakeSession(html_by_url), books, log_queue, threading.Event()
    )
    assert books[0]["series"] == "Другая реальность"
    assert books[1]["series"] == ""
    assert books[2]["series"] == ""


def test_enrich_skips_books_with_existing_series():
    html_by_url = _books_with_series_fixture()
    books = [{"url": "https://www.livelib.ru/book/1", "series": "Уже есть"}]
    sess = FakeSession(html_by_url)
    parsers.enrich_author_books_series(sess, books, Queue(), threading.Event())
    # ни одной вкладки не создано — догрузка не потребовалась
    assert not sess.tabs
    assert books[0]["series"] == "Уже есть"


def test_enrich_survives_navigation_failures():
    html_by_url = _books_with_series_fixture()

    class FailingTab(FakeTab):
        def goto(self, url, timeout=None, wait_until=None):
            raise RuntimeError("navigation failed")

    class FailSession(FakeSession):
        def create_tab(self):
            tab = FailingTab(self.html_by_url)
            self.tabs.append(tab)
            return tab

    books = [{"url": "https://www.livelib.ru/book/1", "series": ""}]
    # не должно падать, серия просто остаётся пустой
    parsers.enrich_author_books_series(FailSession(html_by_url), books, Queue(), threading.Event())
    assert books[0]["series"] == ""


def test_enrich_respects_cancel_event():
    html_by_url = _books_with_series_fixture()
    cancel = threading.Event()
    cancel.set()
    books = [{"url": u, "series": ""} for u in html_by_url]
    parsers.enrich_author_books_series(FakeSession(html_by_url), books, Queue(), cancel)
    assert all(b["series"] == "" for b in books)
