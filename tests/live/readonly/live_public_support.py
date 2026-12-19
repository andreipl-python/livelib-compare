"""Общая поддержка проверок публичных страниц LiveLib в режиме чтения."""

import json
import os
import queue
import re
from contextlib import contextmanager
from urllib.parse import urlsplit
from datetime import datetime, timezone
from pathlib import Path

import pytest
from playwright.sync_api import Error as PlaywrightError

from browser import BrowserSession, CaptchaRequired, _is_blocked_html, fetch_page
from config import BLOCKED_DOMAINS, BLOCKED_RESOURCE_TYPES

ROOT = Path(__file__).resolve().parents[3]
ARTIFACT_ROOT = ROOT / "tests" / "live" / "artifacts" / "readonly"

DEFAULT_BOOK_URL = "https://www.livelib.ru/book/1008368740"
DEFAULT_EDITION_URL = "https://www.livelib.ru/book/1002671854"
DEFAULT_AUTHOR_URL = "https://www.livelib.ru/author/22269/latest/paper"

BOOK_URL = os.environ.get("LIVELIB_LIVE_BOOK_URL", DEFAULT_BOOK_URL)
EDITION_URL = os.environ.get("LIVELIB_LIVE_EDITION_URL", DEFAULT_EDITION_URL)
AUTHOR_URL = os.environ.get("LIVELIB_LIVE_AUTHOR_URL", DEFAULT_AUTHOR_URL)

MUTATION_MARKERS = (
    "/content/save",
    "/content/delete",
    "/content/add",
    "/content/move",
    "/content/reorder",
)

# Изменяющие endpoint'ы, которые read-only проверки обязаны прервать до отправки.
# `/content/add` намеренно не входит сюда: legacy LiveLib использует add-страницу
# как часть безопасного открытия popup, а фактическая запись происходит через save.
MUTATION_BLOCK_PATH_RE = re.compile(
    r"^/(?:content|contents)/(?:save|delete|move|reorder|check|update|sort)(?:/|$)"
)
STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _livelib_path(url):
    """Возвращает path для основного домена LiveLib либо пустую строку."""
    try:
        parts = urlsplit(url)
    except Exception:
        return ""
    if parts.netloc.lower() not in ("www.livelib.ru", "livelib.ru"):
        return ""
    return parts.path or "/"


def is_blocked_mutation_request(method, url):
    """Определяет, должен ли запрос быть прерван read-only сетевым guard.

    Блокируются известные mutation endpoints независимо от HTTP-метода, потому
    что legacy удаление выполняется обычной GET-навигацией. Дополнительно
    блокируются небезопасные методы внутри `/content/` и `/contents/`, если
    endpoint не является поисковым. Поиск содержит `search` в path и является
    read-only операцией, необходимой для проверки редактора.
    """
    path = _livelib_path(url)
    if not path:
        return False
    normalized = path.lower()
    if MUTATION_BLOCK_PATH_RE.match(normalized):
        return True
    method = (method or "").upper()
    if method not in STATE_CHANGING_METHODS:
        return False
    if not normalized.startswith(("/content", "/contents")):
        return False
    segments = [segment for segment in normalized.split("/") if segment]
    # Legacy LiveLib часто использует POST даже для read-only AJAX. Получение
    # popup/form и поиск произведения разрешены, а save/delete/reorder и другие
    # потенциально изменяющие действия остаются заблокированными.
    if any(
        "search" in segment or segment.startswith("get") or segment == "index"
        for segment in segments
    ):
        return False
    return True


def install_mutation_blocker(page, sink, block_resources=False):
    """Прерывает изменяющие запросы до их отправки на LiveLib.

    Это не passive observer: mutation request не покидает браузер, а запись
    о попытке сохраняется в sink и должна приводить live-проверку к failure.
    При block_resources дополнительно отключаются тяжёлые ресурсы и trackers,
    которые не нужны editor-проверкам и не являются mutation attempts.
    """

    def block_or_continue(route):
        request = route.request
        if is_blocked_mutation_request(request.method, request.url):
            sink.append(
                {
                    "method": request.method,
                    "url": request.url,
                    "blocked": True,
                    "reason": "mutation network guard",
                }
            )
            route.abort()
            return
        if block_resources:
            resource_type = getattr(request, "resource_type", "")
            if resource_type in BLOCKED_RESOURCE_TYPES or any(
                domain in request.url for domain in BLOCKED_DOMAINS
            ):
                route.abort()
                return
        route.continue_()

    page.route("**/*", block_or_continue)


def assert_no_blocked_mutation_requests(blocked):
    """Проверяет, что network guard не зарегистрировал попыток записи."""
    assert blocked == [], f"network guard прервал изменяющие запросы: {blocked}"


def validate_public_urls():
    """Проверяет, что конфигурация указывает только на публичные страницы LiveLib."""
    for name, url, pattern in (
        ("LIVELIB_LIVE_BOOK_URL", BOOK_URL, r"^https://www\.livelib\.ru/book/\d+"),
        ("LIVELIB_LIVE_EDITION_URL", EDITION_URL, r"^https://www\.livelib\.ru/book/\d+"),
        ("LIVELIB_LIVE_AUTHOR_URL", AUTHOR_URL, r"^https://www\.livelib\.ru/author/\d+/.+"),
    ):
        if not re.match(pattern, url):
            raise ValueError(f"{name} должен быть публичным URL LiveLib: {url}")


def install_mutation_observer(page, sink):
    """Наблюдает за обращениями к известным изменяющим endpoint'ам."""

    def observe(request):
        url = request.url.lower()
        if "livelib.ru" not in url:
            return
        path = url.split("livelib.ru", 1)[-1]
        if any(marker in path for marker in MUTATION_MARKERS):
            sink.append({"method": request.method, "url": request.url})

    page.on("request", observe)


def assert_no_mutation_requests(observed):
    """Проверяет, что во время проверки не было известных изменяющих запросов."""
    assert observed == [], f"обнаружены изменяющие запросы: {observed}"


def fetch_public_page(session, url, label, on_browser_restart=None):
    """Загружает публичную страницу и отделяет внешнюю блокировку от регрессии.

    При captcha сессия перезапускается в видимом non-persistent режиме, чтобы
    пользователь мог вручную пройти проверку без authenticated profile приложения.
    """
    try:
        html = fetch_page(
            session.page,
            url,
            session.log_queue,
            interactive=session.interactive,
            cancel_event=None,
        )
    except CaptchaRequired:
        try:
            session.start(interactive=True, persistent=False)
        except Exception as exc:
            pytest.skip(
                "внешняя блокировка: не удалось открыть видимое окно для ручной "
                f"проверки {label}: {type(exc).__name__}: {str(exc)[:300]}"
            )
        if on_browser_restart is not None:
            on_browser_restart()
        try:
            html = fetch_page(
                session.page,
                url,
                session.log_queue,
                interactive=True,
                cancel_event=None,
            )
        except PlaywrightError as exc:
            pytest.skip(
                f"внешняя недоступность: не удалось загрузить {label} после "
                f"открытия окна верификации: {type(exc).__name__}: {str(exc)[:300]}"
            )
    except PlaywrightError as exc:
        pytest.skip(
            f"внешняя недоступность: не удалось загрузить {label}: "
            f"{type(exc).__name__}: {str(exc)[:300]}"
        )

    if _is_blocked_html(html):
        pytest.skip(
            f"внешняя блокировка: LiveLib вернул страницу проверки для {label}; "
            "ручная верификация не завершена или не принята"
        )
    if len(html) < 1000:
        pytest.skip(
            f"внешняя недоступность: ответ для {label} подозрительно короткий "
            f"({len(html)} символов)"
        )
    return html


def make_browser_session():
    """Создаёт неинтерактивную browser session для явного live-readonly запуска."""
    validate_public_urls()
    log_queue = queue.Queue()
    session = BrowserSession(log_queue)
    try:
        session.start(interactive=False)
    except Exception as exc:
        try:
            session.close()
        finally:
            pytest.skip(
                "локальная браузерная инфраструктура недоступна: "
                f"{type(exc).__name__}: {str(exc)[:300]}"
            )
    return session


def write_failure_artifacts(test_name, session, url, html, error):
    """Сохраняет минимальные диагностические артефакты product failure."""
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", test_name)[:80]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = ARTIFACT_ROOT / f"{stamp}_{safe_name}"
    target.mkdir(parents=True, exist_ok=True)

    current_url = url
    current_html = html or ""
    if session and session.page:
        try:
            current_url = session.page.url
        except Exception:
            pass
        try:
            current_html = session.page.content()
        except Exception:
            pass

    (target / "page.html").write_text(current_html, encoding="utf-8", newline="\n")
    (target / "summary.json").write_text(
        json.dumps(
            {
                "test": test_name,
                "configured_url": url,
                "current_url": current_url,
                "error_type": type(error).__name__,
                "error": str(error),
                "html_length": len(current_html),
                "created_at": stamp,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target


@contextmanager
def artifacts_on_failure(request, session, url, html=None):
    """Сохраняет HTML и описание только для product failure."""
    try:
        yield
    except pytest.skip.Exception:
        raise
    except Exception as exc:
        artifact_dir = write_failure_artifacts(
            request.node.name, session, url, html, exc
        )
        raise AssertionError(
            f"{exc}\nАртефакты failure сохранены: {artifact_dir}"
        ) from exc


def drain_log(log_queue):
    """Возвращает накопленные сообщения BrowserSession без блокировки."""
    messages = []
    while True:
        try:
            messages.append(log_queue.get_nowait())
        except queue.Empty:
            return messages
