"""Offline mocked tests parallel tabs orchestration (LLC-046)."""

import threading
from queue import Queue

import pytest

import parsers

pytestmark = pytest.mark.offline


class FakeTab:
    """Минимальный tab double: навигация/content/cleanup без браузера."""

    def __init__(self):
        self.goto_calls = []
        self.closed = False

    def goto(self, url, timeout=None, wait_until=None):
        assert wait_until == "commit"
        self.goto_calls.append(url)

    def wait_for_timeout(self, ms):
        pass

    def close(self):
        self.closed = True

    def is_closed(self):
        return self.closed


class FakeSession:
    """Session double уровня Browser Adapter: create_tab/close_tab."""

    def __init__(self, n_tabs=None, fail_tabs=False):
        self.n_tabs = n_tabs or 100
        self.fail_tabs = fail_tabs
        self.tabs = []

    def create_tab(self):
        if self.fail_tabs or len(self.tabs) >= self.n_tabs:
            raise RuntimeError("tab limit")
        tab = FakeTab()
        self.tabs.append(tab)
        return tab


@pytest.fixture
def log_queue():
    return Queue()


@pytest.fixture
def patch_extraction(monkeypatch):
    """Extraction отделена от orchestration — фиксируем детерминированный mapping."""
    monkeypatch.setattr(parsers, "_collect_tab_html", lambda tab, url, log_queue: f"<html>{url}</html>")
    monkeypatch.setattr(
        parsers,
        "_parse_edition_html",
        lambda html, url: {"url": url, "label": "test", "contents": [], "html": html},
    )


def _urls(n):
    return [f"https://www.livelib.ru/book/{i}" for i in range(1, n + 1)]


def test_parallel_batching_respects_max_parallel_tabs(monkeypatch, log_queue, patch_extraction):
    """Количество tabs ограничено MAX_PARALLEL_TABS; URLs обрабатываются батчами."""
    monkeypatch.setattr(parsers, "MAX_PARALLEL_TABS", 3)
    sess = FakeSession()
    cancel = threading.Event()

    results = parsers._parallel_fetch_editions(sess, _urls(7), log_queue, cancel)

    assert len(sess.tabs) == 3  # tabs создаются один раз и переиспользуются
    assert len(results) == 7
    # порядок результатов совпадает с порядком urls
    assert [r["url"] for r in results] == _urls(7)
    # cleanup: все tabs закрыты после завершения
    assert all(t.closed for t in sess.tabs)


def test_single_url_uses_sequential_path(log_queue, patch_extraction):
    sess = FakeSession()
    results = parsers._parallel_fetch_editions(sess, _urls(1), log_queue, threading.Event())
    assert len(results) == 1
    assert sess.tabs == []  # parallel tabs не создаются для одного url


def test_cancellation_stops_before_next_batch(monkeypatch, log_queue, patch_extraction):
    monkeypatch.setattr(parsers, "MAX_PARALLEL_TABS", 2)
    sess = FakeSession()
    cancel = threading.Event()

    original_collect = parsers._collect_tab_html
    calls = []

    def collect_and_cancel(tab, url, lq):
        calls.append(url)
        if len(calls) == 2:
            cancel.set()  # отмена после первого батча
        return "<html>x</html>"

    monkeypatch.setattr(parsers, "_collect_tab_html", collect_and_cancel)
    results = parsers._parallel_fetch_editions(sess, _urls(6), log_queue, cancel)
    assert len(results) < 6  # следующие батчи не запущены
    assert all(t.closed for t in sess.tabs)  # cleanup даже при cancel


def test_tab_creation_failure_falls_back_to_sequential(log_queue, patch_extraction):
    sess = FakeSession(fail_tabs=True)
    results = parsers._parallel_fetch_editions(sess, _urls(2), log_queue, threading.Event())
    assert len(results) == 2
    logs = []
    while not log_queue.empty():
        logs.append(log_queue.get())
    assert any("последовательному" in str(m) or "вкладку" in str(m) for m in logs)


def test_navigation_failure_produces_error_edition(log_queue, monkeypatch):
    class FailNavTab(FakeTab):
        def goto(self, url, timeout=None, wait_until=None):
            raise RuntimeError("nav fail")

    sess = FakeSession()
    # подменяем create_tab на failing tab
    def create_fail_tab():
        tab = FailNavTab()
        sess.tabs.append(tab)
        return tab

    sess.create_tab = create_fail_tab
    results = parsers._parallel_fetch_editions(sess, _urls(2), log_queue, threading.Event())
    assert len(results) == 2
    assert all("error" in r or r.get("label") for r in results)


def test_orchestration_uses_managed_browser_session():
    """DoD: run_* workflows создают sessions через Browser Adapter."""
    import inspect

    import re

    src = inspect.getsource(parsers)
    assert "ManagedBrowserSession(log_queue)" in src
    # raw BrowserSession не должен использоваться как constructor (Managed prefix — ок)
    assert not re.search(r"(?<!Managed)BrowserSession\(log_queue\)", src)
