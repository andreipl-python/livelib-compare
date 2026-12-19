"""Открытие интерфейса в отдельном окне браузера (app-режим).

App-режим Chrome/Edge (`--app=url`) даёт окно без вкладок и адресной строки:
у него собственная иконка в панели задач и в Alt+Tab — интерфейс не тонет
среди вкладок основного браузера. Если Chrome/Edge не найден, используется
стандартное открытие через webbrowser.
"""

import os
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


def open_app_window(url):
    """Открывает url в app-окне Chrome/Edge либо в браузере по умолчанию."""
    browser_exe = find_app_browser()
    if browser_exe:
        try:
            subprocess.Popen(
                [
                    browser_exe,
                    f"--app={url}",
                    "--disable-session-crashed-bubble",
                    "--hide-crash-restore-bubble",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            pass
    webbrowser.open(url)
    return False
