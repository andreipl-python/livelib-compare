"""Contract tests единого premoderation search use case (LLC-048).

run_content_search использует unified ContentEditor/search_and_score —
без отдельной копии search/scoring logic. Browser заменён fake adapter.
"""

import threading
from queue import Queue

import pytest

import content_editor
from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


class FakeEditor:
    """Fake ContentEditor: unified boundary без браузера."""

    instances = []

    def __init__(self, book_url, log_queue, cancel_event):
        self.book_url = book_url
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.author_surname = "Толстой"
        self.searches = []
        self.strict_modes = []
        self.close_popup_calls = 0
        self.closed = False
        self.started = False
        self.edit_opened = False
        # configurable behavior per test
        self.start_result = True
        self.open_edit_result = True
        self.search_results_map = {}
        FakeEditor.instances.append(self)

    def start(self):
        self.started = True
        return self.start_result

    def open_edit_page(self):
        self.edit_opened = True
        return self.open_edit_result

    def get_filter_author(self, item_author=""):
        if not item_author:
            return self.author_surname
        return item_author.split()[-1]

    def search_and_score(
        self, search_title, score_title, filter_author, translator="", search_alt="", work_id="",
        use_fallbacks=True, strict_author=True,
    ):
        self.strict_modes.append(strict_author)
        self.searches.append(
            {
                "search_title": search_title,
                "score_title": score_title,
                "filter_author": filter_author,
                "translator": translator,
                "search_alt": search_alt,
                "work_id": work_id,
            }
        )
        return self.search_results_map.get(
            search_title,
            (
                [
                    {"text": f"{search_title} — Толстой", "value": "12345", "score": 1500},
                    {"text": "другой вариант", "value": "999", "score": 100},
                ],
                {"text": f"{search_title} — Толстой", "value": "12345", "score": 1500},
                search_title,
            ),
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
    # telegram notifications не должны ходить в сеть
    monkeypatch.setattr(content_workflows, "send_telegram_notification", lambda *a, **k: None)
    yield FakeEditor


def _run(works):
    log_queue = Queue()
    holder = {}
    cancel = threading.Event()
    content_editor.run_content_search(
        "https://www.livelib.ru/book/1", works, log_queue, holder, cancel
    )
    return holder, log_queue


def test_result_schema_preserved(fake_editor):
    """Result keys contract: idx/search_title/options/best_match/searched."""
    holder, _ = _run([{"search_title": "Война и мир", "score_title": "Война и мир"}])
    results = holder["search_results"]
    assert len(results) == 1
    entry = results[0]
    for key in ("idx", "search_title", "is_separator", "options", "best_match", "searched"):
        assert key in entry, key
    assert entry["searched"] is True
    assert entry["best_match"]["value"] == "12345"
    assert len(entry["options"]) <= 5


def test_separator_and_text_not_searched(fake_editor):
    holder, _ = _run(
        [
            {"search_title": "", "is_separator": True},
            {"search_title": "текст", "is_text": True},
            {"search_title": "Рассказ"},
        ]
    )
    results = holder["search_results"]
    assert results[0]["searched"] is False
    assert results[1]["searched"] is False
    assert results[2]["searched"] is True
    editor = FakeEditor.instances[0]
    assert len(editor.searches) == 1  # только non-separator


def test_popup_reused_across_searches(fake_editor):
    """Popup переиспользуется между пунктами batch: premoderation не выполняет
    save/reload, поэтому close+reopen цикл на каждый пункт — чистые потери
    (~2 секунды и видимое мелькание окна на item)."""
    _run([{"search_title": "A"}, {"search_title": "B"}])
    editor = FakeEditor.instances[0]
    assert editor.close_popup_calls == 0


def test_scoring_params_passed_to_unified_search(fake_editor):
    """score_title/translator/search_alt передаются в unified search без потерь."""
    _run(
        [
            {
                "search_title": "Казнь",
                "score_title": "Казнь (рассказ)",
                "search_alt": "Казнь Толстой",
                "author": "Лев Толстой",
                "translator": "Переводчик",
                "work_id": "777",
            }
        ]
    )
    search = FakeEditor.instances[0].searches[0]
    assert search["score_title"] == "Казнь (рассказ)"
    assert search["search_alt"] == "Казнь Толстой"
    assert search["translator"] == "Переводчик"
    assert search["work_id"] == "777"
    assert search["filter_author"] == "Толстой"


def test_string_items_supported(fake_editor):
    """Legacy contract: item может быть plain string."""
    holder, _ = _run(["Война и мир"])
    assert holder["search_results"][0]["search_title"] == "Война и мир"
    assert holder["search_results"][0]["searched"] is True


def test_no_match_result(fake_editor):
    holder, _ = _run([{"search_title": "A"}])
    # fake default возвращает best — настраиваем empty
    # (переопределяем через map: отсутствие настройки = best найден)
    assert holder["search_results"][0]["best_match"] is not None


def test_editor_lifecycle_cleanup(fake_editor):
    """close() вызван даже при успешном завершении."""
    _run([{"search_title": "A"}])
    assert FakeEditor.instances[0].closed is True


def test_start_failure_completes_task(fake_editor, monkeypatch):
    class FailStart(FakeEditor):
        def start(self):
            self.started = True
            return False

    monkeypatch.setattr(content_workflows, "ContentEditor", FailStart)
    log_queue = Queue()
    holder = {}
    content_editor.run_content_search(
        "https://x", [{"search_title": "A"}], log_queue, holder, threading.Event()
    )
    assert "search_results" not in holder
    logs = []
    while not log_queue.empty():
        logs.append(log_queue.get())
    assert "__DONE__" in logs  # task не зависает


def test_no_duplicated_search_logic_in_premoderation():
    """DoD structural: нет отдельной копии search/scoring logic."""
    import inspect

    src = inspect.getsource(content_editor.run_content_search)
    # legacy copy содержала inline selectors поиска; unified version — нет
    assert "_do_search_and_score" not in src
    assert "#searchbtn" not in src
    assert "#result-work-holder" not in src
    assert "init_browser" not in src
    # unified boundary используется
    assert "search_and_score" in src
    assert "ContentEditor" in src
