"""
Parsers: edition parsing, author page parsing, content parsing from book pages.
"""

import re
import time
from collections import defaultdict

from bs4 import BeautifulSoup

from browser import BrowserSession, fetch_page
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


# ── Edition parsing ──


def get_edition_links(sess, url, log_queue, cancel_event=None):
    log_queue.put(f"[*] Открываю страницу изданий: {url}")
    html = sess.fetch(url, cancel_event=cancel_event)
    soup = BeautifulSoup(html, "html.parser")

    page_title = ""
    h1 = soup.find("h1")
    if h1:
        page_title = h1.get_text(strip=True)

    links = set()
    for a in soup.find_all("a", class_="book-item__title", href=True):
        href = a["href"]
        if not RE_BOOK_LINK.match(href):
            continue
        if href.startswith("/"):
            href = BASE_URL + href
        links.add(href.split("?")[0].split("#")[0])

    if not links:
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if RE_BOOK_LINK.match(href):
                links.add(BASE_URL + href.split("?")[0].split("#")[0])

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
                    "label": "Ошибка",
                    "contents": [],
                    "cover": "",
                }

    soup = BeautifulSoup(html, "html.parser")
    page_text = html

    title = "Без названия"
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(strip=True)

    year = ""
    isbn = ""
    year_match = RE_YEAR.search(page_text)
    if year_match:
        year = year_match.group(1)
    isbn_match = RE_ISBN.search(page_text)
    if isbn_match:
        isbn = isbn_match.group(1)

    publisher = ""
    pub_match = soup.find("a", class_="bc-info__link", href=RE_PUBLISHER)
    if not pub_match:
        pub_match = soup.find("a", href=RE_PUBLISHER)
    if pub_match:
        publisher = pub_match.get_text(strip=True)

    cover = ""
    cover_match = RE_COVER_URL.search(page_text)
    if cover_match:
        cover = cover_match.group(1)

    def _collect_work_titles(container):
        if not container:
            return []
        out = []
        for wl in container.find_all("a", href=RE_WORK_LINK):
            text = wl.get_text(strip=True)
            if text and len(text) > 1:
                out.append(text)
        return out

    contents = []
    for info_item in soup.find_all("li", class_="bc-info__item_with_sections"):
        info_content = info_item.find("div", class_="bc-info__content")
        if not info_content:
            continue
        work_links = info_content.find_all("a", href=RE_WORK_LINK)
        if len(work_links) >= 1:
            contents = _collect_work_titles(info_content)
            if contents:
                break

    seen = set()
    unique_contents = []
    for item in contents:
        normalized = item.strip().lower()
        if any(normalized.startswith(g) for g in GARBAGE_WORDS):
            continue
        if RE_GARBAGE_LOOK.match(normalized):
            continue
        if normalized not in seen and len(normalized) > 1:
            seen.add(normalized)
            unique_contents.append(item.strip())

    label = title
    if year:
        label += f" ({year})"

    log_queue.put(f"    [{label}]: {len(unique_contents)} произведений")

    return {
        "url": edition_url,
        "title": title,
        "year": year,
        "isbn": isbn,
        "publisher": publisher,
        "label": label,
        "contents": unique_contents,
        "cover": cover,
    }


def classify_editions(editions):
    """Classify editions: same / different / empty."""
    groups = defaultdict(list)
    for ed in editions:
        if ed["contents"]:
            key = tuple(sorted([c.lower() for c in ed["contents"]]))
            groups[key].append(ed)

    if not groups:
        for ed in editions:
            ed["status"] = "empty"
        return editions, groups

    largest_group_key = max(groups, key=lambda k: len(groups[k]))

    for key, group_editions in groups.items():
        status = "same" if key == largest_group_key else "different"
        for ed in group_editions:
            ed["status"] = status
            ed["group_key"] = key

    for ed in editions:
        if not ed["contents"]:
            ed["status"] = "empty"

    return editions, groups


# ── Author page parsing ──


def parse_author_page_books(soup):
    """Extract book metadata from a single author listing page."""
    books = []
    for li in soup.find_all("li", class_="book-item__item"):
        title_a = li.find("a", class_="book-item__title", href=True)
        if not title_a:
            continue
        href = title_a["href"]
        if not RE_BOOK_LINK.match(href):
            continue
        title = title_a.get_text(strip=True)
        title_attr = (title_a.get("title") or "").strip()
        if title_attr and len(title_attr) > len(title):
            title = title_attr
        url = BASE_URL + href.split("?")[0].split("#")[0]

        cover = ""
        img = li.find("img")
        if img:
            cover = (
                img.get("data-pagespeed-lazy-src")
                or img.get("data-src")
                or img.get("data-lazy-src")
                or img.get("src")
                or ""
            )
            if cover and (
                "pagespeed_static" in cover
                or "blank.gif" in cover
                or cover.startswith("data:")
            ):
                cover = ""

        year = ""
        publisher = ""
        for tr in li.find_all("tr"):
            col1 = tr.find("td", class_="book-item-edition__col1")
            if not col1:
                continue
            label = col1.get_text(strip=True).lower()
            val_td = col1.find_next_sibling("td")
            if not val_td:
                continue
            if "год" in label:
                m = re.search(r"\d{4}", val_td.get_text())
                if m:
                    year = m.group()
            elif "издательство" in label:
                pub_a = val_td.find("a")
                publisher = (pub_a or val_td).get_text(strip=True)

        is_volume = bool(RE_VOLUME_TAG.search(title) or RE_SET_TAG.search(title))
        is_collection = bool(RE_COLLECTION_TAG.search(title))

        authors_seen = {}
        for a_tag in li.find_all("a", href=RE_AUTHOR_HREF):
            ahref = a_tag["href"].split("?")[0].split("#")[0]
            if ahref not in authors_seen:
                authors_seen[ahref] = a_tag.get_text(strip=True)
        authors = list(authors_seen.values())
        is_anthology = len(authors_seen) > 1

        books.append(
            {
                "url": url,
                "title": title,
                "year": year,
                "publisher": publisher,
                "cover": cover,
                "authors": authors,
                "is_volume": is_volume,
                "is_anthology": is_anthology,
                "is_collection": is_collection,
            }
        )
    return books


def merge_parsed_books(raw_html, dom_html):
    """Parse books from both raw server HTML and DOM HTML, merge year/publisher."""
    books_raw = (
        parse_author_page_books(BeautifulSoup(raw_html, "html.parser"))
        if raw_html
        else []
    )
    books_dom = parse_author_page_books(BeautifulSoup(dom_html, "html.parser"))

    if books_raw:
        fb_map = {b["url"]: b for b in books_dom}
        for b in books_raw:
            if not b["year"] or not b["publisher"]:
                fb = fb_map.get(b["url"], {})
                b["year"] = b["year"] or fb.get("year", "")
                b["publisher"] = b["publisher"] or fb.get("publisher", "")
        return books_raw
    return books_dom


def get_author_page_count(soup):
    """Detect total pages from pagination block."""
    last = soup.find("a", class_="pagination__page", title="Последняя страница")
    if last and last.get("href"):
        m = re.search(r"~(\d+)", last["href"])
        if m:
            return int(m.group(1))
    pages = soup.find_all("a", class_="pagination__page")
    nums = []
    for p in pages:
        m = re.search(r"~(\d+)", p.get("href", ""))
        if m:
            nums.append(int(m.group(1)))
    return max(nums) if nums else 1


def switch_to_standard_list(page, log_queue):
    """Click 'Стандартный список' toggle to load year/publisher metadata via AJAX.

    Checks if already in standard mode to avoid double page loads.
    """
    try:
        # Already in standard list mode? Check for standard-list table cells
        already = page.locator("td.book-item-edition__col1")
        if already.count() > 0:
            return True

        toggle = page.locator("a.lists__toggle--large")
        if toggle.count() > 0 and toggle.first.is_visible(timeout=2000):
            toggle.first.click()
            try:
                page.locator("td.book-item-edition__col1").first.wait_for(
                    state="attached", timeout=8000
                )
            except Exception:
                page.wait_for_timeout(2000)
            return True
    except Exception:
        pass
    return False


# ── Content parsing from book page ──


def parse_source_content(sess, url, log_queue, cancel_event):
    """Parse active content items from a book page for copying."""
    html = sess.fetch(url, cancel_event=cancel_event)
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
                        const pm = text.match(pagesRe);
                        if (pm) { cur.pages = pm[1].replace(/\\s+/g,'').replace(/[–—]/g,'-'); }
                        if (text.startsWith(',') || genreRe.test(text)) return;
                        if (text.length < 30 && /^[,.0-9 ]/.test(text)) return;
                        return;
                    }
                    if (state === 'idle' && text.length > 1) {
                        // Merge 'Автор: ...' text with previous non-separator item
                        const authorTextRe = /^(?:Автор(?:ы)?\\s*:\\s*)(.+)/i;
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
                                const hasWork = child.querySelector('a[href^="/work/"]');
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
                # Extract author from adjacent /author/ link
                author = ""
                translator = ""
                for sib in wl.next_siblings:
                    if hasattr(sib, "name") and sib.name == "a":
                        sib_href = sib.get("href", "")
                        if RE_AUTHOR_HREF.match(sib_href):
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


def _parse_edition_html(html, edition_url):
    """Parse edition metadata + contents from raw HTML (no browser needed)."""
    soup = BeautifulSoup(html, "html.parser")

    title = "Без названия"
    h1 = soup.find("h1")
    if h1:
        title = h1.get_text(strip=True)

    year = ""
    isbn = ""
    year_match = RE_YEAR.search(html)
    if year_match:
        year = year_match.group(1)
    isbn_match = RE_ISBN.search(html)
    if isbn_match:
        isbn = isbn_match.group(1)

    publisher = ""
    pub_match = soup.find("a", class_="bc-info__link", href=RE_PUBLISHER)
    if not pub_match:
        pub_match = soup.find("a", href=RE_PUBLISHER)
    if pub_match:
        publisher = pub_match.get_text(strip=True)

    cover = ""
    cover_match = RE_COVER_URL.search(html)
    if cover_match:
        cover = cover_match.group(1)

    contents = []
    for info_item in soup.find_all("li", class_="bc-info__item_with_sections"):
        info_content = info_item.find("div", class_="bc-info__content")
        if not info_content:
            continue
        work_links = info_content.find_all("a", href=RE_WORK_LINK)
        if len(work_links) >= 1:
            for wl in info_content.find_all("a", href=RE_WORK_LINK):
                text = wl.get_text(strip=True)
                if text and len(text) > 1:
                    contents.append(text)
            if contents:
                break

    seen = set()
    unique_contents = []
    for item in contents:
        normalized = item.strip().lower()
        if any(normalized.startswith(g) for g in GARBAGE_WORDS):
            continue
        if RE_GARBAGE_LOOK.match(normalized):
            continue
        if normalized not in seen and len(normalized) > 1:
            seen.add(normalized)
            unique_contents.append(item.strip())

    label = title
    if year:
        label += f" ({year})"

    return {
        "url": edition_url,
        "title": title,
        "year": year,
        "isbn": isbn,
        "publisher": publisher,
        "label": label,
        "contents": unique_contents,
        "cover": cover,
    }


def _error_edition(url):
    """Return a stub edition dict for failed fetches."""
    return {
        "url": url,
        "title": "Ошибка загрузки",
        "year": "",
        "isbn": "",
        "publisher": "",
        "label": "Ошибка",
        "contents": [],
        "cover": "",
    }


def _collect_tab_html(tab, url, log_queue):
    """Wait for a tab to finish loading, expand accordion, return HTML."""
    try:
        tab.wait_for_load_state("domcontentloaded", timeout=30000)
        tab.wait_for_timeout(500)
        html = tab.content()

        # DDoS-Guard check (shared cookies should prevent this, but just in case)
        from browser import _is_blocked_html

        if _is_blocked_html(html):
            log_queue.put("[*] DDoS-Guard на вкладке, жду...")
            for _ in range(3):
                try:
                    tab.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                tab.wait_for_timeout(3000)
                html = tab.content()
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
    sess = BrowserSession(log_queue)
    try:
        sess.start(interactive=False)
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
    sess = BrowserSession(log_queue)
    try:
        sess.start(interactive=False)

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


def run_author_parser(url, log_queue, result_holder, cancel_event):
    """Parse all books from an author listing page (with pagination)."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put(f"[*] Открываю страницу автора...")
        sess.start(interactive=False)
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

        result_holder["books"] = all_books
        result_holder["author_name"] = author_name
        result_holder["source_url"] = url

        log_queue.put("[+] Готово!")
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        log_queue.put("__DONE__")
    finally:
        sess.close()
