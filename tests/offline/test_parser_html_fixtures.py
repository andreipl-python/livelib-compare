"""Offline parser extraction tests backed by sanitized HTML fixtures.

These are characterization tests for current parser behavior. They document both
stable extraction contracts and known edge-case quirks without opening a browser
or accessing LiveLib.
"""

import queue

import pytest
from bs4 import BeautifulSoup

from helpers.parser_harness import (
    FIXTURE_DIR,
    FakeParserSession,
    fixture_type,
    load_fixture,
    load_manifest,
)
from parsers import (
    _parse_edition_html,
    classify_editions,
    get_author_page_count,
    get_edition_contents,
    get_edition_links,
    merge_parsed_books,
    parse_author_page_books,
    parse_source_content,
)

pytestmark = pytest.mark.offline

BOOK_URL = "https://www.livelib.ru/book/1001-izbrannaya-lirika"


def _soup(fixture_name):
    return BeautifulSoup(load_fixture(fixture_name), "html.parser")


def _edition(url, contents):
    return {
        "url": url,
        "title": url,
        "contents": contents,
        "label": url,
        "year": "",
        "publisher": "",
        "isbn": "",
        "cover": "",
    }


def _drain_queue(log_queue):
    messages = []
    while True:
        try:
            messages.append(log_queue.get_nowait())
        except queue.Empty:
            return messages


def test_fixture_manifest_covers_every_html_fixture_and_files_are_utf8():
    manifest = load_manifest()
    fixture_names = sorted(manifest["fixtures"])
    html_names = sorted(p.name for p in FIXTURE_DIR.glob("*.html"))

    assert fixture_names == html_names
    for name in fixture_names:
        text = load_fixture(name)
        assert len(text) > 100
        assert "<html" in text.lower()
        assert isinstance(fixture_type(name), str)


def test_html_fixtures_are_synthetic_and_do_not_contain_session_secrets():
    sensitive_markers = (
        "password",
        "passwd",
        "cookie",
        "set-cookie",
        "bearer ",
        "csrf",
        "sessionid",
    )
    for path in FIXTURE_DIR.glob("*.html"):
        lowered = path.read_text(encoding="utf-8").lower()
        for marker in sensitive_markers:
            assert marker not in lowered, f"{marker!r} found in {path.name}"


def test_get_edition_links_primary_markup_dedupes_normalizes_and_sorts():
    log_queue = queue.Queue()
    sess = FakeParserSession(load_fixture("editions_list.html"))

    links, title = get_edition_links(sess, "https://www.livelib.ru/editions/1", log_queue)

    assert links == [
        "https://www.livelib.ru/book/1001-izbrannaya-lirika-ast",
        "https://www.livelib.ru/book/1002-izbrannaya-lirika-eksmo",
    ]
    assert title == "Николай Некрасов. Избранная лирика — издания"
    assert sess.fetched_urls == ["https://www.livelib.ru/editions/1"]
    assert "Найдено 2 изданий" in _drain_queue(log_queue)[-1]


def test_get_edition_links_fallback_markup_uses_generic_book_links():
    log_queue = queue.Queue()
    sess = FakeParserSession(load_fixture("editions_list_fallback.html"))

    links, title = get_edition_links(sess, "https://www.livelib.ru/editions/2", log_queue)

    assert links == [
        "https://www.livelib.ru/book/2001-first-edition",
        "https://www.livelib.ru/book/2002-second-edition",
    ]
    assert title == "Издания без стандартной разметки"


def test_get_edition_links_returns_empty_list_and_title_when_no_book_links():
    html = "<html><body><h1>Пустой список</h1><a href='/work/1-x'>Не книга</a></body></html>"
    links, title = get_edition_links(
        FakeParserSession(html), "https://www.livelib.ru/editions/empty", queue.Queue()
    )

    assert links == []
    assert title == "Пустой список"


def test_parse_edition_html_extracts_metadata_cover_and_clean_contents():
    parsed = _parse_edition_html(load_fixture("edition_book.html"), BOOK_URL)

    assert parsed == {
        "url": BOOK_URL,
        "title": "Избранная лирика",
        "year": "2020",
        "isbn": "978-5-12345-678-9",
        "publisher": "АСТ",
        "series": "Библиотека всемирной литературы",
        "label": "Избранная лирика (2020)",
        "contents": ["В дороге", "Песня Ерёмушке", "Предисловие"],
        "cover": "https://s3.livelib.ru/boocover/10001234/cover.jpg",
    }


def test_parse_edition_html_dedupes_case_insensitively_and_filters_garbage():
    html = """
    <html><body><h1>T</h1><ul><li class="bc-info__item_with_sections">
    <div class="bc-info__content">
      <a href="/work/1-a">Работа</a>
      <a href="/work/2-b"> работа </a>
      <a href="/work/3-c">Смотреть 12</a>
      <a href="/work/4-d">Я</a>
      <a href="/work/5-e">Другая работа</a>
    </div></li></ul></body></html>
    """

    parsed = _parse_edition_html(html, "u")

    assert parsed["contents"] == ["Работа", "Другая работа"]


def test_parse_edition_html_uses_only_first_non_empty_content_section():
    html = """
    <html><body><h1>T</h1><ul>
      <li class="bc-info__item_with_sections"><div class="bc-info__content">
        <a href="/work/1-first">Первая секция</a>
      </div></li>
      <li class="bc-info__item_with_sections"><div class="bc-info__content">
        <a href="/work/2-second">Вторая секция</a>
      </div></li>
    </ul></body></html>
    """

    assert _parse_edition_html(html, "u")["contents"] == ["Первая секция"]


def test_parse_edition_html_edge_fixture_has_safe_empty_defaults():
    parsed = _parse_edition_html(load_fixture("edition_book_edge.html"), "edge-url")

    assert parsed == {
        "url": "edge-url",
        "title": "Без названия",
        "year": "",
        "isbn": "",
        "publisher": "",
        "series": "",
        "label": "Без названия",
        "contents": [],
        "cover": "",
    }


def test_get_edition_contents_matches_pure_parser_for_representative_fixture():
    html = load_fixture("edition_book.html")
    log_queue = queue.Queue()
    sess = FakeParserSession(html)

    parsed = get_edition_contents(sess, BOOK_URL, log_queue)

    assert parsed == _parse_edition_html(html, BOOK_URL)
    assert sess.fetched_urls == [BOOK_URL]
    messages = _drain_queue(log_queue)
    assert len(messages) == 2
    assert "3 произведений" in messages[-1]


def test_get_edition_contents_edge_fixture_returns_empty_defaults():
    sess = FakeParserSession(load_fixture("edition_book_edge.html"))

    parsed = get_edition_contents(sess, "edge-url", queue.Queue())

    assert parsed["title"] == "Без названия"
    assert parsed["contents"] == []
    assert parsed["year"] == ""
    assert parsed["cover"] == ""


def test_classify_editions_groups_case_insensitive_sorted_contents_and_marks_empty():
    editions = [
        _edition("a", ["Вторая", "Первая"]),
        _edition("b", ["первая", "вторая"]),
        _edition("c", ["Другая"]),
        _edition("empty", []),
    ]

    classified, groups = classify_editions(editions)

    assert [ed["status"] for ed in classified] == ["same", "same", "different", "empty"]
    assert classified[0]["group_key"] == ("вторая", "первая")
    assert "group_key" not in classified[3]
    assert sorted(groups.keys()) == [("вторая", "первая"), ("другая",)]


def test_classify_editions_all_empty_returns_no_groups_and_marks_everything_empty():
    editions = [_edition("a", []), _edition("b", [])]

    classified, groups = classify_editions(editions)

    assert [ed["status"] for ed in classified] == ["empty", "empty"]
    assert dict(groups) == {}


def test_parse_author_page_books_extracts_representative_books_and_ignores_invalid_rows():
    books = parse_author_page_books(_soup("author_page.html"))

    assert len(books) == 2
    assert books[0] == {
        "url": "https://www.livelib.ru/book/3001-sobranie-tom-1",
        "title": "Собрание сочинений. Том 1. Стихотворения",
        "year": "2019",
        "publisher": "Эксмо",
        "series": "Библиотека всемирной литературы, Школьная библиотека",
        "cover": "https://s2.livelib.ru/boocover/3001/cover.jpg",
        "authors": ["Николай Некрасов"],
        "is_volume": True,
        "is_anthology": False,
        "is_collection": False,
    }
    assert books[1] == {
        "url": "https://www.livelib.ru/book/3002-russkiy-sbornik",
        "title": "Русский сборник прозы",
        "year": "1956",
        "publisher": "Гослитиздат",
        "series": "",
        "cover": "",
        "authors": ["Николай Некрасов", "Иван Тургенев"],
        "is_volume": False,
        "is_anthology": True,
        "is_collection": True,
    }


def test_parse_author_page_books_title_attr_wins_only_when_longer_than_text():
    html = """
    <ul>
      <li class="book-item__item"><a class="book-item__title" title="Длинное полное название" href="/book/1-x">Короткое</a></li>
      <li class="book-item__item"><a class="book-item__title" title="Короткое" href="/book/2-y">Длинное текстовое название</a></li>
    </ul>
    """

    books = parse_author_page_books(BeautifulSoup(html, "html.parser"))

    assert [book["title"] for book in books] == [
        "Длинное полное название",
        "Длинное текстовое название",
    ]


@pytest.mark.parametrize(
    ("img_attrs", "expected_cover"),
    [
        (
            'data-pagespeed-lazy-src="https://img.example/pagespeed.jpg" data-src="https://img.example/fallback.jpg"',
            "https://img.example/pagespeed.jpg",
        ),
        ('data-src="https://img.example/data-src.jpg"', "https://img.example/data-src.jpg"),
        ('data-lazy-src="https://img.example/lazy.jpg"', "https://img.example/lazy.jpg"),
        ('src="https://img.example/src.jpg"', "https://img.example/src.jpg"),
        ('src="blank.gif"', ""),
        ('src="data:image/gif;base64,abc"', ""),
    ],
)
def test_parse_author_page_books_cover_attribute_priority_and_blank_filter(img_attrs, expected_cover):
    html = f"""
    <ul><li class="book-item__item">
      <a class="book-item__title" href="/book/1-x">Книга</a>
      <img {img_attrs}>
    </li></ul>
    """

    books = parse_author_page_books(BeautifulSoup(html, "html.parser"))

    assert books[0]["cover"] == expected_cover


def test_parse_author_page_books_missing_metadata_and_single_author_defaults():
    books = parse_author_page_books(_soup("author_page_raw_compact.html"))

    assert len(books) == 2
    assert books[0]["year"] == ""
    assert books[0]["publisher"] == ""
    assert books[0]["cover"] == ""
    assert books[0]["authors"] == ["Николай Некрасов"]
    assert books[0]["is_anthology"] is False


def test_parse_author_page_books_duplicate_author_links_are_deduplicated_in_order():
    html = """
    <ul><li class="book-item__item">
      <a class="book-item__title" href="/book/1-x">Книга</a>
      <a href="/author/1-first">Первый</a>
      <a href="/author/1-first">Первый</a>
      <a href="/author/2-second">Второй</a>
    </li></ul>
    """

    books = parse_author_page_books(BeautifulSoup(html, "html.parser"))

    assert books[0]["authors"] == ["Первый", "Второй"]
    assert books[0]["is_anthology"] is True


def test_parse_author_page_books_keeps_full_anthology_author_list_in_site_order():
    """Сборник: все авторы из блока авторов в порядке LiveLib (как на странице книги)."""
    names = ["Константин Симонов", "Михаил Алексеев", "Николай Атаров", "Борис Полевой",
             "Александр Серафимович", "Борис Горбатов", "Борис Зубавин", "Алексей Толстой",
             "Сергей Алексеев", "Галина Николаева", "Виктор Полторацкий", "Николай Терехов",
             "Павел Шебунин", "Константин Новоспасский", "Михаил Лобачев",
             "Константин Финогенов", "Василий Коротеев"]
    links = "".join(
        f'<a class="book-item__author author-item" href="/author/{1000 + i}-a{i}" title="{n}">{n}</a>'
        for i, n in enumerate(names)
    )
    html = f"""
    <ul><li class="book-item__item">
      <a class="book-item__title" href="/book/1005646693-russkij-harakter">Русский характер (Рассказы, очерки, статьи) (сборник)</a>
      <div class="book-card-tile__authors-block">{links}</div>
      <div class="book-item-desc">В сборник включены рассказы А. Серафимовича, А. Толстого и других.</div>
    </li></ul>
    """

    books = parse_author_page_books(BeautifulSoup(html, "html.parser"))

    assert books[0]["authors"] == names
    assert books[0]["is_anthology"] is True
    assert books[0]["is_collection"] is True


def test_get_author_page_count_prefers_explicit_last_page_link():
    assert get_author_page_count(_soup("author_page.html")) == 4


def test_get_author_page_count_fallback_uses_highest_pagination_number():
    html = """
    <div class="pagination">
      <a class="pagination__page" href="/author/1-a/~2">2</a>
      <a class="pagination__page" href="/author/1-a/~7">7</a>
    </div>
    """

    assert get_author_page_count(BeautifulSoup(html, "html.parser")) == 7


def test_get_author_page_count_defaults_to_one_without_pagination():
    assert get_author_page_count(BeautifulSoup("<html></html>", "html.parser")) == 1


def test_merge_parsed_books_raw_wins_and_only_year_publisher_are_backfilled():
    merged = merge_parsed_books(
        load_fixture("author_page_raw_compact.html"), load_fixture("author_page.html")
    )

    assert len(merged) == 2
    assert merged[0]["title"] == "Собрание сочинений. Том 1. Стихотворения"
    assert merged[0]["year"] == "2019"
    assert merged[0]["publisher"] == "Эксмо"
    assert merged[0]["cover"] == ""
    assert merged[1]["year"] == "1956"
    assert merged[1]["publisher"] == "Гослитиздат"


def test_merge_parsed_books_uses_dom_books_when_raw_has_no_rows():
    dom_books = parse_author_page_books(_soup("author_page.html"))

    merged = merge_parsed_books("<html><body>no books</body></html>", load_fixture("author_page.html"))

    assert merged == dom_books


def test_merge_parsed_books_raw_list_is_authoritative_and_does_not_add_dom_only_books():
    raw_html = """
    <ul><li class="book-item__item">
      <a class="book-item__title" href="/book/3001-sobranie-tom-1">Только первая книга</a>
    </li></ul>
    """

    merged = merge_parsed_books(raw_html, load_fixture("author_page.html"))

    assert len(merged) == 1
    assert merged[0]["url"] == "https://www.livelib.ru/book/3001-sobranie-tom-1"
    assert merged[0]["year"] == "2019"
    assert merged[0]["publisher"] == "Эксмо"


def test_parse_source_content_js_path_postprocesses_schema_and_filters_invalid_items():
    raw_items = [
        {
            "title": "  Валидная работа  ",
            "is_work": True,
            "work_id": "55",
            "pages": " 10 - 12 ",
        },
        {"title": "Я", "is_work": True},
        {"title": "Смотреть 3", "is_work": True},
        {"title": "", "is_work": True},
        {"title": "Текстовая вставка", "is_separator": False, "is_work": False},
    ]
    sess = FakeParserSession("<html></html>", evaluate_items=raw_items)

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    assert sess.page.evaluate_calls == 1
    assert items == [
        {
            "search_title": "Валидная работа",
            "title": "Валидная работа",
            "is_separator": False,
            "is_work": True,
            "author": "",
            "translator": "",
            "work_id": "55",
            "full_text": "Валидная работа",
            "pages": " 10 - 12 ",
        },
        {
            "search_title": "Текстовая вставка",
            "title": "Текстовая вставка",
            "is_separator": False,
            "is_work": False,
            "author": "",
            "translator": "",
            "work_id": "",
            "full_text": "Текстовая вставка",
            "pages": "",
        },
    ]


def test_parse_source_content_fallback_fixture_extracts_author_translator_and_work_id():
    sess = FakeParserSession(load_fixture("book_content.html"), evaluate_items=[])

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    assert items == [
        {
            "search_title": "В дороге",
            "title": "В дороге",
            "is_separator": False,
            "is_work": True,
            "author": "Николай Некрасов",
            "translator": "Л. Шапиро",
            "work_id": "101",
            "full_text": "В дороге",
        },
        {
            "search_title": "Песня Ерёмушке",
            "title": "Песня Ерёмушке",
            "is_separator": False,
            "is_work": True,
            "author": "",
            "translator": "",
            "work_id": "102",
            "full_text": "Песня Ерёмушке",
        },
    ]
    assert "pages" not in items[0]


def test_parse_source_content_fallback_preserves_duplicates_and_filters_garbage_or_short_titles():
    sess = FakeParserSession(load_fixture("book_content_edge.html"), evaluate_items=[])

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    assert [item["title"] for item in items] == ["Первое произведение", "Первое произведение"]
    assert [item["work_id"] for item in items] == ["201", "201"]


def test_parse_source_content_fallback_stops_after_first_non_empty_content_section():
    html = """
    <ul>
      <li class="bc-info__item_with_sections"><div class="bc-info__content">
        <a href="/work/1-first">Первое</a>
      </div></li>
      <li class="bc-info__item_with_sections"><div class="bc-info__content">
        <a href="/work/2-second">Второе</a>
      </div></li>
    </ul>
    """
    sess = FakeParserSession(html, evaluate_items=[])

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    assert [item["title"] for item in items] == ["Первое"]


def test_parse_source_content_fallback_extracts_authors_in_multiauthor_markup():
    """Регрессия: авторы произведений многовторых сборников завёрнуты в span.br
    после <br> — раньше sibling-поиск их не находил и автор терялся, что ломало
    скоринг при копировании/заполнении содержания."""
    sess = FakeParserSession(load_fixture("book_content_multiauthor.html"), evaluate_items=[])

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    by_title = {item["title"]: item for item in items}
    assert by_title["Гарнизон «Рябины»"]["author"] == "Павел Шебунин"
    assert by_title["Солдатская слава"]["author"] == ""
    assert by_title["Гибель командарма"]["author"] == "Галина Николаева"
    assert by_title["Русский характер"]["author"] == "Алексей Толстой"
    # текстовый формат без ссылки на автора
    assert by_title["Возвращение"]["author"] == "Борис Горбатов"


def test_modern_book_dehydrated_state_extracts_metadata_and_comparison_contents():
    parsed = _parse_edition_html(load_fixture("modern_book_page.html"), BOOK_URL)

    assert parsed["title"] == "Современная книга. Избранное"
    assert parsed["year"] == "2024"
    assert parsed["isbn"] == "978-5-00000-000-1"
    assert parsed["publisher"] == "Современное издательство"
    assert parsed["cover"] == (
        "https://s1.livelib.ru/boocover/1002671854/200x305/test/cover.jpg"
    )
    assert parsed["contents"] == ["Современное произведение"]


def test_modern_book_dehydrated_state_extracts_copy_content_before_playwright_js():
    sess = FakeParserSession(load_fixture("modern_book_page.html"), evaluate_items=[])

    items = parse_source_content(sess, "book-url", queue.Queue(), None)

    assert items == [
        {
            "search_title": "Современное произведение",
            "title": "Современное произведение",
            "is_separator": False,
            "is_work": True,
            "author": "Н. А. Некрасов",
            "translator": "",
            "work_id": "1000952785",
            "full_text": "Современное произведение\nрассказ  Н. А. Некрасов  стр. 10",
            "pages": "10",
        },
        {
            "search_title": "Текстовый раздел",
            "title": "Текстовый раздел",
            "is_separator": False,
            "is_work": False,
            "author": "",
            "translator": "",
            "work_id": "",
            "full_text": "Текстовый раздел",
            "pages": "",
        },
    ]
    assert sess.page.evaluate_calls == 0


def test_modern_book_page_resolves_art_id_and_fetches_editions_list():
    input_url = "https://www.livelib.ru/book/1002671854"
    editions_url = "https://www.livelib.ru/book/12087376/editions"
    sess = FakeParserSession(
        load_fixture("modern_book_page.html"),
        html_by_url={
            input_url: load_fixture("modern_book_page.html"),
            editions_url: load_fixture("modern_editions_list.html"),
        },
    )

    links, title = get_edition_links(sess, input_url, queue.Queue())

    assert links == [
        "https://www.livelib.ru/book/1001-sovremennaya-kniga-first",
        "https://www.livelib.ru/book/1002-sovremennaya-kniga-second",
    ]
    assert title == "Современная книга. Избранное"
    assert sess.fetched_urls == [input_url, editions_url]


def test_modern_editions_list_follows_public_tilde_pagination():
    base_url = "https://www.livelib.ru/book/12087376/editions"
    sess = FakeParserSession(
        load_fixture("modern_editions_list_page1.html"),
        html_by_url={
            base_url: load_fixture("modern_editions_list_page1.html"),
            base_url + "/~2": load_fixture("modern_editions_list_page2.html"),
        },
    )

    links, _title = get_edition_links(sess, base_url, queue.Queue())

    assert links == [
        "https://www.livelib.ru/book/1001-sovremennaya-kniga-first",
        "https://www.livelib.ru/book/1002-sovremennaya-kniga-second",
    ]
    assert sess.fetched_urls == [base_url, base_url + "/~2"]
