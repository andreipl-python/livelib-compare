"""Offline mocked lifecycle tests infrastructure browser adapter (LLC-041)."""

import threading
from queue import Queue

import pytest

from livelib_compare.infrastructure.browser_adapter import ManagedBrowserSession

pytestmark = pytest.mark.offline


class FakePage:
    def __init__(self):
        self._closed = False
        self.handlers = {}

    def is_closed(self):
        return self._closed

    def close(self):
        self._closed = True

    def on(self, event, handler):
        self.handlers[event] = handler

    def evaluate(self, expr):
        return 2

    def content(self):
        return "<html>logout</html>"


class FakeContext:
    def __init__(self):
        self.pages = []

    def new_page(self):
        page = FakePage()
        self.pages.append(page)
        return page


@pytest.fixture
def fake_browser(monkeypatch):
    import browser as browser_module

    state = {"init_calls": [], "close_calls": []}

    def fake_init(log_queue, headless=True, persistent=False):
        state["init_calls"].append({"headless": headless, "persistent": persistent})
        return "PW", "BROWSER", FakeContext(), FakePage()

    def fake_close(pw, br):
        state["close_calls"].append((pw, br))

    monkeypatch.setattr(browser_module, "init_browser", fake_init)
    monkeypatch.setattr(browser_module, "close_browser", fake_close)
    monkeypatch.setattr(browser_module, "setup_page", lambda page: None)
    return state


def make_session():
    return ManagedBrowserSession(Queue())


def test_close_is_idempotent_and_safe_when_never_started():
    session = make_session()
    session.close()
    session.close()  # no exception
    assert session.session_state()["closed"] is True


def test_context_manager_guarantees_close_on_success(fake_browser):
    with make_session() as session:
        session.start()
        assert session.is_alive()
    assert fake_browser["close_calls"] == [("PW", "BROWSER")]
    assert session.session_state()["closed"] is True


def test_context_manager_guarantees_close_on_error(fake_browser):
    with pytest.raises(RuntimeError):
        with make_session() as session:
            session.start()
            raise RuntimeError("boom")
    assert fake_browser["close_calls"] == [("PW", "BROWSER")]
    assert session.page is None and session.browser is None


def test_tabs_tracked_and_closed_with_session(fake_browser):
    session = make_session()
    session.start()
    tab1 = session.create_tab()
    tab2 = session.create_tab()
    assert session.session_state()["open_tabs"] == 2
    session.close()
    assert tab1.is_closed() and tab2.is_closed()
    assert session.session_state()["open_tabs"] == 0


def test_close_tab_explicit_removes_from_tracking(fake_browser):
    session = make_session()
    session.start()
    tab = session.create_tab()
    session.close_tab(tab)
    assert tab.is_closed()
    assert session.session_state()["open_tabs"] == 0


def test_start_restarts_close_previous_browser(fake_browser):
    session = make_session()
    session.start()
    session.start()
    assert len(fake_browser["init_calls"]) == 2
    # предыдущий browser закрыт перед повторным init — нет утечки
    assert len(fake_browser["close_calls"]) == 1


def test_interactive_mode_uses_persistent_by_default(fake_browser):
    session = make_session()
    session.start(interactive=True)
    assert fake_browser["init_calls"][0] == {"headless": False, "persistent": True}
    session.close()


def test_headless_mode_non_persistent(fake_browser):
    session = make_session()
    session.start()
    assert fake_browser["init_calls"][0] == {"headless": True, "persistent": False}
    session.close()


def test_is_authenticated_positive_marker(fake_browser):
    session = make_session()
    session.start()
    assert session.is_authenticated() is True
    session.close()


def test_is_authenticated_false_without_page():
    assert make_session().is_authenticated() is False


def test_session_state_has_no_sensitive_data():
    session = make_session()
    state = session.session_state()
    assert set(state) == {"alive", "interactive", "closed", "open_tabs"}
    assert all(isinstance(v, (bool, int)) for v in state.values())


def test_captcha_fallback_preserves_interactive_semantics(fake_browser, monkeypatch):
    """Persistent/interactive режимы не упрощены: CaptchaRequired в headless
    вызывает restart interactive и повторный fetch."""
    import browser as browser_module

    calls = []

    def fake_fetch(pw_page, url, log_queue, interactive=False, cancel_event=None):
        calls.append(interactive)
        if not interactive:
            raise browser_module.CaptchaRequired("captcha")
        return "<html>ok</html>"

    monkeypatch.setattr(browser_module, "fetch_page", fake_fetch)
    session = make_session()
    session.start()
    result = session.fetch("https://www.livelib.ru/book/1")
    assert result == "<html>ok</html>"
    assert calls == [False, True]  # fallback в interactive
    session.close()


def test_captcha_in_interactive_reraises(fake_browser, monkeypatch):
    import browser as browser_module

    def fake_fetch(pw_page, url, log_queue, interactive=False, cancel_event=None):
        raise browser_module.CaptchaRequired("captcha")

    monkeypatch.setattr(browser_module, "fetch_page", fake_fetch)
    session = make_session()
    session.start(interactive=True)
    with pytest.raises(browser_module.CaptchaRequired):
        session.fetch("https://www.livelib.ru/book/1")
    session.close()


def test_cancel_event_passed_through_to_fetch_page(fake_browser, monkeypatch):
    import browser as browser_module

    seen = []

    def fake_fetch(pw_page, url, log_queue, interactive=False, cancel_event=None):
        seen.append(cancel_event)
        return "ok"

    monkeypatch.setattr(browser_module, "fetch_page", fake_fetch)
    session = make_session()
    session.start()
    cancel = threading.Event()
    session.fetch("https://www.livelib.ru/book/1", cancel_event=cancel)
    assert seen == [cancel]
    session.close()
