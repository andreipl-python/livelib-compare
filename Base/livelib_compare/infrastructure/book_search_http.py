# -*- coding: utf-8 -*-
"""Поиск изданий (книг) на LiveLib через /find/books/<query> — HTTP, без браузера.

В отличие от searchwork (поиск произведений внутренним JSON-endpoint'ом),
здесь разбирается HTML вкладки «Книги»: блоки object-edition с title
«Автор - Название». Используется автоподстановкой ссылки на книгу при
импорте содержания с fantlab (расширение 22.12.2026).
"""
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
    if " - " in title:
        author, _, name = title.partition(" - ")
        return author.strip(), name.strip()
    return "", title.strip()


def find_books(query, session=None, max_results=10):
    """Издания по запросу: [{url, author, title}]. Пусто при любой сетевой ошибке."""
    sess = session or requests.Session()
    sess.headers.setdefault("User-Agent", LIVELIB_UA)
    # именно /find/books/ — общая лента /find/ урезана и не содержит
    # части книг (24.12.2026: свежесозданная «Вясёлка» была только на вкладке);
    # ISBN-запросы на вкладке «Книги» работают так же, в обеих формах
    url = "https://www.livelib.ru/find/books/" + urllib.parse.quote(query)
    try:
        resp = sess.get(url, timeout=15)
    except requests.RequestException:
        return []
    if resp.status_code != 200:
        return []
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
    return out
