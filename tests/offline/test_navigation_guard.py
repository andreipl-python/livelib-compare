"""Offline tests anti-bot/navigation guard с diagnostics events (LLC-042)."""

import threading
from queue import Queue

import pytest

from livelib_compare.infrastructure.navigation_guard import (
    CaptchaRequired,
    NavigationGuard,
    detect_challenge_kind,
    is_blocked_html,
    is_redirect_page,
)

pytestmark = pytest.mark.offline


class FakePage:
    """Scripted Playwright page: отдаёт заранее заданную последовательность HTML."""

    def __init__(self, html_sequence, url="https://www.livelib.ru/book/1"):
        self._sequence = list(html_sequence)
        self.url = url
        self.goto_calls = []
        self.reload_count = 0

    def goto(self, url, timeout=None, wait_until=None):
        self.goto_calls.append(url)

    def content(self):
        if len(self._sequence) > 1:
            return self._sequence.pop(0)
        return self._sequence[0] if self._sequence else ""

    def wait_for_timeout(self, ms):
        pass

    def wait_for_load_state(self, state, timeout=None):
        pass

    def reload(self, wait_until=None, timeout=None):
        self.reload_count += 1


BLOCKED_DDOS = "<html>ddos-guard check ddg-captcha</html>"
BLOCKED_RATELIMIT = "<html>ratelimitcaptcha page</html>"
REDIRECT = "<html>перенаправление на сайт, подождите</html>"
OK_HTML = "<html><body>нормальная страница книги</body></html>"


def make_guard(events):
    def record(payload):
        events.append(payload)

    return NavigationGuard(Queue(), record_event=record)


def test_clean_page_no_events_no_retries():
    events = []
    guard = make_guard(events)
    page = FakePage([OK_HTML])
    html = guard.fetch(page, "https://www.livelib.ru/book/1")
    assert html == OK_HTML
    assert events == []
    assert page.reload_count == 0


def test_ddos_headless_recovery_emits_event_with_duration():
    events = []
    guard = make_guard(events)
    # первый content — challenge, после reload retries — чистая страница
    page = FakePage([BLOCKED_DDOS, BLOCKED_DDOS, OK_HTML, OK_HTML, OK_HTML])
    html = guard.fetch(page, "https://www.livelib.ru/book/1", interactive=False)
    assert html == OK_HTML
    assert len(events) == 1
    event = events[0]
    assert event["type"] == "browser.antibot"
    assert event["stage"] == "ddos_guard"
    assert event["result"] == "recovered"
    assert event["context"]["recovery"] == "auto_retry"
    assert event["context"]["interactive"] is False
    assert event["duration_ms"] >= 0


def test_ddos_headless_exhausted_raises_and_emits_failed():
    events = []
    guard = make_guard(events)
    page = FakePage([BLOCKED_DDOS] * 30)
    with pytest.raises(CaptchaRequired):
        guard.fetch(page, "https://www.livelib.ru/book/1", interactive=False)
    assert events[-1]["result"] == "failed"
    assert events[-1]["stage"] == "ddos_guard"


def test_ratelimit_interactive_nudges_when_content_clean_but_url_stuck():
    """Инцидент 22.12.2026: rate-limit истёк сам, captcha-URL отдаёт
    нормальную страницу без редиректа — URL-признак «ratelimitcaptcha»
    держит цикл ожидания вечно, хотя контент здоров. Страж обязан сам
    перезагрузить страницу (ровно то, что пользователь делал руками)
    и выйти из ожидания, когда URL отпускает."""
    events = []
    guard = make_guard(events)

    class StuckUrlPage(FakePage):
        def __init__(self):
            big = "<html><body>" + "нормальный контент страницы поиска " * 2000 + "</body></html>"
            super().__init__([big] * 60, url="https://www.livelib.ru/ratelimitcaptcha")
            self._big = big

        def reload(self, wait_until=None, timeout=None):
            super().reload(wait_until=wait_until, timeout=timeout)
            # после перезагрузки сервер отпускает URL — как в боевом инциденте
            self.url = "https://www.livelib.ru/"

    page = StuckUrlPage()
    html = guard.fetch(page, "https://www.livelib.ru/ratelimitcaptcha", interactive=True)
    assert page.reload_count >= 1, "страж обязан перезагрузить застрявшую страницу сам"
    assert "нормальный контент" in html
    assert events[-1]["stage"] == "ratelimit_captcha"
    assert events[-1]["result"] == "recovered"


def test_ratelimit_headless_raises_immediately():
    events = []
    guard = make_guard(events)
    page = FakePage([BLOCKED_RATELIMIT] * 5, url="https://www.livelib.ru/ratelimitcaptcha")
    with pytest.raises(CaptchaRequired):
        guard.fetch(page, "https://www.livelib.ru/book/1", interactive=False)
    assert events[-1]["stage"] == "ratelimit_captcha"
    assert events[-1]["result"] == "failed"


def test_cancel_during_ddos_emits_cancelled():
    events = []
    cancel = threading.Event()
    cancel.set()  # отмена до начала retries
    guard = make_guard(events)
    page = FakePage([BLOCKED_DDOS] * 10)
    guard.fetch(page, "https://www.livelib.ru/book/1", interactive=False, cancel_event=cancel)
    assert events[-1]["result"] == "cancelled"


def test_js_redirect_recovery_emits_event():
    events = []
    guard = make_guard(events)
    page = FakePage([REDIRECT, REDIRECT, OK_HTML, OK_HTML])
    html = guard.fetch(page, "https://www.livelib.ru/book/1")
    assert html == OK_HTML
    redirect_events = [e for e in events if e["stage"] == "js_redirect"]
    assert len(redirect_events) == 1
    assert redirect_events[0]["result"] == "recovered"


def test_events_contain_no_urls_or_secrets():
    events = []
    guard = make_guard(events)
    page = FakePage([BLOCKED_DDOS, OK_HTML, OK_HTML, OK_HTML])
    guard.fetch(page, "https://www.livelib.ru/book/1008005947-secret-slug", interactive=False)
    assert events
    import json

    blob = json.dumps(events, ensure_ascii=False)
    assert "1008005947" not in blob
    assert "secret" not in blob
    assert "livelib.ru/book" not in blob


def test_recorder_failure_does_not_break_navigation():
    def bad_record(payload):
        raise RuntimeError("store unavailable")

    guard = NavigationGuard(Queue(), record_event=bad_record)
    page = FakePage([BLOCKED_DDOS, OK_HTML, OK_HTML, OK_HTML])
    html = guard.fetch(page, "https://www.livelib.ru/book/1", interactive=False)
    assert html == OK_HTML  # navigation не сломана diagnostics


def test_detection_primitives():
    assert is_blocked_html(BLOCKED_DDOS)
    assert is_blocked_html(BLOCKED_RATELIMIT)
    assert not is_blocked_html(OK_HTML)
    assert not is_blocked_html("")
    assert is_redirect_page(REDIRECT)
    assert not is_redirect_page(OK_HTML)
    assert detect_challenge_kind(BLOCKED_DDOS) == "ddos_guard"
    assert detect_challenge_kind(BLOCKED_RATELIMIT) == "ratelimit_captcha"
    assert detect_challenge_kind(OK_HTML) is None


def test_browser_module_delegates_to_guard():
    """Публичный contract browser.py сохранён: fetch_page использует guard,
    CaptchaRequired — тот же класс (identity)."""
    import browser as browser_module

    from livelib_compare.infrastructure import navigation_guard

    assert browser_module.CaptchaRequired is navigation_guard.CaptchaRequired
    assert browser_module._is_blocked_html(BLOCKED_DDOS) is True
    assert browser_module._is_redirect_page(REDIRECT) is True
