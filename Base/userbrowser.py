"""Открытие внешних ссылок в браузере пользователя с выводом окна на передний план.

Простой webbrowser.open открывает вкладку в фоне: наш процесс — фоновый
сервер без foreground rights, поэтому Windows не даёт браузеру активироваться
(окно лишь моргает на панели задач). Здесь после открытия URL окно браузера
активируется принудительно, а процессы app-профиля приложения исключаются,
чтобы не вытащить наверх собственное окно интерфейса.
"""

import subprocess
import sys
import threading
import time
import webbrowser

# классы top-level окон распространённых браузеров Windows
_BROWSER_WINDOW_CLASSES = {
    "chrome_widgetwin_1",   # Chrome, Edge, Brave, Yandex, Opera (Chromium)
    "mozillawindowclass",   # Firefox
}


def _app_profile_pids():
    """PID'ы браузерных процессов app-профиля (по признаку --user-data-dir)."""
    if sys.platform != "win32":
        return set()
    try:
        ps = (
            "Get-CimInstance Win32_Process"
            " | Where-Object { $_.CommandLine -like '*appwindow_profile*' }"
            " | ForEach-Object { $_.ProcessId }"
        )
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        pids = set()
        for token in (result.stdout or b"").decode(errors="ignore").split():
            if token.isdigit():
                pids.add(int(token))
        return pids
    except Exception:
        return set()


def _find_user_browser_window():
    """hwnd верхнего по z-order окна браузера пользователя (вне app-профиля)."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    app_pids = _app_profile_pids()
    found = []

    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, lparam):
        if not u32.IsWindowVisible(hwnd):
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if not length:
            return True  # окна без заголовка — не пользовательские браузеры
        buf = ctypes.create_unicode_buffer(32)
        u32.GetClassNameW(hwnd, buf, 32)
        if buf.value.lower() not in _BROWSER_WINDOW_CLASSES:
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in app_pids:
            return True  # собственное app-окно приложения — пропускаем
        found.append(hwnd)
        return False  # EnumWindows идёт в z-order — первое окно самое верхнее

    u32.EnumWindows(enum_proc(callback), 0)
    return found[0] if found else None


def _force_foreground(hwnd):
    """Выводит окно на передний план в обход foreground lock Windows.

    Фоновому процессу SetForegroundWindow обычно запрещён (окно моргает
    на панели задач). Симуляция нажатия клавиши даёт процессу input rights —
    стандартный хак для активации чужого окна.
    """
    import ctypes

    u32 = ctypes.windll.user32
    KEYEVENTF_KEYUP = 0x0002
    VK_MENU = 0x12  # ALT — нейтральная клавиша, не влияет на ввод
    u32.keybd_event(VK_MENU, 0, 0, 0)
    u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    # SW_RESTORE только для свёрнутого окна: безусловный вызов снимает
    # развёрнутость, и браузер из полноэкранного становится маленьким окном
    if u32.IsIconic(hwnd):
        SW_RESTORE = 9
        u32.ShowWindow(hwnd, SW_RESTORE)
    u32.BringWindowToTop(hwnd)
    u32.SetForegroundWindow(hwnd)


def activate_user_browser_window():
    """Активирует верхнее окно браузера пользователя. True, если окно найдено."""
    if sys.platform != "win32":
        return False
    try:
        hwnd = _find_user_browser_window()
        if not hwnd:
            return False
        _force_foreground(hwnd)
        return True
    except Exception:
        return False


def open_in_user_browser(url):
    """Открывает url в браузере по умолчанию и выводит его окно на передний план.

    Активация выполняется в фоновом потоке с двумя попытками: сразу (браузер
    уже открыт — частый случай) и с задержкой (браузер только запускается).
    """
    if sys.platform == "win32":
        import ctypes

        # input rights до shell-вызова — повышает шанс, что браузер
        # активируется сам, без нашего вмешательства
        u32 = ctypes.windll.user32
        KEYEVENTF_KEYUP = 0x0002
        VK_MENU = 0x12
        u32.keybd_event(VK_MENU, 0, 0, 0)
        u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    webbrowser.open(url)

    def _activate():
        activate_user_browser_window()
        time.sleep(1.2)
        activate_user_browser_window()  # повтор: медленный запуск браузера

    if sys.platform == "win32":
        threading.Thread(target=_activate, daemon=True).start()
