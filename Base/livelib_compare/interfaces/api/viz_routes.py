"""Blueprint сохранённых визуализаций."""

from flask import Blueprint, jsonify, request

from storage import list_viz, save_viz, load_viz, delete_viz, rename_viz

bp = Blueprint("viz", __name__)


@bp.route("/viz/list")
def api_viz_list():
    return jsonify(list_viz())


@bp.route("/viz/save", methods=["POST"])
def api_viz_save():
    result, error = save_viz(request.json)
    if error:
        return jsonify({"error": error}), 400
    return jsonify(result)


@bp.route("/viz/<save_id>")
def api_viz_load(save_id):
    data = load_viz(save_id)
    if data is None:
        return jsonify({"error": "Не найдено"}), 404
    return jsonify(data)


@bp.route("/viz/<save_id>", methods=["DELETE"])
def api_viz_delete(save_id):
    delete_viz(save_id)
    return jsonify({"ok": True})


@bp.route("/viz/<save_id>/rename", methods=["POST"])
def api_viz_rename(save_id):
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    if not rename_viz(save_id, new_name):
        return jsonify({"error": "Не найдено"}), 404
    return jsonify({"ok": True})
