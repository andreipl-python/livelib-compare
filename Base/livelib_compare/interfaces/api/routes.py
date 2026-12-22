"""Регистрация Flask blueprints для текущего legacy API contract."""

from flask import jsonify

from .schemas import ValidationError
from . import (
    content_routes,
    import_routes,
    diagnostics_routes,
    logs_routes,
    misc_routes,
    parsing_routes,
    saved_routes,
    series_routes,
    settings_routes,
    tasks_routes,
    update_routes,
    viz_routes,
)

BLUEPRINTS = (
    misc_routes.bp,
    settings_routes.bp,
    parsing_routes.bp,
    content_routes.bp,
    import_routes.bp,
    tasks_routes.bp,
    update_routes.bp,
    saved_routes.bp,
    series_routes.bp,
    viz_routes.bp,
    diagnostics_routes.bp,
    logs_routes.bp,
)


def register_routes(flask_app):
    """Регистрирует blueprints без изменения URL/response contracts."""
    @flask_app.after_request
    def add_no_cache(response):
        if response.content_type and "text/html" in response.content_type:
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    @flask_app.errorhandler(ValidationError)
    def handle_validation_error(error):
        # Централизованное преобразование validation errors в JSON response
        # с сохранением существующих ключей/статусов контракта.
        return jsonify(error.response_payload()), error.status

    # Local API security (LLC-064): mutations требуют localhost Host
    # и localhost Origin/Referer при его наличии — защита от browser CSRF
    # и DNS rebinding без усложнения до auth.
    from .security import validate_local_mutation_request

    flask_app.before_request(validate_local_mutation_request)

    for blueprint in BLUEPRINTS:
        flask_app.register_blueprint(blueprint)

    return flask_app
