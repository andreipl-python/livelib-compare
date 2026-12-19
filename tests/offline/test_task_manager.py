"""Offline tests TaskManager: uuid ids, lifecycle, thread safety, compat (LLC-024)."""

import threading
import time

import pytest

import tasks as tasks_module
from tasks import TaskManager, create_task, stream_generator, tasks

pytestmark = pytest.mark.offline


def wait_status(manager, task_id, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        entry = manager.get(task_id)
        if entry["status"] in {"completed", "failed", "cancelled"}:
            return entry
        time.sleep(0.01)
    raise AssertionError(f"task {task_id} did not reach terminal status")


# ── Ids и collisions ──


def test_task_ids_are_uuid_hex_and_never_collide_under_rapid_creation():
    manager = TaskManager()
    ids = {manager.create("parse_edition")[0] for _ in range(500)}
    assert len(ids) == 500
    for task_id in ids:
        assert len(task_id) == 32
        assert not task_id.isdigit()  # не timestamp-ms legacy format
        int(task_id, 16)  # валидный hex


def test_create_task_returns_legacy_tuple_shape():
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("fill_content")
    entry = manager.get(task_id)
    assert entry["queue"] is log_q
    assert entry["result"] is result
    assert entry["cancel"] is cancel_evt
    assert entry["task_type"] == "fill_content"
    assert entry["status"] == "queued"
    assert entry["error"] is None
    assert entry["finished_at"] is None
    assert isinstance(entry["created"], float)


# ── Lifecycle без чтения SSE ──


def test_completed_status_available_without_reading_sse():
    manager = TaskManager()

    def worker(url, log_q, result, cancel_evt):
        result["done"] = True

    task_id = manager.launch("parse_edition", worker, ("url", "q", {}, None))
    entry = wait_status(manager, task_id)
    assert entry["status"] == "completed"
    assert entry["finished_at"] is not None
    assert entry["error"] is None


def test_failed_worker_records_error_and_terminates_stream_with_done():
    manager = TaskManager()

    def worker(url):
        raise RuntimeError("boom failure")

    task_id = manager.launch("parse_edition", worker, ("url",))
    entry = wait_status(manager, task_id)
    assert entry["status"] == "failed"
    assert entry["error"] == "boom failure"
    assert entry["finished_at"] is not None

    # stream завершается __DONE__ вместо зависания до timeout;
    # проверяем через module-level registry, который читает stream_generator.
    mod_id, log_q, result, cancel_evt = create_task("parse_edition")
    tasks_module.start_worker_thread(mod_id, worker, ("url",))
    deadline = time.time() + 3.0
    while time.time() < deadline and tasks[mod_id]["status"] != "failed":
        time.sleep(0.01)
    chunks = list(stream_generator(mod_id))
    assert any("__DONE__" in c for c in chunks)
    assert any("boom failure" in c for c in chunks)


def test_cooperative_cancellation_marks_task_cancelled():
    manager = TaskManager()

    # Production path: composition создаёт task и передаёт реальный cancel event
    # в positional args worker — здесь воспроизводим тот же состав вручную.
    task_id, log_q, result, cancel_evt = manager.create("parse_edition")

    def worker(url, q, r, cancel):
        cancel.wait(2.0)

    manager.start_worker(task_id, worker, ("url", log_q, result, cancel_evt))
    manager.get(task_id)["cancel"].set()
    entry = wait_status(manager, task_id)
    assert entry["status"] == "cancelled"


def test_unknown_task_start_raises_key_error():
    manager = TaskManager()
    with pytest.raises(KeyError):
        manager.start_worker("no-such", lambda: None, ())


# ── Thread safety и cleanup ──


def test_concurrent_creation_is_thread_safe():
    manager = TaskManager()
    ids = []
    errors = []

    def create_many():
        try:
            for _ in range(50):
                ids.append(manager.create("parse_books")[0])
        except Exception as exc:  # pragma: no cover - diagnostic path
            errors.append(exc)

    threads = [threading.Thread(target=create_many) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert len(ids) == 400
    assert len(set(ids)) == 400


def test_expiry_cleanup_removes_only_old_tasks():
    manager = TaskManager(expiry_seconds=600)
    old_id = manager.create("x")[0]
    new_id = manager.create("x")[0]
    manager.get(old_id)["created"] = time.time() - 601
    manager.cleanup()
    assert manager.get(old_id) is None
    assert manager.get(new_id) is not None


# ── Compatibility facade ──


def test_module_level_facade_supports_legacy_access_patterns():
    task_id, log_q, result, cancel_evt = create_task("load_content")
    try:
        assert task_id in tasks
        assert tasks[task_id]["result"] is result
        assert tasks[task_id]["cancel"] is cancel_evt
        assert tasks[task_id]["queue"] is log_q
        assert tasks.get("missing") is None
        assert dict(tasks.items())[task_id]["task_type"] == "load_content"
    finally:
        cancel_evt.set()


def test_stream_generator_unknown_task_yields_nothing():
    assert list(stream_generator("no-such-task")) == []


def test_stream_generator_emits_messages_and_done():
    # stream_generator читает module-level compatibility registry.
    task_id, log_q, result, cancel_evt = create_task("parse_edition")
    log_q.put("line one")
    log_q.put("__DONE__")
    chunks = list(stream_generator(task_id))
    assert chunks == [
        "id: 1\ndata: line one\n\n",
        'event: terminal\ndata: {"status": "queued"}\n\n',
        "data: __DONE__\n\n",
    ]
