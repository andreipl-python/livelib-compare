"""Проверки реальных публичных страниц LiveLib в режиме чтения."""

from collections import Counter
import re
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from config import RE_AUTHOR_HREF
from parsers import (
    _parse_edition_html,
    get_author_page_count,
    get_edition_links,
    parse_author_page_books,
    parse_source_content,
    switch_to_standard_list,
)

from live_public_support import (
    AUTHOR_URL,
    BOOK_URL,
    EDITION_URL,
    artifacts_on_failure,
    assert_no_mutation_requests,
    fetch_public_page,
    install_mutation_observer,
    make_browser_session,
)

pytestmark = pytest.mark.live_readonly


@pytest.fixture(scope="module")
def live_browser():
    session = make_browser_session()
    mutation_requests = []
    observed_pages = []

    def ensure_mutation_observer():
        if session.page is None:
            return
        if any(session.page is page for page in observed_pages):
            return
        install_mutation_observer(session.page, mutation_requests)
        observed_pages.append(session.page)

    ensure_mutation_observer()
    try:
        yield session, mutation_requests, ensure_mutation_observer
    finally:
        session.close()


@pytest.fixture(scope="module")
def author_first_html(live_browser):
    session, _mutation_requests, ensure_observer = live_browser
    return fetch_public_page(
        session, AUTHOR_URL, "страница автора", on_browser_restart=ensure_observer
    )


@pytest.fixture(scope="module")
def edition_html(live_browser):
    session, _mutation_requests, ensure_observer = live_browser
    return fetch_public_page(
        session,
        EDITION_URL,
        "публичная страница издания",
        on_browser_restart=ensure_observer,
    )


def test_public_editions_page_contains_book_links_and_metadata(live_browser, request):
    session, mutation_requests, ensure_observer = live_browser
    html = fetch_public_page(
        session, BOOK_URL, "страница изданий книги", on_browser_restart=ensure_observer
    )

    with artifacts_on_failure(request, session, BOOK_URL, html):
        soup = BeautifulSoup(html, "html.parser")
        assert soup.find("h1"), "на странице изданий отсутствует заголовок h1"

        def return_cached_or_fetch_editions(requested_url, *_args, **_kwargs):
            if requested_url.split("?")[0].split("#")[0] == BOOK_URL:
                return html
            return fetch_public_page(
                session,
                requested_url,
                "современный список изданий",
                on_browser_restart=ensure_observer,
            )

        with patch.object(session, "fetch", return_cached_or_fetch_editions):
            links, page_title = get_edition_links(
                session, BOOK_URL, session.log_queue, cancel_event=None
            )

        problems = []
        if not page_title.strip():
            problems.append("parser не извлёк заголовок страницы изданий")
        has_legacy_list = bool(soup.find_all("a", class_="book-item__title"))
        has_modern_state = "self.__next_f.push" in html and "artEditions" in html
        if not (has_legacy_list or has_modern_state):
            problems.append("не найдена ни legacy разметка списка, ни modern dehydrated state")
        if not links:
            problems.append("parser не извлёк ни одной ссылки на издание")
        if len(links) != len(set(links)):
            problems.append("ссылки на издания содержат дубли")

        utility_markers = ("/quotes", "/reviews", "/selections", "/create", "/editions")
        edition_slugs = []
        invalid_links = []
        for link in links:
            path = link.split("livelib.ru", 1)[-1]
            if any(marker in path for marker in utility_markers):
                invalid_links.append(link)
                continue
            match = re.fullmatch(r"/book/\d+-([a-z0-9-]+)", path)
            if match:
                edition_slugs.append(match.group(1))
            else:
                invalid_links.append(link)

        if invalid_links:
            problems.append(
                "среди извлечённых ссылок есть служебные или нерелевантные: "
                + ", ".join(invalid_links[:5])
            )
        common_slugs = Counter(edition_slugs)
        if not common_slugs or common_slugs.most_common(1)[0][1] < 2:
            problems.append(
                "извлечённые ссылки не образуют повторяемую группу изданий одной книги"
            )

        assert not problems, "external compatibility regression: " + "; ".join(problems)

    assert_no_mutation_requests(mutation_requests)


def test_public_edition_metadata_and_content_surface(live_browser, edition_html, request):
    session, mutation_requests, _ensure_observer = live_browser
    html = edition_html

    with artifacts_on_failure(request, session, EDITION_URL, html):
        soup = BeautifulSoup(html, "html.parser")
        parsed = _parse_edition_html(html, EDITION_URL)

        problems = []
        if not soup.find("h1"):
            problems.append("на странице издания отсутствует заголовок h1")
        if not soup.find("a", href=RE_AUTHOR_HREF):
            problems.append("отсутствует относительная ссылка автора, ожидаемая parser contract")
        if not parsed["title"] or parsed["title"] == "Без названия":
            problems.append("parser не извлёк название издания")
        if not parsed["contents"]:
            problems.append("parser не извлёк содержание издания для comparison")
        elif not all(isinstance(item, str) and item.strip() for item in parsed["contents"]):
            problems.append("содержание издания содержит пустые или нестроковые пункты")
        if not any(parsed[field] for field in ("year", "isbn", "publisher", "cover")):
            problems.append("parser не извлёк ни одного поля метаданных издания")

        assert not problems, "external compatibility regression: " + "; ".join(problems)

    assert_no_mutation_requests(mutation_requests)


def test_public_book_content_extraction_surface(live_browser, edition_html, request):
    session, mutation_requests, _ensure_observer = live_browser
    html = edition_html

    with artifacts_on_failure(request, session, EDITION_URL, html):
        def return_cached_html(*_args, **_kwargs):
            return html

        with patch.object(session, "fetch", return_cached_html):
            items = parse_source_content(
                session, EDITION_URL, session.log_queue, cancel_event=None
            )

        assert items, "external compatibility regression: content extraction не вернул ни одного пункта содержания"
        assert any(item.get("title", "").strip() for item in items)
        assert all("is_separator" in item and "is_work" in item for item in items)
        assert all("search_title" in item and "full_text" in item for item in items)

    assert_no_mutation_requests(mutation_requests)


def test_public_author_page_standard_list_and_metadata(live_browser, author_first_html, request):
    session, mutation_requests, _ensure_observer = live_browser

    with artifacts_on_failure(request, session, AUTHOR_URL, author_first_html):
        soup = BeautifulSoup(author_first_html, "html.parser")
        assert soup.find("h1"), "на странице автора отсутствует заголовок h1"

        total_pages = get_author_page_count(soup)
        assert total_pages >= 1, "pagination parser вернул некорректное число страниц"

        switched = switch_to_standard_list(session.page, session.log_queue)
        assert switched, "не удалось переключить список автора в стандартный вид"

        html_after_switch = session.page.content()
        books = parse_author_page_books(BeautifulSoup(html_after_switch, "html.parser"))
        assert books, "parser не извлёк книги со страницы автора"
        assert all(book.get("title") and book.get("url") for book in books)
        assert any(book.get("year") for book in books), (
            "после стандартного переключения не извлечён ни один год"
        )
        assert any(book.get("publisher") for book in books), (
            "после стандартного переключения не извлечено ни одно издательство"
        )

    assert_no_mutation_requests(mutation_requests)


def test_public_author_pagination_second_page(live_browser, author_first_html, request):
    session, mutation_requests, ensure_observer = live_browser
    first_soup = BeautifulSoup(author_first_html, "html.parser")
    total_pages = get_author_page_count(first_soup)
    if total_pages < 2:
        pytest.skip("выбранная публичная страница автора не содержит второй страницы")

    pagination_hrefs = [
        link.get("href", "")
        for link in first_soup.find_all("a", class_="pagination__page")
    ]
    base_url = AUTHOR_URL.rstrip("/").split("~")[0].rstrip("/")
    second_url = f"{base_url}/~2"

    with artifacts_on_failure(request, session, second_url, author_first_html):
        assert any("~2" in href for href in pagination_hrefs), (
            "в пагинации первой страницы отсутствует ссылка на вторую страницу"
        )

    second_html = fetch_public_page(
        session, second_url, "вторая страница автора", on_browser_restart=ensure_observer
    )
    with artifacts_on_failure(request, session, second_url, second_html):
        switched = switch_to_standard_list(session.page, session.log_queue)
        assert switched, "не удалось переключить вторую страницу в стандартный вид"

        html_after_switch = session.page.content()
        second_books = parse_author_page_books(
            BeautifulSoup(html_after_switch, "html.parser")
        )
        assert second_books, "parser не извлёк книги со второй страницы автора"
        assert all(book.get("title") and book.get("url") for book in second_books)

    assert_no_mutation_requests(mutation_requests)
