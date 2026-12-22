"""Local API security validation (LLC-064).

Threat model: local CSRF и DNS rebinding — сторонняя страница в браузере
пользователя не должна вызывать destructive/mutation endpoints локального API.

Модель (простая, без multi-user auth):
- Mutations (POST/PUT/DELETE/PATCH) требуют `Host` из localhost whitelist —
  защита от DNS rebinding (host атакующего домена отклоняется).
- Если `Origin`/`Referer` присутствует, его host тоже обязан быть localhost —
  браузер всегда шлёт Origin при cross-origin mutation, поэтому страница
  злоумышленника отклоняется. Клиенты без Origin (curl, tests, webview без
  политики) — non-browser, пропускаются: они и так имеют полный local access.
- GET/SSE не затрагиваются: cross-origin reads браузеру недоступны для чтения
  из-за SOP, а CSRF-write невозможен через GET-only endpoints по контракту.
"""

from urllib.parse import urlsplit

from flask import jsonify, request

LOCALHOST_NAMES = {"localhost", "127.0.0.1", "::1", "[::1]"}
MUTATION_METHODS = {"POST", "PUT", "DELETE", "PATCH"}


def _host_of(url):
    """Host без порта из абсолютного URL; None при parse failure."""
    try:
        return (urlsplit(url).hostname or "").lower() or None
    except ValueError:
        return None


def _is_localhost_host(host):
    if not host:
        return False
    # Host header может включать порт
    name = host.split("]")[0].rstrip(":") if host.startswith("[") else host.split(":")[0]
    name = name.lower().strip("[]")
    return name in LOCALHOST_NAMES


def validate_local_mutation_request():
    """None если запрос допустим; (response, status) иначе.

    Регистрируется как Flask `before_request` hook.
    """
    if request.method not in MUTATION_METHODS:
        return None

    # DNS rebinding protection: Host обязан быть localhost
    if not _is_localhost_host(request.host):
        return jsonify({"error": "Запрос отклонён: недопустимый host"}), 403

    # CSRF protection: Origin/Referer, если присутствует, обязан быть localhost.
    # Исключение ровно для одного endpoint'а: /api/import_content принимает
    # POST от нашего Chrome-расширения — его Origin chrome-extension://<id>.
    # Веб-страница злоумышленника не может подделать extension-Origin
    # (браузер сам проставляет Origin), поэтому защита от CSRF не ослабевает;
    # а любой локальный процесс и так может вызвать API вообще без Origin.
    allow_extension = request.path == "/api/import_content"
    for header in ("Origin", "Referer"):
        value = request.headers.get(header)
        if not value:
            continue
        if allow_extension and value.startswith("chrome-extension://"):
            continue
        origin_host = _host_of(value)
        if origin_host not in LOCALHOST_NAMES:
            return jsonify({"error": "Запрос отклонён: недопустимый источник"}), 403

    return None
