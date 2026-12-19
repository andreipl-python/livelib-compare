"""Blueprint эпика упорядочивания серий: сбор индекса и доступ к сохранённым."""

from flask import Blueprint, jsonify, request

from .dependencies import get_container
from .schemas import parse_series_index_payload

bp = Blueprint("series", __name__)


@bp.route("/series_index", methods=["POST"])
def start_series_index():
    payload = parse_series_index_payload(request.json or {})
    task_id = get_container().series_tasks.launch_series_index(payload.url)
    return jsonify({"task_id": task_id})


@bp.route("/series_indexes", methods=["GET"])
def list_series_indexes_route():
    from storage import list_series_indexes

    return jsonify({"indexes": list_series_indexes()})


@bp.route("/series_index/<series_id>", methods=["GET"])
def load_series_index_route(series_id):
    from storage import load_series_index

    data = load_series_index(series_id)
    if not data:
        return jsonify({"error": "Индекс серии не найден"}), 404
    return jsonify(data)
