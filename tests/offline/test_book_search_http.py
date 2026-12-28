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
