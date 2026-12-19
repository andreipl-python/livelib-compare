"""Ports (интерфейсы зависимостей) application layer.

Protocols описывают минимальные контракты внешних зависимостей use cases.
Конкретные реализации собираются в composition root; тесты могут подставлять
fakes/mocks без heavyweight DI framework.
"""

from typing import Any, Callable, List, Protocol, Tuple


class ContentNormalizer(Protocol):
    """Порт нормализации пользовательского текста содержания."""

    def __call__(self, text: str) -> List[dict]:
        ...


class TaskLauncher(Protocol):
    """Порт запуска фоновой задачи с worker legacy signature."""

    def launch(
        self,
        task_type: str,
        worker: Callable,
        args: Tuple,
        pass_task_id: bool = False,
    ) -> str:
        """Создаёт task, запускает worker в фоне и возвращает task_id.

        `pass_task_id` воспроизводит legacy contract search worker: task_id
        добавляется последним positional аргументом после cancel event.
        """
        ...


class ParseWorkers(Protocol):
    """Порт browser-heavy parser workers."""

    run_parser: Callable
    run_books_parser: Callable
    run_author_parser: Callable


class ContentWorkers(Protocol):
    """Порт browser-heavy content workers."""

    run_content_filler: Callable
    run_content_search: Callable
    run_update_content: Callable
    run_load_content: Callable
    run_copy_content: Callable
    run_research_items: Callable
    run_update_preview: Callable
