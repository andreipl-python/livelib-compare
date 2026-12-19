"""Offline tests для diagnostics JSONL store и его HTTP API.

Тесты используют только временные каталоги, не обращаются к сети и не создают
файлы в реальном %LOCALAPPDATA%.
"""

import json
import os
import re
import subprocess
import sys
import threading
import time

import pytest

import app as app_module
import livelib_compare.interfaces.api.diagnostics_routes as api_routes
import diagnostics_store as diagnostics_module
from diagnostics_sanitizer import REDACTED
from diagnostics_store import (
    DEFAULT_READ_LIMIT,
    MAX_CONTEXT_BYTES,
    MAX_MESSAGE_LENGTH,
    MAX_READ_LIMIT,
    DiagnosticsStore,
)

pytestmark = pytest.mark.offline

UTC_TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z$")


@pytest.fixture
def diagnostics_file(tmp_path):
    return tmp_path / "diagnostics" / "browser-events.jsonl"


@pytest.fixture
def store(diagnostics_file):
    return DiagnosticsStore(str(diagnostics_file), max_file_bytes=100 * 1024)


@pytest.fixture
def client():
    return app_module.app.test_client()


@pytest.fixture
def api_store(store, monkeypatch):
    monkeypatch.setattr(api_routes, "get_diagnostics_store", lambda: store)
    return store


def _read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ── Импорт модуля ──


def test_module_import_has_no_filesystem_side_effects(tmp_path):
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Base"))
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(tmp_path)
    env["PYTHONPATH"] = base_dir

    result = subprocess.run(
        [sys.executable, "-c", "import diagnostics_store"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "LiveLibCompare").exists()


# ── Схема и server-side enrichment ──


def test_append_minimal_event_enriches_schema_and_writes_one_jsonl_line(store, diagnostics_file):
    event = store.append_event({"type": "navigation_failure"})

    assert event["schema_version"] == diagnostics_module.SCHEMA_VERSION
    assert event["type"] == "navigation_failure"
    assert event["context"] == {}
    assert re.fullmatch(r"[0-9a-f]{32}", event["id"])
    assert UTC_TIMESTAMP_RE.match(event["timestamp"])
    assert event["app_version"]
    assert event["python_version"].count(".") == 2
    assert event["platform"]
    assert event["playwright_version"]
    assert "operation" not in event
    assert "duration_ms" not in event

    lines = _read_jsonl(diagnostics_file)
    assert len(lines) == 1
    assert lines[0] == event


def test_append_full_event_preserves_allowed_fields(store):
    event = store.append_event(
        {
            "type": "browser_operation_failed",
            "operation": "goto",
            "stage": "load",
            "result": "failure",
            "duration_ms": 12.5,
            "error_category": "timeout",
            "message": "Страница не загрузилась",
            "task_id": "task-1",
            "context": {"url": "https://example.test/book/1", "attempt": 2},
        }
    )

    assert event["operation"] == "goto"
    assert event["stage"] == "load"
    assert event["result"] == "failure"
    assert event["duration_ms"] == 12.5
    assert event["error_category"] == "timeout"
    assert event["message"] == "Страница не загрузилась"
    assert event["task_id"] == "task-1"
    assert event["context"] == {"url": "https://example.test/book/1", "attempt": 2}


def test_jsonl_uses_lf_without_windows_crlf(store, diagnostics_file):
    store.append_event({"type": "x_test"})

    raw = diagnostics_file.read_bytes()
    assert raw.endswith(b"\n")
    assert b"\r\n" not in raw


def test_event_ids_are_unique(store):
    first = store.append_event({"type": "x_test"})
    second = store.append_event({"type": "x_test"})

    assert first["id"] != second["id"]


@pytest.mark.parametrize("payload", [None, [], "x", 1])
def test_append_event_rejects_non_object_payload(store, payload):
    with pytest.raises(ValueError, match="JSON object"):
        store.append_event(payload)


@pytest.mark.parametrize("payload", [{}, {"type": ""}, {"type": "   "}, {"type": None}, {"type": 1}])
def test_append_rejects_missing_or_invalid_type_value(store, diagnostics_file, payload):
    with pytest.raises(ValueError):
        store.append_event(payload)

    assert not diagnostics_file.exists()


@pytest.mark.parametrize("event_type", ["UPPER", "two words", "type!", "-bad", "bad..type"])
def test_append_rejects_invalid_type_format(store, event_type):
    with pytest.raises(ValueError, match="type"):
        store.append_event({"type": event_type})


@pytest.mark.parametrize("event_type", ["x_test", "x.test", "x-test", "captcha_detected"])
def test_append_accepts_supported_type_formats(store, event_type):
    assert store.append_event({"type": event_type})["type"] == event_type


@pytest.mark.parametrize("field", ["id", "timestamp", "schema_version", "custom"])
def test_append_rejects_caller_controlled_or_unknown_fields(store, field):
    with pytest.raises(ValueError, match="неподдерживаемые поля"):
        store.append_event({"type": "x_test", field: "value"})


@pytest.mark.parametrize("field", ["operation", "stage", "result", "error_category", "task_id", "message"])
def test_optional_string_fields_must_be_strings(store, field):
    with pytest.raises(ValueError, match="строкой"):
        store.append_event({"type": "x_test", field: 1})


def test_empty_optional_strings_are_omitted(store):
    event = store.append_event({"type": "x_test", "operation": "   ", "message": ""})

    assert "operation" not in event
    assert "message" not in event


@pytest.mark.parametrize("duration", ["1", True, False, -1, -0.1])
def test_duration_ms_must_be_non_negative_number(store, duration):
    with pytest.raises(ValueError, match="duration_ms"):
        store.append_event({"type": "x_test", "duration_ms": duration})


def test_duration_ms_accepts_zero_integer_and_float(store):
    zero = store.append_event({"type": "x_test", "duration_ms": 0})
    fractional = store.append_event({"type": "x_test", "duration_ms": 1.25})

    assert zero["duration_ms"] == 0
    assert fractional["duration_ms"] == 1.25


def test_context_must_be_object(store):
    with pytest.raises(ValueError, match="context"):
        store.append_event({"type": "x_test", "context": []})


@pytest.mark.parametrize(
    "key",
    ["password", "bot_token", "api_secret", "cookie", "authorization", "credential", "session_id", "csrf_token"],
)
def test_context_redacts_secret_like_keys_at_any_depth(store, key):
    event = store.append_event({"type": "x_test", "context": {"nested": [{key: "secret-value"}]}})

    assert event["context"]["nested"][0][key] == REDACTED


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://example.test/?token=abc123", "https://example.test/?token=<redacted>"),
        ("password=abc123", "password=<redacted>"),
        ("api_key=abc123", "api_key=<redacted>"),
        ("access_token=abc123", "access_token=<redacted>"),
        ("session_id=abc123", "session_id=<redacted>"),
        ("Cookie: sessionid=abc123", "Cookie: sessionid=<redacted>"),
        ("Authorization: Bearer abcdefgh", "Authorization: Bearer <redacted>"),
    ],
)
def test_context_redacts_obvious_secret_values(store, value, expected):
    event = store.append_event({"type": "x_test", "context": {"details": value}})

    assert event["context"]["details"] == expected


def test_secret_value_redaction_applies_to_message(store):
    event = store.append_event({"type": "x_test", "message": "Authorization: Bearer abcdefgh"})

    assert event["message"] == "Authorization: Bearer <redacted>"


def test_redacted_secret_assignments_are_accepted(store):
    event = store.append_event(
        {
            "type": "x_test",
            "message": "token=<redacted>",
            "context": {"details": "password=[redacted]"},
        }
    )

    assert event["message"] == "token=<redacted>"
    assert event["context"]["details"] == "password=[redacted]"


def test_benign_words_about_authorization_are_accepted(store):
    event = store.append_event({"type": "auth_required", "message": "authorization required by site"})

    assert event["message"] == "authorization required by site"


def test_context_rejects_non_string_keys(store):
    with pytest.raises(ValueError, match="нестроковый ключ"):
        store.append_event({"type": "x_test", "context": {1: "value"}})


def test_event_rejects_non_string_top_level_keys(store):
    with pytest.raises(ValueError, match="top-level"):
        store.append_event({"type": "x_test", 1: "value"})


def test_context_rejects_circular_references(store):
    context = {}
    context["self"] = context

    with pytest.raises(ValueError, match="циклическую ссылку"):
        store.append_event({"type": "x_test", "context": context})


@pytest.mark.parametrize("value", [object(), (1, 2), {"nested": object()}])
def test_context_rejects_non_json_values(store, value):
    with pytest.raises(ValueError):
        store.append_event({"type": "x_test", "context": {"value": value}})


def test_context_size_limit_is_enforced(store):
    too_large = "x" * MAX_CONTEXT_BYTES

    with pytest.raises(ValueError, match="context"):
        store.append_event({"type": "x_test", "context": {"value": too_large}})


def test_event_size_limit_is_enforced(store):
    # Emoji занимает один Python-символ, но четыре байта в UTF-8, поэтому
    # символьный лимит message сам по себе не защищает от превышения byte limit.
    message = "😀" * MAX_MESSAGE_LENGTH

    with pytest.raises(ValueError, match="event превышает"):
        store.append_event({"type": "x_test", "message": message})


def test_message_length_limit_is_enforced(store):
    with pytest.raises(ValueError, match="message"):
        store.append_event({"type": "x_test", "message": "x" * 2001})


def test_validation_failure_does_not_write_partial_line(store, diagnostics_file):
    with pytest.raises(ValueError):
        store.append_event({"type": "x_test", "context": {"value": object()}})

    assert not diagnostics_file.exists()


def test_append_event_writes_only_sanitized_secrets_to_jsonl(store, diagnostics_file):
    store.append_event(
        {
            "type": "x_test",
            "message": "Authorization: Bearer abcdefgh",
            "context": {
                "password": "secret",
                "url": "https://example.test/?token=abc123",
                "html": '<input type="password" value="secret123">',
            },
        }
    )

    raw = diagnostics_file.read_text(encoding="utf-8")

    for secret in ("abcdefgh", "secret123", "abc123"):
        assert secret not in raw
    assert REDACTED in raw


# ── Чтение, повреждённые строки и фильтрация ──


def test_read_events_returns_newest_first(store):
    first = store.append_event({"type": "x_test", "operation": "op1"})
    second = store.append_event({"type": "x_test", "operation": "op2"})
    third = store.append_event({"type": "x_test", "operation": "op3"})

    data = store.read_events(limit=10)

    assert [event["id"] for event in data["events"]] == [third["id"], second["id"], first["id"]]
    assert data["count"] == 3
    assert data["stats"]["corrupted_lines"] == 0
    assert data["stats"]["scanned_lines"] == 3
    assert data["stats"]["file_count"] == 1
    assert data["stats"]["total_bytes"] > 0


def test_read_events_filters_by_exact_type(store):
    wanted = store.append_event({"type": "navigation_timeout"})
    store.append_event({"type": "navigation_failure"})

    data = store.read_events(limit=10, event_type="navigation_timeout")

    assert [event["id"] for event in data["events"]] == [wanted["id"]]
    assert data["count"] == 1


def test_read_events_limit_returns_only_newest_events(store):
    events = [store.append_event({"type": "x_test", "operation": f"op{index}"}) for index in range(5)]

    data = store.read_events(limit=2)

    assert [event["id"] for event in data["events"]] == [events[4]["id"], events[3]["id"]]
    assert data["count"] == 2
    assert data["stats"]["scanned_lines"] == 5


def test_read_events_default_limit_is_one_hundred(store):
    for index in range(DEFAULT_READ_LIMIT + 2):
        store.append_event({"type": "x_test", "operation": f"op{index}"})

    data = store.read_events()

    assert data["count"] == DEFAULT_READ_LIMIT
    assert data["events"][0]["operation"] == f"op{DEFAULT_READ_LIMIT + 1}"


@pytest.mark.parametrize("limit", [0, -1, MAX_READ_LIMIT + 1, "10", 1.5, True])
def test_read_events_rejects_invalid_limit(store, limit):
    with pytest.raises(ValueError, match="limit"):
        store.read_events(limit=limit)


def test_read_events_rejects_non_string_type_filter(store):
    with pytest.raises(ValueError, match="event_type"):
        store.read_events(limit=1, event_type=1)


def test_read_events_missing_file_returns_empty_result(diagnostics_file):
    store = DiagnosticsStore(str(diagnostics_file))

    data = store.read_events(limit=10)

    assert data["events"] == []
    assert data["count"] == 0
    assert data["stats"] == {"scanned_lines": 0, "corrupted_lines": 0, "file_count": 0, "total_bytes": 0}


def test_read_events_skips_corrupted_lines_and_preserves_valid_events(store, diagnostics_file):
    first = store.append_event({"type": "x_test", "operation": "first"})
    with open(diagnostics_file, "a", encoding="utf-8", newline="") as handle:
        handle.write("{broken\n")
        handle.write("123\n")
        handle.write("\n")
    second = store.append_event({"type": "x_test", "operation": "second"})

    data = store.read_events(limit=10)

    assert [event["id"] for event in data["events"]] == [second["id"], first["id"]]
    assert data["stats"]["scanned_lines"] == 5
    assert data["stats"]["corrupted_lines"] == 3


def test_read_events_counts_non_object_json_as_corrupted(store, diagnostics_file):
    valid = store.append_event({"type": "x_test"})
    with open(diagnostics_file, "a", encoding="utf-8", newline="") as handle:
        handle.write("[1, 2]\n")

    data = store.read_events(limit=10)

    assert [event["id"] for event in data["events"]] == [valid["id"]]
    assert data["stats"]["corrupted_lines"] == 1


def test_read_events_tolerates_invalid_utf8_bytes(store, diagnostics_file):
    valid = store.append_event({"type": "x_test"})
    with open(diagnostics_file, "ab") as handle:
        handle.write(b"\xff\xfe\n")

    data = store.read_events(limit=10)

    assert [event["id"] for event in data["events"]] == [valid["id"]]
    assert data["stats"]["corrupted_lines"] == 1


def test_read_events_resanitizes_legacy_or_manually_written_rows(store, diagnostics_file):
    legacy_event = {
        "type": "x_test",
        "message": "Authorization: Bearer abcdefgh",
        "context": {"password": "secret", "url": "https://example.test/?token=abc123"},
    }
    with open(diagnostics_file, "a", encoding="utf-8", newline="") as handle:
        handle.write(json.dumps(legacy_event, ensure_ascii=False) + "\n")

    data = store.read_events(limit=10)

    event = data["events"][0]
    assert event["message"] == "Authorization: Bearer <redacted>"
    assert event["context"]["password"] == REDACTED
    assert event["context"]["url"] == "https://example.test/?token=<redacted>"


# ── Ротация и retention ──


def test_rotation_preserves_events_across_active_and_rotated_files(diagnostics_file):
    store = DiagnosticsStore(str(diagnostics_file), max_file_bytes=600, rotated_files_count=2)
    events = [store.append_event({"type": "x_test", "operation": f"op{index}"}) for index in range(5)]

    data = store.read_events(limit=10)

    assert [event["id"] for event in data["events"]] == [event["id"] for event in reversed(events)]
    assert diagnostics_file.exists()
    assert pathlib_rotated(diagnostics_file, 1).exists()
    assert pathlib_rotated(diagnostics_file, 2).exists()
    assert data["stats"]["file_count"] == 3


def pathlib_rotated(path, index):
    return path.parent / f"{path.name}.{index}"


def test_rotation_discards_events_beyond_configured_retained_files(diagnostics_file):
    store = DiagnosticsStore(str(diagnostics_file), max_file_bytes=600, rotated_files_count=2)
    events = [store.append_event({"type": "x_test", "operation": f"op{index}"}) for index in range(7)]

    data = store.read_events(limit=10)
    remaining_ids = [event["id"] for event in data["events"]]

    assert events[0]["id"] not in remaining_ids
    assert events[1]["id"] not in remaining_ids
    assert events[2]["id"] in remaining_ids
    assert events[6]["id"] in remaining_ids
    assert not pathlib_rotated(diagnostics_file, 3).exists()


def test_rotation_happens_only_when_next_line_does_not_fit(diagnostics_file):
    store = DiagnosticsStore(str(diagnostics_file), max_file_bytes=600, rotated_files_count=1)
    first = store.append_event({"type": "x_test", "operation": "op0"})
    second = store.append_event({"type": "x_test", "operation": "op1"})

    assert not pathlib_rotated(diagnostics_file, 1).exists()
    assert [event["operation"] for event in store.read_events(limit=10)["events"]] == ["op1", "op0"]

    third = store.append_event({"type": "x_test", "operation": "op2"})

    assert pathlib_rotated(diagnostics_file, 1).exists()
    assert [event["operation"] for event in store.read_events(limit=10)["events"]] == ["op2", "op1", "op0"]
    assert {first["id"], second["id"], third["id"]} == {event["id"] for event in store.read_events(limit=10)["events"]}


def test_zero_rotated_files_removes_active_file_on_rotation(diagnostics_file):
    store = DiagnosticsStore(str(diagnostics_file), max_file_bytes=600, rotated_files_count=0)
    store.append_event({"type": "x_test", "operation": "op0"})
    store.append_event({"type": "x_test", "operation": "op1"})
    store.append_event({"type": "x_test", "operation": "op2"})

    operations = [event["operation"] for event in store.read_events(limit=10)["events"]]

    assert operations == ["op2"]
    assert not pathlib_rotated(diagnostics_file, 1).exists()


def test_retention_removes_old_rotated_files_but_not_active_file(diagnostics_file):
    diagnostics_file.parent.mkdir(parents=True)
    active = diagnostics_file
    rotated = pathlib_rotated(diagnostics_file, 1)
    active.write_text("{}\n", encoding="utf-8")
    rotated.write_text("{}\n", encoding="utf-8")
    old_time = time.time() - 10 * 86400
    os.utime(active, (old_time, old_time))
    os.utime(rotated, (old_time, old_time))

    DiagnosticsStore(str(diagnostics_file), retention_days=1)

    assert active.exists()
    assert not rotated.exists()


def test_constructor_removes_rotated_files_above_configured_count(diagnostics_file):
    diagnostics_file.parent.mkdir(parents=True)
    for index in range(1, 5):
        pathlib_rotated(diagnostics_file, index).write_text("{}\n", encoding="utf-8")

    DiagnosticsStore(str(diagnostics_file), rotated_files_count=2)

    assert pathlib_rotated(diagnostics_file, 1).exists()
    assert pathlib_rotated(diagnostics_file, 2).exists()
    assert not pathlib_rotated(diagnostics_file, 3).exists()
    assert not pathlib_rotated(diagnostics_file, 4).exists()


# ── Потокобезопасность внутри одного процесса ──


def test_concurrent_appends_do_not_interleave_or_corrupt_json_lines(store, diagnostics_file):
    errors = []

    def worker(worker_index):
        try:
            for item_index in range(10):
                store.append_event(
                    {
                        "type": "x_test",
                        "operation": f"worker-{worker_index}-{item_index}",
                        "context": {"worker": worker_index, "item": item_index},
                    }
                )
        except Exception as exc:  # noqa: BLE001 - тест собирает все ошибки потоков
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(index,)) for index in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    lines = diagnostics_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 40
    parsed = [json.loads(line) for line in lines]
    assert len({event["id"] for event in parsed}) == 40
    assert len({event["operation"] for event in parsed}) == 40
    assert store.read_events(limit=MAX_READ_LIMIT)["count"] == 40
    assert store.read_events(limit=MAX_READ_LIMIT)["stats"]["corrupted_lines"] == 0


# ── HTTP API ──


def test_post_diagnostics_event_accepts_valid_payload(client, api_store):
    response = client.post(
        "/diagnostics/events",
        json={
            "type": "navigation_failure",
            "operation": "goto",
            "stage": "load",
            "result": "failure",
            "duration_ms": 25,
            "error_category": "timeout",
            "message": "timeout",
            "context": {"url": "https://example.test"},
        },
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    assert re.fullmatch(r"[0-9a-f]{32}", body["id"])
    assert UTC_TIMESTAMP_RE.match(body["timestamp"])

    data = api_store.read_events(limit=10)
    assert data["count"] == 1
    assert data["events"][0]["id"] == body["id"]
    assert data["events"][0]["operation"] == "goto"


def test_post_diagnostics_event_io_error_returns_json_error(client, api_store, monkeypatch):
    def raise_io_error(payload):
        raise OSError("disk full")

    monkeypatch.setattr(api_store, "append_event", raise_io_error)

    response = client.post("/diagnostics/events", json={"type": "x_test"})

    assert response.status_code == 500
    assert response.get_json() == {"error": "Не удалось записать diagnostics event"}


def test_post_diagnostics_event_rejects_non_json_body(client, api_store):
    response = client.post("/diagnostics/events", data="not-json", content_type="text/plain")

    assert response.status_code == 400
    assert response.get_json() == {"error": "Ожидается JSON object"}


def test_post_diagnostics_event_rejects_invalid_payload_without_writing(client, api_store, diagnostics_file):
    response = client.post("/diagnostics/events", json={"type": "x_test", "password": "secret"})

    assert response.status_code == 400
    assert "неподдерживаемые поля" in response.get_json()["error"]
    assert not diagnostics_file.exists()


def test_post_diagnostics_event_redacts_secret_like_context_key(client, api_store):
    response = client.post(
        "/diagnostics/events",
        json={"type": "x_test", "context": {"nested": {"bot_token": "secret"}}},
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["ok"] is True
    events = api_store.read_events(limit=1)["events"]
    assert events[0]["context"]["nested"]["bot_token"] == REDACTED


def test_get_diagnostics_events_returns_events_stats_and_applies_filter(client, api_store):
    wanted = api_store.append_event({"type": "navigation_timeout", "operation": "goto"})
    api_store.append_event({"type": "navigation_failure", "operation": "goto"})

    response = client.get("/diagnostics/events?limit=10&type=navigation_timeout")

    assert response.status_code == 200
    body = response.get_json()
    assert body["count"] == 1
    assert body["events"][0]["id"] == wanted["id"]
    assert body["stats"]["scanned_lines"] == 2
    assert body["stats"]["corrupted_lines"] == 0


def test_get_diagnostics_events_uses_default_limit(client, api_store):
    for index in range(DEFAULT_READ_LIMIT + 1):
        api_store.append_event({"type": "x_test", "operation": f"op{index}"})

    response = client.get("/diagnostics/events")

    assert response.status_code == 200
    assert response.get_json()["count"] == DEFAULT_READ_LIMIT


@pytest.mark.parametrize("query", ["limit=abc", "limit=0", f"limit={MAX_READ_LIMIT + 1}"])
def test_get_diagnostics_events_rejects_invalid_limit(client, api_store, query):
    response = client.get(f"/diagnostics/events?{query}")

    assert response.status_code == 400
    assert "limit" in response.get_json()["error"]


def test_get_diagnostics_events_empty_store_returns_json_contract(client, api_store):
    response = client.get("/diagnostics/events")

    assert response.status_code == 200
    body = response.get_json()
    assert body["events"] == []
    assert body["count"] == 0
    assert set(body["stats"]) == {"scanned_lines", "corrupted_lines", "file_count", "total_bytes"}
