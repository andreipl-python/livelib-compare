"""Workflows эпика упорядочивания серий.

Сбор индекса издательской серии: серверный обход страниц `/~N`,
извлечение карточек, доменный аудит самосогласованности, локальное
сохранение индекса. Read-only: никаких write-операций на LiveLib.
"""

import json
import os
import re
import time

from livelib_compare.domain.series_audit import audit_series_index, audit_summary_lines
from livelib_compare.infrastructure.parsing_extraction import (
    extract_series_cards,
    extract_series_max_page,
    extract_series_page_meta,
)

# Вежливая пауза между страницами серии: нагрузка на LiveLib минимальна,
# обход типовой серии (10-15 страниц) занимает меньше минуты.
SERIES_PAGE_DELAY = 1.0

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
    from livelib_compare.infrastructure.browser_adapter import ManagedBrowserSession
    from config import SERIES_INDEX_DIR
    from storage import save_series_index

    series_id = extract_series_id(url)
    if not series_id:
        log_queue.put("[!] Некорректный URL серии")
        log_queue.put("__DONE__")
        return

    sess = ManagedBrowserSession(log_queue)
    try:
        base_url = canonical_series_url(url)
        log_queue.put(f"[*] Открываю серию {base_url} …")
        sess.start(visible=True)
        html = sess.fetch(base_url, cancel_event=cancel_event)

        meta = extract_series_page_meta(html)
        if meta.get("title"):
            log_queue.put(f"[+] Серия: «{meta['title']}»")
        if meta.get("owner"):
            log_queue.put(f"[+] Владелец серии: {meta['owner']}")
        if meta.get("declared_count") is not None:
            log_queue.put(f"[+] Заявлено книг в серии: {meta['declared_count']}")

        max_page = extract_series_max_page(html)
        log_queue.put(f"[+] Страниц списка: {max_page}")

        cards_by_row = {}
        for c in extract_series_cards(html):
            cards_by_row[c["row_id"] or c["edition_id"]] = c
        log_queue.put(f"[1/{max_page}] Страница 1 — {len(cards_by_row)} карточек")

        for page_no in range(2, max_page + 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем.")
                log_queue.put("__DONE__")
                return
            page_url = f"{base_url}/~{page_no}"
            try:
                pg_html = sess.fetch(page_url, cancel_event=cancel_event)
            except Exception as e:
                log_queue.put(f"[!] Страница {page_no} недоступна: {str(e)[:120]}")
                continue
            pg_cards = extract_series_cards(pg_html)
            for c in pg_cards:
                cards_by_row[c["row_id"] or c["edition_id"]] = c
            log_queue.put(
                f"[{page_no}/{max_page}] Страница {page_no} — "
                f"{len(pg_cards)} карточек (всего {len(cards_by_row)})"
            )
            if page_no < max_page:
                time.sleep(SERIES_PAGE_DELAY)

        cards = sorted(
            cards_by_row.values(),
            key=lambda c: (c["number"] is None, c["number"] or 0),
        )
        log_queue.put(f"\n[+] Собрано уникальных изданий: {len(cards)}")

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
    finally:
        sess.close()
