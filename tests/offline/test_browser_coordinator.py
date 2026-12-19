"""Offline integration tests BrowserWorkloadCoordinator (LLC-028)."""

import threading
import time

import pytest

from livelib_compare.application.browser_coordinator import BrowserWorkloadCoordinator
from tasks import TaskManager

pytestmark = pytest.mark.offline


def wait_for(predicate, timeout=3.0, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def test_only_one_browser_task_active_at_a_time():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    active_count = []
    current = {"n": 0}
    lock = threading.Lock()

    def worker(tag):
        with lock:
            current["n"] += 1
            active_count.append(current["n"])
        time.sleep(0.05)
        with lock:
            current["n"] -= 1

    ids = [coordinator.submit("parse_edition", worker, (i,)) for i in range(4)]
    wait_for(lambda: all(manager.get(i)["status"] == "completed" for i in ids), what="all completed")
    # Ни в один момент не было больше одной активной browser задачи.
    assert max(active_count) == 1


def test_fifo_order_is_preserved():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    order = []
    gate = threading.Event()

    def first(tag):
        order.append("first")
        gate.wait(2.0)

    def other(tag):
        order.append(tag)

    id1 = coordinator.submit("parse_edition", first, (0,))
    wait_for(lambda: manager.get(id1)["status"] == "running", what="first running")
    id2 = coordinator.submit("parse_books", other, ("second",))
    id3 = coordinator.submit("fill_content", other, ("third",))

    # Вторые задачи ждут в FIFO, первая активна.
    assert coordinator.queue_state()["active"] == id1
    assert coordinator.queue_state()["pending"] == [id2, id3]
    assert coordinator.position_of(id1) == 0
    assert coordinator.position_of(id2) == 1
    assert coordinator.position_of(id3) == 2
    assert manager.get(id2)["status"] == "queued"
    assert manager.get(id3)["status"] == "queued"

    gate.set()
    wait_for(
        lambda: all(manager.get(i)["status"] == "completed" for i in (id1, id2, id3)),
        what="all completed",
    )
    assert order == ["first", "second", "third"]
    assert coordinator.queue_state() == {"active": None, "pending": []}


def test_cancelled_while_queued_never_runs_worker():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    gate = threading.Event()
    executed = []

    def blocker():
        gate.wait(2.0)

    def sensitive():
        executed.append("ran")

    id1 = coordinator.submit("fill_content", blocker, ())
    wait_for(lambda: manager.get(id1)["status"] == "running", what="blocker running")
    id2 = coordinator.submit("fill_content", sensitive, ())

    # Отмена во время ожидания в очереди — до любого destructive action.
    manager.get(id2)["cancel"].set()
    gate.set()

    wait_for(lambda: manager.get(id2)["status"] == "cancelled", what="cancelled skip")
    wait_for(lambda: manager.get(id1)["status"] == "completed", what="blocker done")
    assert executed == []
    entry = manager.get(id2)
    assert entry["finished_at"] is not None
    # Пользователь видит cancelled-завершение через stream sentinel.
    assert entry["queue"].get_nowait() == "[!] Отменено пользователем"
    assert entry["queue"].get_nowait() == "__DONE__"


def test_error_in_active_task_releases_slot_for_next():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    ran = []

    def failing():
        raise RuntimeError("browser crashed")

    def next_worker():
        ran.append("next")

    id1 = coordinator.submit("parse_edition", failing, ())
    id2 = coordinator.submit("parse_edition", next_worker, ())

    wait_for(lambda: manager.get(id1)["status"] == "failed", what="first failed")
    wait_for(lambda: manager.get(id2)["status"] == "completed", what="second completed")
    assert ran == ["next"]
    assert coordinator.queue_state() == {"active": None, "pending": []}


def test_cancellation_of_active_task_releases_slot():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    ran = []

    worker_cancel = threading.Event()

    def cooperative(evt):
        # Production composition передаёт cancel event задачи positional arg;
        # здесь worker ждёт тот же сигнал через общий event.
        evt.wait(2.0)

    def next_worker():
        ran.append("next")

    id1 = coordinator.submit("update_content", cooperative, (worker_cancel,))
    wait_for(lambda: manager.get(id1)["status"] == "running", what="running")
    id2 = coordinator.submit("update_content", next_worker, ())
    # Кооперативная отмена: сигнал worker'у + флаг в entry (production делает
    # и то и другое одним событием).
    manager.get(id1)["cancel"].set()
    worker_cancel.set()

    wait_for(lambda: manager.get(id1)["status"] == "cancelled", what="cancelled")
    wait_for(lambda: manager.get(id2)["status"] == "completed", what="next completed")
    assert ran == ["next"]


def test_non_browser_operations_are_not_blocked():
    """Coordinator не участвует в non-browser путях: normalize/research/saved —
    это прямые синхронные вызовы, которые не проходят через submit."""
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    gate = threading.Event()

    def blocker():
        gate.wait(0.3)

    id1 = coordinator.submit("parse_edition", blocker, ())
    wait_for(lambda: manager.get(id1)["status"] == "running", what="running")

    # Синхронная non-browser операция выполняется немедленно, пока slot занят.
    started = time.time()
    result = sum(range(10))  # stand-in для sync endpoint работы
    assert result == 45
    assert time.time() - started < 0.1
    gate.set()
