"""Доступ к composition root из Flask request context."""

from flask import current_app

from ...application.composition import create_default_container


def get_container():
    """Возвращает container текущего Flask app.

    Вне app context (защитный fallback для legacy callers) создаётся
    default container; нормальный путь — container, установленный factory.
    """
    try:
        return current_app.extensions["livelib_container"]
    except (RuntimeError, KeyError):
        return create_default_container()
