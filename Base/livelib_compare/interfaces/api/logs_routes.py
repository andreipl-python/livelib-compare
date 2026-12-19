"""Blueprint экспорта файловых логов."""

import datetime as _dt

from flask import Blueprint, Response, jsonify

from logging_system import get_log_file_path, get_log_size_info, export_logs_combined

bp = Blueprint("logs", __name__)


@bp.route("/logs/info")
def api_logs_info():
    """Return log file size info."""
    return jsonify(
        {
            "path": get_log_file_path(),
            "size_bytes": get_log_size_info(),
        }
    )


@bp.route("/logs/download")
def api_logs_download():
    """Download combined log file.

    Ответ формируется в памяти: ранее export писался в NamedTemporaryFile(delete=False),
    который никогда не удалялся и накапливался в системном temp каталоге (LLC-089).
    """
    combined = export_logs_combined()
    if not combined:
        return jsonify({"error": "Логи пусты"}), 404
    fname = f"livelib_compare_logs_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
    return Response(
        combined,
        mimetype="text/plain",
        headers={
            "Content-Disposition": f"attachment; filename={fname}",
        },
    )
