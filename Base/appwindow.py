"""Открытие интерфейса в отдельном окне браузера (app-режим).

App-режим Chrome/Edge (`--app=url`) даёт окно без вкладок и адресной строки:
у него собственная иконка в панели задач и в Alt+Tab — интерфейс не тонет
среди вкладок основного браузера. Если Chrome/Edge не найден, используется
стандартное открытие через webbrowser.
"""

import os
import sys
import subprocess
import webbrowser


def _registry_app_path(exe_name):
    """Путь из HKLM/HKCU App Paths, если браузер зарегистрирован."""
    try:
        import winreg

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                key = winreg.OpenKey(
                    hive,
                    r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\\" + exe_name,
                )
                value, _ = winreg.QueryValueEx(key, "")
                winreg.CloseKey(key)
                if value and os.path.exists(value):
                    return value
            except OSError:
                continue
    except ImportError:
        pass
    return None


def find_app_browser():
    """Ищет Chrome или Edge для app-режима. Возвращает путь к exe или None."""
    pf = os.environ.get("ProgramFiles", r"C:\Program Files")
    pfx = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    la = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        # Chrome — предпочтителен: пользовательская привычная среда
        os.path.join(pf, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pfx, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(la, "Google", "Chrome", "Application", "chrome.exe"),
        # Edge — предустановлен на Windows 10/11, надёжный fallback
        os.path.join(pfx, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf, "Microsoft", "Edge", "Application", "msedge.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    for exe_name in ("chrome.exe", "msedge.exe"):
        path = _registry_app_path(exe_name)
        if path:
            return path
    return None


# Заголовок окна приложения — точно совпадает с <title> страницы;
# у обычной вкладки браузера к нему добавляется суффикс " - Google Chrome"/
# " - Microsoft Edge", поэтому точное совпадение находит только app-окно
WINDOW_TITLE = "LiveLib — Сравнение изданий"


def force_dark_titlebar(hwnd):
    """Тёмная строка заголовка окна через DwmSetWindowAttribute.

    DWMWA_USE_IMMERSIVE_DARK_MODE работает на Windows 10 1809+ и Windows 11
    независимо от темы системы: пользователь со светлой Windows всё равно
    получает тёмный интерфейс приложения целиком. Вызов cross-process —
    в худшем случае молча не сработает, поведение не ухудшится.
    """
    if sys.platform != "win32":
        return False
    import ctypes

    try:
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1)
        # 20 — Windows 11 и поздние Windows 10; 19 — ранние сборки Win10
        for attr in (20, 19):
            hr = dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            )
            if hr == 0:
                return True
    except Exception:
        pass
    return False


def activate_existing_window(title=WINDOW_TITLE):
    """Выводит на передний план уже открытое app-окно. True, если найдено.

    Защита от бесконечного размножения окон: повторное открытие из трея
    активирует существующее окно вместо запуска нового.
    """
    if not sys.platform == "win32":
        return False
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    found = []

    enum_proc = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HWND, wintypes.LPARAM
    )

    def callback(hwnd, lparam):
        if not u32.IsWindowVisible(hwnd):
            return True
        length = u32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    u32.EnumWindows(enum_proc(callback), 0)
    if not found:
        return False
    hwnd = found[0]
    force_dark_titlebar(hwnd)
    # SW_RESTORE только для свёрнутого окна: развёрнутое он сворачивает в
    # обычный размер, и Chrome перерисовывает окно с чёрным кадром
    if u32.IsIconic(hwnd):
        SW_RESTORE = 9
        u32.ShowWindow(hwnd, SW_RESTORE)
    # SetForegroundWindow часто блокируется для фоновых процессов —
    # стандартный обход: эмуляция ввода через AttachThreadInput не нужна,
    # если использовать BringWindowToTop + SetForegroundWindow вместе
    u32.BringWindowToTop(hwnd)
    u32.SetForegroundWindow(hwnd)
    return True


def _appwindow_profile_dir():
    """Отдельный Chrome-профиль app-окна в данных приложения."""
    return os.path.join(
        os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
        "LiveLibCompare",
        "appwindow_profile",
    )


def close_app_window(title=WINDOW_TITLE):
    """Мягко закрывает app-окно (WM_CLOSE). True, если окно найдено.

    Нужно при автообновлении: иначе старое окно с мёртвым сервером остаётся
    открытым, а новая версия при запуске активирует его (по совпадению
    заголовка) вместо открытия свежего окна. Окно принадлежит отдельному
    профилю браузера приложения — вкладки пользователя не затрагиваются.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    found = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, lparam):
        length = u32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    u32.EnumWindows(enum_proc(callback), 0)
    closed = False
    if found:
        WM_CLOSE = 0x0010
        u32.PostMessageW(found[0], WM_CLOSE, 0, 0)
        closed = True
    # гарантия закрытия независимо от заголовка окна: процессы браузера
    # нашего отдельного профиля опознаются по командной строке. WM_CLOSE
    # по заголовку ненадёжен — на части машин (другой браузер, новые
    # версии Windows) заголовок app-окна отличается, и окно оставалось
    # висеть мёртвым после обновления
    killed = kill_app_browser_processes()
    return closed or killed


def kill_app_browser_processes():
    """Завершает браузерные процессы app-профиля приложения. True, если был найден хотя бы один.

    Окно запускается с уникальным --user-data-dir (appwindow_profile), поэтому
    его процессы однозначно опознаются по командной строке — основной браузер
    пользователя и его вкладки этот признак не содержат и не затрагиваются.
    """
    if sys.platform != "win32":
        return False
    try:
        ps = (
            "Get-CimInstance Win32_Process"
            " | Where-Object { $_.CommandLine -like '*appwindow_profile*' }"
            " | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; 'killed' }"
        )
        result = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps,
            ],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return b"killed" in (result.stdout or b"")
    except Exception:
        return False


def open_app_window(url):
    """Открывает url в app-окне Chrome/Edge либо в браузере по умолчанию.

    Если окно приложения уже открыто — активирует его, новую копию не создаёт.

    Окно запускается с отдельным user-data-dir: только так гарантированно
    работает --force-dark-mode (флаги игнорируются, когда окно открывается
    в уже запущенном экземпляре браузера пользователя), а он даёт тёмную
    строку заголовка независимо от темы Windows — проверено экспериментом
    на светлой теме. Плата: окно не разделяет сессии основного браузера,
    что для локального интерфейса несущественно; при входе на LiveLib
    из такого окна сессия сохраняется в этом профиле постоянно.
    """
    if activate_existing_window():
        return True
    browser_exe = find_app_browser()
    if browser_exe:
        try:
            subprocess.Popen(
                [
                    browser_exe,
                    f"--app={url}",
                    # развёрнуто на весь экран: интерфейс — рабочий инструмент
                    # с широкими таблицами, оконный режим по умолчанию тесен
                    # (решение 22.12.2026); это maximize, а не F11-полноэкранный —
                    # заголовок и системные кнопки окна остаются доступны
                    "--start-maximized",
                    "--force-dark-mode",
                    f"--user-data-dir={_appwindow_profile_dir()}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-session-crashed-bubble",
                    "--hide-crash-restore-bubble",
                    # окно, закрытое другим окном, Chrome считает невидимым и
                    # перестаёт рисовать; при выводе на передний план извне
                    # (activate_existing_window при импорте с fantlab) оно
                    # оставалось чёрным до клика (24.12.2026)
                    "--disable-features=CalculateNativeWinOcclusion",
                    "--disable-backgrounding-occluded-windows",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            _paint_titlebar_when_window_appears()
            return True
        except OSError:
            pass
    webbrowser.open(url)
    return False


def _paint_titlebar_when_window_appears():
    """Ждёт появления app-окна и применяет тёмный заголовок."""
    import threading
    import time

    def worker():
        for _ in range(40):
            time.sleep(0.25)
            if _paint_first_matching_window():
                return

    threading.Thread(target=worker, daemon=True).start()


def _paint_first_matching_window(title=WINDOW_TITLE):
    """Находит app-окно по точному заголовку и красит строку заголовка."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.windll.user32
    found = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, lparam):
        length = u32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value == title:
                found.append(hwnd)
                return False
        return True

    u32.EnumWindows(enum_proc(callback), 0)
    if not found:
        return False
    force_dark_titlebar(found[0])
    return True
