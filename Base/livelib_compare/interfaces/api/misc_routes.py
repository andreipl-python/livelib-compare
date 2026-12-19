"""Blueprint index page и вспомогательных endpoints."""

from flask import Blueprint, jsonify, render_template, request

from config import APP_VERSION
from fun_facts import get_random_fact

bp = Blueprint("misc", __name__)


@bp.route("/")
def index():
    return render_template("index.html", version=APP_VERSION)


@bp.route("/api/fun-fact")
def api_fun_fact():
    icon, text = get_random_fact()
    return jsonify({"icon": icon, "text": text})


@bp.route("/api/open-external", methods=["POST"])
def api_open_external():
    """Открывает внешнюю ссылку в системном браузере пользователя.

    Интерфейс живёт в отдельном app-окне с собственным профилем —
    без этого endpoint'а ссылки на LiveLib открывались бы внутри него,
    вне сессии и вкладок пользователя.
    """
    url = (request.json or {}).get("url", "")
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return jsonify({"error": "Некорректный URL"}), 400
    from userbrowser import open_in_user_browser

    open_in_user_browser(url)
    return jsonify({"ok": True})
