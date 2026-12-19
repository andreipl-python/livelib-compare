"""Backend smoke regression suite (LLC-023).

Быстрые offline integration tests: app startup, endpoint availability,
template rendering, базовые error paths. Browser-heavy workers не запускаются:
container подменяется fake task launcher, сеть/LiveLib не используются.
"""

import pytest

from livelib_compare import create_app
from livelib_compare.application.composition import Container

pytestmark = pytest.mark.offline


class _FakeTaskLauncher:
    def __init__(self):
        self.launches = []

    def launch(self, task_type, worker, args, pass_task_id=False):
        self.launches.append(task_type)
        return "smoke-task-id"


class _NullWorkers:
    def __getattr__(self, name):
        return lambda *a, **k: None


@pytest.fixture()
def container():
    return Container(
        task_launcher=_FakeTaskLauncher(),
        normalizer=lambda text: [{"title": "stub"}],
        parse_workers=_NullWorkers(),
        content_workers=_NullWorkers(),
    )


@pytest.fixture()
def app(container):
    flask_app = create_app(container=container)
    flask_app.config["TESTING"] = True
    return flask_app


@pytest.fixture()
def client(app):
    return app.test_client()


# ── Startup/template rendering ──


def test_index_renders_template_with_version_and_no_cache_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.content_type
    html = response.get_data(as_text=True)
    assert "<html" in html.lower()
    # версия прокинута в template rendering — читается динамически из единственного
    # источника (config.APP_VERSION): build auto-bump меняет номер каждую сборку
    import re as _re
    from pathlib import Path as _P
    cfg = (_P(__file__).resolve().parents[2] / "Base" / "config.py").read_text(encoding="utf-8")
    version = _re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', cfg, _re.M).group(1)
    assert version in html
    # app-level no-cache contract
    assert response.headers["Cache-Control"] == "no-cache, no-store, must-revalidate"
    assert response.headers["Pragma"] == "no-cache"
    assert response.headers["Expires"] == "0"


def test_static_route_pattern_registered(app):
    rules = {rule.endpoint: rule.rule for rule in app.url_map.iter_rules()}
    assert rules.get("static") == "/static/<path:filename>"


# ── Endpoint availability matrix ──


def test_fun_fact_returns_icon_and_text_keys(client):
    response = client.get("/api/fun-fact")
    assert response.status_code == 200
    data = response.get_json()
    assert set(data) == {"icon", "text"}
    assert isinstance(data["icon"], str)
    assert isinstance(data["text"], str)


def test_logs_info_returns_path_and_size_keys(client):
    response = client.get("/logs/info")
    assert response.status_code == 200
    data = response.get_json()
    assert set(data) == {"path", "size_bytes"}


def test_normalize_content_endpoint_uses_injected_normalizer(client):
    response = client.post("/normalize_content", json={"text": "anything"})
    assert response.status_code == 200
    assert response.get_json() == {"items": [{"title": "stub"}]}


def test_task_launching_endpoints_return_task_id_without_workers(client, container):
    book = "https://www.livelib.ru/book/1008005947-test"
    author = "https://www.livelib.ru/author/12345/latest/paper-x"
    launches = [
        ("/parse", {"url": "https://www.livelib.ru/book/1-x"}),
        ("/parse_books", {"urls": [book, book]}),
        ("/parse_author", {"url": author}),
        ("/fill_content", {"url": book, "items": [{"t": 1}]}),
        ("/search_content", {"url": book, "items": [{"t": 1}]}),
        ("/load_active_content", {"url": book}),
        ("/update_content", {"url": book, "items": []}),
        ("/copy_content", {"source_url": book, "target_url": book}),
    ]
    for path, payload in launches:
        response = client.post(path, json=payload)
        assert response.status_code == 200, path
        assert response.get_json() == {"task_id": "smoke-task-id"}, path
    assert container.task_launcher.launches == [
        "parse_edition",
        "parse_books",
        "parse_author",
        "fill_content",
        "search_content",
        "load_content",
        "update_content",
        "copy_content",
    ]


# ── Error paths ──


def test_stream_unknown_task_returns_404_plain(client):
    response = client.get("/stream/no-such-task")
    assert response.status_code == 404
    assert response.get_data(as_text=True) == "Task not found"


def test_results_unknown_task_returns_404_json(client):
    response = client.get("/results/no-such-task")
    assert response.status_code == 404
    assert response.get_json() == {"error": "Task not found"}


def test_cancel_unknown_task_still_returns_ok(client):
    response = client.post("/cancel/no-such-task")
    assert response.status_code == 200
    assert response.get_json() == {"ok": True}


def test_method_not_allowed_on_readonly_endpoints(client):
    assert client.post("/api/fun-fact").status_code == 405
    assert client.post("/logs/info").status_code == 405
    assert client.post("/stream/x").status_code == 405


def test_empty_json_body_yields_validation_error_not_500(client):
    for path in ("/parse", "/parse_author", "/fill_content", "/update_content"):
        response = client.post(path, json={})
        assert response.status_code == 400, path
        assert "error" in response.get_json(), path


def test_error_responses_are_json_not_html(client):
    response = client.post("/fill_content", json={"url": "bad", "items": [1]})
    assert response.is_json
    assert "text/html" not in response.content_type
