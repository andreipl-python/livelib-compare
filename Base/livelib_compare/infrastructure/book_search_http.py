# -*- coding: utf-8 -*-
"""Поиск изданий (книг) на LiveLib через /find/books/<query> — HTTP, без браузера.

В отличие от searchwork (поиск произведений внутренним JSON-endpoint'ом),
здесь разбирается HTML вкладки «Книги»: блоки object-edition с title
«Автор - Название». Используется автоподстановкой ссылки на книгу при
импорте содержания с fantlab (расширение 22.12.2026).
"""
import html
import re
import urllib.parse

import requests

LIVELIB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

_BLOCK_RE = re.compile(
    r'<a href="(/book/\d+[^"]*)" title="([^"]+)"', re.S
)


def _split_title(title):
    """«Автор - Название» → (автор, название); без автора — пустая строка."""
    title = html.unescape(title)  # атрибут title: «&lt;не указано&gt;», «&quot;»
    if " - " in title:
        author, _, name = title.partition(" - ")
        return author.strip(), name.strip()
    return "", title.strip()


def blockage_kind(resp):
    """Страница блокировки вместо результатов поиска: "ratelimit", "ddos-guard" или None.

    LiveLib отдаёт rate-limit captcha со статусом 200 — редиректом на
    /service/ratelimitcaptcha (инцидент 24.12.2026: ISBN 978-5-17-193768-3
    есть на LiveLib, а контур видел «200, книг ноль», считал это честным
    «не найдено» и предлагал создать дубликат без эскалации в браузер).
    Вызывать только при пустых результатах: на нормальных страницах в
    служебных скриптах встречается строка «ddos-guard».
    """
    url = (getattr(resp, "url", "") or "").lower()
    low = (resp.text or "").lower()
    if "ratelimitcaptcha" in url or "ratelimitcaptcha" in low:
        return "ratelimit"
    if "ddos-guard" in low[:3000] or "ddg-captcha" in low:
        return "ddos-guard"
    return None


def find_books_verbose(query, session=None, max_results=10):
    """Издания по запросу с различением «пусто» и «поиск недоступен».

    Возвращает {"hits": [{url, author, title}], "error": None | str}.
    error — "network" при сетевом сбое, "http_<код>" при не-200 ответе,
    "ratelimit"/"ddos-guard" при странице блокировки со статусом 200
    (ddos-guard/ratelimit LiveLib отвечает 404 — инцидент 23.12.2026:
    голая сессия молча возвращала [], и контур импорта предлагал создать
    книгу, которая на самом деле существует).
    """
    sess = session or requests.Session()
    headers = getattr(sess, "headers", None)
    if headers is not None:
        # BrowserSearchSession headers не имеет — UA там задаёт сам браузер
        headers.setdefault("User-Agent", LIVELIB_UA)
    # именно /find/books/ — общая лента /find/ урезана и не содержит
    # части книг (24.12.2026: свежесозданная «Вясёлка» была только на вкладке);
    # ISBN-запросы на вкладке «Книги» работают так же, в обеих формах
    url = "https://www.livelib.ru/find/books/" + urllib.parse.quote(query)
    try:
        resp = sess.get(url, timeout=15)
    except requests.RequestException:
        return {"hits": [], "error": "network"}
    if resp.status_code != 200:
        return {"hits": [], "error": "http_%d" % resp.status_code}
    out = []
    seen = set()
    for href, title in _BLOCK_RE.findall(resp.text):
        if href in seen:
            continue
        seen.add(href)
        author, name = _split_title(title)
        out.append({
            "url": "https://www.livelib.ru" + href,
            "author": author,
            "title": name,
        })
        if len(out) >= max_results:
            break
    if not out:
        kind = blockage_kind(resp)
        if kind:
            return {"hits": [], "error": kind}
    return {"hits": out, "error": None}


def find_books(query, session=None, max_results=10):
    """Издания по запросу: [{url, author, title}]. Пусто при любой сетевой ошибке."""
    return find_books_verbose(query, session=session, max_results=max_results)["hits"]
