"""Минимальный analyzer diagnostics JSONL для summary и sanitized export."""

from collections import Counter

from diagnostics_sanitizer import sanitize_value
from diagnostics_store import MAX_READ_LIMIT, utc_now_iso

SUMMARY_SCHEMA_VERSION = 1
EXPORT_SCHEMA_VERSION = 1
EXPORT_KIND = "livelib-diagnostics-export"
DEFAULT_PROBLEM_LIMIT = 10
DEFAULT_COUNT_LIMIT = 10

_PROBLEM_RESULTS = {"failure", "failed", "error", "timeout", "unknown", "blocked"}
_PROBLEM_TYPE_MARKERS = (
    "failure",
    "failed",
    "timeout",
    "missing",
    "crashed",
    "unavailable",
    "rate_limited",
    "selector_missing",
    "dom_structure_changed",
    "save_result_unknown",
    "captcha_detected",
    "ddos_guard_detected",
    "auth_required",
)


def _safe_string(value):
    return value if isinstance(value, str) and value.strip() else ""


def is_problem_event(event):
    """Определяет событие-проблему без попытки строить сложную severity model."""
    if not isinstance(event, dict):
        return False
    if _safe_string(event.get("error_category")):
        return True
    result = _safe_string(event.get("result")).lower()
    if result in _PROBLEM_RESULTS:
        return True
    event_type = _safe_string(event.get("type")).lower()
    return any(marker in event_type for marker in _PROBLEM_TYPE_MARKERS)


def _compact_event(event):
    keys = (
        "id",
        "timestamp",
        "type",
        "operation",
        "stage",
        "result",
        "duration_ms",
        "error_category",
        "message",
        "task_id",
        "context",
    )
    return {key: event[key] for key in keys if key in event}


def _timestamp(event):
    return _safe_string(event.get("timestamp"))


def _top_counts(events, key, limit=DEFAULT_COUNT_LIMIT):
    counter = Counter()
    for event in events:
        value = _safe_string(event.get(key))
        if value:
            counter[value] += 1
    return {
        value: count
        for value, count in sorted(
            counter.items(), key=lambda item: (-item[1], item[0])
        )[:limit]
    }


def _problem_group(event):
    return (
        _safe_string(event.get("type")),
        _safe_string(event.get("operation")),
        _safe_string(event.get("stage")),
        _safe_string(event.get("error_category")),
    )


def _top_problem_groups(problem_events, limit=DEFAULT_PROBLEM_LIMIT):
    grouped = {}
    for event in problem_events:
        key = _problem_group(event)
        row = grouped.setdefault(
            key,
            {
                "type": key[0] or None,
                "operation": key[1] or None,
                "stage": key[2] or None,
                "error_category": key[3] or None,
                "count": 0,
                "last_seen": None,
                "latest_message": None,
            },
        )
        row["count"] += 1
        timestamp = _timestamp(event)
        if timestamp and (row["last_seen"] is None or timestamp >= row["last_seen"]):
            row["last_seen"] = timestamp
            row["latest_message"] = event.get("message")

    rows = sorted(grouped.values(), key=lambda row: row["type"] or "")
    rows = sorted(rows, key=lambda row: row["last_seen"] or "", reverse=True)
    rows = sorted(rows, key=lambda row: row["count"], reverse=True)
    return rows[:limit]


def analyze_diagnostics_events(events, stats=None, generated_at=None):
    """Строит deterministic summary по уже прочитанным diagnostics events."""
    events = [event for event in events or [] if isinstance(event, dict)]
    events = sorted(events, key=_timestamp, reverse=True)
    stats = stats or {}
    scanned_lines = int(stats.get("scanned_lines") or 0)
    corrupted_lines = int(stats.get("corrupted_lines") or 0)
    total_events = max(0, scanned_lines - corrupted_lines)
    events_analyzed = len(events)
    if total_events < events_analyzed:
        total_events = events_analyzed
    problem_events = [event for event in events if is_problem_event(event)]

    if total_events == 0 and corrupted_lines == 0:
        state = "empty"
        state_reason = "диагностические события отсутствуют"
    elif problem_events:
        state = "issues_detected"
        state_reason = "обнаружены диагностические проблемы"
    elif corrupted_lines:
        state = "issues_detected"
        state_reason = "обнаружены повреждённые строки diagnostics JSONL"
    else:
        state = "ok"
        state_reason = "проблемы не обнаружены"

    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "generated_at": generated_at or utc_now_iso(),
        "state": state,
        "state_reason": state_reason,
        "events_analyzed": events_analyzed,
        "total_events": total_events,
        "events_truncated": total_events > events_analyzed,
        "latest_event_at": max(
            (_timestamp(event) for event in events if _timestamp(event)), default=None
        ),
        "latest_problem_at": max(
            (_timestamp(event) for event in problem_events if _timestamp(event)),
            default=None,
        ),
        "counts": {
            "problem_events": len(problem_events),
            "by_type": _top_counts(events, "type"),
            "by_operation": _top_counts(events, "operation"),
            "by_result": _top_counts(events, "result"),
            "by_error_category": _top_counts(events, "error_category"),
        },
        "top_problems": _top_problem_groups(problem_events),
        "recent_problems": [
            _compact_event(event) for event in problem_events[:DEFAULT_PROBLEM_LIMIT]
        ],
        "stats": {
            "scanned_lines": scanned_lines,
            "corrupted_lines": corrupted_lines,
            "file_count": int(stats.get("file_count") or 0),
            "total_bytes": int(stats.get("total_bytes") or 0),
        },
    }


def analyze_diagnostics_store(store, max_events=MAX_READ_LIMIT):
    """Читает store backend-side и возвращает summary без доступа frontend к файлам."""
    data = store.read_events(limit=max_events)
    return analyze_diagnostics_events(data.get("events"), data.get("stats"))


def build_diagnostics_export(store, max_events=MAX_READ_LIMIT):
    """Создаёт sanitized diagnostic bundle, пригодный для передачи на анализ."""
    data = store.read_events(limit=max_events)
    generated_at = utc_now_iso()
    summary = analyze_diagnostics_events(
        data.get("events"), data.get("stats"), generated_at=generated_at
    )
    bundle = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "kind": EXPORT_KIND,
        "generated_at": generated_at,
        "summary": summary,
        "events": data.get("events") or [],
        "stats": data.get("stats") or {},
    }
    return sanitize_value(bundle)
