"""Разбор выдачи /find/books: лимит не должен обрезать страницу.

Инцидент 29.12.2026 (edition199176): точное издание «Стихи» 1988 года
(book/1001158467) стояло 16-м в выдаче LiveLib из 20 карточек, а лимит
max_results=10 обрезал его — контур показал экран выбора без единственного
правильного варианта и предлагал создать дубликат.
"""

import pytest

from livelib_compare.infrastructure.book_search_http import find_books_verbose

pytestmark = pytest.mark.offline


def _html(count):
    blocks = "".join(
        '<a href="/book/10000000%02d-slug" title="Автор %d - Название %d">x</a>' % (i, i, i)
        for i in range(count)
    )
    return "<div>" + blocks + "</div>"


class _Resp:
    status_code = 200
    url = "https://www.livelib.ru/find/books/q"

    def __init__(self, text):
        self.text = text


class _Session:
    def __init__(self, text):
        self._text = text

    def get(self, url, timeout=None, headers=None):
        return _Resp(self._text)


def test_full_page_not_truncated():
    # 20 карточек — полная страница LiveLib: все должны дойти до матчера
    res = find_books_verbose("q", session=_Session(_html(20)))
    assert res["error"] is None
    assert len(res["hits"]) == 20
    assert res["hits"][16]["url"].endswith("1000000016-slug")


def test_explicit_small_limit_still_respected():
    # ISBN-поиск сознательно берёт 5 — явный лимит не трогаем
    res = find_books_verbose("q", session=_Session(_html(20)), max_results=5)
    assert len(res["hits"]) == 5


class _PagedSession:
    """Выдача с пагинацией /~N: страницы раздаются по URL."""

    def __init__(self, pages):
        self._pages = pages  # {page_no: html}
        self.requested = []

    def get(self, url, timeout=None, headers=None):
        self.requested.append(url)
        if url.endswith("/~2"):
            return _Resp(self._pages.get(2, ""))
        if url.endswith("/~3"):
            return _Resp(self._pages.get(3, ""))
        return _Resp(self._pages.get(1, ""))


def test_pagination_collects_deep_pages():
    # 20 карточек на первой (полная — значит, есть вторая), 3 на второй
    sess = _PagedSession({1: _html(20), 2: "<div>" + "".join(
        '<a href="/book/20000000%02d-x" title="Автор - Название">x</a>' % i for i in range(3)
    ) + "</div>"})
    res = find_books_verbose("q", session=sess, max_results=100, max_pages=5)
    assert len(res["hits"]) == 23
    assert res["hits"][20]["url"].endswith("2000000000-x")
    # третья страница не запрашивается: вторая короткая — выдача исчерпана
    assert not any(u.endswith("/~3") for u in sess.requested)


def test_pagination_stops_on_exact_match():
    sess = _PagedSession({1: _html(20), 2: _html(20), 3: _html(20)})
    res = find_books_verbose(
        "q", session=sess, max_results=100, max_pages=5,
        stop_if=lambda h: h["url"].endswith("1000000017-slug"))
    # точное совпадение на первой странице — вглубь не идём
    assert len(res["hits"]) == 20
    assert not any(u.endswith("/~2") for u in sess.requested)


def test_single_page_default_unchanged():
    # без max_pages поведение прежнее — одна страница (ISBN-поиск)
    sess = _PagedSession({1: _html(20), 2: _html(20)})
    res = find_books_verbose("q", session=sess, max_results=20)
    assert len(res["hits"]) == 20
    assert len(sess.requested) == 1
