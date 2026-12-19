"""Blueprint задач парсинга изданий, книг и авторов."""

from flask import Blueprint, jsonify, request

from .dependencies import get_container
from .schemas import (
    parse_parse_edition_payload,
    parse_parse_books_payload,
    parse_parse_author_payload,
)

bp = Blueprint("parsing", __name__)


@bp.route("/parse", methods=["POST"])
def start_parse():
    payload = parse_parse_edition_payload(request.json or {})
    task_id = get_container().parser_tasks.launch_edition(payload.url)
    return jsonify({"task_id": task_id})


@bp.route("/parse_books", methods=["POST"])
def start_parse_books():
    payload = parse_parse_books_payload(request.json or {})
    task_id = get_container().parser_tasks.launch_books(payload.urls)
    return jsonify({"task_id": task_id})


@bp.route("/parse_author", methods=["POST"])
def start_parse_author():
    payload = parse_parse_author_payload(request.json or {})
    task_id = get_container().parser_tasks.launch_author(payload.url, payload.with_series)
    return jsonify({"task_id": task_id})
