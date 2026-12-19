"""Offline unit tests application use cases с fake dependencies (LLC-022)."""

import ast
from pathlib import Path

import pytest

from livelib_compare.application.use_cases import (
    LaunchContentTaskUseCase,
    LaunchParserTaskUseCase,
    NormalizeContentUseCase,
)

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


class FakeLauncher:
    def __init__(self):
        self.calls = []

    def launch(self, task_type, worker, args, pass_task_id=False):
        self.calls.append(
            {
                "task_type": task_type,
                "worker": worker,
                "args": args,
                "pass_task_id": pass_task_id,
            }
        )
        return "fake-task-id"


class FakeParseWorkers:
    def __init__(self):
        self.run_parser = object()
        self.run_books_parser = object()
        self.run_author_parser = object()


class FakeContentWorkers:
    def __init__(self):
        self.run_content_filler = object()
        self.run_content_search = object()
        self.run_update_content = object()
        self.run_load_content = object()
        self.run_copy_content = object()
        self.run_research_items = object()


def test_normalize_content_use_case_delegates_to_normalizer_port():
    seen = []

    def fake_normalizer(text):
        seen.append(text)
        return [{"title": "x"}]

    use_case = NormalizeContentUseCase(fake_normalizer)
    assert use_case.execute("raw text") == [{"title": "x"}]
    assert seen == ["raw text"]


def test_parser_task_use_case_launches_correct_task_types_and_args():
    launcher = FakeLauncher()
    workers = FakeParseWorkers()
    use_case = LaunchParserTaskUseCase(launcher, workers)

    assert use_case.launch_edition("url-e") == "fake-task-id"
    use_case.launch_books(["u1", "u2"])
    use_case.launch_author("url-a")

    assert launcher.calls == [
        {
            "task_type": "parse_edition",
            "worker": workers.run_parser,
            "args": ("url-e",),
            "pass_task_id": False,
        },
        {
            "task_type": "parse_books",
            "worker": workers.run_books_parser,
            "args": (["u1", "u2"],),
            "pass_task_id": False,
        },
        {
            "task_type": "parse_author",
            "worker": workers.run_author_parser,
            "args": ("url-a", True),
            "pass_task_id": False,
        },
    ]


def test_content_task_use_case_preserves_legacy_worker_contracts():
    launcher = FakeLauncher()
    workers = FakeContentWorkers()
    use_case = LaunchContentTaskUseCase(launcher, workers)

    use_case.launch_fill("url", [{"a": 1}])
    use_case.launch_search("url", [{"b": 2}])
    use_case.launch_load("url")
    use_case.launch_update("url", [{"c": 3}])
    use_case.launch_copy("src", "dst")

    types = [c["task_type"] for c in launcher.calls]
    assert types == [
        "fill_content",
        "search_content",
        "load_content",
        "update_content",
        "copy_content",
    ]
    # Только search передаёт task_id последним positional аргументом worker.
    assert [c["pass_task_id"] for c in launcher.calls] == [
        False,
        True,
        False,
        False,
        False,
    ]
    assert launcher.calls[0]["worker"] is workers.run_content_filler
    assert launcher.calls[1]["worker"] is workers.run_content_search
    assert launcher.calls[2]["worker"] is workers.run_load_content
    assert launcher.calls[3]["worker"] is workers.run_update_content
    assert launcher.calls[4]["worker"] is workers.run_copy_content
    assert launcher.calls[4]["args"] == ("src", "dst")


def test_legacy_task_launcher_composes_worker_args_in_legacy_order():
    import time

    from livelib_compare.application.browser_coordinator import (
        BrowserWorkloadCoordinator,
    )
    from livelib_compare.application.composition import LegacyTaskLauncher
    from tasks import TaskManager

    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    launcher = LegacyTaskLauncher(coordinator)
    received = []

    def worker(*args):
        received.append(args)

    task_id = launcher.launch("fill_content", worker, ("url", [1]))
    deadline = time.time() + 2
    while not received and time.time() < deadline:
        time.sleep(0.01)
    entry = manager.get(task_id)
    assert received == [
        ("url", [1], entry["queue"], entry["result"], entry["cancel"])
    ]

    launcher.launch("search_content", worker, ("url", [1]), pass_task_id=True)
    deadline = time.time() + 2
    while len(received) < 2 and time.time() < deadline:
        time.sleep(0.01)
    # legacy contract: task_id последним positional arg только у search
    last = received[-1]
    assert len(last) == 6
    assert manager.get(last[-1]) is not None
    assert last[-1] != task_id


def test_routes_do_not_create_tasks_or_browser_sessions_directly():
    """Architectural boundary: parsing/content blueprints — тонкие контроллеры."""
    api_dir = ROOT / "Base" / "livelib_compare" / "interfaces" / "api"
    for name in ("parsing_routes.py", "content_routes.py"):
        tree = ast.parse((api_dir / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
        assert "create_task" not in imported, name
        assert "start_background" not in imported, name
        assert "sync_playwright" not in imported, name
        assert "browser" not in imported, name
        assert "BrowserSession" not in imported, name


def test_launch_author_with_series_flag_is_passed_through():
    """with_series=False прокидывается в worker args (пропуск догрузки серий)."""
    launcher = FakeLauncher()
    workers = FakeParseWorkers()
    use_case = LaunchParserTaskUseCase(launcher, workers)

    use_case.launch_author("url-a", with_series=False)

    assert launcher.calls[-1]["args"] == ("url-a", False)
