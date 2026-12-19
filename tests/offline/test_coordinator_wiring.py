"""Offline API tests интеграции browser-heavy endpoints с coordinator (LLC-029)."""

import ast
import threading
import time
from pathlib import Path

import pytest

from livelib_compare import create_app
from livelib_compare.application.browser_coordinator import BrowserWorkloadCoordinator
from livelib_compare.application.composition import Container, LegacyTaskLauncher
from tasks import TaskManager, get_task_manager

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


class BlockingWorkers:
    """Fake browser workers с контролируемой блокировкой."""

    def __init__(self):
        self.gate = threading.Event()
        self.started = []

    def _worker(self, name):
        def run(*args):
            self.started.append(name)
            self.gate.wait(3.0)

        return run

    def __getattr__(self, name):
        if name.startswith("run_"):
            return self._worker(name)
        raise AttributeError(name)


def _wired_app(coordinator):
    workers = BlockingWorkers()
    container = Container(
        task_launcher=LegacyTaskLauncher(coordinator),
        normalizer=lambda text: [{"title": "x"}],
        parse_workers=workers,
        content_workers=workers,
        coordinator=coordinator,
    )
    app = create_app(container=container)
    app.config["TESTING"] = True
    return app, workers


def wait_for(predicate, timeout=2.0, what="condition"):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


def test_second_browser_task_waits_in_fifo_while_first_active():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    app, workers = _wired_app(coordinator)
    client = app.test_client()
    book = "https://www.livelib.ru/book/1008005947-x"

    r1 = client.post("/parse", json={"url": "https://www.livelib.ru/book/1-x/editions"})
    id1 = r1.get_json()["task_id"]
    wait_for(lambda: manager.get(id1)["status"] == "running", what="first running")

    r2 = client.post("/parse_books", json={"urls": [book, book]})
    id2 = r2.get_json()["task_id"]
    r3 = client.post("/fill_content", json={"url": book, "items": [{"t": 1}]})
    id3 = r3.get_json()["task_id"]

    # HTTP contracts не изменились — task_id возвращается немедленно,
    # но browser tasks сериализованы: вторая/третья ждут в FIFO.
    assert manager.get(id2)["status"] == "queued"
    assert manager.get(id3)["status"] == "queued"
    assert coordinator.queue_state()["active"] == id1
    assert coordinator.queue_state()["pending"] == [id2, id3]
    assert workers.started == ["run_parser"]  # только первая запущена

    workers.gate.set()
    wait_for(
        lambda: len(workers.started) == 3, what="all workers eventually start"
    )
    assert workers.started == ["run_parser", "run_books_parser", "run_content_filler"]


def test_non_browser_endpoint_responds_while_browser_task_active():
    manager = TaskManager()
    coordinator = BrowserWorkloadCoordinator(manager)
    app, workers = _wired_app(coordinator)
    client = app.test_client()

    r1 = client.post("/parse", json={"url": "https://www.livelib.ru/book/1-x/editions"})
    id1 = r1.get_json()["task_id"]
    wait_for(lambda: manager.get(id1)["status"] == "running", what="running")
    try:
        started = time.time()
        resp = client.post("/normalize_content", json={"text": "abc"})
        assert resp.status_code == 200
        assert time.time() - started < 2.0
    finally:
        workers.gate.set()


def test_all_browser_task_types_go_through_same_coordinator():
    """Structural: default composition создаёт один coordinator и launcher
    делегирует ему, а не запускает threads напрямую."""
    from livelib_compare.application.composition import (
        LegacyTaskLauncher,
        create_default_container,
    )

    container = create_default_container()
    assert container.coordinator is not None
    assert isinstance(container.task_launcher, LegacyTaskLauncher)

    # Structural no-bypass: parsing/content blueprints не запускают workers
    # вне coordinator — нет прямых imports lifecycle функций.
    api_dir = ROOT / "Base" / "livelib_compare" / "interfaces" / "api"
    forbidden = {"create_task", "start_background", "start_worker_thread", "launch_task"}
    for name in ("parsing_routes.py", "content_routes.py"):
        tree = ast.parse((api_dir / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imported.update(alias.name for alias in node.names)
        assert not (forbidden & imported), name


def test_research_items_wired_through_coordinator():
    """`/research_items` переведён на background task/coordinator (LLC-049):
    синхронный browser endpoint устранён, repeated search участвует в очереди."""
    source = (
        ROOT / "Base" / "livelib_compare" / "interfaces" / "api" / "content_routes.py"
    ).read_text(encoding="utf-8")
    assert "research_items_sync" not in source
    assert "launch_research" in source
    # legacy sync worker удалён из content_editor
    editor_source = (ROOT / "Base" / "livelib_compare" / "application" / "content_workflows.py").read_text(encoding="utf-8")
    assert "def research_items_sync" not in editor_source
    assert "def run_research_items" in editor_source


def test_queue_state_api_empty_running_queued_cancel_states():
    # Production wiring: coordinator поверх module-level manager — те же
    # entries видны lifecycle routes (`/cancel`) через registry facade.
    manager = get_task_manager()
    coordinator = BrowserWorkloadCoordinator(manager)
    app, workers = _wired_app(coordinator)
    client = app.test_client()
    book = "https://www.livelib.ru/book/1008005947-x"

    # empty state
    resp = client.get("/queue/state")
    assert resp.status_code == 200
    assert resp.get_json() == {
        "active": None,
        "queued": [],
        "counts": {"active": 0, "queued": 0},
    }

    r1 = client.post("/parse", json={"url": "https://www.livelib.ru/book/1-x/editions"})
    id1 = r1.get_json()["task_id"]
    wait_for(lambda: manager.get(id1)["status"] == "running", what="running")
    r2 = client.post("/parse_books", json={"urls": [book, book]})
    id2 = r2.get_json()["task_id"]
    r3 = client.post("/fill_content", json={"url": book, "items": [{"t": 1}]})
    id3 = r3.get_json()["task_id"]

    state = client.get("/queue/state").get_json()
    assert state["counts"] == {"active": 1, "queued": 2}
    assert state["active"]["task_id"] == id1
    assert state["active"]["type"] == "parse_edition"
    assert state["active"]["status"] == "running"
    assert state["active"]["cancel_requested"] is False
    positions = {q["task_id"]: q["position"] for q in state["queued"]}
    assert positions == {id2: 1, id3: 2}
    # никаких sensitive данных: только ids/types/statuses/cancel flag
    allowed = {"task_id", "type", "status", "cancel_requested", "position"}
    assert set(state["active"]) <= allowed
    for q in state["queued"]:
        assert set(q) <= allowed

    # cancellation visibility: запрос отмены queued задачи виден в state
    client.post(f"/cancel/{id2}")
    state = client.get("/queue/state").get_json()
    flagged = {q["task_id"]: q["cancel_requested"] for q in state["queued"]}
    assert flagged[id2] is True
    assert flagged[id3] is False

    workers.gate.set()
    wait_for(lambda: len(workers.started) == 2, what="cancelled task skipped")
    # отменённая в очереди задача никогда не запускает worker
    assert "run_books_parser" not in workers.started


def test_queue_state_api_without_coordinator_returns_empty():
    """Container без coordinator (custom test wiring) — честный empty state."""
    container = Container(
        task_launcher=None,
        normalizer=lambda text: [],
        parse_workers=None,
        content_workers=None,
    )
    from livelib_compare import create_app as make_app

    app = make_app(container=container)
    app.config["TESTING"] = True
    resp = app.test_client().get("/queue/state")
    assert resp.status_code == 200
    assert resp.get_json()["counts"] == {"active": 0, "queued": 0}

