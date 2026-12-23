"""Lightweight composition root application layer.

Собирает конкретные реализации ports из legacy modules и предоставляет
use cases. Без DI framework: один dataclass-контейнер с explicit wiring.
Тесты могут конструировать `Container` с fakes напрямую.
"""

from dataclasses import dataclass

from .use_cases import (
    LaunchContentTaskUseCase,
    LaunchParserTaskUseCase,
    LaunchSeriesTaskUseCase,
    NormalizeContentUseCase,
)


class LegacyTaskLauncher:
    """TaskLauncher поверх TaskManager и BrowserWorkloadCoordinator.

    Все browser-heavy task types сериализуются через FIFO coordinator:
    одновременно активна не более одной browser задачи. Порядок positional
    args worker сохраняется прежним, включая legacy pass_task_id contract.
    """

    def __init__(self, coordinator):
        self._coordinator = coordinator

    def launch(self, task_type, worker, args, pass_task_id=False):
        def build_args(log_q, result, cancel_evt, task_id):
            full_args = args + (log_q, result, cancel_evt)
            if pass_task_id:
                full_args = full_args + (task_id,)
            return full_args

        return self._coordinator.submit(task_type, worker, build_args)


class LegacyParseWorkers:
    """ParseWorkers поверх текущего `parsers` module."""

    def __init__(self):
        from parsers import run_parser, run_books_parser, run_author_parser

        self.run_parser = run_parser
        self.run_books_parser = run_books_parser
        self.run_author_parser = run_author_parser


class LegacyContentWorkers:
    """ContentWorkers поверх application workflows (LLC-058 canonical home)."""

    def __init__(self):
        from livelib_compare.application.content_workflows import (
            run_content_filler,
            run_content_search,
            run_update_content,
            run_load_content,
            run_copy_content,
            run_research_items,
            run_update_preview,
            run_fill_preview,
        )

        self.run_content_filler = run_content_filler
        self.run_content_search = run_content_search
        self.run_update_content = run_update_content
        self.run_load_content = run_load_content
        self.run_copy_content = run_copy_content
        self.run_research_items = run_research_items
        self.run_update_preview = run_update_preview
        self.run_fill_preview = run_fill_preview

        from livelib_compare.application.create_book_workflow import run_create_book

        self.run_create_book = run_create_book


class LegacySeriesWorkers:
    """SeriesWorkers поверх application series workflows."""

    def __init__(self):
        from livelib_compare.application.series_workflows import run_series_index

        self.run_series_index = run_series_index


@dataclass
class Container:
    """Composition root: dependencies и use cases приложения."""

    task_launcher: object
    normalizer: object
    parse_workers: object
    content_workers: object
    series_workers: object = None
    coordinator: object = None

    @property
    def normalize_content(self):
        return NormalizeContentUseCase(self.normalizer)

    @property
    def parser_tasks(self):
        return LaunchParserTaskUseCase(self.task_launcher, self.parse_workers)

    @property
    def content_tasks(self):
        return LaunchContentTaskUseCase(self.task_launcher, self.content_workers)

    @property
    def series_tasks(self):
        return LaunchSeriesTaskUseCase(self.task_launcher, self.series_workers)


def create_default_container():
    """Собирает container с production wiring поверх legacy modules."""
    from text_processing import normalize_content_list

    from tasks import get_task_manager

    from .browser_coordinator import BrowserWorkloadCoordinator

    coordinator = BrowserWorkloadCoordinator(get_task_manager())
    return Container(
        task_launcher=LegacyTaskLauncher(coordinator),
        normalizer=normalize_content_list,
        parse_workers=LegacyParseWorkers(),
        content_workers=LegacyContentWorkers(),
        series_workers=LegacySeriesWorkers(),
        coordinator=coordinator,
    )
