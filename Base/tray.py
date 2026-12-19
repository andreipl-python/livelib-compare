"""System tray icon и запуск интерфейса для packaged exe."""

import os
import threading
import time

import updater
from appwindow import open_app_window
from tasks import tasks


def create_icon_image():
    """Фирменная иконка приложения (та же, что у exe и окна)."""
    from PIL import Image

    from config import resource_path

    try:
        return Image.open(resource_path("static/icons/icon-64.png")).convert("RGBA")
    except Exception:
        # fallback: программная отрисовка прежнего варианта
        from PIL import ImageDraw

        img = Image.new("RGB", (64, 64), "#6c5ce7")
        d = ImageDraw.Draw(img)
        d.rectangle([12, 10, 52, 54], fill="#fff", outline="#4a3fb5", width=2)
        d.line([32, 10, 32, 54], fill="#4a3fb5", width=2)
        return img


def open_interface(port):
    open_app_window(f"http://127.0.0.1:{port}")


def shutdown_app():
    """Отменяет активные задачи и завершает процесс."""
    for _tid, t in tasks.items():
        cancel_evt = t.get("cancel")
        if cancel_evt:
            cancel_evt.set()
    import signal

    try:
        os.kill(os.getpid(), signal.SIGTERM)
    except Exception:
        pass
    os._exit(0)


def apply_update():
    """Запускает установщик обновления и завершает приложение."""
    if updater.launch_installer():
        time.sleep(0.5)
        shutdown_app()


def run_with_tray(app, port):
    """Run Flask server with a system tray icon for clean shutdown."""
    import pystray

    def open_browser(icon, item):
        open_interface(port)

    def quit_app(icon, item):
        icon.stop()
        shutdown_app()

    def notify(icon, message, title="LiveLib Compare"):
        """Toast/balloon уведомление Windows; ошибки не влияют на работу."""
        try:
            icon.notify(message, title)
        except Exception:
            pass

    def watch_check_result(icon):
        """Следит за ручной проверкой и сообщает результат уведомлением."""
        import time as _time

        for _ in range(30):
            _time.sleep(1)
            state = updater.get_state()
            st = state["state"]
            if st == "none":
                notify(icon, "У вас последняя версия " + (state["current"] or ""))
                return
            if st == "available":
                notify(
                    icon,
                    "Доступна версия %s — выберите «Скачать обновление» в этом меню"
                    % state["latest"],
                )
                return
            if st == "error":
                notify(icon, "Не удалось проверить обновления: нет связи")
                return
        # проверка не завершилась за 30 секунд — молча прекращаем слежение

    def watch_download(icon):
        """Уведомляет о готовности скачанного обновления."""
        import time as _time

        for _ in range(600):
            _time.sleep(2)
            state = updater.get_state()
            if state["state"] == "ready":
                notify(
                    icon,
                    "Обновление %s скачано — выберите «Установить обновление» в этом меню"
                    % state["latest"],
                )
                return
            if state["state"] == "error":
                notify(icon, "Не удалось скачать обновление")
                return

    def check_updates_clicked(icon, item):
        state = updater.get_state()
        if state["state"] == "ready":
            notify(icon, "Устанавливаю обновление, приложение перезапустится…")
            apply_update()
        elif state["state"] == "available":
            updater.start_download()
            notify(icon, "Скачиваю обновление %s…" % state["latest"])
            threading.Thread(target=watch_download, args=(icon,), daemon=True).start()
        elif state["state"] == "downloading":
            notify(icon, "Обновление уже скачивается: %d%%" % state["progress"])
        elif state["state"] == "checking":
            notify(icon, "Проверка уже идёт…")
        else:
            notify(icon, "Проверяю обновления…")
            updater.check_async()
            threading.Thread(target=watch_check_result, args=(icon,), daemon=True).start()

    def update_menu_text(item):
        state = updater.get_state()
        if state["state"] == "ready":
            return f"Установить обновление {state['latest']} и перезапустить"
        if state["state"] == "downloading":
            return f"Скачивается обновление… {state['progress']}%"
        if state["state"] == "available":
            return f"Скачать обновление {state['latest']}"
        if state["state"] == "checking":
            return "Проверка обновлений…"
        return "Проверить обновления"

    icon = pystray.Icon(
        "LiveLibCompare",
        create_icon_image(),
        "LiveLib Compare",
        menu=pystray.Menu(
            pystray.MenuItem("Открыть", open_browser, default=True),
            pystray.MenuItem(update_menu_text, check_updates_clicked),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Остановить и выйти", quit_app),
        ),
    )

    flask_thread = threading.Thread(
        target=lambda: app.run(host="127.0.0.1", port=port, threaded=True),
        daemon=True,
    )
    flask_thread.start()
    time.sleep(0.5)
    open_interface(port)
    if updater.should_check_updates():
        updater.start_periodic_checks()

    icon.run()
