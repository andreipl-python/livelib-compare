"""Автономные structural и behavioral проверки live-readonly редактора."""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
LIVE_DIR = ROOT / "tests" / "live" / "readonly"
EDITOR_TEST_FILE = LIVE_DIR / "test_editor_readonly.py"
EDITOR_SUPPORT_FILE = LIVE_DIR / "live_editor_support.py"
PUBLIC_SUPPORT_FILE = LIVE_DIR / "live_public_support.py"


def read_ast(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(LIVE_DIR))
    try:
        spec.loader.exec_module(module)
    finally:
        try:
            sys.path.remove(str(LIVE_DIR))
        except ValueError:
            pass
    return module


def test_editor_live_files_exist_and_use_readonly_marker():
    assert EDITOR_TEST_FILE.is_file()
    assert EDITOR_SUPPORT_FILE.is_file()
    text = EDITOR_TEST_FILE.read_text(encoding="utf-8")
    assert "pytestmark = pytest.mark.live_readonly" in text


def test_editor_live_suite_covers_required_contract():
    tree = read_ast(EDITOR_TEST_FILE)
    test_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }

    assert test_names == {
        "test_editor_page_opens_and_exposes_content_surface",
        "test_editor_popup_search_and_close_without_save",
        "test_popup_adapter_readonly_search_flow",
    }


def test_editor_configuration_is_explicit_and_persistent_auth_is_reused():
    text = EDITOR_SUPPORT_FILE.read_text(encoding="utf-8")

    assert 'DEFAULT_EDITOR_BOOK_URL = "https://www.livelib.ru/book/1008005947"' in text
    assert "LIVELIB_LIVE_EDITOR_BOOK_URL" in text
    assert "LIVELIB_LIVE_EDITOR_SEARCH_QUERY" in text
    assert "validate_editor_config" in text
    assert "session.start(interactive=False, persistent=True)" in text
    assert "session.start(interactive=True, persistent=True)" in text
    assert "Credentials из настроек приложения здесь не читаются" in text
    assert "def ensure_editor_authentication" in text
    assert "def wait_for_editor_popup_or_skip" in text
    assert "def ensure_editor_runtime_or_skip" in text
    assert "def editor_static_runtime_state" in text
    assert "войдите в LiveLib вручную" in text

    forbidden = ("get_credentials", "_login(", "input[type='password']", "pwd_input.fill")
    for token in forbidden:
        assert token not in text


def test_mutation_blocker_is_active_network_guard_not_only_observer():
    text = PUBLIC_SUPPORT_FILE.read_text(encoding="utf-8")

    assert "install_mutation_blocker" in text
    assert "route.abort()" in text
    assert "route.continue_()" in text
    assert "assert_no_blocked_mutation_requests" in text
    assert "STATE_CHANGING_METHODS" in text
    assert "MUTATION_BLOCK_PATH_RE" in text
    for endpoint in ("save", "delete", "move", "reorder", "check", "update", "sort"):
        assert endpoint in text


def test_mutation_classifier_blocks_writes_and_allows_readonly_search():
    support = load_module(PUBLIC_SUPPORT_FILE, "live_public_support_editor_offline")

    for method, url in (
        ("GET", "https://www.livelib.ru/content/delete/4571905"),
        ("GET", "https://www.livelib.ru/content/save"),
        ("POST", "https://www.livelib.ru/content/save"),
        ("POST", "https://www.livelib.ru/content/reorder"),
        ("GET", "https://www.livelib.ru/contents/check"),
        ("POST", "https://www.livelib.ru/content/update"),
    ):
        assert support.is_blocked_mutation_request(method, url), (method, url)

    for method, url in (
        ("GET", "https://www.livelib.ru/content/get/0/1002671854"),
        ("POST", "https://www.livelib.ru/content/get/0/1002671854"),
        ("POST", "https://www.livelib.ru/content/search"),
        ("POST", "https://www.livelib.ru/content/searchwork"),
        ("POST", "https://www.livelib.ru/content/index"),
        ("GET", "https://www.livelib.ru/book/1002671854/contents"),
        ("POST", "https://posthog.livelib.ru/content/save"),
    ):
        assert not support.is_blocked_mutation_request(method, url), (method, url)


def test_mutation_blocker_aborts_write_before_send_and_allows_search():
    support = load_module(PUBLIC_SUPPORT_FILE, "live_public_support_guard_offline")

    class FakeRequest:
        def __init__(self, method, url):
            self.method = method
            self.url = url

    class FakeRoute:
        def __init__(self, method, url):
            self.request = FakeRequest(method, url)
            self.aborted = False
            self.continued = False

        def abort(self):
            self.aborted = True

        def continue_(self):
            self.continued = True

    class FakePage:
        def __init__(self):
            self.handlers = []

        def route(self, pattern, handler):
            self.handlers.append((pattern, handler))

    page = FakePage()
    blocked = []
    support.install_mutation_blocker(page, blocked)
    assert len(page.handlers) == 1
    assert page.handlers[0][0] == "**/*"

    handler = page.handlers[0][1]
    write_route = FakeRoute("GET", "https://www.livelib.ru/content/delete/123")
    handler(write_route)
    assert write_route.aborted
    assert not write_route.continued
    assert blocked == [
        {
            "method": "GET",
            "url": "https://www.livelib.ru/content/delete/123",
            "blocked": True,
            "reason": "mutation network guard",
        }
    ]

    search_route = FakeRoute("POST", "https://www.livelib.ru/content/search")
    handler(search_route)
    assert search_route.continued
    assert not search_route.aborted
    assert len(blocked) == 1


def test_editor_tests_do_not_click_save_delete_reorder_or_result_options():
    text = EDITOR_TEST_FILE.read_text(encoding="utf-8")
    tree = ast.parse(text)

    clicked_segments = []
    checked_segments = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            segment = ast.get_source_segment(text, node) or ""
            if node.func.attr == "click":
                clicked_segments.append(segment)
            if node.func.attr == "check":
                checked_segments.append(segment)

    forbidden_click_tokens = (
        "btn_save",
        "contents_check",
        "select-option",
        "drag_content",
        "/content/delete",
        "current-select-work",
    )
    for segment in clicked_segments:
        for token in forbidden_click_tokens:
            assert token not in segment, segment

    assert "add_button.first.click()" in text
    assert "page.locator(\"#searchbtn\").first.click()" in text
    assert 'close_button.first.dispatch_event("click")' in text
    assert checked_segments == ["work_radio.first.check()"]


def test_editor_popup_flow_reinstalls_guards_and_asserts_no_writes():
    text = EDITOR_TEST_FILE.read_text(encoding="utf-8")

    assert "install_editor_network_guards" in text
    assert "on_browser_restart=ensure_guards" in text
    assert "ensure_editor_runtime_or_skip(page, timeout=10000)" in text
    assert "assert_no_mutation_requests(mutation_requests)" in text
    assert "assert_no_blocked_mutation_requests(blocked_requests)" in text
    assert "WORK_OPTION_SELECTOR" in text
    assert ".first.fill(query)" in text
    assert 'close_button.first.dispatch_event("click")' in text


def test_editor_support_helpers_are_deterministic_offline():
    support = load_module(EDITOR_SUPPORT_FILE, "live_editor_support_offline")

    assert (
        support.editor_contents_url("https://www.livelib.ru/book/1002671854")
        == "https://www.livelib.ru/book/1002671854/contents"
    )
    assert (
        support.editor_contents_url("https://www.livelib.ru/book/1002671854/contents?x=1")
        == "https://www.livelib.ru/book/1002671854/contents"
    )
    assert (
        support.editor_contents_url(
            "https://www.livelib.ru/book/1008005947-morskie-istorii-rasskazy-boris-zhitkov"
        )
        == "https://www.livelib.ru/book/1008005947/contents"
    )
    assert support.html_has_authentication_marker("<a>Выйти</a>")
    assert support.html_has_authentication_marker("<a href='/logout'>logout</a>")
    assert support.html_has_anonymous_marker("<a>Войти</a>")
    assert not support.html_has_anonymous_marker("<a>Войти</a><a>Выйти</a>")
    checked = '<a class="action checked" onclick="contents_check(this, 1)">x</a>'
    unchecked = '<a class="action" onclick="contents_check(this, 1)">x</a>'
    assert support.html_shows_checked_content_lock(checked)
    assert not support.html_shows_checked_content_lock(unchecked)


def test_editor_static_cache_and_editor_guard_behavior(tmp_path, monkeypatch):
    support = load_module(EDITOR_SUPPORT_FILE, "live_editor_support_cache_offline")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    jquery_url = "https://s.livelib.ru/js/main/jquery-3.7.0.min.202612111112.js"
    advert_url = "https://s.livelib.ru/js/main/advert.20170821.js"
    body = b"/* original cached asset */" + b"x" * 2000
    assert support.write_cached_editor_static_asset(jquery_url, body) is not None
    assert support.read_cached_editor_static_asset(jquery_url) == body
    assert support.is_noncritical_editor_script(advert_url)
    assert not support.is_noncritical_editor_script(jquery_url)

    html = (
        "sload('add', 'https://s.livelib.ru/js/main/jquery-3.7.0.min.202612111112.js', "
        "{id:'jquery', after: 'advert'});"
    )
    assert jquery_url in support.extract_editor_static_script_urls(html)

    class FakeRequest:
        def __init__(self, method, url, resource_type="script"):
            self.method = method
            self.url = url
            self.resource_type = resource_type

    class FakeRoute:
        def __init__(self, method, url, resource_type="script"):
            self.request = FakeRequest(method, url, resource_type)
            self.aborted = False
            self.continued = False
            self.fulfilled = None

        def abort(self):
            self.aborted = True

        def continue_(self):
            self.continued = True

        def fulfill(self, **kwargs):
            self.fulfilled = kwargs

    class FakePage:
        def __init__(self):
            self.handlers = []
            self.events = []

        def route(self, pattern, handler):
            self.handlers.append((pattern, handler))

        def on(self, event, handler):
            self.events.append((event, handler))

    page = FakePage()
    mutation_requests = []
    blocked_requests = []
    support.install_editor_network_guards(page, mutation_requests, blocked_requests)
    assert page.handlers[0][0] == "**/*"
    assert any(event == "response" for event, _handler in page.events)
    handler = page.handlers[0][1]

    cached_route = FakeRoute("GET", jquery_url)
    handler(cached_route)
    assert cached_route.fulfilled["status"] == 200
    assert cached_route.fulfilled["body"] == body
    assert not cached_route.continued

    advert_route = FakeRoute("GET", advert_url)
    handler(advert_route)
    assert advert_route.fulfilled["status"] == 200
    assert not advert_route.continued

    write_route = FakeRoute("GET", "https://www.livelib.ru/content/delete/123")
    handler(write_route)
    assert write_route.aborted
    assert blocked_requests == [
        {
            "method": "GET",
            "url": "https://www.livelib.ru/content/delete/123",
            "blocked": True,
            "reason": "mutation network guard",
        }
    ]

    search_route = FakeRoute("POST", "https://www.livelib.ru/content/searchwork")
    handler(search_route)
    assert search_route.continued
    assert not search_route.aborted
    assert mutation_requests == []


def test_editor_support_has_no_network_calls_at_import_time():
    text = EDITOR_SUPPORT_FILE.read_text(encoding="utf-8")

    assert "pytestmark" not in text
    assert not ast_any_call_named(text, "fetch_editor_page")
    assert not ast_any_call_named(text, "make_editor_browser_session")


def ast_any_call_named(text, name):
    """Ищет вызов функции верхнего уровня в import-time коде."""
    tree = ast.parse(text)
    for node in tree.body:
        for child in ast.walk(node):
            if isinstance(child, ast.Call):
                func = child.func
                if isinstance(func, ast.Name) and func.id == name:
                    return True
    return False
