"""
System tray icon for the packaged exe.
"""

import os
import threading
import time
import webbrowser

from tasks import tasks


def run_with_tray(app, port):
    """Run Flask server with a system tray icon for clean shutdown."""
    import pystray
    from PIL import Image, ImageDraw

    def create_icon_image():
        img = Image.new("RGB", (64, 64), "#6c5ce7")
        d = ImageDraw.Draw(img)
        d.rectangle([12, 10, 52, 54], fill="#fff", outline="#4a3fb5", width=2)
        d.line([32, 10, 32, 54], fill="#4a3fb5", width=2)
        d.rectangle([14, 14, 30, 20], fill="#e4e6f0")
        d.rectangle([34, 14, 50, 20], fill="#e4e6f0")
        d.rectangle([14, 24, 30, 30], fill="#e4e6f0")
        d.rectangle([34, 24, 50, 30], fill="#e4e6f0")
        return img

    def open_browser(icon, item):
        webbrowser.open(f"http://127.0.0.1:{port}")

    def quit_app(icon, item):
        icon.stop()
        for tid, t in tasks.items():
            cancel_evt = t.get("cancel")
            if cancel_evt:
                cancel_evt.set()
        import signal

        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except Exception:
            pass
        os._exit(0)

    icon = pystray.Icon(
        "LiveLibCompare",
        create_icon_image(),
        "LiveLib Compare",
        menu=pystray.Menu(
            pystray.MenuItem("Открыть в браузере", open_browser, default=True),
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
    webbrowser.open(f"http://127.0.0.1:{port}")

    icon.run()
