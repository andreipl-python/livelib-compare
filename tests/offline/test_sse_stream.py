"""Offline tests SSE heartbeat/reconnect/terminal semantics (LLC-026)."""

import threading
import time

import pytest

import tasks as tasks_module
from tasks import create_task, stream_generator
from livelib_compare import create_app
from livelib_compare.application.composition import Container

pytestmark = pytest.mark.offline


@pytest.fixture()
def fast_heartbeat(monkeypatch):
    monkeypatch.setattr(tasks_module, "SSE_HEARTBEAT_SECONDS", 0.05)
    monkeypatch.setattr(tasks_module, "SSE_POLL_SECONDS", 0.02)


def _finish_task(task_id, mod_q):
    mod_q.put("__DONE__")


def test_heartbeat_comments_emitted_during_silence(fast_heartbeat):
    """При молчании задачи stream не завершается timeout, а шлёт SSE comments."""
    task_id, log_q, result, cancel_evt = create_task("parse_edition")

    chunks = []

    def consume():
        gen = stream_generator(task_id)
        for _ in range(3):
            chunks.append(next(gen))
        # после heartbeat завершаем задачу и дочитываем terminal
        log_q.put("__DONE__")
        for chunk in gen:
            chunks.append(chunk)
            if chunk == "data: __DONE__\n\n":
                break

    t = threading.Thread(target=consume)
    t.start()
    t.join(timeout=5)
    assert not t.is_alive()
    # Первые chunk'и — heartbeat comments вместо ошибочного [timeout] break.
    assert chunks[0] == ":hb\n\n"
    assert ":hb\n\n" in chunks
    assert chunks[-1] == "data: __DONE__\n\n"
    assert not any("[timeout]" in c for c in chunks)


def test_multiline_messages_are_split_per_sse_spec():
    task_id, log_q, result, cancel_evt = create_task("x")
    log_q.put("line1\nline2")
    log_q.put("__DONE__")
    chunks = list(stream_generator(task_id))
    assert chunks[0] == "id: 1\ndata: line1\ndata: line2\n\n"


def test_terminal_event_contains_lifecycle_status():
    """Structured terminal event несёт фактический status задачи."""
    import tasks as tm

    task_id, log_q, result, cancel_evt = create_task("parse_edition")

    def worker(url):
        pass

    tm.start_worker_thread(task_id, worker, ("u",))
    # worker ничего не кладёт в queue — done не наступит; ставим вручную
    deadline = time.time() + 2
    while time.time() < deadline:
        entry = tm.tasks[task_id]
        if entry["status"] == "completed":
            break
        time.sleep(0.01)
    log_q.put("__DONE__")
    chunks = list(stream_generator(task_id))
    terminal = [c for c in chunks if c.startswith("event: terminal")]
    assert terminal == ['event: terminal\ndata: {"status": "completed"}\n\n']


def test_cursor_replay_skips_already_seen_events():
    task_id, log_q, result, cancel_evt = create_task("x")
    for i in range(1, 5):
        log_q.put(f"m{i}")
    log_q.put("__DONE__")

    # Клиент уже видел события 1-2 — replay начинается с 3.
    chunks = list(stream_generator(task_id, last_event_id=2))
    assert chunks[0] == "id: 3\ndata: m3\n\n"
    assert chunks[1] == "id: 4\ndata: m4\n\n"
    assert not any("m1" in c or "m2" in c for c in chunks)


def test_invalid_last_event_id_falls_back_to_full_replay():
    task_id, log_q, result, cancel_evt = create_task("x")
    log_q.put("m1")
    log_q.put("__DONE__")
    chunks = list(stream_generator(task_id, last_event_id="garbage"))
    assert chunks[0] == "id: 1\ndata: m1\n\n"


def test_stream_endpoint_passes_last_event_id_header():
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
    client = app.test_client()

    task_id, log_q, result, cancel_evt = create_task("parse_edition")
    log_q.put("first")
    log_q.put("second")
    log_q.put("__DONE__")

    # Без header — полный replay.
    resp = client.get(f"/stream/{task_id}")
    body = resp.get_data(as_text=True)
    assert "id: 1\ndata: first" in body
    assert "data: __DONE__" in body
    assert resp.headers["Cache-Control"] == "no-cache"
    assert resp.headers["X-Accel-Buffering"] == "no"

    # С Last-Event-ID=1 — только пропущенные.
    resp = client.get(f"/stream/{task_id}", headers={"Last-Event-ID": "1"})
    body = resp.get_data(as_text=True)
    assert "data: first" not in body
    assert "id: 2\ndata: second" in body


def test_stream_format_remains_compatible_for_single_line_messages():
    """Legacy contract: однострочное сообщение по-прежнему приходит как
    `data: <msg>` в e.data браузера — id/terminal строки EventSource обрабатывает
    прозрачно и в onmessage не передаёт."""
    task_id, log_q, result, cancel_evt = create_task("x")
    log_q.put("обычный лог")
    log_q.put("__DONE__")
    chunks = list(stream_generator(task_id))
    data_lines = [
        line[6:]
        for chunk in chunks
        for line in chunk.splitlines()
        if line.startswith("data: ") and chunk.startswith("id:")
    ]
    assert data_lines == ["обычный лог"]
