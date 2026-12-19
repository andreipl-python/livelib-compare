"""
Parsers: edition parsing, author page parsing, content parsing from book pages.
"""

import json
import re
import time
from collections import defaultdict

from bs4 import BeautifulSoup

from browser import fetch_page
from livelib_compare.infrastructure.browser_adapter import ManagedBrowserSession
from config import (
    BASE_URL,
    GARBAGE_WORDS,
    MAX_PARALLEL_TABS,
    RE_AUTHOR_HREF,
    RE_BOOK_LINK,
    RE_COVER_URL,
    RE_GARBAGE_LOOK,
    RE_ISBN,
    RE_PUBLISHER,
    RE_VOLUME_TAG,
    RE_SET_TAG,
    RE_COLLECTION_TAG,
    RE_WORK_LINK,
    RE_YEAR,
)

# Pure extraction functions перенесены в infrastructure layer (LLC-045);
# имена ре-экспортируются для совместимости consumers и test seams.
from livelib_compare.infrastructure.parsing_extraction import (
    _canonical_editions_base_url,
    _error_edition,
    _extract_dehydrated_queries,
    _extract_json_array_at,
    _extract_modern_art_edition_state,
    _extract_modern_editions_page,
    _iter_next_flight_payloads,
    _modern_content_items,
    _modern_edition_links_from_payload,
    _normalize_book_href,
    _parse_edition_html,
    _query_payload,
    classify_editions,
    extract_series_from_book_html,
    get_author_page_count,
    merge_parsed_books,
    parse_author_page_books,
)


# ── Извлечение dehydrated state современного LiveLib ──




















def _collect_modern_edition_links(sess, first_html, first_url, cancel_event=None):
    """Собирает современные ссылки изданий из embedded state, проходя страницы ``/~N``."""
    parsed = _extract_modern_editions_page(first_html)
    if parsed is None:
        return None

    payload, page_number = parsed
    links = []
    seen = set()
    visited_pages = {page_number}

    def add_current(current_payload):
        added = 0
        for link in _modern_edition_links_from_payload(current_payload):
            if link not in seen:
                seen.add(link)
                links.append(link)
                added += 1
        return added

    add_current(payload)

    # ``next_page`` во embedded state является внутренним API path. Публичная
    # навигация использует /editions/~2, /editions/~3, поэтому значение API
    # применяется только как boolean-признак наличия следующей страницы.
    while (payload.get("pagination") or {}).get("next_page"):
        next_page = page_number + 1
        if next_page in visited_pages or next_page > 100:
            break
        next_url = f"{_canonical_editions_base_url(first_url)}/~{next_page}"
        try:
            next_html = sess.fetch(next_url, cancel_event=cancel_event)
        except Exception:
            break
        parsed_next = _extract_modern_editions_page(next_html)
        if parsed_next is None:
            break
        payload, actual_page = parsed_next
        if actual_page in visited_pages:
            break
        visited_pages.add(actual_page)
        page_number = actual_page
        if add_current(payload) == 0:
            break

    return links




# ── Edition parsing ──


def get_edition_links(sess, url, log_queue, cancel_event=None):
    log_queue.put(f"[*] Открываю страницу изданий: {url}")
    html = sess.fetch(url, cancel_event=cancel_event)
    soup = BeautifulSoup(html, "html.parser")

    page_title = ""
    h1 = soup.find("h1")
    if h1:
        page_title = h1.get_text(strip=True)

    # Современный LiveLib предоставляет полный список изданий через dehydrated
    # React Query state. Публичную страницу издания сначала нужно разрешить в
    # art id и затем перейти на /book/<art_id>/editions.
    modern_links = _collect_modern_edition_links(
        sess, html, url, cancel_event=cancel_event
    )
    if modern_links is None:
        art_state = _extract_modern_art_edition_state(html)
        detail = art_state.get("detail") or {}
        art_id = detail.get("art_id")
        if art_id:
            editions_url = f"{BASE_URL}/book/{art_id}/editions"
            log_queue.put(f"[*] Открываю современный список изданий: {editions_url}")
            editions_html = sess.fetch(editions_url, cancel_event=cancel_event)
            modern_links = _collect_modern_edition_links(
                sess, editions_html, editions_url, cancel_event=cancel_event
            )

    if modern_links is not None:
        links = set(modern_links)
        log_queue.put(f"[+] Найдено {len(links)} изданий")
        return sorted(links), page_title

    links = set()
    for a in soup.find_all("a", class_="book-item__title", href=True):
        normalized = _normalize_book_href(a["href"])
        if normalized:
            links.add(normalized)

    if not links:
        for a in soup.find_all("a", href=True):
            normalized = _normalize_book_href(a["href"])
            if normalized:
                links.add(normalized)

    log_queue.put(f"[+] Найдено {len(links)} изданий")
    return sorted(links), page_title


def get_edition_contents(sess, edition_url, log_queue, cancel_event=None):
    log_queue.put(f"  Загружаю: {edition_url.split('/')[-1]}")
    MAX_RETRIES = 3
    html = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            html = sess.fetch(edition_url, cancel_event=cancel_event)
            pw_page = sess.page
            try:
                closed = pw_page.locator(
                    "li.bc-info__item_with_sections details:not([open])"
                )
                if closed.count() > 0:
                    closed.first.locator("summary").click(timeout=2000)
                    pw_page.locator(
                        "li.bc-info__item_with_sections .bc-info__content"
                    ).wait_for(state="attached", timeout=5000)
                    pw_page.wait_for_timeout(300)
                    html = pw_page.content()
            except Exception:
                pass
            break
        except Exception as e:
            log_queue.put(f"  [!] Попытка {attempt}/{MAX_RETRIES} — ошибка: {e}")
            if attempt < MAX_RETRIES:
                time.sleep(2 * attempt)
            else:
                log_queue.put(f"  [!] Пропускаю после {MAX_RETRIES} попыток")
                return {
                    "url": edition_url,
                    "title": "Ошибка загрузки",
                    "year": "",
                    "isbn": "",
                    "publisher": "",
                    "series": "",
                    "label": "Ошибка",
                    "contents": [],
                    "cover": "",
                }

    parsed = _parse_edition_html(html, edition_url)
    log_queue.put(
        f"    [{parsed['label']}]: {len(parsed['contents'])} произведений"
    )
    return parsed




# ── Author page parsing ──








def switch_to_standard_list(page, log_queue):
    """Click 'Стандартный список' toggle to load year/publisher metadata via AJAX.

    Checks if already in standard mode to avoid double page loads.
    """
    try:
        # Already in standard list mode? Check for standard-list table cells
        if (
            page.locator("td.book-item-edition__col1").count() > 0
            or page.locator("table.book-item-edition").count() > 0
        ):
            return True

        toggle = page.locator("a.lists__toggle--large")
        if toggle.count() > 0:
            # Icon-only link: its clickable area comes from CSS background,
            # which is blocked by resource-blocking (setup_page). That makes
            # is_visible() return False, so use force=True to click anyway.
            try:
                toggle.first.click(force=True, timeout=5000)
            except Exception:
                # Fallback: trigger the onclick handler directly
                page.evaluate(
                    "() => { const a = document.querySelector("
                    "'a.lists__toggle--large'); if (a) a.click(); }"
                )
            try:
                page.locator("td.book-item-edition__col1").first.wait_for(
                    state="attached", timeout=8000
                )
            except Exception:
                page.wait_for_timeout(2000)
            return (
                page.locator("td.book-item-edition__col1").count() > 0
                or page.locator("table.book-item-edition").count() > 0
            )
    except Exception:
        pass
    return False


# ── Content parsing from book page ──


def parse_source_content(sess, url, log_queue, cancel_event):
    """Parse active content items from a book page for copying."""
    html = sess.fetch(url, cancel_event=cancel_event)

    modern_items = _modern_content_items(html)
    if modern_items:
        return modern_items

    pw_page = sess.page

    # Expand content accordion if collapsed
    try:
        closed = pw_page.locator("li.bc-info__item_with_sections details:not([open])")
        if closed.count() > 0:
            closed.first.locator("summary").click(timeout=2000)
            pw_page.wait_for_timeout(2000)
            html = pw_page.content()
    except Exception:
        pass

    try:
        toggle = pw_page.locator("li.bc-info__item_with_sections .bc-info__header")
        if toggle.count() > 0:
            content_div = pw_page.locator(
                "li.bc-info__item_with_sections .bc-info__content"
            )
            if content_div.count() == 0 or not content_div.first.is_visible(
                timeout=1000
            ):
                toggle.first.click(timeout=2000)
                pw_page.wait_for_timeout(3000)
                html = pw_page.content()
    except Exception:
        pass

    try:
        pw_page.locator("li.bc-info__item_with_sections .bc-info__content").wait_for(
            state="attached", timeout=5000
        )
        pw_page.wait_for_timeout(1000)
        html = pw_page.content()
    except Exception:
        pass

    # Walk the DOM with a state machine to collect ALL content items
    items = []
    try:
        items_raw = pw_page.evaluate(
            """
            () => {
                const sections = document.querySelectorAll(
                    'li.bc-info__item_with_sections .bc-info__content'
                );
                if (!sections.length) return [];
                const section = sections[0];
                const items = [];
                const seen = new Set();
                const sepRe = /^-{4,}.+-{4,}$/;
                const transRe = /^(?:Перевод|пер\\.|п\\.)\\s*:\\s*(.+)/i;
                const authorTextRe = /^(?:Автор(?:ы)?\\s*:\\s*)(.+)/i;
                const genreRe = /^(?:,\\s*)?(?:рассказ|повесть|роман|пьеса|стихотворени|поэма|очерк|эссе|статья|сказка|новелла|микрорассказ|цикл|отрывок|пьеса)/i;
                const garbageRe = /^(?:произведение|смотреть|развернуть|свернуть|содержание|isbn|страниц)/i;
                const pagesRe = /(?:^|,\\s*)стр\\.\\s*(\\d+(?:\\s*[-–—]\\s*\\d+)?)/i;
                const metaFragRe = /^(?:,\\s*)?(?:стр\\.|рассказ|повесть|роман|пьеса|стихотворени|поэма|очерк|эссе|статья|сказка|новелла|микрорассказ|цикл|отрывок)/i;

                let state = 'idle';
                let cur = null;
                let brCount = 0;

                function flush() {
                    if (cur && cur.title) {
                        const key = cur.title.toLowerCase();
                        if (!seen.has(key) && !garbageRe.test(key)) {
                            seen.add(key);
                            let ft = cur.title;
                            if (cur.meta && cur.meta.length) {
                                ft += '\\n' + cur.meta.join('  ');
                            }
                            cur.full_text = ft;
                            items.push(cur);
                        }
                    }
                    cur = null;
                    state = 'idle';
                }

                function handleText(text) {
                    if (!text) return;
                    if (sepRe.test(text)) {
                        flush();
                        const clean = text.replace(/^-+/, '').replace(/-+$/, '').trim();
                        if (clean) {
                            items.push({
                                title: clean,
                                is_work: false,
                                is_separator: true,
                                author: '',
                                translator: '',
                                pages: ''
                            });
                            seen.add(clean.toLowerCase());
                        }
                        return;
                    }
                    if (state === 'in_work' && cur) {
                        cur.meta.push(text);
                        const tm = text.match(transRe);
                        if (tm) { cur.translator = tm[1].trim(); return; }
                        // 'Автор: X' строка внутри пункта произведения — типично для
                        // многовторых сборников, где автор каждого произведения свой
                        const amw = text.match(authorTextRe);
                        if (amw) {
                            let authorAndRest = amw[1].trim();
                            const pmw = authorAndRest.match(pagesRe);
                            if (pmw) {
                                cur.pages = pmw[1].replace(/\\s+/g,'').replace(/[–—]/g,'-');
                                authorAndRest = authorAndRest.replace(pagesRe, '').replace(/,\\s*$/,'').trim();
                            }
                            cur.author = authorAndRest;
                            return;
                        }
                        const pm = text.match(pagesRe);
                        if (pm) { cur.pages = pm[1].replace(/\\s+/g,'').replace(/[–—]/g,'-'); }
                        if (text.startsWith(',') || genreRe.test(text)) return;
                        if (text.length < 30 && /^[,.0-9 ]/.test(text)) return;
                        return;
                    }
                    if (state === 'idle' && text.length > 1) {
                        // Merge 'Автор: ...' text with previous non-separator item
                        if (items.length > 0 && !items[items.length-1].is_separator && authorTextRe.test(text)) {
                            const prev = items[items.length-1];
                            const am = text.match(authorTextRe);
                            if (am) {
                                let authorAndRest = am[1].trim();
                                const pm = authorAndRest.match(pagesRe);
                                if (pm) {
                                    prev.pages = pm[1].replace(/\\s+/g,'').replace(/[–—]/g,'-');
                                    authorAndRest = authorAndRest.replace(pagesRe, '').replace(/,\\s*$/,'').trim();
                                }
                                prev.author = authorAndRest;
                            }
                            return;
                        }
                        // Merge metadata fragments (pages, genre) with previous item
                        if (items.length > 0 && !items[items.length-1].is_separator && metaFragRe.test(text)) {
                            const prev = items[items.length-1];
                            const sep = text.startsWith(',') ? ' ' : ', ';
                            prev.full_text = (prev.full_text || prev.title) + sep + text;
                            const pm = text.match(pagesRe);
                            if (pm) { prev.pages = pm[1].replace(/\\s+/g,'').replace(/[–—]/g,'-'); }
                            return;
                        }
                        if (!garbageRe.test(text) && !/^[0-9]+$/.test(text)) {
                            flush();
                            const pm = text.match(pagesRe);
                            items.push({
                                title: text,
                                is_work: false,
                                is_separator: false,
                                author: '',
                                translator: '',
                                pages: pm ? pm[1].replace(/\\s+/g,'').replace(/[–—]/g,'-') : ''
                            });
                            seen.add(text.toLowerCase());
                        }
                    }
                }

                function walk(node) {
                    for (const child of node.childNodes) {
                        if (child.nodeType === Node.ELEMENT_NODE) {
                            const tag = child.tagName;
                            if (tag === 'BR') {
                                brCount++;
                                if (brCount >= 2 && state === 'in_work') flush();
                                continue;
                            }
                            brCount = 0;
                            if (tag === 'P' || tag === 'DIV' || tag === 'HR' ||
                                tag === 'TABLE' || tag === 'UL' || tag === 'OL') {
                                flush();
                                if (tag !== 'HR') walk(child);
                                flush();
                                continue;
                            }
                            if (tag === 'A') {
                                const href = child.getAttribute('href') || '';
                                if (/^\\/work\\//.test(href)) {
                                    flush();
                                    brCount = 0;
                                    const title = child.textContent.trim();
                                    const wm = href.match(/\\/work\\/(\\d+)/);
                                    const wid = wm ? wm[1] : '';
                                    if (title && title.length > 1) {
                                        cur = {
                                            title: title,
                                            is_work: true,
                                            is_separator: false,
                                            author: '',
                                            translator: '',
                                            work_id: wid,
                                            pages: '',
                                            meta: []
                                        };
                                        state = 'in_work';
                                    }
                                } else if (/^\\/author\\//.test(href)) {
                                    const authorName = child.textContent.trim();
                                    if (state === 'in_work' && cur) {
                                        cur.author = authorName;
                                        cur.meta.push(authorName);
                                    } else if (state === 'idle' && items.length > 0 && !items[items.length-1].is_separator) {
                                        items[items.length-1].author = authorName;
                                    }
                                }
                            } else {
                                // Рекурсия и при авторских ссылках: в многовторых
                                // сборниках 'Автор: <a href="/author/...">' завёрнут
                                // в span — иначе автор произведения терялся
                                const hasWork = child.querySelector('a[href^="/work/"], a[href^="/author/"]');
                                if (hasWork) {
                                    walk(child);
                                } else {
                                    const text = child.textContent.trim();
                                    if (text) handleText(text);
                                }
                            }
                        } else if (child.nodeType === Node.TEXT_NODE) {
                            const text = child.textContent.trim();
                            if (text) {
                                brCount = 0;
                                handleText(text);
                            }
                        }
                    }
                }

                walk(section);
                flush();
                return items;
            }
        """
        )
    except Exception:
        items_raw = []

    for raw in items_raw:
        title = raw.get("title", "").strip()
        if not title or len(title) < 2:
            continue
        normalized = title.lower()
        if any(normalized.startswith(g) for g in GARBAGE_WORDS):
            continue
        if RE_GARBAGE_LOOK.match(normalized):
            continue
        items.append(
            {
                "search_title": title,
                "title": title,
                "is_separator": raw.get("is_separator", False),
                "is_work": raw.get("is_work", False),
                "author": raw.get("author", ""),
                "translator": raw.get("translator", ""),
                "work_id": raw.get("work_id", ""),
                "full_text": raw.get("full_text", title),
                "pages": raw.get("pages", ""),
            }
        )

    # Fallback: BeautifulSoup if Playwright JS found nothing
    if not items:
        soup = BeautifulSoup(html, "html.parser")
        for info_item in soup.find_all("li", class_="bc-info__item_with_sections"):
            info_content = info_item.find("div", class_="bc-info__content")
            if not info_content:
                continue
            for wl in info_content.find_all("a", href=RE_WORK_LINK):
                title = wl.get_text(strip=True)
                if not title or len(title) < 2:
                    continue
                normalized = title.strip().lower()
                if any(normalized.startswith(g) for g in GARBAGE_WORDS):
                    continue
                if RE_GARBAGE_LOOK.match(normalized):
                    continue
                href = wl.get("href", "")
                wid_m = re.search(r"/work/(\d+)", href)
                wid = wid_m.group(1) if wid_m else ""
                # Extract author: ссылка /author/ может быть завёрнута в span
                # внутри того же пункта (многовторые сборники) — ищем по всему
                # родительскому контейнеру, а не только среди прямых siblings
                author = ""
                translator = ""
                parent = wl.parent
                # если родитель — весь контейнер содержания (нет <p>-обёрток),
                # поиск по нему приписал бы чужого автора — пропускаем
                if parent and "bc-info__content" in (parent.get("class") or []):
                    parent = None
                if parent:
                    al = parent.find("a", href=RE_AUTHOR_HREF)
                    if al:
                        author = al.get_text(strip=True)
                    else:
                        am = re.search(
                            r"Автор(?:ы)?\s*:\s*([^,;<]+)", parent.get_text()
                        )
                        if am:
                            author = am.group(1).strip()
                for sib in wl.next_siblings:
                    if hasattr(sib, "name") and sib.name == "a":
                        sib_href = sib.get("href", "")
                        if RE_AUTHOR_HREF.match(sib_href) and not author:
                            author = sib.get_text(strip=True)
                        break
                    sib_text = sib.get_text() if hasattr(sib, "get_text") else str(sib)
                    tr_m = re.search(
                        r"(?:перевод|пер\.)\s+((?:[А-ЯЁ]\.\s*){0,2}[А-ЯЁ][а-яё]+)",
                        sib_text,
                        re.IGNORECASE,
                    )
                    if tr_m:
                        translator = tr_m.group(1).strip()
                items.append(
                    {
                        "search_title": title,
                        "title": title,
                        "is_separator": False,
                        "is_work": True,
                        "author": author,
                        "translator": translator,
                        "work_id": wid,
                        "full_text": title,
                    }
                )
            if items:
                break

    return items


# ══════════════════════════════════════════════════════════════════════════════
# Parallel tab helpers
# ══════════════════════════════════════════════════════════════════════════════






from browser import _is_redirect_page, _is_blocked_html


def _collect_tab_html(tab, url, log_queue):
    """Wait for a tab to finish loading, expand accordion, return HTML."""
    try:
        tab.wait_for_load_state("domcontentloaded", timeout=30000)
        tab.wait_for_timeout(500)
        html = ""
        for _ct in range(5):
            try:
                html = tab.content()
                break
            except Exception:
                try:
                    tab.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
                tab.wait_for_timeout(1500)

        # LiveLib JS redirect page ("Пожалуйста, подождите...")
        if _is_redirect_page(html):
            for _ in range(10):
                try:
                    tab.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass
                tab.wait_for_timeout(1500)
                try:
                    html = tab.content()
                except Exception:
                    continue
                if not _is_redirect_page(html):
                    break

        # DDoS-Guard check (shared cookies should prevent this, but just in case)
        if _is_blocked_html(html):
            log_queue.put("[*] DDoS-Guard на вкладке, жду...")
            for _ in range(3):
                try:
                    tab.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                tab.wait_for_timeout(3000)
                try:
                    html = tab.content()
                except Exception:
                    continue
                if not _is_blocked_html(html):
                    break
                tab.reload(wait_until="domcontentloaded", timeout=30000)
                tab.wait_for_timeout(1500)

        # Expand content accordion if present
        try:
            closed = tab.locator("li.bc-info__item_with_sections details:not([open])")
            if closed.count() > 0:
                closed.first.locator("summary").click(timeout=2000)
                tab.locator(
                    "li.bc-info__item_with_sections .bc-info__content"
                ).wait_for(state="attached", timeout=5000)
                tab.wait_for_timeout(300)
                html = tab.content()
        except Exception:
            pass

        return html
    except Exception:
        return None


def _parallel_fetch_editions(sess, urls, log_queue, cancel_event):
    """Fetch edition contents in parallel using batched tab navigation.

    Single-thread approach: fire goto(commit) on N tabs (browser loads them
    in parallel), then collect results one by one. No threads — no greenlet
    errors.  Returns list of edition dicts in the same order as urls.
    """
    total = len(urls)
    if total <= 1:
        editions = []
        for i, url in enumerate(urls, 1):
            if cancel_event and cancel_event.is_set():
                return editions
            log_queue.put(f"[{i}/{total}]")
            ed = get_edition_contents(sess, url, log_queue, cancel_event=cancel_event)
            editions.append(ed)
        return editions

    n_tabs = min(total, MAX_PARALLEL_TABS)
    log_queue.put(f"[*] Параллельный режим: {n_tabs} вкладок")

    tabs = []
    for _ in range(n_tabs):
        try:
            tabs.append(sess.create_tab())
        except Exception as e:
            log_queue.put(f"[!] Не удалось создать вкладку: {e}")
            break

    if not tabs:
        log_queue.put("[!] Откат к последовательному режиму")
        editions = []
        for i, url in enumerate(urls, 1):
            if cancel_event and cancel_event.is_set():
                return editions
            log_queue.put(f"[{i}/{total}]")
            ed = get_edition_contents(sess, url, log_queue, cancel_event=cancel_event)
            editions.append(ed)
        return editions

    results = []
    completed = 0

    try:
        # Process URLs in batches of len(tabs)
        for batch_start in range(0, total, len(tabs)):
            if cancel_event and cancel_event.is_set():
                break

            batch_urls = urls[batch_start : batch_start + len(tabs)]
            batch_tabs = tabs[: len(batch_urls)]

            # Phase 1: Fire navigations on all tabs (fast — only waits for
            # server response headers, browser continues loading in parallel)
            nav_ok = []
            for ti, (tab, url) in enumerate(zip(batch_tabs, batch_urls)):
                if cancel_event and cancel_event.is_set():
                    break
                if ti > 0:
                    tab.wait_for_timeout(300)
                try:
                    tab.goto(url, timeout=60000, wait_until="commit")
                    nav_ok.append((tab, url, True))
                except Exception as e:
                    log_queue.put(f"  [!] Навигация: {url.split('/')[-1]} — {e}")
                    nav_ok.append((tab, url, False))

            # Phase 2: Collect content from each tab (pages already loading
            # in the browser while we were firing the rest of the batch)
            for tab, url, ok in nav_ok:
                if cancel_event and cancel_event.is_set():
                    break
                if not ok:
                    ed = _error_edition(url)
                else:
                    html = _collect_tab_html(tab, url, log_queue)
                    if html:
                        ed = _parse_edition_html(html, url)
                    else:
                        ed = _error_edition(url)
                results.append(ed)
                completed += 1
                log_queue.put(
                    f"[{completed}/{total}] [{ed['label']}]: "
                    f"{len(ed['contents'])} произведений"
                )
    finally:
        for tab in tabs:
            try:
                tab.close()
            except Exception:
                pass

    return results


# ══════════════════════════════════════════════════════════════════════════════
# Background task orchestration functions
# ══════════════════════════════════════════════════════════════════════════════


def run_parser(url, log_queue, result_holder, cancel_event):
    """Parse editions in a background thread."""
    sess = ManagedBrowserSession(log_queue)
    try:
        sess.start(visible=True)
        edition_links, page_title = get_edition_links(
            sess, url, log_queue, cancel_event=cancel_event
        )

        if cancel_event.is_set():
            log_queue.put("[!] Отменено пользователем.")
            log_queue.put("__DONE__")
            return

        if not edition_links:
            log_queue.put("[!] Не найдено изданий по этому URL.")
            log_queue.put("__DONE__")
            return

        total = len(edition_links)
        log_queue.put(f"\n[*] Парсинг {total} изданий...\n")

        editions = _parallel_fetch_editions(
            sess, edition_links, log_queue, cancel_event
        )

        if cancel_event.is_set():
            log_queue.put("\n[!] Отменено пользователем.")
            log_queue.put("__DONE__")
            return

        log_queue.put("\n[+] Анализ содержаний...")
        editions, groups = classify_editions(editions)

        result_holder["editions"] = editions
        result_holder["page_title"] = page_title or ""

        log_queue.put("[+] Готово!")
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        log_queue.put("__DONE__")
    finally:
        sess.close()


def run_books_parser(urls, log_queue, result_holder, cancel_event):
    """Parse individual books and compare."""
    sess = ManagedBrowserSession(log_queue)
    try:
        sess.start(visible=True)

        total = len(urls)
        log_queue.put(f"\n[*] Парсинг {total} книг...\n")

        editions = _parallel_fetch_editions(sess, urls, log_queue, cancel_event)

        if cancel_event.is_set():
            log_queue.put("\n[!] Отменено пользователем.")
            log_queue.put("__DONE__")
            return

        log_queue.put("\n[+] Анализ содержаний...")
        editions, groups = classify_editions(editions)

        result_holder["editions"] = editions
        titles = [ed.get("title", "") for ed in editions if ed.get("title")]
        if len(titles) <= 3:
            result_holder["page_title"] = ", ".join(titles)
        else:
            result_holder["page_title"] = (
                ", ".join(titles[:2]) + f" и ещё {len(titles) - 2}"
            )

        log_queue.put("[+] Готово!")
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        log_queue.put("__DONE__")
    finally:
        sess.close()


def enrich_author_books_series(sess, all_books, log_queue, cancel_event):
    """Догружает серии книг со страниц самих книг параллельными вкладками.

    В списке автора LiveLib серию больше не отдаёт ни в одном из видов —
    она вшита только в initial HTML страницы книги (dehydrated detailed).
    Ошибки отдельных книг не прерывают процесс: серия просто остаётся пустой.
    """
    missing = [b for b in all_books if not b.get("series") and b.get("url")]
    if not missing:
        return
    log_queue.put(f"[*] Догружаю серии для {len(missing)} книг...")
    n_tabs = min(len(missing), MAX_PARALLEL_TABS)
    tabs = []
    for _ in range(n_tabs):
        try:
            tabs.append(sess.create_tab())
        except Exception as e:
            log_queue.put(f"[!] Не удалось создать вкладку: {e}")
            break
    if not tabs:
        log_queue.put("[!] Серии не догружены: нет рабочих вкладок")
        return

    processed = 0
    found = 0
    try:
        for batch_start in range(0, len(missing), len(tabs)):
            if cancel_event.is_set():
                break
            batch = missing[batch_start : batch_start + len(tabs)]
            batch_tabs = tabs[: len(batch)]

            # Phase 1: fire navigations
            nav_ok = []
            for ti, (tab, book) in enumerate(zip(batch_tabs, batch)):
                if cancel_event.is_set():
                    break
                if ti > 0:
                    tab.wait_for_timeout(300)
                try:
                    tab.goto(book["url"], timeout=60000, wait_until="commit")
                    nav_ok.append((tab, book, True))
                except Exception:
                    nav_ok.append((tab, book, False))

            # Phase 2: collect results — dehydrated state вшит в initial HTML,
            # поэтому достаточно domcontentloaded, исполнения JS не требуется
            for tab, book, ok in nav_ok:
                if cancel_event.is_set():
                    break
                if ok:
                    try:
                        tab.wait_for_load_state("domcontentloaded", timeout=20000)
                        series = extract_series_from_book_html(tab.content())
                        if series:
                            book["series"] = series
                            found += 1
                    except Exception:
                        pass
                processed += 1
            log_queue.put(
                f"    Серии: {processed}/{len(missing)} книг, найдено серий: {found}"
            )
    finally:
        for tab in tabs:
            sess.close_tab(tab)

    if cancel_event.is_set():
        log_queue.put("[!] Догрузка серий прервана — часть серий может отсутствовать")
    else:
        log_queue.put(f"[+] Серии догружены: найдено у {found} книг")


def run_author_parser(url, with_series, log_queue, result_holder, cancel_event):
    """Parse all books from an author listing page (with pagination).

    `with_series=False` пропускает догрузку серий со страниц книг —
    сбор идёт в разы быстрее, но поле series остаётся пустым.
    """
    sess = ManagedBrowserSession(log_queue)
    try:
        log_queue.put(f"[*] Открываю страницу автора...")
        sess.start(visible=True)
        html = sess.fetch(url, cancel_event=cancel_event)
        raw = sess.get_raw_html(url)
        soup = BeautifulSoup(raw or html, "html.parser")

        author_name = ""
        h1 = soup.find("h1")
        if h1:
            author_name = h1.get_text(strip=True)

        total_pages = get_author_page_count(soup)
        log_queue.put(f"[+] Найдено страниц: {total_pages}")

        page = sess.page
        switched = switch_to_standard_list(page, log_queue)
        if switched:
            log_queue.put("[+] Переключено на стандартный список")
            html = page.content()
        else:
            log_queue.put(
                "[!] Не удалось переключить вид, метаданные могут отсутствовать"
            )

        all_books = parse_author_page_books(BeautifulSoup(html, "html.parser"))
        if raw:
            raw_books = parse_author_page_books(BeautifulSoup(raw, "html.parser"))
            if raw_books:
                raw_map = {b["url"]: b for b in raw_books}
                for b in all_books:
                    if not b["year"] or not b["publisher"]:
                        fb = raw_map.get(b["url"], {})
                        b["year"] = b["year"] or fb.get("year", "")
                        b["publisher"] = b["publisher"] or fb.get("publisher", "")
                        b["series"] = b.get("series", "") or fb.get("series", "")

        log_queue.put(f"[1/{total_pages}] Страница 1 — {len(all_books)} книг")
        with_year = sum(1 for b in all_books if b.get("year"))
        with_pub = sum(1 for b in all_books if b.get("publisher"))
        log_queue.put(
            f"    С годом: {with_year}/{len(all_books)}, с издательством: {with_pub}/{len(all_books)}"
        )

        base_url = url.rstrip("/").split("~")[0].rstrip("/")
        remaining_pages = list(range(2, total_pages + 1))

        if remaining_pages:
            n_tabs = min(len(remaining_pages), MAX_PARALLEL_TABS)
            log_queue.put(
                f"[*] Параллельный режим: {n_tabs} вкладок для"
                f" {len(remaining_pages)} страниц"
            )

            tabs = []
            for _ in range(n_tabs):
                try:
                    tabs.append(sess.create_tab())
                except Exception as e:
                    log_queue.put(f"[!] Не удалось создать вкладку: {e}")
                    break

            if tabs:
                pg_completed = 0
                try:
                    for batch_start in range(0, len(remaining_pages), len(tabs)):
                        if cancel_event.is_set():
                            break
                        batch = remaining_pages[batch_start : batch_start + len(tabs)]
                        batch_tabs = tabs[: len(batch)]

                        # Phase 1: fire navigations
                        nav_ok = []
                        for ti, (tab, pg_no) in enumerate(zip(batch_tabs, batch)):
                            if cancel_event.is_set():
                                break
                            if ti > 0:
                                tab.wait_for_timeout(300)
                            pg_url = f"{base_url}/~{pg_no}"
                            try:
                                tab.goto(pg_url, timeout=60000, wait_until="commit")
                                nav_ok.append((tab, pg_no, True))
                            except Exception:
                                nav_ok.append((tab, pg_no, False))

                        # Phase 2: collect results
                        for tab, pg_no, ok in nav_ok:
                            if cancel_event.is_set():
                                break
                            pg_books = []
                            if ok:
                                try:
                                    tab.wait_for_load_state(
                                        "domcontentloaded", timeout=30000
                                    )
                                    tab.wait_for_timeout(500)
                                    switch_to_standard_list(tab, log_queue)
                                    pg_html = tab.content()
                                    pg_books = parse_author_page_books(
                                        BeautifulSoup(pg_html, "html.parser")
                                    )
                                except Exception:
                                    pg_books = []
                            all_books.extend(pg_books)
                            pg_completed += 1
                            log_queue.put(
                                f"[{1 + pg_completed}/{total_pages}] "
                                f"Страница {pg_no} — {len(pg_books)} книг"
                            )
                finally:
                    for tab in tabs:
                        try:
                            tab.close()
                        except Exception:
                            pass
            else:
                # Откат к последовательному режиму
                for page_no in remaining_pages:
                    if cancel_event.is_set():
                        log_queue.put("\n[!] Отменено пользователем.")
                        log_queue.put("__DONE__")
                        return
                    page_url = f"{base_url}/~{page_no}"
                    sess.fetch(page_url, cancel_event=cancel_event)
                    switch_to_standard_list(page, log_queue)
                    pg_html = page.content()
                    page_books = parse_author_page_books(
                        BeautifulSoup(pg_html, "html.parser")
                    )
                    all_books.extend(page_books)
                    log_queue.put(
                        f"[{page_no}/{total_pages}] Страница {page_no}"
                        f" — {len(page_books)} книг"
                    )

        log_queue.put(f"\n[+] Всего найдено: {len(all_books)} книг")

        if with_series and not cancel_event.is_set():
            enrich_author_books_series(sess, all_books, log_queue, cancel_event)

        result_holder["books"] = all_books
        result_holder["author_name"] = author_name
        result_holder["source_url"] = url
        result_holder["with_series"] = bool(with_series)

        log_queue.put("[+] Готово!")
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        log_queue.put("__DONE__")
    finally:
        sess.close()
