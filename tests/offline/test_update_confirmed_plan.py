"""Contract tests confirmed-plan Update execution (LLC-053)."""

import queue
import threading
from unittest.mock import MagicMock

import pytest

import content_editor
from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


class FakePage:
    def __init__(self, events):
        self.goto_urls = []
        self.events = events

    def locator(self, selector):
        loc = MagicMock()
        loc.drag_to = lambda *a, **k: None
        return loc

    def wait_for_timeout(self, *args, **kwargs):
        pass

    def goto(self, url, **kwargs):
        self.goto_urls.append(url)
        self.events.append(("goto", url))


class FakeEditor:
    def __init__(self, rows):
        self.events = []
        self.page = FakePage(self.events)
        self.rows = list(rows)

    def start(self):
        return True

    def remove_content_check(self):
        return True

    def restore_content_check(self):
        return ""

    def open_edit_page(self):
        return True

    def close(self):
        pass

    def close_popup(self):
        pass
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def read_existing_rows(self):
        return list(self.rows)

    def read_current_cids(self):
        return [row["content_id"] for row in self.rows]

    def add_as_text(self, *a, **k):
        return True

    def get_filter_author(self, author):
        return author

    def search_and_score(self, *a, **k):
        return [], None, ""

    def find_by_work_id(self, work_id):
        return 0

    def select_option_by_index(self, index, pages=""):
        return True, "ok"

    def click_option_and_save(self, *a, **k):
        return True


def _existing(title, content_id, work_id="", is_section=False):
    return {
        "title": title,
        "content_id": content_id,
        "is_section": is_section,
        "work_id": work_id,
        "pages": "",
        "full_text": title,
    }


def _fingerprint(rows):
    return [
        {"content_id": str(r["content_id"]), "title": r["title"], "work_id": str(r.get("work_id", "") or "")}
        for r in rows
    ]


def _confirmed_plan(rows, delete_cids):
    return {
        "state_fingerprint": _fingerprint(rows),
        "plan": {
            "actions": [
                {"action": "delete", "content_id": str(cid)} for cid in delete_cids
            ]
        },
    }


@pytest.fixture
def run_update(monkeypatch):
    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *args, **kwargs: None
    )

    def run(items, existing_rows, confirmed_plan=None):
        created = []

        def factory(book_url, log_queue, cancel_event):
            editor = FakeEditor(existing_rows)
            created.append(editor)
            return editor

        monkeypatch.setattr(content_workflows, "ContentEditor", factory)
        log_queue = queue.Queue()
        result_holder = {}
        content_editor.run_update_content(
            "https://www.livelib.ru/book/100",
            items,
            log_queue,
            result_holder,
            threading.Event(),
            confirmed_plan=confirmed_plan,
        )
        return created[0], result_holder, list(log_queue.queue)

    return run


def test_stale_plan_stops_before_any_destructive_action(run_update):
    """DoD: сайт изменился после preview — execution останавливается."""
    rows = [_existing("В дороге", "101"), _existing("Лишняя", "102")]
    # fingerprint плана построен для ДРУГОГО состояния (без «Лишняя»)
    plan = _confirmed_plan([_existing("В дороге", "101")], delete_cids=["102"])
    editor, holder, logs = run_update([], rows, confirmed_plan=plan)

    assert holder["stale_plan"] is True
    assert holder["update_error"] == "stale_plan"
    # ни одного delete navigation не выполнено
    deletes = [u for u in editor.page.goto_urls if "/content/delete/" in u]
    assert deletes == []


def test_fresh_plan_executes_confirmed_deletes(run_update):
    rows = [_existing("В дороге", "101"), _existing("Лишняя", "102")]
    plan = _confirmed_plan(rows, delete_cids=["102"])
    editor, holder, logs = run_update(
        [{"search_title": "В дороге", "work_id": "", "is_separator": False, "is_text": False}],
        rows,
        confirmed_plan=plan,
    )
    assert "stale_plan" not in holder
    deletes = [u for u in editor.page.goto_urls if "/content/delete/" in u]
    assert any("102" in u for u in deletes)


def test_unconfirmed_rows_are_not_deleted(run_update):
    """Delete gating: rows вне confirmed плана не удаляются даже при recomputed match."""
    rows = [_existing("В дороге", "101"), _existing("Лишняя", "102"), _existing("Ещё одна", "103")]
    # план подтверждает удаление только 102; 103 тоже unmatched, но не подтверждена
    plan = _confirmed_plan(rows, delete_cids=["102"])
    editor, holder, logs = run_update(
        [{"search_title": "В дороге", "work_id": "", "is_separator": False, "is_text": False}],
        rows,
        confirmed_plan=plan,
    )
    deletes = [u for u in editor.page.goto_urls if "/content/delete/" in u]
    assert any("102" in u for u in deletes)
    assert not any("103" in u for u in deletes)  # неподтверждённая row сохранена
    assert any("не в подтверждённом плане" in str(m) or "Пропущено" in str(m) for m in logs)


def test_without_plan_legacy_behavior_unchanged(run_update):
    """Без confirmed_plan все unmatched rows удаляются — legacy contract."""
    rows = [_existing("В дороге", "101"), _existing("Лишняя", "102")]
    editor, holder, logs = run_update(
        [{"search_title": "В дороге", "work_id": "", "is_separator": False, "is_text": False}],
        rows,
    )
    assert "stale_plan" not in holder
    deletes = [u for u in editor.page.goto_urls if "/content/delete/" in u]
    assert any("102" in u for u in deletes)


def test_fingerprint_order_matters(run_update):
    """reorder-concurrent edit тоже stale: порядок rows — часть fingerprint."""
    rows = [_existing("A", "101"), _existing("B", "102")]
    reversed_rows = list(reversed(rows))
    plan = _confirmed_plan(reversed_rows, delete_cids=[])
    editor, holder, logs = run_update([], rows, confirmed_plan=plan)
    assert holder["stale_plan"] is True



def test_separator_add_tracked_in_execution_report(run_update):
    """LLC-084 follow-up: separator/text adds попадают в execution report executed."""
    rows = [_existing("В дороге", "101")]
    plan = _confirmed_plan(rows, delete_cids=[])
    items = [
        {"search_title": "В дороге", "work_id": "", "is_separator": False, "is_text": False},
        {"search_title": "Раздел", "work_id": "", "is_separator": True, "is_text": False},
        {"search_title": "Заметка", "work_id": "", "is_separator": False, "is_text": True},
    ]
    editor, holder, logs = run_update(items, rows, confirmed_plan=plan)
    path = holder.get("execution_report_path")
    assert path, "execution report должен быть зафиксирован"
    import json as _json
    payload = _json.loads(open(path, encoding="utf-8").read())
    executed = payload["report"]["phases"]["add"]["executed"]
    kinds = sorted(e["as"] for e in executed)
    # work item падает в text-fallback (fake editor не находит work) — тоже tracked
    assert kinds == ["separator", "text", "text"], f"add tracking неполный: {executed}"
