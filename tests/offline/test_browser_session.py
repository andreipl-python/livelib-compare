"""Автономные проверки wiring режимов запуска BrowserSession."""

import queue

import pytest

import browser as browser_module
from browser import BrowserSession

pytestmark = pytest.mark.offline


class DummyPage:
    """Минимальный объект страницы для проверок режимов запуска без Playwright."""

    def __init__(self):
        self.listeners = []
        self.routes = []

    def on(self, event, callback):
        self.listeners.append((event, callback))

    def route(self, pattern, callback):
        self.routes.append((pattern, callback))


def test_browser_session_start_preserves_default_interactive_persistent_mode(monkeypatch):
    calls = []

    def fake_init_browser(log_queue, headless, persistent):
        calls.append((headless, persistent))
        return None, None, None, DummyPage()

    monkeypatch.setattr(browser_module, "init_browser", fake_init_browser)
    session = BrowserSession(queue.Queue())

    session.start(interactive=True)

    assert calls == [(False, True)]
    assert session.interactive is True


def test_browser_session_start_supports_visible_nonpersistent_manual_verification(monkeypatch):
    calls = []

    def fake_init_browser(log_queue, headless, persistent):
        calls.append((headless, persistent))
        return None, None, None, DummyPage()

    monkeypatch.setattr(browser_module, "init_browser", fake_init_browser)
    session = BrowserSession(queue.Queue())

    session.start(interactive=True, persistent=False)

    assert calls == [(False, False)]
    assert session.interactive is True


def test_browser_session_start_headless_default_remains_nonpersistent(monkeypatch):
    calls = []

    def fake_init_browser(log_queue, headless, persistent):
        calls.append((headless, persistent))
        return None, None, None, DummyPage()

    monkeypatch.setattr(browser_module, "init_browser", fake_init_browser)
    session = BrowserSession(queue.Queue())

    session.start(interactive=False)

    assert calls == [(True, False)]
    assert session.interactive is False
