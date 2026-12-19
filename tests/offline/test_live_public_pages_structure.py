"""Автономные structural проверки live-readonly набора публичных страниц."""

import ast
import importlib.util
import queue
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
LIVE_FILE = ROOT / "tests" / "live" / "readonly" / "test_public_pages.py"
SUPPORT_FILE = ROOT / "tests" / "live" / "readonly" / "live_public_support.py"


def read_ast(path):
    return ast.parse(path.read_text(encoding="utf-8"))


def test_public_live_files_exist_and_artifacts_are_ignored():
    assert LIVE_FILE.is_file()
    assert SUPPORT_FILE.is_file()
    assert "tests/live/artifacts/" in (ROOT / ".gitignore").read_text(encoding="utf-8")


def test_default_public_urls_and_overrides_are_explicit():
    text = SUPPORT_FILE.read_text(encoding="utf-8")

    assert 'DEFAULT_BOOK_URL = "https://www.livelib.ru/book/1008368740"' in text
    assert 'DEFAULT_EDITION_URL = "https://www.livelib.ru/book/1002671854"' in text
    assert 'DEFAULT_AUTHOR_URL = "https://www.livelib.ru/author/22269/latest/paper"' in text
    for variable in (
        "LIVELIB_LIVE_BOOK_URL",
        "LIVELIB_LIVE_EDITION_URL",
        "LIVELIB_LIVE_AUTHOR_URL",
    ):
        assert variable in text
    assert "validate_public_urls" in text


def test_public_live_suite_covers_required_page_types():
    tree = read_ast(LIVE_FILE)
    test_names = {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_")
    }

    assert test_names == {
        "test_public_editions_page_contains_book_links_and_metadata",
        "test_public_edition_metadata_and_content_surface",
        "test_public_book_content_extraction_surface",
        "test_public_author_page_standard_list_and_metadata",
        "test_public_author_pagination_second_page",
    }


def test_public_live_tests_do_not_directly_use_editing_actions():
    tree = read_ast(LIVE_FILE)
    forbidden_methods = {"fill", "check", "type", "press", "select_option"}
    used = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in forbidden_methods:
                used.add(node.func.attr)

    assert not used, f"обнаружены прямые editing actions: {sorted(used)}"

    text = LIVE_FILE.read_text(encoding="utf-8")
    for forbidden in ("btn_save", "searchbtn", "content/save", "content/delete"):
        assert forbidden not in text


def test_failure_artifacts_and_blocked_classification_are_implemented():
    support_text = SUPPORT_FILE.read_text(encoding="utf-8")
    test_text = LIVE_FILE.read_text(encoding="utf-8")

    assert "CaptchaRequired" in support_text
    assert "pytest.skip" in support_text
    assert "write_failure_artifacts" in support_text
    assert "page.html" in support_text
    assert "summary.json" in support_text
    assert "artifacts_on_failure" in support_text
    assert test_text.count("artifacts_on_failure") >= 5


def test_mutation_observer_covers_known_write_endpoints():
    text = SUPPORT_FILE.read_text(encoding="utf-8")

    for marker in (
        "/content/save",
        "/content/delete",
        "/content/add",
        "/content/move",
        "/content/reorder",
    ):
        assert marker in text
    assert "install_mutation_observer" in text
    assert "assert_no_mutation_requests" in text


def test_captcha_manual_fallback_is_visible_nonpersistent_and_reobserved():
    support_text = SUPPORT_FILE.read_text(encoding="utf-8")
    test_text = LIVE_FILE.read_text(encoding="utf-8")

    assert "session.start(interactive=True, persistent=False)" in support_text
    assert "on_browser_restart" in support_text
    assert "interactive=session.interactive" in support_text
    assert "authenticated profile" in support_text
    assert "ensure_mutation_observer" in test_text
    assert "on_browser_restart=ensure_observer" in test_text


def test_live_file_has_readonly_marker_and_no_network_at_import_in_support():
    live_text = LIVE_FILE.read_text(encoding="utf-8")
    support_text = SUPPORT_FILE.read_text(encoding="utf-8")

    assert "pytestmark = pytest.mark.live_readonly" in live_text
    assert not re.search(r"^[\t ]*(?:\w+\s*=\s*)?fetch_public_page\(", support_text, re.M)
    assert not re.search(r"^[\t ]*(?:\w+\s*=\s*)?make_browser_session\(", support_text, re.M)


def load_support_module():
    spec = importlib.util.spec_from_file_location("live_public_support_offline", SUPPORT_FILE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_fetch_public_page_manual_captcha_fallback_uses_visible_nonpersistent_restart(monkeypatch):
    support = load_support_module()

    class FakeSession:
        def __init__(self):
            self.log_queue = queue.Queue()
            self.interactive = False
            self.page = object()
            self.start_calls = []

        def start(self, interactive=False, persistent=None):
            self.start_calls.append((interactive, persistent))
            self.interactive = interactive
            self.page = object()

    session = FakeSession()
    first_page = session.page
    fetch_calls = []

    def fake_fetch_page(page, url, log_queue, interactive=False, cancel_event=None):
        fetch_calls.append((page, interactive))
        if len(fetch_calls) == 1:
            raise support.CaptchaRequired("RateLimitCaptcha")
        return "<html><body>" + ("x" * 1100) + "</body></html>"

    restarted_pages = []
    monkeypatch.setattr(support, "fetch_page", fake_fetch_page)

    html = support.fetch_public_page(
        session,
        "https://www.livelib.ru/book/1008368740",
        "тестовая страница",
        on_browser_restart=lambda: restarted_pages.append(session.page),
    )

    assert html.startswith("<html>")
    assert session.start_calls == [(True, False)]
    assert restarted_pages == [session.page]
    assert fetch_calls == [(first_page, False), (session.page, True)]
