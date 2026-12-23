"""Резолв книги при импорте с fantlab: автоматически — только по ISBN.

Инцидент 23.12.2026: сборник Бядули 1997 года (ISBN 5-7880-0686-4, на
LiveLib отсутствует) молча сопоставился по названию с изданием 2006 года
(ISBN 985-02-0874-0). Совпадение по названию+автору не различает издания
одного произведения, поэтому без ISBN-хита — только экран выбора.
"""

import pytest

from livelib_compare.infrastructure import book_search_http, import_store
from livelib_compare.interfaces.api import import_routes

pytestmark = pytest.mark.offline

TITLE_HIT = {
    "url": "https://www.livelib.ru/book/1000943512-syarebranaya-tabakerka-zmitrok-byadulya",
    "author": "Змітрок Бядуля",
    "title": "Сярэбраная табакерка",
}
ISBN_HIT = {
    "url": "https://www.livelib.ru/book/1000000001-isbn-hit",
    "author": "Змітрок Бядуля",
    "title": "Сярэбраная табакерка",
}


@pytest.fixture
def env(monkeypatch):
    state = {"saved": None, "launched": [], "isbn_index": {}}

    def fake_find(query, session=None, max_results=10):
        if query in state["isbn_index"]:
            return [state["isbn_index"][query]]
        if query[:1].isdigit():
            return []
        return [TITLE_HIT]

    class _Tasks:
        def launch_search(self, url, items):
            state["launched"].append(url)
            return "task-1"

    class _Container:
        content_tasks = _Tasks()

    monkeypatch.setattr(book_search_http, "find_books", fake_find)
    monkeypatch.setattr(import_store, "save_pending", lambda p: state.__setitem__("saved", p))
    monkeypatch.setattr(import_routes, "get_container", lambda: _Container())
    return state


def _payload(isbn):
    return {
        "source": "fantlab",
        "book_title": "Сярэбраная табакерка",
        "book_authors": ["Змітрок Бядуля"],
        "isbn": isbn,
        "items": [{"kind": "work", "author": "Змітрок Бядуля", "title": "Салавей", "line": "x"}],
    }


def _run(payload):
    import_routes._resolve_impl(payload, payload["items"])


def test_isbn_not_found_never_auto_matches_by_title(env):
    _run(_payload("5-7880-0686-4"))
    assert env["launched"] == []
    saved = env["saved"]
    assert saved["status"] == "book_not_found"
    assert saved["not_found_reason"] == "isbn_not_found"
    assert saved["candidates"][0]["url"] == TITLE_HIT["url"]


def test_strict_isbn_hit_launches_search(env):
    env["isbn_index"]["5788006864"] = ISBN_HIT
    _run(_payload("5-7880-0686-4"))
    assert env["launched"] == [ISBN_HIT["url"]]
    assert env["saved"]["status"] == "searching"
    assert env["saved"]["match_method"] == "isbn"


def test_no_isbn_shows_choice_screen(env):
    _run(_payload(""))
    assert env["launched"] == []
    assert env["saved"]["not_found_reason"] == "no_isbn"
    assert env["saved"]["candidates"]


def test_invalid_isbn_shows_choice_screen(env):
    _run(_payload("5-7880-0686-5"))
    assert env["launched"] == []
    assert env["saved"]["not_found_reason"] == "isbn_invalid"
    assert env["saved"]["isbn_rejected"] == "5-7880-0686-5"
