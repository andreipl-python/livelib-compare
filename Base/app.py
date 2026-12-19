"""Compatibility entry point Flask-приложения LiveLib Compare."""

import sys

from logging_system import log_startup
from livelib_compare import create_app


app = create_app()


def main():
    port = 5000
    is_exe = getattr(sys, "_MEIPASS", None) is not None
    log_startup()
    if is_exe:
        from single_instance import acquire_mutex

        if not acquire_mutex():
            # Второй экземпляр: сервер уже работает — просто открываем
            # окно интерфейса и завершаемся, без второй иконки в трее.
            from appwindow import open_app_window

            open_app_window(f"http://127.0.0.1:{port}")
            return
        from tray import run_with_tray

        run_with_tray(app, port)
    else:
        app.run(debug=True, port=port, threaded=True)


if __name__ == "__main__":
    main()
