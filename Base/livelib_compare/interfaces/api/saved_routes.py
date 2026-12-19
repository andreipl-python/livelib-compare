"""Blueprint сохранённых результатов сравнения."""

from flask import Blueprint, jsonify, request

from storage import list_saved, save_result, load_saved, delete_saved, rename_saved

bp = Blueprint("saved", __name__)


@bp.route("/saved")
def api_list_saved():
    return jsonify(list_saved())


@bp.route("/save", methods=["POST"])
def api_save_results():
    result, error = save_result(request.json)
    if error:
        return jsonify({"error": error}), 400
    return jsonify(result)


@bp.route("/saved/<save_id>/rename", methods=["POST"])
def api_rename_saved(save_id):
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    if not rename_saved(save_id, new_name):
        return jsonify({"error": "Не найдено"}), 404
    return jsonify({"ok": True})


@bp.route("/saved/<save_id>")
def api_load_saved(save_id):
    data = load_saved(save_id)
    if data is None:
        return jsonify({"error": "Не найдено"}), 404
    return jsonify(data)


@bp.route("/saved/<save_id>", methods=["DELETE"])
def api_delete_saved(save_id):
    delete_saved(save_id)
    return jsonify({"ok": True})
