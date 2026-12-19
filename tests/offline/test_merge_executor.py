"""Offline tests execution layer merge actions (LLC-050).

Mock adapter sequence tests + failure injection: executor механически
исполняет план, протоколирует destructive actions, проверяет cancellation
и не принимает бизнес-решений.
"""

import threading
from queue import Queue

import pytest

from livelib_compare.application.merge_executor import (
    ExecutionStatus,
    MergeExecutionError,
    MergeExecutor,
)
from livelib_compare.domain.content import (
    ContentItem,
    ExistingContentRow,
    MergeAction,
    MergeActionType,
    MergePlan,
)

pytestmark = pytest.mark.offline


class FakePort:
    """Mock adapter: записывает sequence вызовов, моделирует состояние сайта."""

    def __init__(self, initial_cids=()):
        self.calls = []
        self.cids = list(initial_cids)
        self.fail_on = set()  # имена методов, которые падают/возвращают False
        self.raise_on = set()

    def delete_row(self, content_id):
        self.calls.append(("delete_row", content_id))
        if "delete_row" in self.raise_on:
            raise RuntimeError("delete crashed")
        if "delete_row" in self.fail_on:
            return False
        self.cids = [c for c in self.cids if str(c) != str(content_id)]
        return True

    def add_item(self, item, work_id=""):
        self.calls.append(("add_item", getattr(item, "search_title", ""), work_id))
        if "add_item" in self.raise_on:
            raise RuntimeError("add crashed")
        if "add_item" in self.fail_on:
            return False
        new_cid = f"new{len(self.cids)}"
        self.cids.append(new_cid)
        return True

    def update_pages_in_place(self, content_id, pages):
        self.calls.append(("update_pages_in_place", content_id, pages))
        if "update_pages_in_place" in self.fail_on:
            return False
        return True

    def reorder(self, ordered):
        self.calls.append(("reorder", list(ordered)))
        if "reorder" in self.fail_on:
            return False
        existing = [c for c in ordered if c in self.cids]
        rest = [c for c in self.cids if c not in ordered]
        self.cids = existing + rest
        return True

    def read_current_cids(self):
        return list(self.cids)


def _item(title="Рассказ", work_id=""):
    return ContentItem(search_title=title, work_id=work_id, pages="10")


def _row(cid, title="Старый"):
    return ExistingContentRow(content_id=cid, title=title)


def _plan(actions, policy="smart_merge"):
    return MergePlan(policy=policy, actions=actions)


def _execute(plan, port, cancel=None, confirm_uncertain=False):
    executor = MergeExecutor(port, Queue(), cancel or threading.Event())
    return executor.execute(plan, confirm_uncertain=confirm_uncertain)


# ── mechanical sequencing ──


def test_keep_is_noop():
    port = FakePort()
    plan = _plan([MergeAction(action=MergeActionType.KEEP, row=_row("1"))])
    report = _execute(plan, port)
    assert port.calls == []  # keep ничего не исполняет
    assert report.records[0].status is ExecutionStatus.SKIPPED


def test_delete_sequence_and_verification():
    port = FakePort(initial_cids=["10", "11"])
    plan = _plan([MergeAction(action=MergeActionType.DELETE, row=_row("10"))])
    report = _execute(plan, port)
    assert port.calls == [("delete_row", "10")]
    assert report.records[0].status is ExecutionStatus.EXECUTED
    assert report.records[0].irreversible is True
    assert "10" not in port.cids


def test_add_with_work_id():
    port = FakePort()
    plan = _plan([MergeAction(action=MergeActionType.ADD, item=_item(work_id="777"))])
    report = _execute(plan, port)
    assert port.calls == [("add_item", "Рассказ", "777")]
    assert report.records[0].status is ExecutionStatus.EXECUTED


def test_replace_is_delete_then_add():
    port = FakePort(initial_cids=["10"])
    plan = _plan(
        [MergeAction(action=MergeActionType.REPLACE, row=_row("10"), item=_item())]
    )
    report = _execute(plan, port)
    names = [c[0] for c in port.calls]
    assert names == ["delete_row", "add_item"]  # стратегия Q7 сохранена
    assert report.records[0].status is ExecutionStatus.EXECUTED


def test_reorder_verification():
    port = FakePort(initial_cids=["a", "b"])
    plan = _plan([MergeAction(action=MergeActionType.REORDER, target_position=["b", "a"])])
    report = _execute(plan, port)
    assert report.records[0].status is ExecutionStatus.EXECUTED
    assert port.cids == ["b", "a"]


# ── executor не выполняет действий вне плана ──


def test_unresolved_without_required_data():
    port = FakePort(initial_cids=["1"])
    plan = _plan(
        [
            MergeAction(action=MergeActionType.DELETE),  # без row/content_id
            MergeAction(action=MergeActionType.ADD),  # без item
            MergeAction(action=MergeActionType.REORDER),  # без ordered ids
        ]
    )
    report = _execute(plan, port)
    assert all(r.status is ExecutionStatus.UNRESOLVED for r in report.records)
    assert port.calls == []  # executor не додумывает данные


# ── uncertainty gate ──


def test_uncertain_delete_blocked_without_confirmation():
    port = FakePort(initial_cids=["10"])
    plan = _plan(
        [MergeAction(action=MergeActionType.DELETE, row=_row("10"), uncertain=True)]
    )
    report = _execute(plan, port)
    assert report.records[0].status is ExecutionStatus.BLOCKED_UNCERTAIN
    assert port.calls == []  # destructive не выполнен
    assert "10" in port.cids


def test_uncertain_delete_executed_with_explicit_confirmation():
    port = FakePort(initial_cids=["10"])
    plan = _plan(
        [MergeAction(action=MergeActionType.DELETE, row=_row("10"), uncertain=True)]
    )
    report = _execute(plan, port, confirm_uncertain=True)
    assert report.records[0].status is ExecutionStatus.EXECUTED
    assert "10" not in port.cids


def test_uncertain_add_not_blocked():
    """ADD не destructive-irreversible в смысле потери данных — gate не применяется."""
    port = FakePort()
    plan = _plan([MergeAction(action=MergeActionType.ADD, item=_item(), uncertain=True)])
    report = _execute(plan, port)
    assert report.records[0].status is ExecutionStatus.EXECUTED


# ── failure injection ──


def test_failed_delete_does_not_crash_executor():
    port = FakePort(initial_cids=["10", "11"])
    port.fail_on.add("delete_row")
    plan = _plan(
        [
            MergeAction(action=MergeActionType.DELETE, row=_row("10")),
            MergeAction(action=MergeActionType.DELETE, row=_row("11")),
        ]
    )
    report = _execute(plan, port)
    assert len(report.records) == 2  # оба действия обработаны, нет crash
    assert all(r.status is ExecutionStatus.FAILED for r in report.records)
    assert port.cids == ["10", "11"]  # состояние не изменилось


def test_exception_in_primitive_recorded():
    port = FakePort(initial_cids=["10"])
    port.raise_on.add("delete_row")
    plan = _plan([MergeAction(action=MergeActionType.DELETE, row=_row("10"))])
    report = _execute(plan, port)
    assert report.records[0].status is ExecutionStatus.FAILED
    assert "delete crashed" in report.records[0].error


def test_replace_partial_execution_is_explicit():
    """LiveLib не атомарен: delete успешен, add упал — report отражает irreversible."""
    port = FakePort(initial_cids=["10"])
    port.fail_on.add("add_item")
    plan = _plan(
        [MergeAction(action=MergeActionType.REPLACE, row=_row("10"), item=_item())]
    )
    report = _execute(plan, port)
    record = report.records[0]
    assert record.status is ExecutionStatus.FAILED
    assert record.irreversible is True  # delete уже совершён!
    assert len(report.completed_destructive) == 1
    assert report.to_dict()["atomic"] is False
    assert "10" not in port.cids  # реальное состояние: строка удалена


# ── cancellation ──


def test_cancellation_marks_remaining_actions():
    cancel = threading.Event()
    port = FakePort(initial_cids=["10", "11", "12"])

    original_delete = port.delete_row

    def delete_and_cancel(cid):
        result = original_delete(cid)
        cancel.set()  # отмена после первого destructive action
        return result

    port.delete_row = delete_and_cancel
    plan = _plan(
        [
            MergeAction(action=MergeActionType.DELETE, row=_row("10")),
            MergeAction(action=MergeActionType.DELETE, row=_row("11")),
            MergeAction(action=MergeActionType.DELETE, row=_row("12")),
        ]
    )
    report = _execute(plan, port, cancel=cancel)
    assert report.cancelled is True
    statuses = [r.status for r in report.records]
    assert statuses[0] is ExecutionStatus.EXECUTED  # первое успело выполниться
    assert all(s is ExecutionStatus.CANCELLED for s in statuses[1:])
    # recovery: report знает, что одно irreversible действие уже совершено
    assert len(report.completed_destructive) == 1
    assert "11" in port.cids and "12" in port.cids  # не тронуты


# ── structural contract ──


def test_executor_makes_no_business_decisions():
    """DoD: executor не содержит search/scoring/matching logic."""
    import inspect

    from livelib_compare.application import merge_executor

    src = inspect.getsource(merge_executor)
    for forbidden in ("score_content_option", "search_and_score", "match_candidates", "searchwork"):
        assert forbidden not in src, forbidden


def test_report_serialization():
    port = FakePort(initial_cids=["10"])
    plan = _plan([MergeAction(action=MergeActionType.DELETE, row=_row("10"))])
    report = _execute(plan, port)
    data = report.to_dict()
    assert data["policy"] == "smart_merge"
    assert data["summary"]["executed"] == 1
    assert data["summary"]["irreversible_completed"] == 1
    assert data["atomic"] is False
    assert data["records"][0]["content_id"] == "10"
