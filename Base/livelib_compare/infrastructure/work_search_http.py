# -*- coding: utf-8 -*-
"""Поиск произведений LiveLib прямым HTTP без браузера.

Endpoint `/content/searchwork` — тот же, что использует popup редактора
содержания (`#searchbtn`): POST form-encoded `text=<запрос>`, ответ JSON
с HTML опций внутри. Требует авторизации — cookies из браузерного профиля
приложения (см. series_workflows.fetch_livelib_cookies).

Добыто экспериментом 20.12.2026: выдача идентична popup-вариантам, но без
браузерной возни — поиск 77 пунктов занимает минуту вместо восьми.

Ограничения:
- AND-матчинг по словам запроса: каждое слово сужает выдачу вплоть до нуля.
- В HTML приходит до ~50 опций; читаем первые 8 — паритет с browser-путём.
"""

import json
import re

import requests

SEARCHWORK_URL = "https://www.livelib.ru/content/searchwork"

_RE_OPTION = re.compile(
    r'<span[^>]*class="select-option"[^>]*data-value="(\d+)"[^>]*>(.*?)</span>',
    re.S,
)
_RE_TAGS = re.compile(r"<[^>]+>")
_RE_COUNT = re.compile(r"Найдено\s+(\d+)")


class WorkSearchError(Exception):
    """Сбой HTTP-поиска произведений (сеть, формат, авторизация).

    `status` — HTTP-код ответа, если сбой именно ответный (404/403 ddos-guard);
    None для сетевых и форматных ошибок. По статусу вызывающий отличает
    протухший clearance (лечится browser-refresh) от прочих сбоев.
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def make_session(cookies):
    """requests.Session с cookies профиля LiveLib."""
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "X-Requested-With": "XMLHttpRequest",
        }
    )
    for c in cookies:
        session.cookies.set(c["name"], c["value"], domain=c.get("domain", ""))
    return session


def _warmup(session):
    """Прогрев ddos-guard clearance: GET главной подхватывает свежие
    __ddg*-cookies в сессию. ddos-guard нередко отвечает 404 на первые
    POST-запросы свежей сессии и «отпускает» после обновления cookies —
    наблюдалось в живом прогоне 20.12.2026 (первые ~8 пунктов подряд)."""
    try:
        session.get("https://www.livelib.ru/", timeout=15)
    except requests.RequestException:
        pass


def searchwork(query, session, max_options=8, retries=2):
    """Поиск произведения по запросу. Возвращает (options, total_count).

    options — список {"text", "value"} в порядке выдачи сайта (первые
    max_options); total_count — заявленное число результатов («Найдено N»).

    Непред-200 ответы и сетевые сбои ретраятся с прогревом сессии и backoff —
    транзиентные 404 ddos-guard не должны обрывать поиск пункта.
    """
    import time

    last_exc = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(1.5 * attempt)
            _warmup(session)
        try:
            resp = session.post(
                SEARCHWORK_URL,
                data={"text": query},
                headers={
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            last_exc = WorkSearchError(f"сеть: {exc}")
            continue
        if resp.status_code == 200:
            break
        last_exc = WorkSearchError(f"HTTP {resp.status_code}", status=resp.status_code)
    else:
        raise last_exc
    try:
        payload = json.loads(resp.text)
    except ValueError as exc:
        raise WorkSearchError("ответ не JSON — вероятно, нет авторизации") from exc
    if payload.get("error_code") not in (0, None):
        raise WorkSearchError(f"error_code={payload.get('error_code')}: "
                              f"{payload.get('message', '')}")
    html = payload.get("content", "")
    options = []
    for value, text_html in _RE_OPTION.findall(html):
        if value == "0":
            continue
        text = _RE_TAGS.sub("", text_html).strip()
        options.append({"text": text, "value": value})
        if len(options) >= max_options:
            break
    count_m = _RE_COUNT.search(html)
    total = int(count_m.group(1)) if count_m else 0
    return options, total


def fetch_book_authors(book_url, session):
    """Авторы книги из шапки серверной страницы /book/<id>.

    Та же логика, что ContentEditor._extract_author: только .bc-header —
    на странице полно посторонних /author/ ссылок из рекомендаций.
    Возвращает список имён в порядке следования.
    """
    import re

    from bs4 import BeautifulSoup

    try:
        resp = session.get(book_url, timeout=20)
    except requests.RequestException:
        return []
    if resp.status_code != 200:
        return []
    soup = BeautifulSoup(resp.text, "html.parser")
    header = soup.select_one(".bc-header") or soup
    re_href = re.compile(r"^(?:https?://(?:www\.)?livelib\.ru)?/author/\d+")
    authors = []
    for a in header.find_all("a", href=re_href):
        name = a.get_text(strip=True)
        if name and len(name) > 2 and name not in authors:
            authors.append(name)
    return authors


class ClearanceSession:
    """HTTP-сессия поиска с самолечением протухшего ddos-guard clearance.

    Сценарий протухания: clearance-cookies профиля устарели или не выданы —
    тогда ВСЕ запросы бьются о 404/403 и пункты ложно помечаются «не найдено»
    (живой прогон 20.12.2026: 4 пункта подряд с 404). Лечение — прохождение
    проверки видимым браузером и пересоздание сессии из свежих cookies.
    """

    def __init__(self, session, log_queue, cancel_event=None, max_refreshes=2):
        self.session = session
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.refreshes_left = max_refreshes

    def run_with_retry(self, fn):
        """fn(session) с одним retry после browser-refresh при clearance-сбое."""
        for attempt in range(2):
            try:
                return fn(self.session)
            except Exception as exc:
                status = getattr(exc, "status", None)
                if status in (403, 404) and attempt == 0 and self.refreshes_left:
                    self.refreshes_left -= 1
                    self.log_queue.put(
                        "[!] Запросы бьются о проверку ddos-guard — "
                        "прохожу её в окне браузера"
                    )
                    if refresh_clearance_via_browser(self.log_queue, self.cancel_event):
                        from livelib_compare.application.series_workflows import (
                            fetch_livelib_cookies,
                        )

                        self.session = make_session(fetch_livelib_cookies())
                        continue
                raise
        return None


def refresh_clearance_via_browser(log_queue, cancel_event=None):
    """Обновление ddos-guard clearance через видимый браузер приложения.

    Сценарий: HTTP-поиск бьётся о persistent 404/403 — clearance-cookies в
    профиле протухли или не выданы (простой GET-прогрев challenge не проходит,
    нужен настоящий браузер с JS). Видимый браузер проходит JS-challenge
    автоматически, свежие __ddg*-cookies оседают в persistent-профиле —
    после этого HTTP-сессию надо пересоздать из новых cookies профиля.

    Возвращает True, если главная открылась неблокированной.
    """
    import time as _time

    try:
        from browser import init_browser, close_browser
        from livelib_compare.infrastructure.navigation_guard import is_blocked_html
    except Exception as exc:
        log_queue.put(f"  [!] Не удалось поднять браузер для проверки: {exc}")
        return False

    log_queue.put("[*] Обновляю проверку ddos-guard через браузер...")
    pw = ctx = None
    try:
        pw, ctx, _, page = init_browser(log_queue, headless=False, persistent=True)
    except Exception as exc:
        log_queue.put(f"  [!] Браузер не запустился: {exc}")
        return False
    try:
        try:
            page.goto(
                "https://www.livelib.ru/", timeout=60000, wait_until="domcontentloaded"
            )
            page.wait_for_timeout(2000)
        except Exception:
            pass

        nudges = 0
        t0 = _time.time()
        while _time.time() - t0 < 120:
            if cancel_event is not None and cancel_event.is_set():
                return False
            try:
                html = page.content()
            except Exception:
                page.wait_for_timeout(2000)
                continue
            if not is_blocked_html(html):
                log_queue.put("[+] Проверка пройдена, продолжаю поиск")
                return True
            if nudges < 2 and _time.time() - t0 >= 12 * (nudges + 1):
                nudges += 1
                log_queue.put("[*] Проверка не движется — перезагружаю страницу...")
                try:
                    page.reload(wait_until="domcontentloaded", timeout=30000)
                    page.wait_for_timeout(2000)
                except Exception:
                    pass
            else:
                if nudges >= 2:
                    log_queue.put("[*] Пройдите проверку в окне браузера...")
                    # дальше только ждём ручного прохождения
                    while _time.time() - t0 < 120:
                        if cancel_event is not None and cancel_event.is_set():
                            return False
                        page.wait_for_timeout(3000)
                        try:
                            if not is_blocked_html(page.content()):
                                log_queue.put("[+] Проверка пройдена, продолжаю поиск")
                                return True
                        except Exception:
                            pass
                    return False
                page.wait_for_timeout(3000)
        log_queue.put("[!] Проверка не пройдена за отведённое время")
        return False
    finally:
        try:
            close_browser(pw, ctx)
        except Exception:
            pass
