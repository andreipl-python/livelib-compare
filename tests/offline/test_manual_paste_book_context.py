"""Ручной ввод содержания: контекст книги по вставленной ссылке (1.1.2027).

Ссылка приходит не из расширения fantlab, а вставлена руками — но шапка
книги и наследование автора должны работать так же: у одноавторской книги
безавторные произведения получают автора книги с пометой «из книги»,
произведения других авторов (предисловия, вступления) не трогаются.
"""

import pytest

from livelib_compare import create_app
from livelib_compare.application.composition import (
    Container,
    LegacyContentWorkers,
    LegacyParseWorkers,
)
from text_processing import normalize_content_list

pytestmark = pytest.mark.offline

ZHTKOV_CONTENT = """Виктория Чуткова. Человек, рожденный для приключений..... 3
РАССКАЗЫ О ЖИВОТНЫХ
Галка...................................7
Вечер...................................9
МОРСКИЕ ИСТОРИИ
На воде. (Шквал).....................102
Над водой............................113
"""

BOOK_URL = "https://www.livelib.ru/book/1003646372-rasskazy-o-zhivotnyh-boris-zhitkov"


class _FakeTaskLauncher:
    def launch(self, task_type, worker, args, pass_task_id=False):
        return "task-fake"


def _container():
    return Container(
        task_launcher=_FakeTaskLauncher(),
        normalizer=normalize_content_list,
        parse_workers=LegacyParseWorkers(),
        content_workers=LegacyContentWorkers(),
    )


@pytest.fixture()
def client(monkeypatch):
    import livelib_compare.infrastructure.work_search_http as wsh
    import livelib_compare.application.series_workflows as sw

    monkeypatch.setattr(sw, "fetch_livelib_session_data", lambda: ([], None))
    monkeypatch.setattr(
        wsh,
        "fetch_book_head",
        lambda url, session: {"authors": ["Борис Житков"], "title": "Рассказы о животных"},
    )
    app = create_app(container=_container())
    app.config["TESTING"] = True
    return app.test_client()


def test_book_context_in_response(client):
    resp = client.post(
        "/normalize_content", json={"text": ZHTKOV_CONTENT, "url": BOOK_URL}
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["book"]["authors"] == ["Борис Житков"]
    assert data["book"]["title"] == "Рассказы о животных"


def test_single_book_author_inherited(client):
    resp = client.post(
        "/normalize_content", json={"text": ZHTKOV_CONTENT, "url": BOOK_URL}
    )
    items = resp.get_json()["items"]
    works = [
        it
        for it in items
        if not it.get("is_separator") and not it.get("is_text") and (it.get("search_title") or "").strip()
    ]
    by_title = {it["search_title"]: it for it in works}
    # произведения без автора в тексте получают автора книги
    assert by_title["Галка"]["author"] == "Борис Житков"
    assert by_title["Галка"]["author_inherited"] == "book"
    assert by_title["На воде"]["author"] == "Борис Житков"
    # предисловие другого автора не трогаем
    intro = [it for it in works if "Человек" in (it.get("search_title") or "")]
    assert intro, "предисловие Чутковой должно остаться в списке"
    assert "Чуткова" in intro[0]["author"]
    assert intro[0].get("author_inherited") != "book"


def test_multi_author_book_no_inheritance(client, monkeypatch):
    import livelib_compare.infrastructure.work_search_http as wsh

    monkeypatch.setattr(
        wsh,
        "fetch_book_head",
        lambda url, session: {"authors": ["Борис Житков", "Евгений Чарушин"], "title": "X"},
    )
    resp = client.post(
        "/normalize_content", json={"text": ZHTKOV_CONTENT, "url": BOOK_URL}
    )
    items = resp.get_json()["items"]
    galca = [it for it in items if (it.get("search_title") or "") == "Галка"]
    assert galca and not (galca[0].get("author") or "").strip()


def test_no_url_no_book(client):
    resp = client.post("/normalize_content", json={"text": ZHTKOV_CONTENT})
    assert resp.status_code == 200
    assert resp.get_json()["book"] is None


def test_parse_book_details_html():
    """пины характеристик издания: издательство, год, первый ISBN (1.1.2027)"""
    from livelib_compare.infrastructure.work_search_http import parse_book_details_html

    html = (
        '<div class="X1_DetailedInfoRow"><p class="X1_DetailedInfoRowValue">'
        'Издательство<!-- -->: </p><p class="X1_DetailedInfoRowValue">АСТ, Астрель</p></div>'
        '<div class="X1_DetailedInfoRow"><p>ISBN<!-- -->: </p><p>978-5-17-026380-6, 978-5-271-09895-6</p></div>'
        '<div class="X1_DetailedInfoRow"><p>Год издания<!-- -->: </p><p>2008</p></div>'
    )
    d = parse_book_details_html(html)
    assert d["publisher"] == "АСТ, Астрель"
    assert d["year"] == "2008"
    assert d["isbn"] == "978-5-17-026380-6"
    assert parse_book_details_html("") == {"publisher": "", "year": "", "isbn": ""}
