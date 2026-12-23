"""Use cases application layer.

Каждый use case получает зависимости явно (composition root передаёт ports),
поэтому тестируется с fakes без Flask/browser/network. Flask routes остаются
тонкими: validation payload → вызов use case → response.
"""


class NormalizeContentUseCase:
    """Нормализует пользовательский текст в typed items."""

    def __init__(self, normalizer):
        self._normalizer = normalizer

    def execute(self, text):
        return self._normalizer(text)


class LaunchParserTaskUseCase:
    """Запускает parser worker как фоновую задачу и возвращает task_id."""

    def __init__(self, task_launcher, workers):
        self._task_launcher = task_launcher
        self._workers = workers

    def launch_edition(self, url):
        return self._task_launcher.launch(
            "parse_edition", self._workers.run_parser, (url,)
        )

    def launch_books(self, urls):
        return self._task_launcher.launch(
            "parse_books", self._workers.run_books_parser, (urls,)
        )

    def launch_author(self, url, with_series=True):
        return self._task_launcher.launch(
            "parse_author", self._workers.run_author_parser, (url, with_series)
        )


class LaunchContentTaskUseCase:
    """Запускает content worker как фоновую задачу и возвращает task_id."""

    def __init__(self, task_launcher, workers):
        self._task_launcher = task_launcher
        self._workers = workers

    def launch_fill(self, url, items, merge_payload=None):
        worker = self._workers.run_content_filler
        if merge_payload:
            # merge_payload передаётся keyword binding — positional contract
            # worker (url, items, log, result, cancel) не изменяется
            from functools import partial

            worker = partial(worker, merge_payload=merge_payload)
        return self._task_launcher.launch(
            "fill_content", worker, (url, items)
        )

    def launch_fill_preview(self, url, items, fresh_book=False):
        from functools import partial

        worker = self._workers.run_fill_preview
        if fresh_book:
            worker = partial(worker, fresh_book=True)
        return self._task_launcher.launch(
            "fill_preview", worker, (url, items)
        )

    def launch_search(self, url, items):
        # Текущий contract: search worker дополнительно получает task_id,
        # поэтому launch выполняется через partial-like обёртку в launcher.
        return self._task_launcher.launch(
            "search_content",
            self._workers.run_content_search,
            (url, items),
            pass_task_id=True,
        )

    def launch_load(self, url):
        return self._task_launcher.launch(
            "load_content", self._workers.run_load_content, (url,)
        )

    def launch_create_book(self, payload):
        # payload уже проверен Архивариусом в UI — исполнение write-флоу
        return self._task_launcher.launch(
            "create_book", self._workers.run_create_book, (payload,)
        )

    def launch_update_preview(self, url, items):
        return self._task_launcher.launch(
            "update_preview", self._workers.run_update_preview, (url, items)
        )

    def launch_update(self, url, final_items, confirmed_plan=None):
        worker = self._workers.run_update_content
        if confirmed_plan:
            # confirmed_plan передаётся keyword binding — positional contract
            # worker (url, items, log, result, cancel) не изменяется
            from functools import partial

            worker = partial(worker, confirmed_plan=confirmed_plan)
        return self._task_launcher.launch(
            "update_content", worker, (url, final_items)
        )

    def launch_research(self, url, items):
        return self._task_launcher.launch(
            "research_items", self._workers.run_research_items, (url, items)
        )

    def launch_copy(self, source_url, target_url):
        return self._task_launcher.launch(
            "copy_content",
            self._workers.run_copy_content,
            (source_url, target_url),
        )


class LaunchSeriesTaskUseCase:
    """Запускает workflows эпика серий как фоновые задачи."""

    def __init__(self, task_launcher, workers):
        self._task_launcher = task_launcher
        self._workers = workers

    def launch_series_index(self, url):
        return self._task_launcher.launch(
            "series_index", self._workers.run_series_index, (url,)
        )
