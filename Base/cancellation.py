"""Единый cancellation protocol для browser workflows (LLC-027).

Фазовая модель выполнения browser-heavy операций:

1. PREPARATION — чтение страниц, поиск кандидатов, построение плана.
   Отмена безопасна всегда: ни одного destructive action не выполнено.
2. DESTRUCTIVE_BATCH — применение изменений на LiveLib (add/delete/update
   строк содержания). Browser operations нельзя отменить мгновенно: токен
   проверяется на границе каждого действия. Отмена во время batch означает,
   что уже применённые действия необратимы — они обязаны протоколироваться
   (count + описание в task log/result).
3. FINALIZE — запись результата, DONE. Destructive actions уже не выполняются.

Существующие workers (`parsers.py`, `content_editor.py`) исторически получают
plain `threading.Event` и проверяют его кооперативно на границах batch items —
этот модуль не ломает их contract, а формализует протокол для нового кода:
`CancellationToken` — каноническая обёртка, которая добавляет typed ошибку,
точки проверки и пользовательскую видимость состояния отмены.
"""

import threading


class TaskCancelledError(Exception):
    """Задача отменена кооперативно; worker обязан завершиться без destructive actions."""

    def __init__(self, point=""):
        self.point = point
        suffix = f" на этапе {point}" if point else ""
        super().__init__(f"Задача отменена{suffix}")


# Фазы выполнения browser workflow.
PHASE_PREPARATION = "preparation"
PHASE_DESTRUCTIVE_BATCH = "destructive_batch"
PHASE_FINALIZE = "finalize"


class CancellationToken:
    """Канонический cancellation token поверх threading.Event.

    Обратно совместим с legacy workers: `.event` — тот же объект, который
    передаётся в существующие workers как `cancel_event`.
    """

    def __init__(self, event=None):
        self.event = event if event is not None else threading.Event()

    @classmethod
    def from_event(cls, event):
        """Оборачивает существующий threading.Event без создания нового."""
        return cls(event)

    def is_set(self):
        return self.event.is_set()

    def cancel(self):
        self.event.set()

    def wait(self, timeout=None):
        return self.event.wait(timeout)

    def throw_if_cancelled(self, point=""):
        """Проверка границы отмены; бросает TaskCancelledError при cancel."""
        if self.event.is_set():
            raise TaskCancelledError(point)

    def check_batch_boundary(self, log_queue, phase, applied=0, total=None):
        """Проверка на границе destructive batch item.

        Возвращает True, если выполнение может продолжаться. При отмене пишет
        пользовательски видимое сообщение: до destructive batch — без счётчика,
        во время batch — с количеством уже применённых (необратимых) действий.
        """
        if not self.event.is_set():
            return True
        if phase == PHASE_DESTRUCTIVE_BATCH and applied:
            log_queue.put(
                f"\n[!] Отменено пользователем: уже применено {applied} действий, "
                "они не могут быть откачены автоматически"
            )
        else:
            log_queue.put("\n[!] Отменено пользователем")
        return False


def notify_cancellation_requested(log_queue):
    """Пользовательски видимое подтверждение запроса отмены.

    Browser operations нельзя отменить мгновенно — сообщение показывает, что
    запрос принят и worker остановится на ближайшей безопасной границе.
    """
    log_queue.put("[!] Отмена запрошена — завершаю текущую операцию...")
