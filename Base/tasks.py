"""
Task management: явная модель задач, потокобезопасный реестр, SSE streaming.

TaskManager заменяет прежний timestamp/dict registry: uuid ids устраняют
millisecond collisions, задачи имеют explicit lifecycle
queued/running/completed/failed/cancelled, а состояние доступно без чтения
transient SSE. Module-level API (`tasks`, `create_task`, `start_background`,
`stream_generator`) сохранён как compatibility layer для существующих callers.
"""

import queue
import threading
import time
import uuid

from config import TASK_EXPIRY_SECONDS
from diagnostics_sanitizer import sanitize_text
from logging_system import log_task_message, log_task_start, log_task_end

TERMINAL_STATUSES = {"completed", "failed", "cancelled"}

MAX_EVENTS_PER_TASK = 1000


class _EventCaptureQueue(queue.Queue):
    """Queue, которая передаёт каждое сообщение в event sink при production.

    Capture происходит в момент `put` (production side), а не при consumption
    SSE клиентом: события персистятся и сохраняются в истории задачи даже если
    EventSource никогда не подключался, отключился или молчит.
    """

    def __init__(self, on_put):
        super().__init__()
        self._on_put = on_put

    def put(self, item, block=True, timeout=None):
        try:
            self._on_put(item)
        except Exception:
            # Sink failure не должен ломать worker/task execution.
            pass
        return super().put(item, block, timeout)


class TaskManager:
    """Потокобезопасный реестр фоновых задач с explicit lifecycle."""

    def __init__(self, expiry_seconds=TASK_EXPIRY_SECONDS):
        self._lock = threading.RLock()
        self._tasks = {}
        self._expiry_seconds = expiry_seconds

    def cleanup(self):
        """Remove tasks older than expiry seconds."""
        now = time.time()
        with self._lock:
            expired = [
                k
                for k, v in self._tasks.items()
                if now - v.get("created", 0) > self._expiry_seconds
            ]
            for k in expired:
                del self._tasks[k]

    def create(self, task_type=""):
        """Create a new task with log queue, result holder, and cancel event.

        Returns legacy tuple (task_id, log_queue, result_holder, cancel_event).
        Task id — uuid4 hex: в отличие от timestamp-ms не допускает collisions
        при быстром последовательном создании.
        """
        self.cleanup()
        task_id = uuid.uuid4().hex
        result = {}
        cancel_evt = threading.Event()
        entry = {
            "id": task_id,
            "queue": None,
            "result": result,
            "cancel": cancel_evt,
            "created": time.time(),
            "task_type": task_type,
            "status": "queued",
            "error": None,
            "finished_at": None,
            "events": [],
            "event_seq": 0,
            "done": False,
            "wakeup": threading.Event(),
        }

        def capture(msg, _entry=entry, _task_id=task_id, _task_type=task_type):
            try:
                if msg == "__DONE__":
                    log_task_end(_task_id, _task_type)
                    _entry["done"] = True
                    return
                # Файловый лог персистится при production независимо от SSE client.
                log_task_message(_task_id, msg)
                # In-memory история для reconnect/inspection; sanitize на случай
                # accidental secret material в сообщении. Ограничена по размеру.
                # seq монотонно растёт и не переиспользуется после eviction —
                # это курсор reconnect semantics SSE.
                _entry["event_seq"] += 1
                events = _entry["events"]
                events.append(
                    {
                        "seq": _entry["event_seq"],
                        "at": time.time(),
                        "message": sanitize_text(str(msg)),
                    }
                )
                if len(events) > MAX_EVENTS_PER_TASK:
                    del events[: len(events) - MAX_EVENTS_PER_TASK]
            finally:
                _entry["wakeup"].set()

        log_q = _EventCaptureQueue(capture)
        entry["queue"] = log_q
        with self._lock:
            self._tasks[task_id] = entry
        if task_type:
            log_task_start(task_id, task_type)
        return task_id, log_q, result, cancel_evt

    def launch(self, task_type, worker, args):
        """Создаёт task и запускает worker с lifecycle transitions."""
        task_id = self.create(task_type)[0]
        self.start_worker(task_id, worker, args)
        return task_id

    def start_worker(self, task_id, worker, args):
        """Запускает worker для уже созданной задачи с lifecycle transitions.

        Статус завершения определяется самим runner, а не чтением SSE:
        worker return → completed (или cancelled, если cancel event установлен),
        необработанное исключение → failed с error message и завершением stream.
        """
        with self._lock:
            entry = self._tasks.get(task_id)
        if entry is None:
            raise KeyError(f"unknown task_id: {task_id}")
        log_q = entry["queue"]
        cancel_evt = entry["cancel"]

        def runner():
            with self._lock:
                if entry.get("status") == "queued":
                    entry["status"] = "running"
            try:
                worker(*args)
            except Exception as exc:
                with self._lock:
                    entry["status"] = "failed"
                    entry["error"] = str(exc)[:500]
                    entry["finished_at"] = time.time()
                # Завершаем SSE stream, чтобы клиент не зависал до timeout.
                try:
                    log_q.put(f"[!] Ошибка задачи: {str(exc)[:200]}")
                except Exception:
                    pass
                try:
                    log_q.put("__DONE__")
                except Exception:
                    pass
            else:
                with self._lock:
                    entry["status"] = (
                        "cancelled" if cancel_evt.is_set() else "completed"
                    )
                    entry["finished_at"] = time.time()

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        return thread

    def get(self, task_id):
        with self._lock:
            return self._tasks.get(task_id)

    def snapshot(self):
        """Point-in-time копия реестра для безопасной итерации."""
        with self._lock:
            return dict(self._tasks)


class _TaskRegistryFacade:
    """Compatibility read facade поверх TaskManager для legacy callers.

    Поддерживает `in`, `[task_id]`, `get()` и `items()`; возвращаемые entries —
    те же mutable dicts, поэтому чтение `result`/`cancel`/`queue`/`task_type`
    ведёт себя как прежде.
    """

    def __init__(self, manager):
        self._manager = manager

    def __contains__(self, task_id):
        return self._manager.get(task_id) is not None

    def __getitem__(self, task_id):
        entry = self._manager.get(task_id)
        if entry is None:
            raise KeyError(task_id)
        return entry

    def get(self, task_id, default=None):
        entry = self._manager.get(task_id)
        return entry if entry is not None else default

    def items(self):
        return self._manager.snapshot().items()


_manager = TaskManager()


def get_task_manager():
    """Возвращает process-wide TaskManager для composition root."""
    return _manager

# Compatibility registry facade (ранее — plain dict).
tasks = _TaskRegistryFacade(_manager)


def cleanup_old_tasks():
    """Remove tasks older than TASK_EXPIRY_SECONDS."""
    _manager.cleanup()


def create_task(task_type=""):
    """Create a new background task with log queue, result holder, and cancel event.

    Returns (task_id, log_queue, result_holder, cancel_event).
    """
    return _manager.create(task_type)


def launch_task(task_type, worker, args):
    """Создаёт task и запускает worker с explicit lifecycle transitions."""
    return _manager.launch(task_type, worker, args)


def start_worker_thread(task_id, worker, args):
    """Запускает worker для существующей задачи с lifecycle transitions."""
    return _manager.start_worker(task_id, worker, args)


def start_background(target, args):
    """Start a daemon thread for a background task."""
    thread = threading.Thread(target=target, args=args, daemon=True)
    thread.start()
    return thread


SSE_HEARTBEAT_SECONDS = 15
SSE_POLL_SECONDS = 1.0


def _format_sse_event(seq, message):
    """Форматирует событие с id для Last-Event-ID reconnect semantics.

    Multi-line сообщения разбиваются на отдельные `data:` строки по SSE spec;
    браузер склеивает их обратно через newline, поэтому формат совместим
    с текущим frontend для однострочных сообщений.
    """
    lines = str(message).split("\n") or [""]
    payload = "".join(f"data: {line}\n" for line in lines)
    return f"id: {seq}\n{payload}\n"


def stream_generator(task_id, last_event_id=0):
    """SSE generator: event-sourced tail истории задачи с cursor semantics.

    Генератор не consumpt shared queue — он читает authoritative events
    историю со своим курсором, поэтому reconnect через Last-Event-ID не даёт
    дублей и не теряет события, а несколько consumers не конкурируют.
    Heartbeat передаётся SSE comments (`:`), которые браузерный EventSource
    игнорирует, — long captcha/manual waits больше не завершаются ошибочным
    timeout. Terminal событие дублируется forward-compatible named event
    `terminal` с JSON status перед legacy sentinel `__DONE__`.
    """
    if task_id not in tasks:
        return
    task_info = tasks[task_id]
    wakeup = task_info.get("wakeup")
    try:
        cursor = int(last_event_id or 0)
    except (TypeError, ValueError):
        cursor = 0

    silence = 0.0
    while True:
        if task_id not in tasks:
            # Задача expired/удалена mid-stream.
            return
        events = task_info.get("events") or []
        emitted = False
        for event in events:
            if event["seq"] <= cursor:
                continue
            cursor = event["seq"]
            emitted = True
            yield _format_sse_event(event["seq"], event["message"])
        if emitted:
            silence = 0.0

        if task_info.get("done"):
            # Все события до курсора отправлены — structured terminal + legacy sentinel.
            status = task_info.get("status") or "completed"
            yield f'event: terminal\ndata: {{"status": "{status}"}}\n\n'
            yield "data: __DONE__\n\n"
            return

        if wakeup is None:
            return
        wakeup.wait(SSE_POLL_SECONDS)
        wakeup.clear()
        # Тишина дольше heartbeat interval — отправляем SSE comment heartbeat,
        # чтобы прокси/браузер не считали соединение мёртвым. EventSource
        # игнорирует comment lines, поэтому frontend их не отображает.
        silence += SSE_POLL_SECONDS
        if silence >= SSE_HEARTBEAT_SECONDS:
            silence = 0.0
            yield ":hb\n\n"
