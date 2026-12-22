"""Blueprint настроек приложения."""

from flask import Blueprint, jsonify, request

from livelib_compare.application.settings_service import get_settings_service

bp = Blueprint("settings", __name__)

# Фиксированный sentinel маски — не раскрывает длину реального пароля (LLC-060)
PASSWORD_MASK_SENTINEL = "********"


def _is_mask_value(value):
    """Любая строка только из asterisks считается маской, а не паролем.

    Legacy contract использовал len-matching маску — tolerant обработка
    переходного периода: маска НИКОГДА не сохраняется как credential.
    """
    return bool(value) and set(value) == {"*"}


@bp.route("/settings", methods=["GET"])
def get_settings():
    s = get_settings_service().load()
    # LLC-060: raw password НИКОГДА не покидает backend —
    # клиент получает только факт наличия и sentinel для pre-fill поля
    password = s.pop("livelib_password", "")
    s["livelib_password_set"] = bool(password)
    s["livelib_password_masked"] = PASSWORD_MASK_SENTINEL if password else ""
    return jsonify(s)


@bp.route("/settings", methods=["POST"])
def post_settings():
    body = request.json or {}
    service = get_settings_service()
    current = service.load()
    if "livelib_login" in body:
        current["livelib_login"] = body["livelib_login"].strip()
    if "livelib_password" in body:
        incoming = body["livelib_password"]
        # Маска или пустая строка — не изменяем сохранённый пароль
        # (legacy semantics пустого значения сохранена); masked value
        # никогда не становится credential (LLC-060 bug fix).
        if incoming and not _is_mask_value(incoming):
            current["livelib_password"] = incoming
    if "telegram_chat_id" in body:
        current["telegram_chat_id"] = body["telegram_chat_id"].strip()
    if "check_updates" in body:
        current["check_updates"] = bool(body["check_updates"])
    if "new_work_test_mode" in body:
        current["new_work_test_mode"] = bool(body["new_work_test_mode"])
    if "default_work_lang" in body:
        val = str(body["default_work_lang"] or "").strip()
        if val in ("", "ru", "be", "en"):
            current["default_work_lang"] = val
    service.save(current)
    return jsonify({"ok": True})
