"""Contract tests research_items background workflow (LLC-049).

Перепоиск переведён на HTTP-каскад (без браузера — 20.12.2026): тот же
`_search_item_cascade`, что и в премодерационном поиске, — результаты
перепоиска согласованы с первоначальным поиском.
"""

import threading
from queue import Queue

import pytest

import content_editor
from livelib_compare.application import series_workflows
from livelib_compare.infrastructure import work_search_http

pytestmark = pytest.mark.offline


@pytest.fixture
def fake_http(monkeypatch):
    state = {"queries": [], "responses": {}, "fail_on": set()}

    def fake_searchwork(query, session, log_queue=None):
        state["queries"].append(query)
        if query in state["fail_on"]:
            raise RuntimeError("search crashed")
        return state["responses"].get(query, ([], 0))

    monkeypatch.setattr(
        series_workflows, "fetch_livelib_session_data",
        lambda: ([{"name": "x", "value": "y"}], "UA-test"),
    )
    monkeypatch.setattr(work_search_http, "make_session", lambda cookies, user_agent="": object())
    monkeypatch.setattr(work_search_http, "searchwork", fake_searchwork)
    monkeypatch.setattr(work_search_http, "_warmup", lambda session: None)
    monkeypatch.setattr(
        work_search_http, "fetch_book_authors", lambda url, session: ["Лев Толстой"]
    )
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    return state


def _run(items):
    log_queue = Queue()
    holder = {}
    cancel = threading.Event()
    content_editor.run_research_items(
        "https://www.livelib.ru/book/1", items, log_queue, holder, cancel
    )
    return holder, log_queue


def _hit(title, author="Лев Толстой", wid="555"):
    return {"text": f"{author}. «{title}», роман", "value": wid}


def test_logical_result_preserved(fake_http):
    """Logical result: mapping str(idx) → {options, best_match} — как legacy sync."""
    fake_http["responses"]["Рассказ"] = ([_hit("Рассказ")], 1)
    holder, _ = _run([{"idx": 3, "search_title": "Рассказ", "author": "Лев Толстой"}])
    results = holder["research_results"]
    assert "3" in results
    assert results["3"]["best_match"]["value"] == "555"
    assert len(results["3"]["options"]) <= 5


def test_research_uses_http_cascade_not_browser():
    """DoD structural: перепоиск не использует браузер — тот же HTTP-каскад,
    что и премодерационный поиск, иначе результаты разойдутся."""
    import inspect

    src = inspect.getsource(content_editor.run_research_items)
    assert "ContentEditor(" not in src
    assert "search_and_score" not in src
    assert "_search_item_cascade" in src


def test_empty_search_title_skipped(fake_http):
    holder, _ = _run([{"idx": 1, "search_title": ""}])
    assert holder["research_results"]["1"] == {"options": [], "best_match": None}
    assert fake_http["queries"] == []


def test_cancellation_breaks_loop(fake_http):
    """Research отменяется через cancel_event — требование DoD."""
    cancel = threading.Event()
    cancel.set()
    log_queue = Queue()
    holder = {}
    content_editor.run_research_items(
        "https://www.livelib.ru/book/1",
        [{"idx": 0, "search_title": "A"}, {"idx": 1, "search_title": "B"}],
        log_queue,
        holder,
        cancel,
    )
    assert holder["research_results"] == {}  # ни один item не обработан


def test_result_written_even_without_cookies(monkeypatch):
    """Polling contract: ключ research_results появляется даже при failure."""
    monkeypatch.setattr(series_workflows, "fetch_livelib_session_data", lambda: ([], ""))
    import time

    monkeypatch.setattr(time, "sleep", lambda s: None)
    holder, log_queue = _run([{"idx": 0, "search_title": "A"}])
    assert holder["research_results"] == {}
    logs = []
    while not log_queue.empty():
        logs.append(log_queue.get())
    assert "__DONE__" in logs


def test_error_in_one_item_does_not_stop_others(fake_http):
    """Ошибка одного item → empty result для него, остальные обрабатываются."""
    fake_http["responses"]["OK"] = ([_hit("OK")], 1)
    fake_http["fail_on"].add("FAIL")
    holder, _ = _run(
        [{"idx": 0, "search_title": "FAIL"}, {"idx": 1, "search_title": "OK"}]
    )
    assert holder["research_results"]["0"] == {"options": [], "best_match": None, "poem": None}
    assert holder["research_results"]["1"]["best_match"] is not None
