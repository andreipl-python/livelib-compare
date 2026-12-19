"""Автообновление через GitHub Releases.

Схема:
- при старте (и по кнопке) проверяется последний релиз публичного репозитория
  через GitHub API — без аутентификации;
- если версия новее текущей, UI показывает баннер, в трее появляется пункт;
- по согласию пользователя установщик скачивается во временную папку,
  запускается в тихом режиме, приложение завершает работу; Inno Setup дожидается
  освобождения mutex, заменяет файлы и перезапускает приложение.

Модуль не знает о Flask/pystray — состояние читается через get_state(),
управление threading-only. Сетевые ошибки не пробрасываются наружу:
обновление — фоновая возможность, а не критичный процесс.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

from config import APP_VERSION

# ── IPv4-first для исходящих соединений ──
# На машинах с битым IPv6 (ISP выдаёт адрес, но трафик не ходит) браузеры
# незаметно работают через Happy Eyeballs, а Python пробует IPv6 первым
# и умирает по таймауту — при этом пользователь уверен, что «интернет есть».
# Предпочтение IPv4 ничего не ломает: все используемые хосты (github,
# livelib, telegram) доступны по IPv4.
_orig_getaddrinfo = socket.getaddrinfo


def _ipv4_first_getaddrinfo(*args, **kwargs):
    infos = _orig_getaddrinfo(*args, **kwargs)
    infos.sort(key=lambda info: 0 if info[0] == socket.AF_INET else 1)
    return infos


def prefer_ipv4():
    """Однократно подменяет getaddrinfo на вариант с IPv4 в начале списка."""
    if socket.getaddrinfo is not _ipv4_first_getaddrinfo:
        socket.getaddrinfo = _ipv4_first_getaddrinfo

GITHUB_REPO = "andreipl-python/livelib-compare"
API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
INSTALLER_PREFIX = "LiveLibCompare-"
CHECK_TIMEOUT = 15

# Состояния: idle → checking → none|available → downloading → ready → applying
# error — сбой сети/скачивания, приложение продолжает работать
_state = {
    "state": "idle",
    "current": APP_VERSION,
    "latest": None,
    "progress": 0,
    "error": None,
    "installer": None,
    "release_url": None,
}
_lock = threading.Lock()
_download_thread = None


def parse_version(text):
    """'v3.2.9' / '3.2.9' → (3, 2, 9); нечисловое хвосты отбрасываются."""
    parts = []
    for chunk in str(text).lstrip("vV").split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer(latest, current):
    return parse_version(latest) > parse_version(current)


def _set(**kwargs):
    with _lock:
        _state.update(kwargs)


def get_state():
    with _lock:
        state = dict(_state)
    state["available"] = bool(
        state["latest"] and is_newer(state["latest"], state["current"])
    )
    return state


def _fetch_latest_release():
    """Данные последнего релиза GitHub: (tag, installer asset url, page url).

    (None, None, None), если релизов ещё нет — GitHub отвечает 404,
    это штатная ситуация до первой публикации, а не ошибка.
    """
    req = urllib.request.Request(
        API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"LiveLibCompare/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=CHECK_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None, None, None
        raise
    tag = str(data.get("tag_name", "")).lstrip("vV")
    page_url = data.get("html_url")
    asset_url = None
    for asset in data.get("assets", []):
        name = asset.get("name", "")
        if name.startswith(INSTALLER_PREFIX) and name.endswith("-setup.exe"):
            asset_url = asset.get("browser_download_url")
            break
    return tag, asset_url, page_url


RELEASES_PAGE = f"https://github.com/{GITHUB_REPO}/releases/latest"
DOWNLOAD_TEMPLATE = (
    f"https://github.com/{GITHUB_REPO}/releases/download/v{{}}/"
    "LiveLibCompare-{}-setup.exe"
)


def _fetch_latest_release_fallback():
    """Запасной канал через HTML-страницу релизов.

    github.com/releases/latest перенаправляет на /releases/tag/vX.Y.Z —
    версия извлекается из финального URL, ссылка на установщик
    реконструируется по шаблону (release.py всегда называет asset одинаково).
    Работает, когда недоступен именно api.github.com: пользователь при этом
    может спокойно скачивать релизы через браузер с github.com.
    """
    req = urllib.request.Request(
        RELEASES_PAGE,
        headers={"User-Agent": f"LiveLibCompare/{APP_VERSION}"},
    )
    with urllib.request.urlopen(req, timeout=CHECK_TIMEOUT) as resp:
        final_url = resp.geturl()
    if "/releases/tag/" not in final_url:
        return None, None, None
    tag = final_url.rsplit("/releases/tag/", 1)[1].strip("/").lstrip("vV")
    if not tag:
        return None, None, None
    return tag, DOWNLOAD_TEMPLATE.format(tag, tag), final_url


def check_for_update():
    """Однократная проверка обновления; возвращает актуальное состояние."""
    prefer_ipv4()
    _set(state="checking", error=None)
    try:
        tag, asset_url, page_url = _fetch_latest_release()
    except Exception as exc:
        # основной API недоступен — пробуем запасной канал через github.com
        try:
            tag, asset_url, page_url = _fetch_latest_release_fallback()
        except Exception:
            detail = str(exc) or exc.__class__.__name__
            _set(state="error", error=f"нет связи с сервером обновлений ({exc.__class__.__name__}: {detail[:120]})")
            return get_state()
    if not tag or not is_newer(tag, APP_VERSION):
        _set(state="none", latest=tag or None, installer=None, release_url=page_url)
        return get_state()
    if not asset_url:
        _set(state="error", latest=tag, error="в релизе нет установщика")
        return get_state()
    _set(state="available", latest=tag, installer=asset_url, release_url=page_url)
    return get_state()


def check_async():
    threading.Thread(target=check_for_update, daemon=True).start()


def _download_worker(url, dest):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": f"LiveLibCompare/{APP_VERSION}"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(dest, "wb") as fh:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    fh.write(chunk)
                    done += len(chunk)
                    if total:
                        _set(progress=min(99, int(done * 100 / total)))
        _set(state="ready", progress=100, installer=dest)
    except Exception as exc:
        try:
            os.unlink(dest)
        except OSError:
            pass
        _set(state="error", error=f"не удалось скачать обновление ({exc.__class__.__name__})")


def start_download():
    """Запускает скачивание установщика во временную папку. True, если начато."""
    global _download_thread
    state = get_state()
    if state["state"] in ("downloading", "ready"):
        return True
    url = state.get("installer")
    # error допускается: повторная попытка после сбоя скачивания —
    # ссылка на installer в состоянии сохраняется
    if state["state"] not in ("available", "error") or not url or not url.startswith("http"):
        return False
    prefer_ipv4()
    dest = os.path.join(
        tempfile.gettempdir(), f"LiveLibCompare-{state['latest']}-setup.exe"
    )
    _set(state="downloading", progress=0, error=None)
    _download_thread = threading.Thread(
        target=_download_worker, args=(url, dest), daemon=True
    )
    _download_thread.start()
    return True


def launch_installer():
    """Запускает скачанный установщик в тихом режиме. True при успехе.

    Inno Setup проверяет AppMutex в первые миллисекунды старта — приложение
    в этот момент ещё живо (завершается секундой позже), и в тихом режиме
    диалог «закройте приложение» автоматически отвечается отменой. Поэтому
    установщик запускается через batch-посредник с задержкой: приложение
    успевает умереть и освободить mutex до старта Inno. Проверено логами
    Inno (/LOG): при свободном mutex установка проходит и postinstall
    перезапускает приложение даже в /VERYSILENT.
    """
    state = get_state()
    installer = state.get("installer")
    if state["state"] != "ready" or not installer or not os.path.exists(installer):
        return False
    helper = os.path.join(tempfile.gettempdir(), "llc_update_runner.bat")
    try:
        with open(helper, "w", newline="") as fh:
            fh.write("@echo off\r\n")
            # Задержка через ping, а не timeout: timeout.exe при отсутствии
            # консольного stdin завершается мгновенно («Input redirection
            # is not supported») и задержки не даёт — гонка mutex повторяется.
            # ping -n 6 даёт ~5 секунд независимо от stdin. Проверено вживую
            # в точных условиях боевого запуска (Popen, CREATE_NO_WINDOW).
            fh.write(r"%windir%\System32\ping.exe -n 6 127.0.0.1 >nul" + "\r\n")
            fh.write(
                'start "" "{}" /VERYSILENT /NORESTART /SUPPRESSMSGBOXES /LOG="{}"\r\n'.format(
                    installer,
                    os.path.join(tempfile.gettempdir(), "llc_setup_log.txt"),
                )
            )
        subprocess.Popen(
            # Путь НЕ обрамлять кавычками вручную: subprocess сам экранирует
            # аргумент при сборке командной строки, а ручные кавычки дают
            # удвоение ""path"" — cmd такой batch не исполняет вовсе (rc=1).
            ["cmd", "/c", helper],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except OSError as exc:
        _set(state="error", error=f"не удалось запустить установщик ({exc})")
        return False
    _set(state="applying")
    return True


def should_check_updates():
    """Настройка 'проверять обновления' (по умолчанию включена)."""
    try:
        from config import load_settings

        return bool(load_settings().get("check_updates", True))
    except Exception:
        return True



CHECK_INTERVAL_SECONDS = 3600
_periodic_started = False


def start_periodic_checks():
    """Фоновая проверка обновлений: сразу при старте и далее раз в час.

    Приложение может быть открыто весь день — проверка только при запуске
    пропустила бы релиз, вышедший после старта. Неаутентифицированный лимит
    GitHub API (60 запросов/час с IP) часовой интервал не затрагивает.
    """
    global _periodic_started
    if _periodic_started:
        return
    _periodic_started = True

    def loop():
        while True:
            try:
                if should_check_updates():
                    check_for_update()
            except Exception:
                pass
            time.sleep(CHECK_INTERVAL_SECONDS)

    threading.Thread(target=loop, daemon=True).start()


def frozen():
    return getattr(sys, "_MEIPASS", None) is not None
