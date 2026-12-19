"""Проверки редактора содержания LiveLib без сохранения данных."""

import re

import pytest
from bs4 import BeautifulSoup

from content_editor import ContentEditor

from live_editor_support import (
    EDITOR_BOOK_URL,
    EDITOR_SEARCH_QUERY,
    editor_contents_url,
    fetch_editor_page,
    install_editor_network_guards,
    make_editor_browser_session,
    ensure_editor_authentication,
    ensure_editor_runtime_or_skip,
    ensure_editor_static_assets_ready,
    html_shows_checked_content_lock,
    wait_for_editor_popup_or_skip,
)
from live_public_support import (
    artifacts_on_failure,
    assert_no_blocked_mutation_requests,
    assert_no_mutation_requests,
)

pytestmark = pytest.mark.live_readonly

EDIT_URL = editor_contents_url()
_EDITOR_PAGE_CACHE = {}
ROW_SELECTOR = '#content-table tr[name="drag_content"]'
WORK_OPTION_SELECTOR = (
    "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
)


def _is_visible(locator, timeout=1500):
    """Безопасно проверяет видимость первого совпадения locator."""
    try:
        return locator.first.is_visible(timeout=timeout)
    except Exception:
        return False


def _content_reader(session):
    """Создаёт ContentEditor только для read-only DOM extraction."""
    editor = ContentEditor(EDITOR_BOOK_URL, session.log_queue, cancel_event=None)
    editor.page = session.page
    return editor


def _choose_search_query(rows):
    """Выбирает повторяемый безопасный поисковый запрос из существующих строк."""
    for row in rows:
        title = (row.get("title") or "").strip()
        if row.get("work_id") and title:
            return title
    for row in rows:
        title = (row.get("title") or "").strip()
        if title:
            return title
    return EDITOR_SEARCH_QUERY.strip()


@pytest.fixture(scope="module")
def editor_browser():
    """Persistent browser session с активной блокировкой mutation requests."""
    session = make_editor_browser_session()
    mutation_requests = []
    blocked_requests = []
    observed_pages = []

    def ensure_network_guards():
        if session.page is None or session.page in observed_pages:
            return
        install_editor_network_guards(
            session.page, mutation_requests, blocked_requests
        )
        observed_pages.append(session.page)

    ensure_network_guards()
    try:
        yield session, mutation_requests, blocked_requests, ensure_network_guards
    finally:
        session.close()


@pytest.fixture(scope="module")
def editor_html(editor_browser):
    """Загружает редактор и требует уже существующую авторизацию.

    При внешней недоступности причина skip кешируется внутри модуля, чтобы
    pytest не выполнял повторную навигацию для каждого test case.
    """
    if "html" in _EDITOR_PAGE_CACHE:
        return _EDITOR_PAGE_CACHE["html"]
    if "skip_reason" in _EDITOR_PAGE_CACHE:
        pytest.skip(_EDITOR_PAGE_CACHE["skip_reason"])

    session, _mutation_requests, _blocked_requests, ensure_guards = editor_browser
    try:
        html = fetch_editor_page(
            session,
            EDIT_URL,
            "страница редактирования содержания",
            on_browser_restart=ensure_guards,
        )
        html = ensure_editor_authentication(
            session,
            html,
            EDIT_URL,
            on_browser_restart=ensure_guards,
        )
        html = ensure_editor_static_assets_ready(session, html)
    except pytest.skip.Exception as exc:
        _EDITOR_PAGE_CACHE["skip_reason"] = str(exc)
        raise

    if html_shows_checked_content_lock(html):
        reason = (
            "test fixture unavailable: выбранная книга уже находится в состоянии "
            "'Содержание проверено', поэтому LiveLib скрывает editing controls"
        )
        _EDITOR_PAGE_CACHE["skip_reason"] = reason
        pytest.skip(reason)

    _EDITOR_PAGE_CACHE["html"] = html
    return html


def test_editor_page_opens_and_exposes_content_surface(
    editor_browser, editor_html, request
):
    """Проверяет открытие edit page и read-only extraction существующих строк."""
    session, mutation_requests, blocked_requests, _ensure_guards = editor_browser

    with artifacts_on_failure(request, session, EDIT_URL, editor_html):
        soup = BeautifulSoup(editor_html, "html.parser")
        page = session.page
        problems = []

        if not soup.find("h1"):
            problems.append("на странице редактирования отсутствует заголовок h1")
        if not soup.select_one("#content-add"):
            problems.append("в HTML отсутствует кнопка #content-add")
        if not _is_visible(page.locator("#content-add")):
            problems.append("кнопка #content-add не видна на странице редактирования")
        if not soup.select_one("#content-table"):
            problems.append("отсутствует tbody #content-table")
        if not soup.select_one("#content-table-inner"):
            problems.append("отсутствует контейнер #content-table-inner")
        if not soup.select_one("a[onclick*='contents_check']"):
            problems.append("отсутствует контроль подтверждения содержания contents_check")

        rows = _content_reader(session).read_existing_rows()
        dom_row_count = page.locator(ROW_SELECTOR).count()
        if not isinstance(rows, list):
            problems.append("read_existing_rows вернул не список")
        else:
            if len(rows) != dom_row_count:
                problems.append(
                    "read_existing_rows не совпадает с числом DOM rows: "
                    f"{len(rows)} != {dom_row_count}"
                )
            for index, row in enumerate(rows[:20]):
                if not row.get("content_id"):
                    problems.append(f"строка {index} не содержит content_id")
                if "is_section" not in row or "position" not in row:
                    problems.append(f"строка {index} не содержит обязательные поля")
                if row.get("work_id") and not re.fullmatch(r"\d+", str(row["work_id"])):
                    problems.append(f"строка {index} содержит некорректный work_id")

        assert not problems, "external compatibility regression: " + "; ".join(problems)

    assert_no_mutation_requests(mutation_requests)
    assert_no_blocked_mutation_requests(blocked_requests)


def test_editor_popup_search_and_close_without_save(editor_browser, editor_html, request):
    """Открывает popup, выполняет поиск произведения и закрывает popup без записи."""
    session, mutation_requests, blocked_requests, _ensure_guards = editor_browser

    with artifacts_on_failure(request, session, EDIT_URL, editor_html):
        page = session.page
        editor = _content_reader(session)
        rows = editor.read_existing_rows()
        query = _choose_search_query(rows)

        add_button = page.locator("#content-add")
        add_button.first.wait_for(state="visible", timeout=5000)
        ensure_editor_runtime_or_skip(page, timeout=10000)
        add_button.first.click()

        work_radio = wait_for_editor_popup_or_skip(page, timeout=8000)

        problems = []
        if page.locator("#content0").count() == 0:
            problems.append("отсутствует popup container #content0")
        if page.locator("a.a-close").count() == 0:
            problems.append("в popup отсутствует close link a.a-close")
        if page.locator("input[name='content\\[is_section\\]'][value='1']").count() == 0:
            problems.append("отсутствует radio типа 'Не произведение'")
        if page.locator("#search-work").count() == 0:
            problems.append("отсутствует поле поиска #search-work")
        if page.locator("#searchbtn").count() == 0:
            problems.append("отсутствует кнопка поиска #searchbtn")
        if page.locator("input[name='btn_save']").count() == 0:
            problems.append("отсутствует save control input[name='btn_save']")
        assert not problems, "external compatibility regression: " + "; ".join(problems)

        work_radio.first.check()
        search_input = page.locator("#search-work")
        search_input.first.wait_for(state="visible", timeout=5000)
        search_input.first.fill(query)
        page.locator("#searchbtn").first.click()

        options = page.locator(WORK_OPTION_SELECTOR)
        options.first.wait_for(state="attached", timeout=10000)
        option_count = options.count()
        assert option_count > 0, (
            "external compatibility regression: поиск произведения не вернул "
            f"ни одного результата для запроса {query!r}"
        )

        invalid_options = []
        for index in range(min(option_count, 8)):
            value = options.nth(index).get_attribute("data-value") or ""
            text = (options.nth(index).text_content() or "").strip()
            if not re.fullmatch(r"\d+", value):
                invalid_options.append(f"{index}: value={value!r}")
            if not text:
                invalid_options.append(f"{index}: пустой текст")
        assert not invalid_options, (
            "external compatibility regression: повреждены result options: "
            + ", ".join(invalid_options)
        )

        close_button = page.locator("#add-contents-popup a.a-close")
        close_button.first.wait_for(state="attached", timeout=3000)
        close_button.first.dispatch_event("click")
        page.wait_for_timeout(500)
        popup_html = page.locator("#content0").inner_html()
        assert not popup_html.strip() or not _is_visible(close_button), (
            "popup не был закрыт после безопасного close action"
        )

    assert_no_mutation_requests(mutation_requests)
    assert_no_blocked_mutation_requests(blocked_requests)

def test_popup_adapter_readonly_search_flow(editor_browser, editor_html, request):
    """Live readonly проверка нового adapter `ContentEditorPopup` (LLC-044):
    open/search/collect/close на реальном LiveLib без save/delete."""
    from livelib_compare.infrastructure.content_editor_popup import (
        ContentEditorPopup,
    )

    session, mutation_requests, blocked_requests, _ensure_guards = editor_browser

    with artifacts_on_failure(request, session, EDIT_URL, editor_html):
        page = session.page
        editor = _content_reader(session)
        rows = editor.read_existing_rows()
        query = _choose_search_query(rows)

        popup = ContentEditorPopup(page)
        assert popup.is_open() is False

        ensure_editor_runtime_or_skip(page, timeout=10000)
        popup.open()
        assert popup.is_open() is True

        popup.select_type_existing_work()
        popup.type_search_query(query)
        popup.submit_search()
        options = popup.collect_options()
        assert options, "search не вернул ни одной option"
        work_options = [o for o in options if o.is_work]
        assert work_options, "search не вернул ни одной linked work option"
        for option in work_options[:5]:
            assert option.value.isdigit()
            assert option.label.strip()

        popup.close()
        assert popup.is_open() is False

    assert_no_mutation_requests(mutation_requests)
    assert_no_blocked_mutation_requests(blocked_requests)

