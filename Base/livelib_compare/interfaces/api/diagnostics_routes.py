"""Blueprint backend-only diagnostics API."""

import json
from datetime import datetime, timezone

from flask import Blueprint, Response, jsonify, request

from diagnostics_analyzer import analyze_diagnostics_store, build_diagnostics_export
from diagnostics_store import DEFAULT_READ_LIMIT, MAX_READ_LIMIT, get_diagnostics_store

bp = Blueprint("diagnostics", __name__)


@bp.route("/diagnostics/events", methods=["POST"])
def api_diagnostics_append_event():
    body = request.get_json(silent=True)
    if body is None:
        return jsonify({"error": "Ожидается JSON object"}), 400
    try:
        event = get_diagnostics_store().append_event(body)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError:
        return jsonify({"error": "Не удалось записать diagnostics event"}), 500
    return jsonify({"ok": True, "id": event["id"], "timestamp": event["timestamp"]})


@bp.route("/diagnostics/events")
def api_diagnostics_read_events():
    raw_limit = request.args.get("limit", str(DEFAULT_READ_LIMIT))
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return jsonify({"error": "limit должен быть целым числом"}), 400
    event_type = request.args.get("type") or None
    try:
        data = get_diagnostics_store().read_events(limit=limit, event_type=event_type)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(data)


@bp.route("/diagnostics/summary")
def api_diagnostics_summary():
    try:
        data = analyze_diagnostics_store(get_diagnostics_store())
    except (OSError, ValueError):
        return jsonify({"error": "Не удалось проанализировать diagnostics events"}), 500
    return jsonify(data)


@bp.route("/diagnostics/export")
def api_diagnostics_export():
    raw_limit = request.args.get("limit", str(MAX_READ_LIMIT))
    try:
        limit = int(raw_limit)
    except (TypeError, ValueError):
        return jsonify({"error": "limit должен быть целым числом"}), 400
    try:
        bundle = build_diagnostics_export(get_diagnostics_store(), max_events=limit)
        payload = json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except OSError:
        return jsonify({"error": "Не удалось экспортировать diagnostics events"}), 500

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"livelib-diagnostics-{stamp}.json"
    return Response(
        payload,
        content_type="application/json; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
