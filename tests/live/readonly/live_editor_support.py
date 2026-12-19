"""Общая поддержка проверок редактора содержания LiveLib в режиме чтения."""

import concurrent.futures
import hashlib
import json
import os
import queue
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import Error as PlaywrightError

from browser import BrowserSession, CaptchaRequired, _is_blocked_html, fetch_page

from config import BLOCKED_DOMAINS, BLOCKED_RESOURCE_TYPES
from live_public_support import install_mutation_observer, is_blocked_mutation_request

DEFAULT_EDITOR_BOOK_URL = "https://www.livelib.ru/book/1008005947"
DEFAULT_EDITOR_SEARCH_QUERY = "Кому на Руси жить хорошо"

EDITOR_BOOK_URL = os.environ.get(
    "LIVELIB_LIVE_EDITOR_BOOK_URL", DEFAULT_EDITOR_BOOK_URL
)
EDITOR_SEARCH_QUERY = os.environ.get(
    "LIVELIB_LIVE_EDITOR_SEARCH_QUERY", DEFAULT_EDITOR_SEARCH_QUERY
)


def validate_editor_config():
    """Проверяет, что editor-проверка использует только публичный URL книги."""
    if not re.match(r"^https://www\.livelib\.ru/book/\d+", EDITOR_BOOK_URL):
        raise ValueError(
            "LIVELIB_LIVE_EDITOR_BOOK_URL должен быть публичным URL книги LiveLib: "
            f"{EDITOR_BOOK_URL}"
        )
    if not EDITOR_SEARCH_QUERY.strip():
        raise ValueError("LIVELIB_LIVE_EDITOR_SEARCH_QUERY не должен быть пустым")


def editor_contents_url(book_url=EDITOR_BOOK_URL):
    """Возвращает canonical legacy URL редактирования содержания книги.

    Современный LiveLib принимает editor URL только в числовой форме
    `/book/<id>/contents`; slug-вариант может возвращать «Страница не найдена».
    """
    base = book_url.split("?")[0].split("#")[0].rstrip("/")
    match = re.search(r"/book/(\d+)", base)
    if not match:
        raise ValueError(f"не удалось извлечь numeric book id из URL: {book_url}")
    return f"https://www.livelib.ru/book/{match.group(1)}/contents"


def make_editor_browser_session():
    """Создаёт persistent browser session без автоматического входа.

    Проверка использует только уже существующую авторизацию persistent profile.
    Credentials из настроек приложения здесь не читаются и не вводятся.
    """
    validate_editor_config()
    log_queue = queue.Queue()
    session = BrowserSession(log_queue)
    try:
        session.start(interactive=False, persistent=True)
    except Exception as exc:
        try:
            session.close()
        finally:
            pytest.skip(
                "локальная браузерная инфраструктура недоступна: "
                f"{type(exc).__name__}: {str(exc)[:300]}"
            )
    return session


EDITOR_NONCRITICAL_SCRIPT_MARKERS = (
    "/js/pushnew.",
    "/js/main/advert.",
)
EDITOR_STATIC_SCRIPT_RE = re.compile(r"https://s\.livelib\.ru/js/[^'\"<\s]+")


def editor_static_cache_dir():
    """Возвращает user-level cache оригинальных static assets LiveLib."""
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / ".cache"
    return root / "LiveLibCompare" / "editor_static_cache"


def editor_static_cache_path(url, cache_dir=None):
    """Возвращает путь cache entry для конкретного versioned static URL."""
    target = Path(cache_dir) if cache_dir else editor_static_cache_dir()
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]
    filename = url.split("?", 1)[0].split("#", 1)[0].rsplit("/", 1)[-1]
    filename = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename) or "script.js"
    return target / f"{digest}_{filename}"


def is_noncritical_editor_script(url):
    """Определяет scripts, которые не участвуют в editor contract."""
    return any(marker in url for marker in EDITOR_NONCRITICAL_SCRIPT_MARKERS)


def extract_editor_static_script_urls(html):
    """Извлекает versioned static JS URLs из server HTML редактора."""
    return sorted(set(EDITOR_STATIC_SCRIPT_RE.findall(html or "")))


def _unversioned_asset_name(filename):
    """Имя static asset без deploy cache-buster версии.

    LiveLib embeds версию развёртывания в имя файла (`jquery-3.7.0.min.
    202612170812.js`); контент библиотек и bundle (hash в имени — content
    identifier) от неё не зависит, поэтому при недоступности CDN допустим
    fallback на тот же asset из кеша предыдущего deploy.
    """
    return re.sub(r"\.\d{12}(?=\.js$)", "", filename)


def read_cached_editor_static_asset(url):
    """Читает ранее полученный оригинальный static asset, если он есть.

    Сначала exact versioned entry; если её нет (новый deploy, а CDN
    недоступен для priming) — fallback на тот же unversioned asset из
    кеша предыдущей версии. Fallback безопасен: версия — deploy cache-buster,
    а не часть контента; для bundle hash в имени является content id.
    """
    path = editor_static_cache_path(url)
    try:
        if path.is_file() and path.stat().st_size > 1000:
            return path.read_bytes()
    except OSError:
        pass
    try:
        filename = path.name.split("_", 1)[-1]
        wanted = _unversioned_asset_name(filename)
        cache_dir = path.parent
        candidates = sorted(
            (
                entry
                for entry in cache_dir.iterdir()
                if entry.is_file()
                and _unversioned_asset_name(entry.name.split("_", 1)[-1]) == wanted
                and entry.stat().st_size > 1000
            ),
            key=lambda entry: entry.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            return candidates[0].read_bytes()
    except OSError:
        pass
    return None


def write_cached_editor_static_asset(url, body):
    """Атомарно сохраняет оригинальный static asset в user-level cache."""
    if not body or len(body) <= 1000:
        return None
    path = editor_static_cache_path(url)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_bytes(body)
        tmp.replace(path)
        return path
    except OSError:
        return None


def fetch_editor_static_asset(url, attempts=14, connect_timeout=1.8, read_timeout=10):
    """Получает critical static asset с CDN с retry и сохраняет оригинальные bytes."""
    if read_cached_editor_static_asset(url):
        return True
    for _attempt in range(max(1, attempts)):
        try:
            response = requests.get(url, timeout=(connect_timeout, read_timeout))
        except requests.RequestException:
            continue
        if response.status_code == 200 and len(response.content) > 1000:
            return write_cached_editor_static_asset(url, response.content) is not None
    return False


def prime_editor_static_assets(html, max_workers=4):
    """Параллельно заполняет cache critical editor scripts из реального CDN."""
    urls = [
        url
        for url in extract_editor_static_script_urls(html)
        if not is_noncritical_editor_script(url)
    ]
    if not urls:
        return {}
    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(fetch_editor_static_asset, url): url for url in urls
        }
        for future in concurrent.futures.as_completed(future_map):
            url = future_map[future]
            try:
                results[url] = bool(future.result())
            except Exception:
                results[url] = False
    return results


def cache_editor_static_response(response):
    """Сохраняет static script, который браузер смог загрузить без route cache."""
    try:
        url = response.url
        if (
            response.status == 200
            and url.startswith("https://s.livelib.ru/js/")
            and not is_noncritical_editor_script(url)
            and not read_cached_editor_static_asset(url)
        ):
            write_cached_editor_static_asset(url, response.body())
    except Exception:
        pass


def install_editor_network_guards(page, mutation_requests, blocked_requests):
    """Устанавливает mutation guard и deterministic доступ к critical editor JS."""
    install_mutation_observer(page, mutation_requests)
    page.on("response", cache_editor_static_response)

    def block_or_continue(route):
        request = route.request
        if is_blocked_mutation_request(request.method, request.url):
            blocked_requests.append(
                {
                    "method": request.method,
                    "url": request.url,
                    "blocked": True,
                    "reason": "mutation network guard",
                }
            )
            route.abort()
            return
        if is_noncritical_editor_script(request.url):
            route.fulfill(
                status=200,
                content_type="application/javascript",
                body="/* noncritical editor script disabled in read-only test */",
            )
            return
        cached = read_cached_editor_static_asset(request.url)
        if cached:
            route.fulfill(
                status=200,
                content_type="application/javascript",
                body=cached,
            )
            return
        resource_type = getattr(request, "resource_type", "")
        if resource_type in BLOCKED_RESOURCE_TYPES or any(
            domain in request.url for domain in BLOCKED_DOMAINS
        ):
            route.abort()
            return
        route.continue_()

    page.route("**/*", block_or_continue)


def ensure_editor_static_assets_ready(session, html):
    """Заполняет static cache и перезагружает editor page, если runtime ещё не поднялся."""
    if not session or not session.page:
        return html
    try:
        session.page.wait_for_function(
            "() => typeof window.get_content === 'function' "
            "&& typeof window.jQuery === 'function'",
            timeout=3000,
        )
        return html
    except PlaywrightError:
        pass
    state = editor_static_runtime_state(session.page)
    if state.get("get_content") == "function" and state.get("jquery") == "function":
        return html
    results = prime_editor_static_assets(html)
    if not any(results.values()):
        return html
    try:
        session.page.reload(wait_until="domcontentloaded", timeout=20000)
        session.page.wait_for_timeout(700)
        return session.page.content()
    except PlaywrightError:
        return html


def _write_editor_debug_trace(events, url, outcome, page=None):
    """Сохраняет opt-in network trace editor fixture для локальной диагностики."""
    root = Path(__file__).resolve().parents[3]
    artifact_dir = root / "tests" / "live" / "artifacts" / "readonly"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    ready_state = ""
    current_url = ""
    html_length = None
    if page is not None:
        try:
            ready_state = page.evaluate("document.readyState")
        except Exception:
            pass
        try:
            current_url = page.url
        except Exception:
            pass
        try:
            html_length = len(page.content())
        except Exception:
            pass
    payload = {
        "created_at": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"),
        "target_url": url,
        "current_url": current_url,
        "ready_state": ready_state,
        "html_length": html_length,
        "outcome": outcome,
        "events": events,
    }
    name = "editor_fetch_debug.jsonl"
    with (artifact_dir / name).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")


def fetch_editor_page(session, url, label, on_browser_restart=None):
    """Загружает страницу редактора и классифицирует внешние блокировки.

    При captcha persistent session перезапускается в видимом окне, чтобы человек
    мог вручную пройти проверку без потери уже существующей авторизации.
    """
    debug_enabled = os.environ.get("LIVELIB_EDITOR_DEBUG") == "1"
    debug_events = []
    if debug_enabled and session and session.page:
        def _dbg(kind, payload):
            debug_events.append({"kind": kind, "payload": payload, "t": time.time()})

        session.page.on(
            "request",
            lambda request: _dbg(
                "request",
                {
                    "method": request.method,
                    "url": request.url,
                    "resource_type": request.resource_type,
                },
            ),
        )
        session.page.on(
            "response",
            lambda response: _dbg(
                "response", {"status": response.status, "url": response.url}
            ),
        )
        session.page.on(
            "requestfailed",
            lambda request: _dbg(
                "requestfailed",
                {
                    "method": request.method,
                    "url": request.url,
                    "resource_type": request.resource_type,
                    "failure": str(request.failure),
                },
            ),
        )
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
            session.start(interactive=True, persistent=True)
        except Exception as exc:
            pytest.skip(
                "внешняя блокировка: не удалось открыть видимое persistent окно "
                f"для ручной проверки {label}: {type(exc).__name__}: {str(exc)[:300]}"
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
        if debug_enabled:
            _write_editor_debug_trace(
                debug_events,
                url,
                f"error:{type(exc).__name__}:{str(exc)[:300]}",
                session.page if session else None,
            )
        pytest.skip(
            f"внешняя недоступность: не удалось загрузить {label}: "
            f"{type(exc).__name__}: {str(exc)[:300]}"
        )

    if debug_enabled:
        _write_editor_debug_trace(
            debug_events,
            url,
            "loaded",
            session.page if session else None,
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


def html_has_authentication_marker(html):
    """Возвращает True только при положительном признаке авторизации."""
    low = (html or "").lower()
    return "logout" in low or "выйти" in low


def html_has_anonymous_marker(html):
    """Возвращает True при явном признаке неавторизованного интерфейса."""
    low = (html or "").lower()
    return "войти" in low and not html_has_authentication_marker(html)


def html_shows_checked_content_lock(html):
    """Определяет состояние 'Содержание проверено', скрывающее editing controls."""
    soup = BeautifulSoup(html or "", "html.parser")
    for control in soup.select("a[onclick*='contents_check']"):
        if "checked" in control.get("class", []):
            return True
    return False


def ensure_editor_authentication(session, html, edit_url, on_browser_restart=None):
    """Проверяет авторизацию и при необходимости открывает окно ручного входа.

    Credentials не читаются и не вводятся автоматически. Пользователь может
    один раз войти в видимом persistent browser; после успешного входа проверка
    возвращается на страницу редактирования содержания.
    """
    current_html = html or ""
    if session and session.page:
        try:
            current_html = session.page.content()
        except Exception:
            pass
    if html_has_authentication_marker(current_html):
        return current_html

    try:
        session.start(interactive=True, persistent=True)
    except Exception as exc:
        pytest.skip(
            "auth unavailable: не удалось открыть видимое persistent окно "
            f"для ручного входа: {type(exc).__name__}: {str(exc)[:300]}"
        )
    if on_browser_restart is not None:
        on_browser_restart()

    try:
        fetch_page(
            session.page,
            "https://www.livelib.ru/",
            session.log_queue,
            interactive=True,
            cancel_event=None,
        )
    except PlaywrightError as exc:
        pytest.skip(
            "auth unavailable: не удалось открыть LiveLib для ручного входа: "
            f"{type(exc).__name__}: {str(exc)[:300]}"
        )

    session.log_queue.put(
        "[*] Для live read-only проверки редактора войдите в LiveLib вручную "
        "в открытом окне браузера"
    )
    deadline = time.time() + 180
    authenticated_html = ""
    while time.time() < deadline:
        try:
            authenticated_html = session.page.content()
        except Exception:
            authenticated_html = ""
        if html_has_authentication_marker(authenticated_html):
            break
        session.page.wait_for_timeout(3000)
    else:
        pytest.skip(
            "auth unavailable: ручной вход в persistent browser profile не завершён "
            "за отведённое время"
        )

    try:
        return fetch_page(
            session.page,
            edit_url,
            session.log_queue,
            interactive=True,
            cancel_event=None,
        )
    except PlaywrightError as exc:
        pytest.skip(
            "внешняя недоступность: не удалось вернуться на страницу редактирования "
            f"после ручного входа: {type(exc).__name__}: {str(exc)[:300]}"
        )


def editor_static_runtime_state(page):
    """Возвращает состояние critical editor JS runtime без network access."""
    try:
        return page.evaluate(
            """() => ({
                get_content: typeof window.get_content,
                jquery: typeof window.jQuery,
                dollar: typeof window.$,
                static_scripts: Array.from(document.scripts || [])
                    .map((script) => script.src || "")
                    .filter((src) => src.includes("s.livelib.ru")),
            })"""
        )
    except Exception:
        return {}


def ensure_editor_runtime_or_skip(page, timeout=10000):
    """Ждёт выполнение deferred editor scripts до первого UI click.

    Без этого клик по `#content-add` может быть потерян: legacy `onclick` ещё
    не имеет глобальной функции `get_content`, а после поздней загрузки scripts
    повторное ожидание уже не восстанавливает пропущенное действие.
    """
    try:
        page.wait_for_function(
            "() => typeof window.get_content === 'function' "
            "&& typeof window.jQuery === 'function'",
            timeout=timeout,
        )
        return
    except PlaywrightError:
        state = editor_static_runtime_state(page)
        static_scripts = state.get("static_scripts") or []
        if static_scripts:
            pytest.skip(
                "внешняя недоступность: critical editor static JS с s.livelib.ru "
                "не выполнен за время ожидания (get_content/jQuery undefined)"
            )
        raise


def wait_for_editor_popup_or_skip(page, timeout=8000):
    """Ждёт popup либо честно классифицирует недоступность static editor JS.

    Если legacy onclick всё ещё ссылается на `get_content`, но и `get_content`,
    и jQuery отсутствуют при наличии script tags `s.livelib.ru`, страница не
    может выполнить клиентский popup flow из-за недоступного external static
    runtime. Это внешняя блокировка проверки, а не regression селекторов.
    """
    work_radio = page.locator("input[name='content\\[is_section\\]'][value='0']")
    try:
        work_radio.first.wait_for(state="visible", timeout=timeout)
        return work_radio
    except PlaywrightError:
        state = editor_static_runtime_state(page)
        static_scripts = state.get("static_scripts") or []
        runtime_missing = (
            state.get("get_content") == "undefined"
            or state.get("jquery") == "undefined"
        )
        if static_scripts and runtime_missing:
            pytest.skip(
                "внешняя недоступность: critical editor static JS с s.livelib.ru "
                "не выполнен (get_content/jQuery undefined), поэтому UI popup flow "
                "недоступен без ручного изменения сети"
            )
        raise


def require_editor_authentication(session, html):
    """Пропускает проверку, если persistent profile не авторизован на LiveLib."""
    current_html = html or ""
    current_url = ""
    if session and session.page:
        try:
            current_html = session.page.content()
        except Exception:
            pass
        try:
            current_url = session.page.url.lower()
        except Exception:
            pass

    if html_has_authentication_marker(current_html):
        return
    if (
        html_has_anonymous_marker(current_html)
        or "/login" in current_url
        or "/auth" in current_url
    ):
        pytest.skip(
            "auth unavailable: persistent browser profile не содержит активной "
            "сессии LiveLib; автоматический ввод credentials в read-only suite не используется"
        )
    pytest.skip(
        "auth unavailable: не найден положительный признак авторизации LiveLib "
        "в persistent browser profile"
    )
