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
        from tray import run_with_tray

        run_with_tray(app, port)
    else:
        app.run(debug=True, port=port, threaded=True)


if __name__ == "__main__":
    main()
