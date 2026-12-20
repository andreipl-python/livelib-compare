"""Golden planner tests: fill workflow decisions = pure planner output (LLC-051)."""

import queue
import threading
from unittest.mock import MagicMock

import pytest

import content_editor
from livelib_compare.domain.policies import plan_smart_merge

pytestmark = pytest.mark.offline


def _existing(title, content_id, is_section=False, work_id=""):
    return {
        "title": title,
        "content_id": content_id,
        "is_section": is_section,
        "work_id": work_id,
        "pages": "",
        "full_text": title,
    }


def _source(title, **overrides):
    item = {
        "original": title,
        "search_title": title,
        "is_separator": False,
        "is_text": False,
        "pages": "",
    }
    item.update(overrides)
    return item


class FakeEditor:
    def __init__(self, rows):
        self.page = MagicMock()
        self._rows = list(rows)

    def read_existing_rows(self):
        return list(self._rows)

    def read_current_cids(self):
        return [row["content_id"] for row in self._rows]

    def close_popup(self):
        pass
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def get_filter_author(self, author):
        return author

    def search_and_score(self, *args, **kwargs):
        return [], None, ""

    def find_by_work_id(self, work_id):
        return None

    def click_option_and_save(self, *args, **kwargs):
        return False

    def add_as_text(self, *args, **kwargs):
        return True


def _run_merge(works, rows):
    editor = FakeEditor(rows)
    holder = {}
    content_editor._smart_merge_content(
        editor, works, list(rows), queue.Queue(), threading.Event(), holder
    )
    return holder


GOLDEN_SCENARIOS = [
    (
        "exact match без pages → keep",
        [_source("В дороге")],
        [_existing("В дороге", "101")],
        ["keep"],
    ),
    (
        "exact match + pages → replace",
        [_source("В дороге", pages="21-23")],
        [_existing("В дороге", "101")],
        ["replace"],
    ),
    (
        "нет кандидатов → add, existing сохраняется",
        [_source("Новый рассказ")],
        [_existing("В дороге", "101")],
        ["add"],
    ),
    (
        "work_id exact — strongest evidence",
        [_source("Другое название", work_id="55")],
        [_existing("В дороге", "101", work_id="55")],
        ["keep"],
    ),
]


@pytest.mark.parametrize("name,works,rows,expected", GOLDEN_SCENARIOS, ids=[s[0] for s in GOLDEN_SCENARIOS])
def test_workflow_decisions_match_pure_planner(name, works, rows, expected):
    """Golden: действия workflow совпадают с pure planner для тех же входных."""
    holder = _run_merge(works, rows)
    workflow_actions = [r["action"] for r in holder["merge_report"]["rows"] if r["action"] != "extra"]

    plan = plan_smart_merge(works, rows)
    # reorder — позиционное действие, не per-item decision; сравниваем decisions
    # extras KEEP entries (item=None) — row-level информация для preview,
    # не per-item decision; golden сравнивает решения по строкам источника
    planner_actions = [
        a.action.value for a in plan.actions
        if a.action.value != "reorder" and a.item is not None
    ]

    assert workflow_actions == planner_actions == expected


def test_report_rows_explain_decisions():
    """DoD: report объясняет keep/add/replace — reason присутствует."""
    holder = _run_merge(
        [_source("В дороге", pages="21-23"), _source("Новый рассказ")],
        [_existing("В дороге", "101")],
    )
    rows = holder["merge_report"]["rows"]
    replace_row = next(r for r in rows if r["action"] == "replace")
    add_row = next(r for r in rows if r["action"] == "add")
    assert "pages" in replace_row["reason"] or "обновление" in replace_row["reason"]
    assert add_row["reason"]  # нет кандидатов — объяснение присутствует


def test_unmatched_existing_rows_never_deleted():
    """DoD: unmatched existing rows сохраняются — delete не планируется никогда."""
    holder = _run_merge(
        [_source("Совершенно новое")],
        [_existing("В дороге", "101"), _existing("Кому на Руси", "102")],
    )
    actions = [r["action"] for r in holder["merge_report"]["rows"]]
    assert "delete" not in actions
    extras = [r for r in holder["merge_report"]["rows"] if r["action"] == "extra"]
    assert len(extras) >= 2  # обе unmatched строки сохранены как extra
