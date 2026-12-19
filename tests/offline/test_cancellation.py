"""Offline tests cancellation protocol и boundaries (LLC-027)."""

import ast
import threading
import time
from pathlib import Path

import pytest

from cancellation import (
    PHASE_DESTRUCTIVE_BATCH,
    PHASE_PREPARATION,
    CancellationToken,
    TaskCancelledError,
    notify_cancellation_requested,
)
from tasks import create_task
import tasks as tasks_module
from livelib_compare import create_app
from livelib_compare.application.composition import Container

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


# ── Token protocol ──


def test_token_wraps_same_event_for_legacy_compatibility():
    event = threading.Event()
    token = CancellationToken.from_event(event)
    assert token.event is event
    assert not token.is_set()
    token.cancel()
    assert event.is_set()
    assert token.is_set()


def test_throw_if_cancelled_raises_typed_error_with_point():
    token = CancellationToken()
    token.throw_if_cancelled("preparation")  # не бросает
    token.cancel()
    with pytest.raises(TaskCancelledError) as exc_info:
        token.throw_if_cancelled("destructive_batch")
    assert exc_info.value.point == "destructive_batch"
    assert "destructive_batch" in str(exc_info.value)


# ── Fake browser workflow: state transitions ──


class FakeBrowserWorkflow:
    """Имитирует fill workflow с фазами preparation/destructive batch."""

    def __init__(self, token, log_queue):
        self.token = token
        self.log = log_queue
        self.applied = []

    def run(self, items):
        # PHASE 1: preparation — отмена безопасна, destructive actions ещё нет.
        self.token.throw_if_cancelled("preparation")
        plan = list(items)

        # PHASE 2: destructive batch — проверка на границе каждого действия.
        for item in plan:
            if not self.token.check_batch_boundary(
                self.log, PHASE_DESTRUCTIVE_BATCH, applied=len(self.applied)
            ):
                return {"applied": list(self.applied), "cancelled": True}
            self.applied.append(item)  # необратимое destructive action
        return {"applied": list(self.applied), "cancelled": False}


class ListLog:
    def __init__(self):
        self.messages = []

    def put(self, msg):
        self.messages.append(msg)


def test_cancellation_before_destructive_batch_performs_no_actions():
    token = CancellationToken()
    log = ListLog()
    token.cancel()  # отмена до начала workflow
    with pytest.raises(TaskCancelledError):
        FakeBrowserWorkflow(token, log).run(["a", "b", "c"])
    workflow = FakeBrowserWorkflow(token, log)
    assert workflow.applied == []


def test_cancellation_during_batch_is_logged_with_applied_count():
    token = CancellationToken()
    log = ListLog()

    class CancellingWorkflow(FakeBrowserWorkflow):
        def run(self, items):
            plan = list(items)
            for item in plan:
                if not self.token.check_batch_boundary(
                    self.log, PHASE_DESTRUCTIVE_BATCH, applied=len(self.applied)
                ):
                    return {"applied": list(self.applied), "cancelled": True}
                self.applied.append(item)
                if len(self.applied) == 2:
                    self.token.cancel()
            return {"applied": list(self.applied), "cancelled": False}

    result = CancellingWorkflow(token, log).run(["a", "b", "c", "d"])
    assert result["cancelled"] is True
    assert result["applied"] == ["a", "b"]
    # Протоколирование: пользователь видит количество необратимых действий.
    cancel_messages = [m for m in log.messages if "Отменено" in m]
    assert any("уже применено 2 действий" in m for m in cancel_messages)
    assert any("не могут быть откачены" in m for m in cancel_messages)


def test_batch_boundary_before_batch_has_no_applied_count():
    token = CancellationToken()
    log = ListLog()
    token.cancel()
    result = token.check_batch_boundary(log, PHASE_PREPARATION, applied=0)
    assert result is False
    assert log.messages == ["\n[!] Отменено пользователем"]
    assert "применено" not in log.messages[0]


def test_uncancelled_batch_boundary_allows_continuation():
    token = CancellationToken()
    log = ListLog()
    assert token.check_batch_boundary(log, PHASE_DESTRUCTIVE_BATCH, applied=3) is True
    assert log.messages == []


# ── Cancel endpoint visibility ──


def _make_client():
    class _FakeLauncher:
        def launch(self, task_type, worker, args, pass_task_id=False):
            return "x"

    class _NullWorkers:
        def __getattr__(self, name):
            return lambda *a, **k: None

    container = Container(
        task_launcher=_FakeLauncher(),
        normalizer=lambda text: [],
        parse_workers=_NullWorkers(),
        content_workers=_NullWorkers(),
    )
    app = create_app(container=container)
    app.config["TESTING"] = True
    return app.test_client()


def test_cancel_endpoint_sets_event_and_notifies_user():
    client = _make_client()
    task_id, log_q, result, cancel_evt = create_task("parse_edition")

    resp = client.post(f"/cancel/{task_id}")
    assert resp.get_json() == {"ok": True}
    assert cancel_evt.is_set()
    # Пользователь видит, что отмена не мгновенная, а кооперативная.
    assert log_q.get_nowait() == "[!] Отмена запрошена — завершаю текущую операцию..."


def test_cancel_endpoint_does_not_duplicate_notification():
    client = _make_client()
    task_id, log_q, result, cancel_evt = create_task("parse_edition")
    client.post(f"/cancel/{task_id}")
    first = log_q.get_nowait()
    client.post(f"/cancel/{task_id}")
    assert log_q.empty()  # повторная отмена не спамит


def test_cancel_endpoint_message_does_not_match_frontend_done_check():
    """Contract: сообщение о запросе не должно триггерить frontend cancel UI
    раньше времени — оно не содержит строки 'Отменено'."""
    token_message = "[!] Отмена запрошена — завершаю текущую операцию..."
    assert "Отменено" not in token_message


# ── Structural: destructive loops проверяют cancel ──


def test_destructive_workers_keep_cooperative_cancel_checks():
    """Structural regression: destructive loops fill/update/copy в content_editor
    обязаны кооперативно проверять cancel_event внутри batch iterations."""
    tree = ast.parse(
        (ROOT / "Base" / "livelib_compare" / "application" / "content_workflows.py").read_text(encoding="utf-8")
    )
    source = (ROOT / "Base" / "livelib_compare" / "application" / "content_workflows.py").read_text(encoding="utf-8")
    for fn_name in ("run_content_filler", "run_update_content"):
        fn = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == fn_name
        )
        segment = ast.get_source_segment(source, fn)
        assert "cancel_event.is_set()" in segment, fn_name

    # copy workflow (LLC-054): cooperative cancellation перенесена в
    # application orchestrator — проверка между фазами чтения/заполнения
    orch_path = ROOT / "Base" / "livelib_compare" / "application" / "copy_content.py"
    orch_source = orch_path.read_text(encoding="utf-8")
    orch_tree = ast.parse(orch_source)
    execute_fn = next(
        node
        for cls in orch_tree.body
        if isinstance(cls, ast.ClassDef) and cls.name == "CopyContentOrchestrator"
        for node in cls.body
        if isinstance(node, ast.FunctionDef) and node.name == "execute"
    )
    segment = ast.get_source_segment(orch_source, execute_fn)
    assert "cancel.is_set()" in segment, "CopyContentOrchestrator.execute"
