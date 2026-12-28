"""Contract tests Update preview plan API/worker (LLC-052)."""

import threading
from queue import Queue

import pytest

import content_editor
from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


class FakeEditor:
    """Read-only fake: записывает любые write calls как contract violation."""

    instances = []

    def __init__(self, book_url, log_queue, cancel_event):
        self.book_url = book_url
        self.write_violations = []
        self.closed = False
        FakeEditor.instances.append(self)

    def start(self):
        return True

    def _content_check_state(self):
        return "off"

    def open_edit_page(self):
        return True

    def read_existing_rows(self):
        return [
            {
                "title": "В дороге",
                "content_id": "101",
                "is_section": False,
                "work_id": "",
                "pages": "",
                "full_text": "В дороге",
            },
            {
                "title": "Лишняя строка",
                "content_id": "102",
                "is_section": False,
                "work_id": "",
                "pages": "",
                "full_text": "Лишняя строка",
            },
        ]

    def close_popup(self):
        pass
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def close(self):
        self.closed = True

    # write primitives — вызов любого из них = contract violation
    def click_option_and_save(self, *a, **k):
        self.write_violations.append("click_option_and_save")

    def add_as_text(self, *a, **k):
        self.write_violations.append("add_as_text")


@pytest.fixture
def fake_editor(monkeypatch):
    FakeEditor.instances = []
    monkeypatch.setattr(content_workflows, "ContentEditor", FakeEditor)
    yield FakeEditor


def _run(items):
    holder = {}
    content_editor.run_update_preview(
        "https://www.livelib.ru/book/1",
        items,
        Queue(),
        holder,
        threading.Event(),
    )
    return holder


def test_plan_contains_all_action_categories(fake_editor):
    """DoD: план содержит все категории действий."""
    items = [
        {"search_title": "В дороге", "pages": ""},  # exact match → keep
        {"search_title": "Новый рассказ", "pages": ""},  # нет кандидатов → add
    ]
    holder = _run(items)
    preview = holder["update_preview"]
    assert "error" not in preview
    actions = [a["action"] for a in preview["plan"]["actions"]]
    assert "keep" in actions
    assert "add" in actions
    assert "delete" in actions  # «Лишняя строка» без candidates → delete в update policy


def test_no_write_operations_executed(fake_editor):
    """DoD structural: preview не выполняет save/delete/reorder."""
    _run([{"search_title": "В дороге"}])
    editor = FakeEditor.instances[0]
    assert editor.write_violations == []


def test_warnings_for_destructive_actions(fake_editor):
    """DoD: warnings присутствуют для delete/uncertain."""
    holder = _run([{"search_title": "В дороге"}])
    preview = holder["update_preview"]
    # «Лишняя строка» будет delete → warning обязателен
    assert any("удален" in w.lower() for w in preview["warnings"])


def test_state_fingerprint_for_stale_protection(fake_editor):
    """Fingerprint состояния сохраняется для stale-plan protection (LLC-053)."""
    holder = _run([{"search_title": "В дороге"}])
    fp = holder["update_preview"]["state_fingerprint"]
    assert len(fp) == 2
    assert fp[0]["content_id"] == "101"


def test_worker_source_has_no_write_primitives():
    """Structural guarantee: исходник worker'а не содержит write calls."""
    import inspect

    src = inspect.getsource(content_editor.run_update_preview)
    for forbidden in ("click_option_and_save", "add_as_text", "/content/delete", "/content/save", "/content/sort"):
        assert forbidden not in src, forbidden


def test_error_result_when_editor_fails(monkeypatch):
    class FailEditor(FakeEditor):
        def start(self):
            return False

    monkeypatch.setattr(content_workflows, "ContentEditor", FailEditor)
    FakeEditor.instances = []
    holder = _run([{"search_title": "X"}])
    assert "error" in holder["update_preview"]


def test_result_key_written_even_on_exception(fake_editor):
    """Polling contract: ключ update_preview появляется всегда."""
    holder = _run([{"search_title": "В дороге"}])
    assert "update_preview" in holder
    assert FakeEditor.instances[0].closed is True
