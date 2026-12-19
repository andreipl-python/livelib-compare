"""Workflows эпика упорядочивания серий.

Сбор индекса издательской серии: серверный обход страниц `/~N`,
извлечение карточек, доменный аудит самосогласованности, локальное
сохранение индекса. Read-only: никаких write-операций на LiveLib.

Страницы серии — серверные и публичные, поэтому обход идёт прямым HTTP
без браузера (разведка SERIES_ORDERING_RECON): это быстрее и надёжнее,
т.к. JS-рендер переписывает разметку пагинации ленивой подгрузкой.
Граница обхода — первый 404: страницы за пределами диапазона отдают
чистый 404, поэтому разметка пагинации для определения длины не нужна.
"""

import os
import re
import time

import requests

from livelib_compare.domain.series_audit import audit_series_index, audit_summary_lines
from livelib_compare.infrastructure.parsing_extraction import (
    extract_series_cards,
    extract_series_page_meta,
)

# Вежливая пауза между страницами серии: нагрузка на LiveLib минимальна,
# обход типовой серии (10-15 страниц) занимает меньше минуты.
SERIES_PAGE_DELAY = 1.0

# Предохранитель от бесконечного обхода при аномальных ответах сервера.
SERIES_MAX_PAGES = 200

SERIES_HTTP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

RE_PUBSERIES_URL = re.compile(r"^https?://(?:www\.)?livelib\.ru/pubseries/(\d+)(?:[-/].*)?$")


def extract_series_id(url):
    """Числовой id серии из URL вида /pubseries/<id>[-slug]."""
    m = RE_PUBSERIES_URL.match((url or "").strip())
    return m.group(1) if m else ""


def canonical_series_url(url):
    """Канонический URL первой страницы серии без пагинации и служебных хвостов."""
    series_id = extract_series_id(url)
    if not series_id:
        return ""
    return f"https://www.livelib.ru/pubseries/{series_id}"


def run_series_index(url, log_queue, result_holder, cancel_event):
    """Собирает полный индекс серии: карточки всех страниц + аудит.

    Worker-контракт фоновой задачи: логи в log_queue, результат в
    result_holder, остановка по cancel_event. Собранный индекс сохраняется
    в SERIES_INDEX_DIR/<series_id>.json — это основа дельт при повторных сборах.
    """
    from storage import save_series_index

    series_id = extract_series_id(url)
    if not series_id:
        log_queue.put("[!] Некорректный URL серии")
        log_queue.put("__DONE__")
        return

    base_url = canonical_series_url(url)
    log_queue.put(f"[*] Открываю серию {base_url} …")

    http = requests.Session()
    http.headers.update({"User-Agent": SERIES_HTTP_UA})

    def get_page(page_url):
        """(status, html); сетевые ошибки возвращают status=0."""
        try:
            resp = http.get(page_url, timeout=30)
            return resp.status_code, resp.text
        except requests.RequestException:
            return 0, ""

    status, html = get_page(base_url)
    if status != 200:
        log_queue.put(f"[!] Серия недоступна: HTTP {status or 'ошибка сети'}")
        log_queue.put("__DONE__")
        return

    meta = extract_series_page_meta(html)
    if meta.get("title"):
        log_queue.put(f"[+] Серия: «{meta['title']}»")
    if meta.get("owner"):
        log_queue.put(f"[+] Владелец серии: {meta['owner']}")
    if meta.get("declared_count") is not None:
        log_queue.put(f"[+] Заявлено книг в серии: {meta['declared_count']}")

    cards_by_row = {}
    first_cards = extract_series_cards(html)
    for c in first_cards:
        cards_by_row[c["row_id"] or c["edition_id"]] = c
    log_queue.put(f"[1] Страница 1 — {len(first_cards)} карточек")

    page_no = 1
    cancelled = False
    while page_no < SERIES_MAX_PAGES:
        if cancel_event.is_set():
            cancelled = True
            break
        page_no += 1
        status, pg_html = get_page(f"{base_url}/~{page_no}")
        if status == 404:
            break
        if status != 200:
            log_queue.put(f"[!] Страница {page_no}: HTTP {status or 'ошибка сети'} — обход остановлен")
            break
        pg_cards = extract_series_cards(pg_html)
        if not pg_cards:
            log_queue.put(f"[!] Страница {page_no} пуста — обход остановлен")
            break
        before = len(cards_by_row)
        for c in pg_cards:
            cards_by_row[c["row_id"] or c["edition_id"]] = c
        log_queue.put(
            f"[{page_no}] Страница {page_no} — {len(pg_cards)} карточек "
            f"(всего {len(cards_by_row)})"
        )
        if len(cards_by_row) == before:
            # Страница повторила уже собранные карточки — страховка от зацикливания
            log_queue.put(f"[!] Страница {page_no} повторяет собранное — обход остановлен")
            break
        time.sleep(SERIES_PAGE_DELAY)

    if cancelled:
        log_queue.put("\n[!] Отменено пользователем.")
        log_queue.put("__DONE__")
        return

    cards = sorted(
        cards_by_row.values(),
        key=lambda c: (c["number"] is None, c["number"] or 0),
    )
    log_queue.put(f"\n[+] Собрано уникальных изданий: {len(cards)} (страниц: {page_no})")

    report = audit_series_index(cards, meta.get("declared_count"))
    lines = audit_summary_lines(report)
    log_queue.put("\n[+] Аудит самосогласованности:")
    for line in lines:
        log_queue.put("    " + line)

    result_holder["series_id"] = series_id
    result_holder["series"] = meta
    result_holder["cards"] = cards
    result_holder["audit"] = report
    result_holder["audit_lines"] = lines
    result_holder["source_url"] = url

    record = {
        "series_id": series_id,
        "series": meta,
        "source_url": url,
        "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cards": cards,
        "audit": report,
    }
    try:
        fpath = save_series_index(record)
        log_queue.put(f"[+] Индекс сохранён: {os.path.basename(fpath)}")
    except Exception as e:
        log_queue.put(f"[!] Не удалось сохранить индекс: {str(e)[:120]}")

    log_queue.put("[+] Готово!")
    log_queue.put("__DONE__")
