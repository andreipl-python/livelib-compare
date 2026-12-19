"""Blueprint index page и вспомогательных endpoints."""

from flask import Blueprint, jsonify, render_template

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
