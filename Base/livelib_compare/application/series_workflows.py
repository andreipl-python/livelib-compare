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
    extract_series_history,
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


def fetch_livelib_session_data():
    """(cookies, user_agent) из персистентного профиля браузера приложения.

    UA нужен HTTP-сессии поиска: ddos-guard clearance привязан к fingerprint
    браузера, и requests с чужим UA бессилен даже со свежими cookies
    (инцидент 21.12.2026). HeadlessChrome в UA нормализуется в Chrome —
    clearance для requests собирается видимым браузером, а голый
    «Headless» в строке сам по себе бот-сигнатура.
    """
    try:
        from playwright.sync_api import sync_playwright

        from browser import _cleanup_profile_locks
        from config import PW_PROFILE_DIR

        if not os.path.isdir(PW_PROFILE_DIR):
            return [], ""
        _cleanup_profile_locks()
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                PW_PROFILE_DIR, headless=True, timeout=20000
            )
            try:
                cookies = ctx.cookies("https://www.livelib.ru")
                ua = ""
                try:
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    ua = page.evaluate("navigator.userAgent") or ""
                except Exception:
                    pass
                return cookies, ua.replace("HeadlessChrome/", "Chrome/")
            finally:
                ctx.close()
    except Exception:
        return [], ""


def fetch_livelib_cookies():
    """Cookies LiveLib из персистентного профиля браузера приложения.

    Headless-запуск на секунды только ради доступа к cookie-хранилищу —
    навигации нет, поэтому VPN не мешает. Без профиля/при занятом профиле
    возвращает пустой список: история тогда просто не обогащается.
    """
    cookies, _ua = fetch_livelib_session_data()
    return cookies


def collect_history_forensics(series_id, present_ids, log_queue, cancel_event):
    """Форензика фантомов счётчика: события истории серии о книгах, которых
    нет в текущем списке.

    История серии доступна только авторизованным — cookies поднимаются из
    браузерного профиля приложения. События идут от новых к старым; для каждой
    отсутствующей книги берётся самое свежее событие — оно и объясняет её судьбу.
    """
    out = {"fetched": False, "absent_events": [], "total_events": 0, "note": ""}
    cookies = fetch_livelib_cookies()
    if not cookies:
        out["note"] = "нет сессии LiveLib (cookies не прочитаны)"
        return out
    http = requests.Session()
    http.headers.update({"User-Agent": SERIES_HTTP_UA})
    for c in cookies:
        http.cookies.set(c["name"], c["value"], domain=c["domain"].lstrip("."))

    base = f"https://www.livelib.ru/selection/{series_id}/history"
    try:
        resp = http.get(base, timeout=30)
    except requests.RequestException:
        out["note"] = "история недоступна (сеть)"
        return out
    if resp.status_code != 200:
        out["note"] = f"история недоступна: HTTP {resp.status_code}"
        return out

    events = extract_series_history(resp.text)
    if not events:
        out["note"] = "история пуста или нужна авторизация на LiveLib"
        return out

    # шаблон пагинации из ссылки вида /series/<id>/history-<slug>/~N
    template = ""
    m = re.search(r'href="(/series/[^"]*?/~)\d+"', resp.text)
    if m:
        template = "https://www.livelib.ru" + m.group(1) + "{n}"

    page_no = 1
    while template and page_no < SERIES_MAX_PAGES:
        if cancel_event.is_set():
            break
        page_no += 1
        try:
            r = http.get(template.format(n=page_no), timeout=30)
        except requests.RequestException:
            break
        if r.status_code == 404:
            break
        if r.status_code != 200:
            break
        page_events = extract_series_history(r.text)
        if not page_events:
            break
        events.extend(page_events)
        time.sleep(SERIES_PAGE_DELAY)

    out["total_events"] = len(events)

    # события о книгах вне текущего списка — самое свежее на каждую книгу
    seen = set()
    for ev in events:
        eid = ev.get("edition_id")
        if not eid or eid in present_ids or eid in seen:
            continue
        seen.add(eid)
        out["absent_events"].append(ev)
        if len(out["absent_events"]) >= 50:
            break
    out["fetched"] = True
    return out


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

    # форензика фантомов: только когда счётчик расходится — тогда история
    # объясняет, что стало с книгами, которых нет в списке
    history_report = {"fetched": False, "absent_events": [], "total_events": 0, "note": ""}
    if report.get("counter_diff"):
        log_queue.put("\n[*] Расхождение счётчика — разбираю историю изменений серии…")
        history_report = collect_history_forensics(
            series_id, set(cards_by_row.keys()) | {c.get("edition_id") for c in cards},
            log_queue, cancel_event,
        )
        if history_report["fetched"]:
            n = len(history_report["absent_events"])
            log_queue.put(
                f"[+] История: событий {history_report['total_events']}, "
                f"из них о книгах вне списка — {n}"
            )
        else:
            log_queue.put(f"[!] История не разобрана: {history_report['note']}")

    result_holder["series_id"] = series_id
    result_holder["series"] = meta
    result_holder["cards"] = cards
    result_holder["audit"] = report
    result_holder["audit_lines"] = lines
    result_holder["history"] = history_report
    result_holder["source_url"] = url

    record = {
        "series_id": series_id,
        "series": meta,
        "source_url": url,
        "collected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "cards": cards,
        "audit": report,
        "history": history_report,
    }
    try:
        fpath = save_series_index(record)
        log_queue.put(f"[+] Индекс сохранён: {os.path.basename(fpath)}")
    except Exception as e:
        log_queue.put(f"[!] Не удалось сохранить индекс: {str(e)[:120]}")

    log_queue.put("[+] Готово!")
    log_queue.put("__DONE__")
