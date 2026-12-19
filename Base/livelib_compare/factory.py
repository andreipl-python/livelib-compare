"""Application factory для Flask backend LiveLib Compare."""

import os

from flask import Flask

import config
from config import resource_path

from .application.composition import create_default_container
from .interfaces.api.routes import register_routes


def create_app(container=None):
    """Создаёт Flask app и регистрирует текущий API contract."""
    # Явная инициализация runtime paths/environment при startup приложения;
    # импорт модулей сам по себе filesystem/env side effects не создаёт.
    config.init_runtime_paths()
    if container is None:
        container = create_default_container()
    flask_app = Flask(
        "livelib_compare",
        template_folder=resource_path("templates"),
        root_path=os.path.dirname(resource_path("templates")),
    )
    flask_app.extensions["livelib_container"] = container
    # Local app: static assets всегда свежие — иначе браузер/webview может
    # закэшировать устаревший JS/CSS между версиями (LLC-065).
    flask_app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    register_routes(flask_app)
    return flask_app
