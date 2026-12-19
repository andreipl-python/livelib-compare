"""Blueprint автообновления приложения."""

import os
import threading
import time

from flask import Blueprint, jsonify

import updater

bp = Blueprint("update", __name__)


@bp.route("/api/update/status")
def update_status():
    state = updater.get_state()
    # Путь к локальному файлу установщика наружу не отдаём
    state.pop("installer", None)
    return jsonify(state)


@bp.route("/api/update/check", methods=["POST"])
def update_check():
    updater.check_async()
    return jsonify({"ok": True})


@bp.route("/api/update/download", methods=["POST"])
def update_download():
    started = updater.start_download()
    return jsonify({"ok": started})


def _shutdown_after_delay():
    """Завершает процесс после запуска установщика.

    Небольшая задержка, чтобы HTTP response успел уйти клиенту.
    Отменяет активные задачи — как при выходе из трея.
    """
    time.sleep(1.0)
    try:
        from tasks import tasks

        for _tid, task in tasks.items():
            cancel_evt = task.get("cancel")
            if cancel_evt:
                cancel_evt.set()
    except Exception:
        pass
    try:
        # закрыть окно интерфейса: иначе перезапущенная версия активирует
        # старое мёртвое окно по совпадению заголовка вместо свежего
        import appwindow

        appwindow.close_app_window()
    except Exception:
        pass
    os._exit(0)


@bp.route("/api/update/apply", methods=["POST"])
def update_apply():
    if not updater.launch_installer():
        return jsonify({"ok": False, "error": "установщик ещё не скачан"}), 409
    threading.Thread(target=_shutdown_after_delay, daemon=True).start()
    return jsonify({"ok": True})
