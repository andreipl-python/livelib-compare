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
    """Сбой HTTP-поиска произведений (сеть, формат, авторизация)."""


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
        last_exc = WorkSearchError(f"HTTP {resp.status_code}")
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
