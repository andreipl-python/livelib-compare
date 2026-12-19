"""Offline tests для diagnostics analyzer и backend summary/export API."""

import json
import re

import pytest

import app as app_module
import livelib_compare.interfaces.api.diagnostics_routes as api_routes
from diagnostics_analyzer import (
    EXPORT_KIND,
    analyze_diagnostics_events,
    analyze_diagnostics_store,
    build_diagnostics_export,
    is_problem_event,
)
from diagnostics_sanitizer import REDACTED
from diagnostics_store import DiagnosticsStore, MAX_READ_LIMIT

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


def _stats(scanned=0, corrupted=0, files=0, bytes_count=0):
    return {
        "scanned_lines": scanned,
        "corrupted_lines": corrupted,
        "file_count": files,
        "total_bytes": bytes_count,
    }


def test_empty_summary_has_explicit_empty_contract():
    summary = analyze_diagnostics_events([], _stats(), generated_at="2026-01-02T03:04:05.000Z")

    assert summary["schema_version"] == 1
    assert summary["generated_at"] == "2026-01-02T03:04:05.000Z"
    assert summary["state"] == "empty"
    assert summary["state_reason"] == "диагностические события отсутствуют"
    assert summary["events_analyzed"] == 0
    assert summary["total_events"] == 0
    assert summary["events_truncated"] is False
    assert summary["latest_event_at"] is None
    assert summary["latest_problem_at"] is None
    assert summary["counts"] == {
        "problem_events": 0,
        "by_type": {},
        "by_operation": {},
        "by_result": {},
        "by_error_category": {},
    }
    assert summary["top_problems"] == []
    assert summary["recent_problems"] == []
    assert summary["stats"] == _stats()


def test_success_only_summary_is_ok():
    events = [
        {
            "timestamp": "2026-01-02T03:04:05.000Z",
            "type": "chromium_runtime_verified",
            "operation": "chromium_runtime",
            "result": "success",
        }
    ]
    summary = analyze_diagnostics_events(events, _stats(scanned=1, files=1, bytes_count=100))

    assert summary["state"] == "ok"
    assert summary["state_reason"] == "проблемы не обнаружены"
    assert summary["latest_event_at"] == "2026-01-02T03:04:05.000Z"
    assert summary["latest_problem_at"] is None
    assert summary["counts"]["problem_events"] == 0
    assert summary["counts"]["by_type"] == {"chromium_runtime_verified": 1}
    assert summary["counts"]["by_operation"] == {"chromium_runtime": 1}
    assert summary["counts"]["by_result"] == {"success": 1}


@pytest.mark.parametrize(
    "event",
    [
        {"type": "custom", "error_category": "timeout"},
        {"type": "custom", "result": "failure"},
        {"type": "custom", "result": "unknown"},
        {"type": "navigation_timeout"},
        {"type": "browser_crashed"},
        {"type": "captcha_detected"},
        {"type": "ddos_guard_detected"},
        {"type": "auth_required"},
        {"type": "selector_missing"},
        {"type": "save_result_unknown"},
    ],
)
def test_problem_event_classifier_covers_error_results_and_problem_types(event):
    assert is_problem_event(event)


@pytest.mark.parametrize(
    "event",
    [
        {"type": "chromium_runtime_verified", "result": "success"},
        {"type": "captcha_resolved"},
        {"type": "ddos_guard_resolved"},
        {"type": "auth_succeeded"},
        {"type": "custom", "result": "ok"},
    ],
)
def test_problem_event_classifier_does_not_mark_success_or_resolution(event):
    assert not is_problem_event(event)


def test_populated_summary_groups_latest_problems_and_counts():
    older_timeout = {
        "id": "older",
        "timestamp": "2026-01-02T03:04:05.000Z",
        "type": "navigation_timeout",
        "operation": "goto",
        "stage": "load",
        "result": "timeout",
        "error_category": "timeout",
        "message": "older timeout",
    }
    newer_timeout = {
        "id": "newer",
        "timestamp": "2026-01-02T03:05:05.000Z",
        "type": "navigation_timeout",
        "operation": "goto",
        "stage": "load",
        "result": "timeout",
        "error_category": "timeout",
        "message": "newer timeout",
        "context": {"url": "https://example.test"},
    }
    crash = {
        "id": "crash",
        "timestamp": "2026-01-02T03:06:05.000Z",
        "type": "browser_crashed",
        "operation": "chromium_runtime",
        "message": "crashed",
    }
    success = {
        "id": "ok",
        "timestamp": "2026-01-02T03:07:05.000Z",
        "type": "chromium_runtime_verified",
        "operation": "chromium_runtime",
        "result": "success",
    }
    events = [older_timeout, crash, newer_timeout, success]

    summary = analyze_diagnostics_events(events, _stats(scanned=4, files=1, bytes_count=400))

    assert summary["state"] == "issues_detected"
    assert summary["events_analyzed"] == 4
    assert summary["total_events"] == 4
    assert summary["events_truncated"] is False
    assert summary["latest_event_at"] == "2026-01-02T03:07:05.000Z"
    assert summary["latest_problem_at"] == "2026-01-02T03:06:05.000Z"
    assert summary["counts"]["problem_events"] == 3
    assert summary["counts"]["by_type"] == {
        "browser_crashed": 1,
        "chromium_runtime_verified": 1,
        "navigation_timeout": 2,
    }
    assert summary["counts"]["by_operation"] == {"chromium_runtime": 2, "goto": 2}
    assert summary["counts"]["by_error_category"] == {"timeout": 2}

    assert summary["top_problems"][0] == {
        "type": "navigation_timeout",
        "operation": "goto",
        "stage": "load",
        "error_category": "timeout",
        "count": 2,
        "last_seen": "2026-01-02T03:05:05.000Z",
        "latest_message": "newer timeout",
    }
    assert summary["top_problems"][1]["type"] == "browser_crashed"
    assert [event["id"] for event in summary["recent_problems"]] == ["crash", "newer", "older"]


def test_summary_marks_truncation_when_store_read_limit_excludes_older_events():
    events = [{"timestamp": "2026-01-02T03:04:05.000Z", "type": "x_test"}]
    summary = analyze_diagnostics_events(events, _stats(scanned=20, files=2, bytes_count=1000))

    assert summary["events_analyzed"] == 1
    assert summary["total_events"] == 20
    assert summary["events_truncated"] is True


def test_corrupted_only_file_is_issue_even_without_valid_events():
    summary = analyze_diagnostics_events([], _stats(scanned=3, corrupted=3, files=1, bytes_count=20))

    assert summary["state"] == "issues_detected"
    assert summary["state_reason"] == "обнаружены повреждённые строки diagnostics JSONL"
    assert summary["total_events"] == 0


def test_analyzer_tolerates_sparse_manually_written_events():
    events = [{"type": "navigation_failure"}, {"message": "no type"}]
    summary = analyze_diagnostics_events(events, _stats(scanned=2, files=1))

    assert summary["state"] == "issues_detected"
    assert summary["counts"]["problem_events"] == 1
    assert summary["top_problems"][0]["type"] == "navigation_failure"
    assert summary["top_problems"][0]["operation"] is None


def test_store_analysis_uses_synthetic_jsonl_newest_first(store):
    success = store.append_event(
        {"type": "chromium_runtime_verified", "operation": "chromium_runtime", "result": "success"}
    )
    failure = store.append_event(
        {
            "type": "browser_operation_failed",
            "operation": "parse_author",
            "result": "failure",
            "error_category": "timeout",
            "message": "network timeout",
        }
    )

    summary = analyze_diagnostics_store(store)

    assert summary["state"] == "issues_detected"
    assert summary["events_analyzed"] == 2
    assert summary["total_events"] == 2
    assert summary["latest_problem_at"] == failure["timestamp"]
    assert summary["recent_problems"][0]["id"] == failure["id"]
    assert success["id"] not in {event["id"] for event in summary["recent_problems"]}


def test_export_bundle_resanitizes_legacy_manual_rows(store, diagnostics_file):
    legacy_event = {
        "schema_version": 1,
        "id": "legacy",
        "timestamp": "2026-01-02T03:04:05.000Z",
        "type": "navigation_failure",
        "operation": "goto",
        "message": "Authorization: Bearer abcdefgh",
        "context": {"password": "secret123", "url": "https://example.test/?token=abc123"},
    }
    diagnostics_file.parent.mkdir(parents=True, exist_ok=True)
    diagnostics_file.write_text(json.dumps(legacy_event, ensure_ascii=False) + "\n", encoding="utf-8")

    bundle = build_diagnostics_export(store)
    serialized = json.dumps(bundle, ensure_ascii=False)

    assert bundle["schema_version"] == 1
    assert bundle["kind"] == EXPORT_KIND
    assert UTC_TIMESTAMP_RE.match(bundle["generated_at"])
    assert bundle["summary"]["state"] == "issues_detected"
    assert bundle["events"][0]["id"] == "legacy"
    for secret in ("abcdefgh", "secret123", "abc123"):
        assert secret not in serialized
    assert REDACTED in serialized


def test_export_respects_max_events_limit(store):
    store.append_event({"type": "x_test", "operation": "oldest"})
    newest = store.append_event({"type": "x_test", "operation": "newest"})

    bundle = build_diagnostics_export(store, max_events=1)

    assert [event["id"] for event in bundle["events"]] == [newest["id"]]
    assert bundle["summary"]["events_analyzed"] == 1
    assert bundle["summary"]["total_events"] == 2
    assert bundle["summary"]["events_truncated"] is True


# ── HTTP API ──


def test_summary_api_empty_store_returns_explicit_contract(client, api_store):
    response = client.get("/diagnostics/summary")

    assert response.status_code == 200
    body = response.get_json()
    assert body["state"] == "empty"
    assert body["events_analyzed"] == 0
    assert body["total_events"] == 0
    assert body["top_problems"] == []
    assert body["recent_problems"] == []
    assert UTC_TIMESTAMP_RE.match(body["generated_at"])


def test_summary_api_populated_store_returns_latest_problems_without_secrets(client, api_store):
    api_store.append_event({"type": "chromium_runtime_verified", "operation": "chromium_runtime", "result": "success"})
    problem = api_store.append_event(
        {
            "type": "navigation_timeout",
            "operation": "goto",
            "result": "timeout",
            "error_category": "timeout",
            "message": "Authorization: Bearer abcdefgh",
            "context": {"token": "secret-token"},
        }
    )

    response = client.get("/diagnostics/summary")

    assert response.status_code == 200
    body = response.get_json()
    assert body["state"] == "issues_detected"
    assert body["events_analyzed"] == 2
    assert body["counts"]["problem_events"] == 1
    assert body["top_problems"][0]["count"] == 1
    assert body["recent_problems"][0]["id"] == problem["id"]
    serialized = json.dumps(body, ensure_ascii=False)
    assert "abcdefgh" not in serialized
    assert "secret-token" not in serialized
    assert REDACTED in serialized


def test_summary_api_backend_read_error_returns_json_error(client, api_store, monkeypatch):
    def raise_io_error(limit):
        raise OSError("disk unavailable")

    monkeypatch.setattr(api_store, "read_events", raise_io_error)

    response = client.get("/diagnostics/summary")

    assert response.status_code == 500
    assert response.get_json() == {"error": "Не удалось проанализировать diagnostics events"}


def test_export_api_empty_store_returns_json_attachment(client, api_store):
    response = client.get("/diagnostics/export")

    assert response.status_code == 200
    assert response.content_type.startswith("application/json")
    assert "attachment" in response.headers["Content-Disposition"]
    assert "livelib-diagnostics-" in response.headers["Content-Disposition"]
    bundle = json.loads(response.get_data(as_text=True))
    assert bundle["kind"] == EXPORT_KIND
    assert bundle["summary"]["state"] == "empty"
    assert bundle["events"] == []
    assert bundle["stats"]["corrupted_lines"] == 0


def test_export_api_populated_store_returns_sanitized_bundle(client, api_store, diagnostics_file):
    legacy_event = {
        "schema_version": 1,
        "id": "legacy",
        "timestamp": "2026-01-02T03:04:05.000Z",
        "type": "navigation_failure",
        "operation": "goto",
        "message": "Authorization: Bearer abcdefgh",
        "context": {"password": "secret123", "url": "https://example.test/?token=abc123"},
    }
    diagnostics_file.write_text(json.dumps(legacy_event, ensure_ascii=False) + "\n", encoding="utf-8")

    response = client.get("/diagnostics/export")

    assert response.status_code == 200
    raw = response.get_data(as_text=True)
    bundle = json.loads(raw)
    assert bundle["events"][0]["id"] == "legacy"
    assert bundle["summary"]["state"] == "issues_detected"
    for secret in ("abcdefgh", "secret123", "abc123"):
        assert secret not in raw
    assert REDACTED in raw


def test_export_api_counts_nonstandard_json_constants_as_corrupted(client, api_store, diagnostics_file):
    diagnostics_file.write_text('{"type":"x_test","duration_ms":NaN}\n', encoding="utf-8")

    response = client.get("/diagnostics/export")

    assert response.status_code == 200
    bundle = json.loads(response.get_data(as_text=True))
    assert bundle["events"] == []
    assert bundle["stats"]["corrupted_lines"] == 1
    assert bundle["summary"]["state"] == "issues_detected"
    assert bundle["summary"]["state_reason"] == "обнаружены повреждённые строки diagnostics JSONL"


@pytest.mark.parametrize("query", ["limit=abc", "limit=0", f"limit={MAX_READ_LIMIT + 1}"])
def test_export_api_rejects_invalid_limit(client, api_store, query):
    response = client.get(f"/diagnostics/export?{query}")

    assert response.status_code == 400
    assert "limit" in response.get_json()["error"]


def test_export_api_backend_read_error_returns_json_error(client, api_store, monkeypatch):
    def raise_io_error(limit):
        raise OSError("disk unavailable")

    monkeypatch.setattr(api_store, "read_events", raise_io_error)

    response = client.get("/diagnostics/export")

    assert response.status_code == 500
    assert response.get_json() == {"error": "Не удалось экспортировать diagnostics events"}
