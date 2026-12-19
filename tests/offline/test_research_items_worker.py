"""Contract tests research_items background workflow (LLC-049)."""

import threading
from queue import Queue

import pytest

import content_editor
from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


class FakeEditor:
    instances = []

    def __init__(self, book_url, log_queue, cancel_event):
        self.book_url = book_url
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.author_surname = "Толстой"
        self.searches = []
        self.closed = False
        self.close_popup_calls = 0
        FakeEditor.instances.append(self)

    def start(self):
        return True

    def open_edit_page(self):
        return True

    def get_filter_author(self, item_author=""):
        return self.author_surname

    def search_and_score(self, search_title, score_title, filter_author, translator="", search_alt="", work_id="", use_fallbacks=True, strict_author=True):
        self.searches.append({"search_title": search_title, "use_fallbacks": use_fallbacks})
        return (
            [{"text": f"{search_title} — совпадение", "value": "555", "score": 1200}],
            {"text": f"{search_title} — совпадение", "value": "555", "score": 1200},
            search_title,
        )

    def close_popup(self):
        self.close_popup_calls += 1
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def close(self):
        self.closed = True


@pytest.fixture
def fake_editor(monkeypatch):
    FakeEditor.instances = []
    monkeypatch.setattr(content_workflows, "ContentEditor", FakeEditor)
    yield FakeEditor


def _run(items):
    log_queue = Queue()
    holder = {}
    cancel = threading.Event()
    content_editor.run_research_items(
        "https://www.livelib.ru/book/1", items, log_queue, holder, cancel
    )
    return holder, log_queue


def test_logical_result_preserved(fake_editor):
    """Logical result: mapping str(idx) → {options, best_match} — как legacy sync."""
    holder, _ = _run([{"idx": 3, "search_title": "Рассказ"}])
    results = holder["research_results"]
    assert "3" in results
    assert results["3"]["best_match"]["value"] == "555"
    assert len(results["3"]["options"]) <= 5


def test_single_search_without_fallbacks(fake_editor):
    """Research не использует fallback retries — legacy sync semantics."""
    _run([{"idx": 0, "search_title": "Казнь"}])
    search = FakeEditor.instances[0].searches[0]
    assert search["use_fallbacks"] is False


def test_empty_search_title_skipped(fake_editor):
    holder, _ = _run([{"idx": 1, "search_title": ""}])
    assert holder["research_results"]["1"] == {"options": [], "best_match": None}
    assert FakeEditor.instances[0].searches == []


def test_cancellation_breaks_loop(fake_editor):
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


def test_editor_cleanup_on_completion(fake_editor):
    _run([{"idx": 0, "search_title": "A"}])
    assert FakeEditor.instances[0].closed is True


def test_result_written_even_when_editor_start_fails(monkeypatch):
    """Polling contract: ключ research_results появляется даже при failure."""
    class FailStart(FakeEditor):
        def start(self):
            return False

    monkeypatch.setattr(content_workflows, "ContentEditor", FailStart)
    FakeEditor.instances = []
    holder, log_queue = _run([{"idx": 0, "search_title": "A"}])
    assert holder["research_results"] == {}
    logs = []
    while not log_queue.empty():
        logs.append(log_queue.get())
    assert "__DONE__" in logs


def test_error_in_one_item_does_not_stop_others(fake_editor, monkeypatch):
    """Legacy behavior: ошибка одного item → empty result для него, остальные обрабатываются."""
    original = FakeEditor.search_and_score

    def flaky(self, search_title, *args, **kwargs):
        if search_title == "FAIL":
            raise RuntimeError("search crashed")
        return original(self, search_title, *args, **kwargs)

    monkeypatch.setattr(FakeEditor, "search_and_score", flaky)
    holder, _ = _run(
        [{"idx": 0, "search_title": "FAIL"}, {"idx": 1, "search_title": "OK"}]
    )
    assert holder["research_results"]["0"] == {"options": [], "best_match": None}
    assert holder["research_results"]["1"]["best_match"] is not None
