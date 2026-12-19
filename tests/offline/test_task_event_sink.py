"""Offline tests task event sink независимо от SSE consumption (LLC-025)."""

import time

import pytest

import tasks as tasks_module
from tasks import MAX_EVENTS_PER_TASK, TaskManager, create_task, stream_generator

pytestmark = pytest.mark.offline


@pytest.fixture()
def captured_file_logs(monkeypatch):
    """Перехватывает file logging без записи реальных файлов."""
    calls = {"messages": [], "starts": [], "ends": []}
    monkeypatch.setattr(
        tasks_module,
        "log_task_message",
        lambda task_id, msg: calls["messages"].append((task_id, msg)),
    )
    monkeypatch.setattr(
        tasks_module,
        "log_task_start",
        lambda task_id, task_type: calls["starts"].append((task_id, task_type)),
    )
    monkeypatch.setattr(
        tasks_module,
        "log_task_end",
        lambda task_id, task_type="": calls["ends"].append((task_id, task_type)),
    )
    return calls


def test_events_persist_without_any_sse_consumer(captured_file_logs):
    """Сообщения персистятся при production даже если SSE никогда не подключался."""
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("parse_edition")

    log_q.put("step one")
    log_q.put("step two")
    log_q.put("__DONE__")

    # Ни один stream не читал события, но file logging уже выполнен.
    assert [m for _, m in captured_file_logs["messages"]] == ["step one", "step two"]
    assert captured_file_logs["ends"] == [(task_id, "parse_edition")]

    # In-memory история доступна для reconnect/inspection.
    events = manager.get(task_id)["events"]
    assert [e["message"] for e in events] == ["step one", "step two"]
    assert [e["seq"] for e in events] == [1, 2]
    assert all(isinstance(e["at"], float) for e in events)


def test_no_event_loss_when_sse_consumer_never_reads(captured_file_logs):
    """Молчащий/отсутствующий SSE не приводит к потере событий."""
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("fill_content")
    for i in range(30):
        log_q.put(f"progress {i}")
    log_q.put("__DONE__")

    assert len(manager.get(task_id)["events"]) == 30
    assert len(captured_file_logs["messages"]) == 30


def test_events_available_after_disconnect_and_reconnect(captured_file_logs):
    """Сценарий disconnect/reconnect: события не теряются и доступны из истории."""
    # stream_generator читает module registry — используем module-level task.
    mod_id, mod_q, mod_result, mod_cancel = create_task("parse_books")
    mod_q.put("m1")
    mod_q.put("m2")
    mod_q.put("m3")
    mod_q.put("__DONE__")

    # partial consumption: только первое сообщение
    stream = stream_generator(mod_id)
    first = next(stream)
    assert first == "id: 1\ndata: m1\n\n"
    # «disconnect»: generator брошен без чтения m2/m3/DONE

    # события после disconnect всё равно доступны в истории
    from tasks import tasks as registry

    events = registry[mod_id]["events"]
    assert [e["message"] for e in events] == ["m1", "m2", "m3"]
    # file logging тоже содержит все сообщения, а не только consumed
    logged = [m for tid, m in captured_file_logs["messages"] if tid == mod_id]
    assert logged == ["m1", "m2", "m3"]

    # reconnect с Last-Event-ID=1: replay только пропущенных событий без дублей
    replayed = list(stream_generator(mod_id, last_event_id="1"))
    assert replayed[0] == "id: 2\ndata: m2\n\n"
    assert replayed[1] == "id: 3\ndata: m3\n\n"
    assert replayed[-1] == "data: __DONE__\n\n"
    assert not any("m1" in chunk for chunk in replayed)


def test_done_is_not_stored_as_regular_event_but_ends_task(captured_file_logs):
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("x")
    log_q.put("work")
    log_q.put("__DONE__")
    events = manager.get(task_id)["events"]
    assert [e["message"] for e in events] == ["work"]
    assert captured_file_logs["ends"] == [(task_id, "x")]


def test_event_messages_are_sanitized_in_memory(captured_file_logs):
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("x")
    log_q.put("login user@example.com password=supersecret123")
    events = manager.get(task_id)["events"]
    assert "supersecret123" not in events[0]["message"]


def test_events_history_is_capped(captured_file_logs):
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("x")
    for i in range(MAX_EVENTS_PER_TASK + 50):
        log_q.put(f"msg {i}")
    events = manager.get(task_id)["events"]
    assert len(events) == MAX_EVENTS_PER_TASK
    # Самые старые события вытесняются, последние сохраняются.
    assert events[-1]["message"] == f"msg {MAX_EVENTS_PER_TASK + 49}"


def test_sink_failure_does_not_break_worker_production(monkeypatch):
    """Если file logging падает, worker всё равно может класть сообщения."""
    monkeypatch.setattr(
        tasks_module,
        "log_task_message",
        lambda *a: (_ for _ in ()).throw(OSError("disk full")),
    )
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("x")
    log_q.put("still works")  # не бросает
    assert log_q.get_nowait() == "still works"


def test_stream_translates_without_double_logging(captured_file_logs):
    """Stream consumption не дублирует file logging — sink уже записал."""
    mod_id, mod_q, mod_result, mod_cancel = create_task("parse_edition")
    mod_q.put("only once")
    mod_q.put("__DONE__")
    before = len(captured_file_logs["messages"])
    assert before == 1
    chunks = list(stream_generator(mod_id))
    assert chunks[0] == "id: 1\ndata: only once\n\n"
    assert chunks[-1] == "data: __DONE__\n\n"
    assert len(chunks) == 3  # message + terminal event + sentinel
    # consumption не добавил повторных записей
    assert len(captured_file_logs["messages"]) == 1
    assert len(captured_file_logs["ends"]) == 1


def test_long_running_fake_task_events_survive_client_timeout(captured_file_logs):
    """Long-running task: клиент получает timeout и отключается, но события
    продолжают персиститься — потери при молчании SSE нет."""
    manager = TaskManager()
    task_id, log_q, result, cancel_evt = manager.create("parse_edition")
    # имитация long-running work после «таймаута» клиента
    time.sleep(0.01)
    log_q.put("late progress after client timeout")
    log_q.put("__DONE__")
    events = manager.get(task_id)["events"]
    assert [e["message"] for e in events] == ["late progress after client timeout"]
    assert len(captured_file_logs["messages"]) == 1
