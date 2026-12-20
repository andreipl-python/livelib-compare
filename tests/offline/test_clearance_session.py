"""Тесты самолечения ddos-guard clearance в HTTP-поиске."""
import sys

import pytest

sys.path.insert(0, 'Base')

pytestmark = pytest.mark.offline

import livelib_compare.infrastructure.work_search_http as wh


class FakeQueue:
    def __init__(self):
        self.messages = []

    def put(self, msg):
        self.messages.append(msg)


def _fail(status):
    err = wh.WorkSearchError(f"HTTP {status}", "HTTP " + str(status))
    err.status = status
    raise err


def test_retry_after_refresh(monkeypatch):
    """404 → браузерное обновление clearance → повторная попытка успешна."""
    log = FakeQueue()
    monkeypatch.setattr(wh, "refresh_clearance_via_browser", lambda *a: True)
    monkeypatch.setattr(
        "livelib_compare.application.series_workflows.fetch_livelib_cookies",
        lambda: {"c": "1"},
    )
    monkeypatch.setattr(wh, "make_session", lambda cookies: "new_session")

    cs = wh.ClearanceSession("old_session", log, max_refreshes=1)
    calls = []

    def fn(session):
        calls.append(session)
        if len(calls) == 1:
            _fail(404)
        return "ok"

    assert cs.run_with_retry(fn) == "ok"
    assert calls == ["old_session", "new_session"]
    assert any("ddos-guard" in m for m in log.messages)


def test_retry_despite_refresh_failure(monkeypatch):
    """Неудачный/упавший refresh НЕ отменяет retry: cookies могут оказаться
    свежими даже при нештатном завершении — инцидент 21.12.2026: проверка
    фактически прошла, пользователь закрыл окно, а retry не выполнился
    и пункт ложно пометился «не найдено»."""
    log = FakeQueue()

    def boom(*a):
        raise RuntimeError("Target page, context or browser has been closed")

    monkeypatch.setattr(wh, "refresh_clearance_via_browser", boom)
    monkeypatch.setattr(
        "livelib_compare.application.series_workflows.fetch_livelib_cookies",
        lambda: {"c": "1"},
    )
    monkeypatch.setattr(wh, "make_session", lambda cookies: "new_session")

    cs = wh.ClearanceSession("old", log, max_refreshes=1)
    calls = []

    def fn(session):
        calls.append(session)
        if len(calls) == 1:
            _fail(404)
        return "recovered"

    assert cs.run_with_retry(fn) == "recovered"
    assert calls == ["old", "new_session"]


def test_retry_failure_zeroes_budget(monkeypatch):
    """Retry после refresh тоже уперся в clearance — бюджет обнуляется:
    новые окна в рамках задачи бессмысленны."""
    log = FakeQueue()
    monkeypatch.setattr(wh, "refresh_clearance_via_browser", lambda *a: True)
    monkeypatch.setattr(
        "livelib_compare.application.series_workflows.fetch_livelib_cookies",
        lambda: {"c": "1"},
    )
    monkeypatch.setattr(wh, "make_session", lambda cookies: "new")

    cs = wh.ClearanceSession("old", log, max_refreshes=2)

    def fn(session):
        _fail(404)

    try:
        cs.run_with_retry(fn)
        assert False
    except wh.WorkSearchError:
        pass
    assert cs.refreshes_left == 0


def test_no_retry_for_other_errors(monkeypatch):
    """Ошибки без status (таймауты сети) не запускают браузерное лечение."""
    log = FakeQueue()
    refreshed = []
    monkeypatch.setattr(
        wh, "refresh_clearance_via_browser", lambda *a: refreshed.append(1) or True
    )
    cs = wh.ClearanceSession("s", log, max_refreshes=1)

    def fn(session):
        raise wh.WorkSearchError("network timeout", "network")

    try:
        cs.run_with_retry(fn)
        assert False
    except wh.WorkSearchError:
        pass
    assert refreshed == []


def test_refresh_budget_exhausts(monkeypatch):
    """Не более max_refreshes браузерных прохождений — защита от цикла."""
    log = FakeQueue()
    monkeypatch.setattr(wh, "refresh_clearance_via_browser", lambda *a: True)
    monkeypatch.setattr(
        "livelib_compare.application.series_workflows.fetch_livelib_cookies",
        lambda: {"c": "1"},
    )
    monkeypatch.setattr(wh, "make_session", lambda cookies: "s")

    cs = wh.ClearanceSession("s", log, max_refreshes=1)

    def fn(session):
        _fail(404)

    try:
        cs.run_with_retry(fn)
        assert False
    except wh.WorkSearchError:
        pass
