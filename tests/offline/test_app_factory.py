"""Offline smoke tests для package application factory и compatibility entry point."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from flask import Flask

from config import resource_path
from livelib_compare import create_app

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
BASE_DIR = ROOT / "Base"
AUTOMATIC_FLASK_METHODS = {"HEAD", "OPTIONS"}


def _custom_routes(flask_app):
    routes = set()
    for rule in flask_app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        for method in rule.methods - AUTOMATIC_FLASK_METHODS:
            routes.add((method, rule.rule))
    return routes


def _documented_routes():
    contracts = json.loads((ROOT / "docs" / "api_contracts.json").read_text(encoding="utf-8"))
    return {
        (method, endpoint["path"])
        for endpoint in contracts["endpoints"]
        for method in endpoint["methods"]
    }


def test_create_app_returns_independent_flask_instances_with_legacy_root_layout():
    first = create_app()
    second = create_app()

    assert isinstance(first, Flask)
    assert isinstance(second, Flask)
    assert first is not second
    assert first.import_name == "livelib_compare"
    assert first.root_path == str(BASE_DIR)
    assert first.template_folder == resource_path("templates")
    assert first.static_folder == str(BASE_DIR / "static")
    assert first.template_folder == second.template_folder
    assert _custom_routes(first) == _custom_routes(second)


def test_factory_runtime_routes_match_documented_api_inventory():
    flask_app = create_app()

    assert _custom_routes(flask_app) == _documented_routes()


def test_factory_app_startup_index_and_fun_fact_smoke():
    client = create_app().test_client()

    index_response = client.get("/")
    assert index_response.status_code == 200
    assert index_response.content_type.startswith("text/html")
    assert index_response.headers["Cache-Control"] == "no-cache, no-store, must-revalidate"
    assert index_response.headers["Pragma"] == "no-cache"
    assert index_response.headers["Expires"] == "0"

    fact_response = client.get("/api/fun-fact")
    assert fact_response.status_code == 200
    assert set(fact_response.get_json()) == {"icon", "text"}


def test_factory_can_be_used_without_importing_legacy_entrypoint():
    script = f"""
import sys
sys.path.insert(0, {str(BASE_DIR)!r})
from livelib_compare import create_app
flask_app = create_app()
print('legacy_entry_imported=' + str('app' in sys.modules))
print('custom_rule_count=' + str(sum(1 for rule in flask_app.url_map.iter_rules() if rule.endpoint != 'static')))
"""
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 0, result.stderr
    assert "legacy_entry_imported=False" in result.stdout
    assert "custom_rule_count=49" in result.stdout


def test_legacy_compatibility_module_exposes_factory_created_app():
    import app as app_module

    assert isinstance(app_module.app, Flask)
    assert _custom_routes(app_module.app) == _documented_routes()


def test_entrypoint_debug_path_delegates_to_flask_run(monkeypatch):
    import app as app_module

    calls = []

    class FakeFlaskApp:
        def run(self, **kwargs):
            calls.append(("run", kwargs))

    def fake_log_startup():
        calls.append(("log_startup", {}))

    monkeypatch.setattr(app_module, "app", FakeFlaskApp())
    monkeypatch.setattr(app_module, "log_startup", fake_log_startup)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)

    app_module.main()

    assert calls == [
        ("log_startup", {}),
        ("run", {"debug": True, "port": 5000, "threaded": True}),
    ]


def test_entrypoint_frozen_path_delegates_to_tray_runner(monkeypatch):
    import app as app_module
    import tray

    calls = []
    fake_app = object()

    def fake_log_startup():
        calls.append(("log_startup",))

    def fake_run_with_tray(flask_app, port):
        calls.append(("tray", flask_app, port))

    monkeypatch.setattr(app_module, "app", fake_app)
    monkeypatch.setattr(app_module, "log_startup", fake_log_startup)
    monkeypatch.setattr(tray, "run_with_tray", fake_run_with_tray)
    # single-instance mutex изолирован от реальной системы: запущенный
    # exe на машине разработчика не должен влиять на offline-тест
    monkeypatch.setattr("single_instance.acquire_mutex", lambda: True)
    monkeypatch.setattr(sys, "_MEIPASS", str(ROOT / "frozen"), raising=False)

    app_module.main()

    assert calls == [("log_startup",), ("tray", fake_app, 5000)]


def test_entrypoint_second_instance_only_opens_window(monkeypatch):
    """Повторный запуск exe: mutex занят — окно открывается, сервер не стартует."""
    import app as app_module
    import tray

    calls = []

    monkeypatch.setattr(app_module, "log_startup", lambda: calls.append(("log",)))
    monkeypatch.setattr(
        tray, "run_with_tray", lambda *a: calls.append(("tray",))
    )
    monkeypatch.setattr("single_instance.acquire_mutex", lambda: False)
    monkeypatch.setattr(
        "appwindow.open_app_window", lambda url: calls.append(("open", url))
    )
    monkeypatch.setattr(sys, "_MEIPASS", str(ROOT / "frozen"), raising=False)

    app_module.main()

    assert ("tray",) not in calls
    assert ("open", "http://127.0.0.1:5000") in calls


def test_target_package_skeleton_layers_are_importable():
    import importlib

    for package_name in (
        "livelib_compare.application",
        "livelib_compare.domain",
        "livelib_compare.infrastructure",
        "livelib_compare.interfaces",
        "livelib_compare.interfaces.api",
    ):
        module = importlib.import_module(package_name)
        assert module.__name__ == package_name


def test_pyinstaller_spec_explicitly_includes_application_package_modules():
    spec = (BASE_DIR / "LiveLibCompare.spec").read_text(encoding="utf-8")

    assert "['app.py']" in spec
    for module_name in (
        "livelib_compare",
        "livelib_compare.factory",
        "livelib_compare.interfaces.api.routes",
    ):
        assert repr(module_name) in spec


EXPECTED_BLUEPRINTS = {
    "misc",
    "settings",
    "parsing",
    "content", "import_content",
    "tasks",
    "saved",
    "series",
    "viz",
    "diagnostics",
    "logs",
    "update",
}


def test_factory_registers_exactly_expected_bounded_context_blueprints():
    from livelib_compare import create_app

    flask_app = create_app()

    assert set(flask_app.blueprints) == EXPECTED_BLUEPRINTS


def test_every_non_static_rule_is_namespaced_by_its_blueprint():
    from livelib_compare import create_app

    flask_app = create_app()

    for rule in flask_app.url_map.iter_rules():
        if rule.endpoint == "static":
            continue
        blueprint, _, handler = rule.endpoint.partition(".")
        assert blueprint in EXPECTED_BLUEPRINTS, rule.endpoint
        assert handler, rule.endpoint


def test_blueprint_modules_define_single_blueprint_without_app_level_routes():
    import ast

    api_dir = BASE_DIR / "livelib_compare" / "interfaces" / "api"
    module_names = {
        "misc_routes",
        "settings_routes",
        "parsing_routes",
        "content_routes",
        "import_routes",
        "tasks_routes",
        "saved_routes",
        "series_routes",
        "viz_routes",
        "diagnostics_routes",
        "logs_routes",
        "update_routes",
    }
    found = {}
    for module_path in sorted(api_dir.glob("*_routes.py")):
        tree = ast.parse(module_path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                func = node.value.func
                if isinstance(func, ast.Name) and func.id == "Blueprint":
                    found[module_path.stem] = [
                        target.id for target in node.targets if isinstance(target, ast.Name)
                    ]
    assert set(found) == module_names
    assert all(targets == ["bp"] for targets in found.values())
