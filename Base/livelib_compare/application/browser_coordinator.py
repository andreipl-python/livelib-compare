"""BrowserWorkloadCoordinator: FIFO serialization browser-heavy задач.

Ограничивает параллелизм browser workflows одной активной задачей: persistent
profile, captcha flows и редактор LiveLib не выдерживают конкурентных browser
sessions разных задач. Остальные задачи стоят в FIFO-очереди с явной позицией.
Non-browser operations через coordinator не проходят и не блокируются.

Parallel tabs внутри одной parsing задачи не затрагиваются — coordinator
работает на границе задач, а не внутри worker.
"""

import threading
import time
from collections import deque


class BrowserWorkloadCoordinator:
    """FIFO coordinator: одновременно активна не более одной browser задачи."""

    def __init__(self, task_manager):
        self._manager = task_manager
        self._lock = threading.RLock()
        self._pending = deque()  # task_ids в порядке FIFO
        self._active_id = None

    def submit(self, task_type, worker, args):
        """Создаёт задачу и ставит в FIFO. Возвращает task_id.

        `args` — либо готовый tuple positional args worker, либо callable
        `(log_q, result, cancel_evt, task_id) -> tuple` для composition,
        которой нужны task pieces (например, legacy pass_task_id contract).

        Задача стартует немедленно только если нет активной; иначе остаётся
        в статусе queued до освобождения browser slot. Отменённая до старта
        задача destructive actions не выполняет: при dequeue она помечается
        cancelled и пропускается без запуска worker.
        """
        task_id, log_q, result, cancel_evt = self._manager.create(task_type)
        if callable(args):
            args = args(log_q, result, cancel_evt, task_id)
        with self._lock:
            self._pending.append((task_id, worker, args))
        self._pump()
        return task_id

    def queue_state(self):
        """Snapshot состояния для diagnostics/API: active + ordered pending ids."""
        with self._lock:
            return {
                "active": self._active_id,
                "pending": [task_id for task_id, _, _ in self._pending],
            }

    def queue_details(self):
        """Детализированный snapshot для API: active/queued entries с
        type/status/cancel_requested и FIFO positions. Без sensitive данных —
        только ids/types/statuses. Данные берутся из собственного manager
        coordinator, а не из module-level registry."""
        state = self.queue_state()
        active = None
        queued = []
        if state["active"] is not None:
            entry = self._manager.get(state["active"])
            if entry is not None:
                active = self._entry_view(state["active"], entry)
        for position, task_id in enumerate(state["pending"], 1):
            entry = self._manager.get(task_id)
            if entry is None:
                continue
            view = self._entry_view(task_id, entry)
            view["position"] = position
            queued.append(view)
        return {
            "active": active,
            "queued": queued,
            "counts": {"active": 1 if active else 0, "queued": len(queued)},
        }

    @staticmethod
    def _entry_view(task_id, entry):
        return {
            "task_id": task_id,
            "type": entry.get("task_type"),
            "status": entry.get("status"),
            "cancel_requested": bool(entry["cancel"].is_set()),
        }

    def position_of(self, task_id):
        """Позиция в очереди: 0 — активна, 1+ — порядковый номер ожидания, None — нет."""
        with self._lock:
            if self._active_id == task_id:
                return 0
            for index, (pending_id, _, _) in enumerate(self._pending, 1):
                if pending_id == task_id:
                    return index
            return None

    def _pump(self):
        """Запускает следующую queued задачу, если browser slot свободен."""
        with self._lock:
            if self._active_id is not None:
                return
            while self._pending:
                task_id, worker, args = self._pending.popleft()
                entry = self._manager.get(task_id)
                if entry is None:
                    continue
                if entry["cancel"].is_set():
                    # Отменена в очереди — без запуска и destructive actions.
                    entry["status"] = "cancelled"
                    entry["finished_at"] = time.time()
                    try:
                        entry["queue"].put("[!] Отменено пользователем")
                        entry["queue"].put("__DONE__")
                    except Exception:
                        pass
                    continue
                self._active_id = task_id
                break
            else:
                return
        self._start_active(worker, args)

    def _start_active(self, worker, args):
        task_id = self._active_id

        def guarded(*a):
            try:
                worker(*a)
            finally:
                self._finish(task_id)

        self._manager.start_worker(task_id, guarded, args)

    def _finish(self, task_id):
        with self._lock:
            if self._active_id == task_id:
                self._active_id = None
        self._pump()
