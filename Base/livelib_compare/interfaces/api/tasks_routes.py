"""Blueprint жизненного цикла фоновых задач и SSE."""

from flask import Blueprint, Response, jsonify, request

from cancellation import notify_cancellation_requested
from tasks import tasks, stream_generator

from .dependencies import get_container

bp = Blueprint("tasks", __name__)


@bp.route("/stream/<task_id>")
def stream(task_id):
    if task_id not in tasks:
        return "Task not found", 404
    # EventSource автоматически передаёт Last-Event-ID при reconnect;
    # генератор использует его как cursor для replay без дублей.
    last_event_id = request.headers.get("Last-Event-ID", 0)
    return Response(
        stream_generator(task_id, last_event_id=last_event_id),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@bp.route("/cancel/<task_id>", methods=["POST"])
def cancel_task(task_id):
    if task_id in tasks:
        entry = tasks[task_id]
        already = entry["cancel"].is_set()
        entry["cancel"].set()
        if not already and not entry.get("done"):
            # Browser operations нельзя отменить мгновенно — пользователю видно,
            # что запрос принят и worker остановится на ближайшей границе.
            try:
                notify_cancellation_requested(entry["queue"])
            except Exception:
                pass
    return jsonify({"ok": True})


@bp.route("/results/<task_id>")
def get_results(task_id):
    if task_id not in tasks:
        return jsonify({"error": "Task not found"}), 404
    result = tasks[task_id]["result"]
    return jsonify(result)

@bp.route("/queue/state")
def queue_state():
    """Snapshot состояния browser queue: активная задача, FIFO positions,
    cancellation visibility. Без sensitive данных — только ids/types/statuses.

    Семантика restart: очередь и реестр задач in-memory — после перезапуска
    процесса состояние честно пустое, interrupted истории не существует.
    """
    container = get_container()
    coordinator = getattr(container, "coordinator", None)
    if coordinator is None:
        return jsonify(
            {"active": None, "queued": [], "counts": {"active": 0, "queued": 0}}
        )
    return jsonify(coordinator.queue_details())

    return {
        "task_id": task_id,
        "type": entry.get("task_type"),
        "status": entry.get("status"),
        "cancel_requested": bool(entry["cancel"].is_set()),
    }

