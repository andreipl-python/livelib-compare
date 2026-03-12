import sys
import os
import time
import re
import json
import queue
import random
import threading
import webbrowser
import subprocess
from collections import defaultdict

from bs4 import BeautifulSoup
from flask import Flask, render_template, request, Response, jsonify
import pymorphy3

_morph = pymorphy3.MorphAnalyzer()


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller"""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath(os.path.dirname(__file__)), relative_path)


app = Flask(__name__, template_folder=resource_path("templates"))

APP_VERSION = "2.2.0"
BASE_URL = "https://www.livelib.ru"
TASK_EXPIRY_SECONDS = 600

# Directory for saved results
SAVED_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LiveLibCompare", "saved"
)
os.makedirs(SAVED_DIR, exist_ok=True)

# Pre-compiled regex patterns
RE_BOOK_LINK = re.compile(r"^/book/\d+")
RE_WORK_LINK = re.compile(r"^/work/")
RE_PUBLISHER = re.compile(r"/publisher/")
RE_YEAR = re.compile(r"Год издания[^<]*?(\d{4})", re.DOTALL)
RE_ISBN = re.compile(r"ISBN[^<]*?([\d][\d\-X]{8,})", re.DOTALL)
RE_COVER_URL = re.compile(r'(https?://s\d+\.livelib\.ru/boocover/[^"\'>\s]+)')
RE_GARBAGE_LOOK = re.compile(r"^смотреть \d+$")
RE_BOOK_URL = re.compile(r"^https?://(www\.)?livelib\.ru/book/\d+[\w-]*$")
RE_AUTHOR_URL = re.compile(r"^https?://(www\.)?livelib\.ru/author/\d+/.+")
RE_VOLUME_TAG = re.compile(
    r"(?:^|\s)(?:Том|том|Т\.|т\.)\s*[\dIVXLCDMivxlcdm]+", re.UNICODE
)
RE_SET_TAG = re.compile(r"\bкомплект\b", re.IGNORECASE)
RE_COLLECTION_TAG = re.compile(r"\bсборник\b", re.IGNORECASE)
RE_AUTHOR_HREF = re.compile(r"^/author/\d+")

# Content normalization patterns
_GENRE_TAGS = {
    "стихотворение",
    "поэма",
    "отрывок",
    "рассказ",
    "повесть",
    "роман",
    "пьеса",
    "сказка",
    "эссе",
    "очерк",
    "цикл",
    "баллада",
    "песня",
    "миниатюра",
    "новелла",
    "статья",
    "микрорассказ",
    "драма",
    "ода",
    "басня",
    "сонет",
    "элегия",
    "притча",
    "фрагмент",
}
RE_ROMAN_PREFIX = re.compile(r"^[IVXLCDM]+\.\s+")
# Author: "Имя Фамилия." or "Имя Отчество Фамилия."
RE_AUTHOR_FULLNAME = re.compile(
    r"^([А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z][а-яёa-z]+){1,2})\.\s*(.+)$"
)
# Author with initials: "Н.А. Фамилия." or "Н. А. Фамилия." or "А. Фамилия."
RE_AUTHOR_INITIALS = re.compile(
    r"^((?:[А-ЯЁA-Z]\.\s*){1,2}[А-ЯЁA-Z][а-яёa-z]+)\.\s*(.+)$"
)
# Pre-cleaning patterns
RE_PAGE_REF = re.compile(r",?\s*стр\.\s*\d+(?:\s*[-–—]\s*\d+)?")
RE_TRAILING_PAGE = re.compile(r"[\s.…·,*]+\d{1,4}\s*$")
RE_ANGLE_BRACKETS = re.compile(r"<([^>]+)>")
RE_ASTERISKS = re.compile(r"\s*\*+\s*")
# Dotted leaders: 3+ dots (or Unicode …) and everything after them
RE_DOT_LEADERS = re.compile(r"\s*(?:\.{3,}|…)[\s.…·]*.*$")
# Spaced year on its own line: "18 7 1", "1 8 6 3—1 8 7 7"
RE_SPACED_YEAR_LINE = re.compile(
    r"^\s*\d{1,2}(?:\s+\d{1,2}){2,}(?:\s*[—–-]\s*\d{1,2}(?:\s+\d{1,2}){2,})?\s*$"
)
# Spaced year prefix at start of line: "18 7 1 Княгиня..."
RE_SPACED_YEAR_PREFIX = re.compile(r"^(\d{1,2}(?:\s+\d{1,2}){2,})\s+")
# Translator: "перевод Л. Жданова", "пер. Н. Галь", "п. И. Иванова"
RE_TRANSLATOR = re.compile(
    r"(?:перевод(?:чик)?|пер\.|п\.)\s+"
    r"((?:[А-ЯЁ]\.\s*){0,2}[А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё]+)?)",
    re.IGNORECASE,
)
# Incipit inside parens: («text...»)  or  («text»)
RE_INCIPIT_PAREN = re.compile(r"\(«([^»]+)»\)")
# Standalone «text...» at start of line
RE_QUOTED_START = re.compile(r'^[«"„]')
# Non-fiction genre tags: when detected, include author in search query
_NONFICTION_GENRES = {
    "статья",
    "очерк",
    "эссе",
    "предисловие",
    "послесловие",
    "рецензия",
    "комментарии",
}


def _surname_to_nominative(surname):
    """Convert a Russian surname from genitive (or other oblique) case to nominative."""
    parsed = _morph.parse(surname)
    for p in parsed:
        if "Surn" in p.tag or "Fixd" in p.tag:
            nom = p.inflect({"nomn"})
            if nom:
                # Preserve original capitalisation pattern
                word = nom.word
                if surname[0].isupper():
                    word = word[0].upper() + word[1:]
                return word
    # Fallback: try any noun-like parse
    for p in parsed:
        nom = p.inflect({"nomn"})
        if nom:
            word = nom.word
            if surname[0].isupper():
                word = word[0].upper() + word[1:]
            return word
    return surname


def _fuzzy_surname_match(surname, text):
    """Check if surname fuzzy-matches any word in text (handles case inflections)."""
    if not surname or len(surname) < 3:
        return False
    words = re.split(r'[\s.,;:()«»"\']+', text)
    for w in words:
        if len(w) < 3:
            continue
        # Check if one is prefix of the other (handles Оганян/Оганяна, Жданов/Жданова)
        shorter, longer = (surname, w) if len(surname) <= len(w) else (w, surname)
        if longer.startswith(shorter) and len(shorter) >= 4:
            return True
        # Also check exact match for short names (3 chars)
        if surname == w:
            return True
    return False


def _score_content_option(txt, s_title, f_author, f_translator=""):
    """Score a dropdown option against search criteria.

    RULES (strict):
    1. Author MUST match if known. No author match → reject (even if title is exact).
    2. Title must have meaningful match. Author alone is not enough.
    3. Translator MUST match if known. No translator match → reject.

    Score interpretation:
    - >= 1000: good match (author + title confirmed)
    - < 1000 with author known: reject
    - < 0: always reject
    """
    s = 0
    t = txt.lower().replace("ё", "е")
    st = s_title.lower().replace("ё", "е")

    # Author matching — MANDATORY if known
    if f_author:
        author_lower = f_author.lower().replace("ё", "е")
        if _fuzzy_surname_match(author_lower, t):
            s += 1000
        else:
            s -= 2000

    # Translator matching — MANDATORY if known
    if f_translator:
        tr_parts = f_translator.split()
        tr_surname = tr_parts[-1].lower().replace("ё", "е") if tr_parts else ""
        if tr_surname and _fuzzy_surname_match(tr_surname, t):
            s += 800
        elif tr_surname:
            # Translator known but NOT found in option → heavy penalty
            s -= 1500

    # Title matching
    title_matched = False
    exact = f"\u00ab{st}\u00bb"
    if exact in t:
        pos = t.find(exact)
        after = t[pos + len(exact) :].lstrip()
        if not after or after[0] in ",.;":
            s += 500
        else:
            s += 200
        title_matched = True
    elif st in t:
        # For short titles (≤8 chars), substring match is unreliable
        # ("новости" matches "деревенские новости") — require exact «title»
        if len(st) <= 8:
            s += 50
        else:
            s += 100
            title_matched = True

    # If title is meaningful (3+ chars) but doesn't appear in the option at all,
    # this is likely a false positive (e.g. right author, wrong work) → heavy penalty
    if len(st) >= 3 and not title_matched:
        s -= 500

    s -= len(txt)
    return s


def normalize_content_list(raw_text):
    """Parse raw user text into structured content items.

    Returns list of dicts: {original, author, title, search_title, translator, is_separator}
    """
    items = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        # ── Phase 0: skip spaced-year-only lines: "18 7 1", "1 8 6 3—1 8 7 7" ──
        if RE_SPACED_YEAR_LINE.match(stripped):
            continue

        original = stripped

        # ── Phase 1: pre-clean the line ──
        cleaned = stripped
        # Strip spaced year prefix: "18 7 1 Княгиня" → "Княгиня"
        m_year = RE_SPACED_YEAR_PREFIX.match(cleaned)
        if m_year:
            digits = re.sub(r"\s+", "", m_year.group(1))
            if digits.isdigit() and 1000 <= int(digits) <= 2100:
                cleaned = cleaned[m_year.end() :]
        # Remove dotted leaders and everything after: "Title...... 5 419" → "Title"
        cleaned = RE_DOT_LEADERS.sub("", cleaned)
        # Remove page references: , стр. 5-25
        cleaned = RE_PAGE_REF.sub("", cleaned)
        # Remove trailing page numbers with dots/spaces: . . 365, ...368
        cleaned = RE_TRAILING_PAGE.sub("", cleaned)
        # Remove asterisks
        cleaned = RE_ASTERISKS.sub(" ", cleaned)
        # Remove angle brackets but keep content: <Эпитафия> → Эпитафия
        cleaned = RE_ANGLE_BRACKETS.sub(r"\1", cleaned)
        cleaned = cleaned.strip()
        # Remove ALL CAPS duplicate prefix: "ДЕДУШКА Дедушка" → "Дедушка"
        parts = cleaned.split(None, 1)
        if len(parts) == 2 and parts[0].isupper() and len(parts[0]) >= 2:
            if parts[1].lower().startswith(parts[0].lower()):
                cleaned = parts[1]
        if not cleaned:
            continue

        # ── Phase 2: extract translator ──
        translator = ""
        tr_match = RE_TRANSLATOR.search(cleaned)
        if tr_match:
            raw_name = tr_match.group(1).strip()
            # Extract surname only (last word) and convert genitive → nominative
            name_parts = raw_name.split()
            surname_raw = name_parts[-1]
            translator = _surname_to_nominative(surname_raw)

        # ── Phase 3: extract author ──
        author = ""
        title = cleaned

        # Try full name first: "Корней Чуковский. Title"
        m = RE_AUTHOR_FULLNAME.match(cleaned)
        if not m:
            # Try initials: "Н.А. Некрасов. Title" or "Н. А. Некрасов. Title"
            m = RE_AUTHOR_INITIALS.match(cleaned)
        if m:
            author = m.group(1)
            title = m.group(2).strip()

        # ── Phase 4: build search_title from title ──
        search = title

        # Remove Roman numeral prefix (I., II., III., etc.)
        search = RE_ROMAN_PREFIX.sub("", search)

        # Remove genre tags in parentheses: (стихотворение), (поэма), (статья)
        had_nonfiction_genre = False
        for g in _GENRE_TAGS:
            pattern = r"\s*\(" + re.escape(g) + r"\)"
            if re.search(pattern, search, re.IGNORECASE):
                if g in _NONFICTION_GENRES:
                    had_nonfiction_genre = True
                search = re.sub(pattern, "", search, flags=re.IGNORECASE)

        # Remove leftover page refs from title portion
        search = RE_PAGE_REF.sub("", search)
        search = search.strip()

        # Check for incipit inside parentheses: Label («First line...»)
        incipit_match = RE_INCIPIT_PAREN.search(search)

        if RE_QUOTED_START.match(search):
            # Title starts with «/"/„ — quoted title, extract up to closing quote
            close_map = {"«": "»", "\u201c": "\u201d", "\u201e": "\u201c", '"': '"'}
            close = close_map.get(search[0], "»")
            idx = search.find(close, 1)
            if idx > 0:
                search = search[: idx + 1]
        elif incipit_match:
            # Has («incipit text...») — use main title BEFORE parentheses for search
            # e.g. 'Зине («Ты еще на жизнь имеешь право…»)' → 'Зине'
            main_part = search[: incipit_match.start()].strip().rstrip(",;.")
            if main_part and len(main_part) >= 2:
                search = main_part
            else:
                # Fallback: use incipit text if main part is too short
                search = incipit_match.group(1)
                search = re.sub(r"[.…]+$", "", search).strip()
        else:
            # Take everything before first '('
            paren = search.find("(")
            if paren > 0:
                search = search[:paren]

        # Final cleanup
        search = search.strip().rstrip(",;.")

        # score_title: clean title for scoring dropdown options
        score_title = search

        # For non-fiction genres (статья, очерк, etc.), prepend author
        # to search query — the title alone is often too generic
        if had_nonfiction_genre and author:
            search = author + ". " + search

        items.append(
            {
                "original": original,
                "author": author,
                "title": title,
                "search_title": search,
                "score_title": score_title,
                "translator": translator,
                "is_separator": False,
            }
        )
    return items


# Directory for saved visualizations
VIZ_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "viz",
)
os.makedirs(VIZ_DIR, exist_ok=True)


BROWSERS_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ms-playwright"
)
# Force Playwright to use system AppData, not _MEIPASS
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = BROWSERS_PATH


def ensure_chromium(log_queue=None):
    """Auto-install Playwright Chromium if not present."""
    from playwright._impl._driver import compute_driver_executable, get_driver_env

    # Quick check: try to find existing Chromium
    if os.path.isdir(BROWSERS_PATH) and any(
        d.startswith("chromium") for d in os.listdir(BROWSERS_PATH)
    ):
        return  # Already installed

    if log_queue:
        log_queue.put("[*] Первый запуск: скачиваю браузер (~110 MB)...")

    node_exe, cli_js = compute_driver_executable()
    env = get_driver_env()
    env["PLAYWRIGHT_BROWSERS_PATH"] = BROWSERS_PATH
    proc = subprocess.Popen(
        [str(node_exe), str(cli_js), "install", "chromium"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    for raw_line in proc.stdout:
        line = raw_line.decode("utf-8", errors="ignore").strip()
        if not line or not log_queue:
            continue
        # Extract percentage and build clean ASCII progress bar
        pct_match = re.search(r"(\d+)%", line)
        if pct_match:
            pct = int(pct_match.group(1))
            filled = pct // 5  # 20 chars total
            bar = "#" * filled + "-" * (20 - filled)
            log_queue.put(f"[*] Загрузка: [{bar}] {pct}%")
        elif not line.startswith("("):
            log_queue.put(f"[*] {line}")
    proc.wait()

    if log_queue:
        log_queue.put("[+] Браузер установлен!")


# Resource types we don't need (we only parse text)
BLOCKED_RESOURCE_TYPES = {"image", "stylesheet", "font", "media"}
# Analytics/tracker domains that slow down page loads
BLOCKED_DOMAINS = (
    "mc.yandex.ru",
    "abt.s3.yandex.net",
    "counter.yadro.ru",
    "posthog.livelib.ru",
    "google-analytics.com",
    "googletagmanager.com",
    "cdn.jsdelivr.net",
)


class CaptchaRequired(Exception):
    pass


def _is_blocked_html(html: str) -> bool:
    if not html:
        return False
    low = html.lower()
    return (
        "ratelimitcaptcha" in low
        or "ddos-guard" in low
        or "ddg-captcha" in low
        or "ddg-captcha-page" in low
    )


def setup_page(pw_page):
    """Block images, CSS, fonts and trackers — we only need HTML text."""

    def handle_route(route):
        req_url = route.request.url
        # Never block DDoS-Guard resources (needed for JS challenge to solve)
        if "ddos-guard" in req_url or "ddg-" in req_url:
            route.continue_()
        elif route.request.resource_type in BLOCKED_RESOURCE_TYPES:
            route.abort()
        elif any(d in req_url for d in BLOCKED_DOMAINS):
            route.abort()
        else:
            route.continue_()

    pw_page.route("**/*", handle_route)


def fetch_page(pw_page, url, log_queue, interactive=False, cancel_event=None):
    """Navigate to URL, handle rate-limit / DDoS-Guard, return HTML.

    If interactive=True, a visible browser window is used and we wait for the user
    to complete verification.
    """
    pw_page.goto(url, timeout=60000, wait_until="domcontentloaded")
    # LiveLib is server-rendered — DOM is ready at domcontentloaded
    # Small pause for any inline scripts that modify DOM
    pw_page.wait_for_timeout(500)

    html = pw_page.content()

    low = html.lower() if html else ""

    # Check for DDoS-Guard challenge/captcha page
    if "ddos-guard" in low or "ddg-captcha" in low or "ddg-captcha-page" in low:
        log_queue.put("[*] DDoS-Guard проверка, ожидаю...")
        # Wait for JS challenge to solve and page to reload
        for _attempt in range(3):
            if cancel_event is not None and cancel_event.is_set():
                return html
            try:
                pw_page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            pw_page.wait_for_timeout(3000)
            html = pw_page.content()
            low = html.lower() if html else ""
            if not _is_blocked_html(html):
                break
            # Cookie may be set — reload
            log_queue.put("[*] Повторная загрузка...")
            pw_page.reload(wait_until="domcontentloaded", timeout=30000)
            pw_page.wait_for_timeout(1500)

        # If still blocked after retries
        if _is_blocked_html(html):
            if not interactive:
                raise CaptchaRequired("DDoS-Guard")
            log_queue.put(
                "[*] Требуется ручная проверка в окне браузера. Пройдите капчу/проверку..."
            )
            t0 = time.time()
            while time.time() - t0 < 300:
                if cancel_event is not None and cancel_event.is_set():
                    return html
                try:
                    pw_page.wait_for_load_state("networkidle", timeout=2000)
                except Exception:
                    pass
                pw_page.wait_for_timeout(1000)
                html = pw_page.content()
                if not _is_blocked_html(html):
                    break

    # Refresh low after potential waits/reloads
    low = html.lower() if html else ""

    # Check for rate-limit page — requires user verification nowadays
    if "ratelimitcaptcha" in low:
        if not interactive:
            raise CaptchaRequired("RateLimitCaptcha")
        log_queue.put(
            "[*] Ожидаю верификацию в окне браузера (пройдите капчу/проверку)..."
        )
        t0 = time.time()
        while time.time() - t0 < 300:
            if cancel_event is not None and cancel_event.is_set():
                return html
            try:
                pw_page.wait_for_load_state("networkidle", timeout=2000)
            except Exception:
                pass
            pw_page.wait_for_timeout(1000)
            html = pw_page.content()
            if not _is_blocked_html(html):
                break

    return html


def get_edition_links(sess, url, log_queue, cancel_event=None):
    log_queue.put(f"[*] Открываю страницу изданий: {url}")
    html = sess.fetch(url, cancel_event=cancel_event)
    soup = BeautifulSoup(html, "html.parser")

    # Extract page title for history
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
            # Expand closed "Содержание" accordion (lazy-loaded via AJAX)
            try:
                closed = pw_page.locator(
                    "li.bc-info__item_with_sections details:not([open])"
                )
                if closed.count() > 0:
                    closed.first.locator("summary").click(timeout=2000)
                    # Wait for content to actually appear (up to 5s)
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

    # Обложка — быстрый regex по HTML, без поиска по DOM
    cover = ""
    cover_match = RE_COVER_URL.search(page_text)
    if cover_match:
        cover = cover_match.group(1)

    def _collect_work_titles(container):
        if not container:
            return []
        out = []
        for wl in container.find_all("a", href=RE_WORK_LINK):
            gap_text = ""
            for sib in wl.next_siblings:
                if hasattr(sib, "name") and sib.name == "a":
                    break
                gap_text += sib.get_text() if hasattr(sib, "get_text") else str(sib)
            if "статья" in gap_text.lower():
                continue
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

    GARBAGE = {"произведение", "смотреть", "развернуть", "свернуть", "содержание"}
    seen = set()
    unique_contents = []
    for item in contents:
        normalized = item.strip().lower()
        if any(normalized.startswith(g) for g in GARBAGE):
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
    """Классифицирует издания: same / different / empty."""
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


PW_PROFILE_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "pw_profile",
)

SETTINGS_FILE = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "settings.json",
)

TELEGRAM_BOT_TOKEN = "8615485194:AAGBqf4qtaKLpkMJcLqpYIuG6eBr0s0Zyyw"


def _load_settings():
    """Load settings from JSON file."""
    defaults = {
        "livelib_login": "",
        "livelib_password": "",
        "telegram_chat_id": "",
    }
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            defaults.update(data)
    except Exception:
        pass
    return defaults


def _save_settings(data):
    """Save settings to JSON file."""
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _get_credentials():
    """Get LiveLib login/password from settings."""
    s = _load_settings()
    return s.get("livelib_login", ""), s.get("livelib_password", "")


def _send_telegram_notification(message):
    """Send a Telegram notification to the configured chat."""
    s = _load_settings()
    chat_id = s.get("telegram_chat_id", "").strip()
    if not chat_id or not TELEGRAM_BOT_TOKEN:
        return
    try:
        import urllib.request
        import urllib.parse

        url = (
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage?"
            + urllib.parse.urlencode(
                {"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
            )
        )
        urllib.request.urlopen(url, timeout=10)
    except Exception:
        pass


def _init_browser(log_queue, headless=True, persistent=False):
    """Shared browser init for both parser modes."""
    from playwright.sync_api import sync_playwright

    ensure_chromium(log_queue)
    log_queue.put(
        "[*] Запускаю браузер..." + (" (окно верификации)" if not headless else "")
    )
    pw = sync_playwright().start()
    if persistent:
        os.makedirs(PW_PROFILE_DIR, exist_ok=True)
        try:
            browser = pw.chromium.launch_persistent_context(
                PW_PROFILE_DIR,
                headless=headless,
                channel="chrome",
            )
        except Exception:
            browser = pw.chromium.launch_persistent_context(
                PW_PROFILE_DIR,
                headless=headless,
            )
        pw_page = browser.pages[0] if browser.pages else browser.new_page()
    else:
        browser = pw.chromium.launch(headless=headless)
        pw_page = browser.new_page()

    if headless and not persistent:
        setup_page(pw_page)

    return pw, browser, pw_page


class BrowserSession:
    def __init__(self, log_queue):
        self.log_queue = log_queue
        self.pw = None
        self.browser = None
        self.page = None
        self.interactive = False
        self._raw_responses = {}

    def _setup_response_capture(self):
        """Capture raw server HTML before JS modifies the DOM."""

        def _on_response(response):
            try:
                ct = response.headers.get("content-type", "")
                if "text/html" in ct and response.status == 200:
                    body = response.text()
                    if body and not _is_blocked_html(body):
                        key = response.url.split("?")[0].split("#")[0].rstrip("/")
                        self._raw_responses[key] = body
            except Exception:
                pass

        if self.page:
            self.page.on("response", _on_response)

    def get_raw_html(self, url):
        """Get raw server-rendered HTML for a URL (before JS modifications)."""
        key = url.split("?")[0].split("#")[0].rstrip("/")
        return self._raw_responses.get(key)

    def start(self, interactive=False):
        self.interactive = interactive
        self.close()
        self._raw_responses = {}
        self.pw, self.browser, self.page = _init_browser(
            self.log_queue,
            headless=not interactive,
            persistent=interactive,
        )
        self._setup_response_capture()

    def close(self):
        if self.browser or self.pw:
            _close_browser(self.pw, self.browser)
        self.pw = None
        self.browser = None
        self.page = None

    def fetch(self, url, cancel_event=None):
        if not self.page:
            self.start(interactive=False)
        try:
            return fetch_page(
                self.page,
                url,
                self.log_queue,
                interactive=self.interactive,
                cancel_event=cancel_event,
            )
        except CaptchaRequired as e:
            if self.interactive:
                raise
            self.log_queue.put(
                f"[!] Нужна ручная верификация ({e}). Открываю окно браузера..."
            )
            self.start(interactive=True)
            return fetch_page(
                self.page,
                url,
                self.log_queue,
                interactive=True,
                cancel_event=cancel_event,
            )


def _close_browser(pw, browser):
    if browser:
        try:
            browser.close()
        except Exception:
            pass
    if pw:
        try:
            pw.stop()
        except Exception:
            pass


def run_parser(url, log_queue, result_holder, cancel_event):
    """Запускает парсер изданий в отдельном потоке."""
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

        editions = []
        for i, link in enumerate(edition_links, 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем.")
                log_queue.put("__DONE__")
                return
            log_queue.put(f"[{i}/{total}]")
            ed = get_edition_contents(sess, link, log_queue, cancel_event=cancel_event)
            editions.append(ed)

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
    """Парсит отдельные книги (не страницу изданий) и сравнивает."""
    sess = BrowserSession(log_queue)
    try:
        sess.start(interactive=False)

        total = len(urls)
        log_queue.put(f"\n[*] Парсинг {total} книг...\n")

        editions = []
        for i, url in enumerate(urls, 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем.")
                log_queue.put("__DONE__")
                return
            log_queue.put(f"[{i}/{total}]")
            ed = get_edition_contents(sess, url, log_queue, cancel_event=cancel_event)
            editions.append(ed)

        log_queue.put("\n[+] Анализ содержаний...")
        editions, groups = classify_editions(editions)

        result_holder["editions"] = editions
        # Build page_title from book titles for history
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
        # Prefer title attribute (full title) over truncated link text
        title_attr = (title_a.get("title") or "").strip()
        if title_attr and len(title_attr) > len(title):
            title = title_attr
        url = BASE_URL + href.split("?")[0].split("#")[0]

        # Cover
        cover = ""
        img = li.find("img")
        if img:
            cover = img.get("data-pagespeed-lazy-src") or img.get("src") or ""
            if cover and "pagespeed_static" in cover:
                cover = ""

        # Year & publisher from table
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

        # Authors: collect unique author names from links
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


def _merge_parsed_books(raw_html, dom_html):
    """Parse books from both raw server HTML and DOM HTML, merge year/publisher."""
    from bs4 import BeautifulSoup as _BS

    books_raw = (
        parse_author_page_books(_BS(raw_html, "html.parser")) if raw_html else []
    )
    books_dom = parse_author_page_books(_BS(dom_html, "html.parser"))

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
    # Fallback: count all pagination links
    pages = soup.find_all("a", class_="pagination__page")
    nums = []
    for p in pages:
        m = re.search(r"~(\d+)", p.get("href", ""))
        if m:
            nums.append(int(m.group(1)))
    return max(nums) if nums else 1


def run_content_filler(
    book_url, works, log_queue, result_holder, cancel_event, clear_existing=False
):
    """Automate filling book contents on LiveLib via visible browser."""
    from playwright.sync_api import sync_playwright

    ensure_chromium(log_queue)
    log_queue.put("[*] Запускаю браузер (видимый режим)...")

    pw = sync_playwright().start()
    os.makedirs(PW_PROFILE_DIR, exist_ok=True)

    try:
        ctx = pw.chromium.launch_persistent_context(
            PW_PROFILE_DIR,
            headless=False,
            channel="chrome",
        )
    except Exception:
        ctx = pw.chromium.launch_persistent_context(
            PW_PROFILE_DIR,
            headless=False,
        )

    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    added_works = 0
    added_text = 0
    skipped = 0
    failed = 0

    # Handle JS alerts (e.g. "Произведение уже находится в содержании!")
    _last_alert = [None]

    def _on_dialog(dialog):
        _last_alert[0] = dialog.message
        dialog.dismiss()

    page.on("dialog", _on_dialog)

    try:
        # --- Navigate to LiveLib ---
        log_queue.put("[*] Открываю livelib.ru...")
        page.goto(BASE_URL, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        # DDoS-Guard check
        if _is_blocked_html(page.content()):
            log_queue.put("[!] DDoS-Guard. Пройдите проверку в окне браузера...")
            t0 = time.time()
            while time.time() - t0 < 180:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if not _is_blocked_html(page.content()):
                    break
            if _is_blocked_html(page.content()):
                log_queue.put("[!] Не удалось пройти DDoS-Guard")
                log_queue.put("__DONE__")
                return

        # --- Login ---
        # Detect "Войти" button/link — could be <a> or <button>
        login_sel = page.locator("a:has-text('Войти'), button:has-text('Войти')").first
        needs_login = False
        try:
            needs_login = login_sel.is_visible(timeout=5000)
        except Exception:
            pass

        if needs_login:
            log_queue.put("[*] Вход на LiveLib...")
            login_sel.click()
            page.wait_for_timeout(2000)

            # "Войти по почте или логину"
            try:
                page.locator(
                    "button:has-text('Войти по почте'), " "a:has-text('Войти по почте')"
                ).first.click()
            except Exception:
                page.get_by_text("Войти по почте или логину").click()
            page.wait_for_timeout(2000)

            # Fill credentials — password field is the most reliable anchor
            try:
                pwd_input = page.locator("input[type='password']").first
                pwd_input.wait_for(state="visible", timeout=5000)
                # Login input is the text/email input BEFORE the password input
                all_inputs = page.locator("input[type='text'], input[type='email']")
                ll_login, ll_password = _get_credentials()
                for i in range(all_inputs.count()):
                    inp = all_inputs.nth(i)
                    if inp.is_visible():
                        inp.fill(ll_login)
                        break
                pwd_input.fill(ll_password)
            except Exception as e:
                log_queue.put(f"[!] Ошибка заполнения формы: {e}")

            # Submit — find the submit button inside the login form
            page.wait_for_timeout(500)
            try:
                page.locator(
                    "button[type='submit']:has-text('Войти'), "
                    "button:has-text('Войти')"
                ).last.click()
            except Exception:
                pass

            page.wait_for_timeout(4000)

            # Verify login succeeded — check if "Войти" is still visible
            still_needs_login = False
            try:
                still_needs_login = page.locator(
                    "a:has-text('Войти'), button:has-text('Войти')"
                ).first.is_visible(timeout=3000)
            except Exception:
                pass

            if still_needs_login:
                log_queue.put(
                    "[!] Автоматический вход не удался. "
                    "Войдите вручную в окне браузера (3 мин)..."
                )
                t0 = time.time()
                while time.time() - t0 < 180:
                    if cancel_event.is_set():
                        log_queue.put("__DONE__")
                        return
                    page.wait_for_timeout(3000)
                    try:
                        if not page.locator(
                            "a:has-text('Войти'), button:has-text('Войти')"
                        ).first.is_visible(timeout=1000):
                            break
                    except Exception:
                        break

            log_queue.put("[+] Вход выполнен!")
        else:
            log_queue.put("[+] Уже авторизован")

        # --- Open book page ---
        log_queue.put(f"[*] Открываю страницу книги...")
        page.goto(book_url, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        if _is_blocked_html(page.content()):
            log_queue.put("[!] DDoS-Guard на странице книги. Пройдите проверку...")
            t0 = time.time()
            while time.time() - t0 < 180:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if not _is_blocked_html(page.content()):
                    break

        # Parse author surname from book page
        author_surname = ""
        try:
            html = page.content()
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=RE_AUTHOR_HREF):
                name = a.get_text(strip=True)
                if name and len(name) > 2:
                    parts = name.split()
                    author_surname = parts[-1] if parts else ""
                    log_queue.put(f"[+] Автор: {name}")
                    break
        except Exception:
            pass

        if not author_surname:
            log_queue.put(
                "[!] Не удалось определить автора, буду брать первый результат"
            )

        # --- Navigate to contents editing ---
        log_queue.put("[*] Перехожу к редактированию содержания...")

        def _check_edit_page():
            """Return True if 'Добавить новый пункт' link is visible."""
            try:
                return page.locator(
                    "a:has-text('Добавить новый пункт'), "
                    "span:has-text('Добавить новый пункт')"
                ).first.is_visible(timeout=3000)
            except Exception:
                return False

        edit_opened = _check_edit_page()

        # Click the pencil icon in the Содержание section on the book page
        if not edit_opened:
            try:
                pencil = page.locator(
                    "li.bc-info__item_with_sections a[href*='contents']"
                ).first
                if pencil.is_visible(timeout=3000):
                    pencil.click()
                    page.wait_for_timeout(3000)
                    edit_opened = _check_edit_page()
                    if edit_opened:
                        log_queue.put("[+] Открыто через карандаш в секции Содержание")
            except Exception:
                pass

        # Fallback: ask user to click manually
        if not edit_opened:
            log_queue.put("[!] Нажмите на карандашик рядом с 'Содержание' вручную...")
            t0 = time.time()
            while time.time() - t0 < 120:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if _check_edit_page():
                    edit_opened = True
                    log_queue.put("[+] Обнаружена страница редактирования")
                    break

        if not edit_opened:
            log_queue.put("[!] Время ожидания истекло")
            log_queue.put("__DONE__")
            return

        log_queue.put("[+] Страница редактирования содержания готова")

        # === Optional: clear existing content before filling ===
        if clear_existing:
            log_queue.put("[*] Удаляю существующие пункты содержания...")
            cleared = 0
            for _attempt in range(200):
                if cancel_event.is_set():
                    break
                del_links = page.locator(
                    "a[href*='delete_content'], "
                    "a:has-text('удалить'), "
                    "a.content-delete, "
                    "a[onclick*='delete']"
                )
                count = del_links.count()
                if count == 0:
                    break
                _last_alert[0] = None
                try:
                    del_links.first.click(timeout=3000)
                    page.wait_for_timeout(2000)
                    cleared += 1
                except Exception:
                    try:
                        page.reload(timeout=10000)
                        page.wait_for_timeout(2000)
                    except Exception:
                        break
            if cleared:
                log_queue.put(f"[+] Удалено {cleared} пунктов")

        log_queue.put(f"[*] Начинаю добавление {len(works)} пунктов...\n")

        # --- Process each work ---
        # Real DOM selectors (from HTML dump analysis):
        #   "Добавить новый пункт": a#content-add
        #   Radio "Произведение":   input[name='content[is_section]'][value='0']
        #   Search input:           input#search-work
        #   "Найти" button:         input#searchbtn
        #   Results dropdown:       div#result-work-holder > span.select-option
        #   Hidden value input:     input#result-work-input
        #   "Сохранить" button:     input[name='btn_save']
        #   Fallback name input:    input[name='content[name]']

        # Helper: close popup form after alert or error
        def _close_popup():
            try:
                page.locator("a.a-close").first.click(timeout=2000)
            except Exception:
                page.evaluate(
                    "var e=document.getElementById('content0');" "if(e)e.innerHTML='';"
                )
            page.wait_for_timeout(500)

        # Helper: add item as "Не произведение" text
        def _add_as_text(display_title):
            nonlocal added_text, skipped
            log_queue.put("  [~] Добавляю как текст")
            page.locator("input[name='content\\[is_section\\]'][value='1']").check()
            page.wait_for_timeout(500)

            name_inp = page.locator("input[name='content\\[name\\]']")
            name_inp.wait_for(state="visible", timeout=3000)
            name_inp.fill(display_title)
            page.wait_for_timeout(300)

            # Clear author field (may be pre-filled)
            author_inp = page.locator("input[name='content\\[author\\]']")
            try:
                if author_inp.is_visible(timeout=1000):
                    author_inp.fill("")
                    page.wait_for_timeout(200)
            except Exception:
                pass

            _last_alert[0] = None
            page.locator("input[name='btn_save']").click()
            page.wait_for_timeout(2000)

            if _last_alert[0] and "уже" in _last_alert[0].lower():
                log_queue.put("  [=] Уже в содержании, пропускаю")
                skipped += 1
                _close_popup()
            else:
                added_text += 1

        total = len(works)
        for idx, item in enumerate(works, 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем")
                break

            # Support both dict (normalized) and plain string (legacy)
            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                display_title = item.get("title", search_title).strip()
                score_title = item.get("score_title", search_title).strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_work = item.get("is_work", True)
                item_work_id = item.get("work_id", "")
            else:
                search_title = str(item).strip()
                display_title = search_title
                score_title = search_title
                item_author = ""
                item_translator = ""
                is_separator = False
                is_work = True
                item_work_id = ""

            if not search_title and not display_title:
                continue

            log_queue.put(f"[{idx}/{total}] {search_title}")

            try:
                # 1. Click "Добавить новый пункт"
                page.locator("#content-add").click()
                page.wait_for_timeout(1500)

                # Separator: add as "----Title----" via text mode
                if is_separator:
                    sep_name = f"----{search_title}----"
                    try:
                        _add_as_text(sep_name)
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                        try:
                            page.reload(timeout=10000)
                            page.wait_for_timeout(2000)
                        except Exception:
                            pass
                    continue

                # Non-work text: add as text directly, don't search
                if not is_work:
                    try:
                        _add_as_text(search_title)
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                        try:
                            page.reload(timeout=10000)
                            page.wait_for_timeout(2000)
                        except Exception:
                            pass
                    continue

                # 2. Select "Произведение" radio (value="0")
                radio = page.locator("input[name='content\\[is_section\\]'][value='0']")
                radio.check()
                page.wait_for_timeout(1000)

                # 3. Fill search field with search_title
                search_inp = page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(search_title.replace("ё", "е").replace("Ё", "Е"))
                page.wait_for_timeout(300)

                # 4. Click "Найти"
                page.locator("#searchbtn").click()
                page.wait_for_timeout(3000)

                # 5. Check results in custom dropdown
                found_work = False
                item_skipped = False
                holder = page.locator("#result-work-holder")

                # Determine author to filter by (item-level or page-level)
                filter_author = ""
                if item_author:
                    parts = item_author.split()
                    filter_author = parts[-1] if parts else ""
                elif author_surname:
                    filter_author = author_surname

                try:
                    page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    options = holder.locator(
                        "span.select-option[data-value]:not([data-value='0'])"
                    )
                    opt_count = options.count()

                    if opt_count > 0:
                        best = None

                        # Priority 1: if work_id known, find exact match by data-value
                        if item_work_id:
                            for oi in range(opt_count):
                                val = options.nth(oi).get_attribute("data-value") or ""
                                if val == item_work_id:
                                    best = oi
                                    log_queue.put(
                                        f"  [=] Найден по work_id={item_work_id}"
                                    )
                                    break

                        # Priority 2: score-based selection
                        if best is None:
                            scores = []
                            for oi in range(opt_count):
                                txt = options.nth(oi).text_content() or ""
                                sc = _score_content_option(
                                    txt, score_title, filter_author, item_translator
                                )
                                scores.append((sc, oi, txt))
                            scores.sort(key=lambda x: -x[0])

                            best_score, best_idx, best_txt = scores[0]
                            if filter_author and best_score < 1000:
                                best = None
                            elif best_score < 0:
                                best = None
                            else:
                                best = best_idx

                        if best is not None:
                            sel_text = (options.nth(best).text_content() or "").strip()

                            page.locator("div.current-select-work").click()
                            page.wait_for_timeout(500)
                            options.nth(best).scroll_into_view_if_needed()
                            options.nth(best).click(force=True)
                            page.wait_for_timeout(800)

                            _last_alert[0] = None
                            page.locator("input[name='btn_save']").click()
                            page.wait_for_timeout(2000)

                            if _last_alert[0] and "уже" in _last_alert[0].lower():
                                log_queue.put("  [=] Уже в содержании, пропускаю")
                                skipped += 1
                                item_skipped = True
                                _close_popup()
                            else:
                                found_work = True
                                added_works += 1
                                log_queue.put(f"  [+] {sel_text[:80]}")

                except Exception as e:
                    log_queue.put(f"  [!] Ошибка результатов: {e}")

                if not found_work and not item_skipped:
                    try:
                        _add_as_text(search_title)
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                        try:
                            page.reload(timeout=10000)
                            page.wait_for_timeout(2000)
                        except Exception:
                            pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                failed += 1
                try:
                    _close_popup()
                except Exception:
                    pass
                try:
                    page.reload(timeout=10000)
                    page.wait_for_timeout(2000)
                except Exception:
                    pass

        log_queue.put(f"\n[+] Готово!")
        log_queue.put(f"    Произведений добавлено: {added_works}")
        log_queue.put(f"    Как текст: {added_text}")
        if skipped:
            log_queue.put(f"    Пропущено (уже были): {skipped}")
        if failed:
            log_queue.put(f"    Ошибок: {failed}")

        result_holder["added_works"] = added_works
        result_holder["added_text"] = added_text
        result_holder["skipped"] = skipped
        result_holder["failed"] = failed
        _send_telegram_notification(
            f"✅ Заполнение завершено\n"
            f"Произведений: {added_works}, текст: {added_text}, пропущено: {skipped}, ошибок: {failed}"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        _send_telegram_notification(f"❌ Ошибка заполнения: {e}")
        log_queue.put("__DONE__")
    finally:
        try:
            ctx.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass


def run_content_search(
    book_url, works, log_queue, result_holder, cancel_event, task_id=None
):
    """Search all items on LiveLib without filling — for pre-moderation."""
    pw, ctx, page = _init_browser(log_queue, headless=False, persistent=True)
    try:
        log_queue.put("[*] Открываю страницу книги...")
        fetch_page(
            page, book_url, log_queue, interactive=True, cancel_event=cancel_event
        )
        page.wait_for_timeout(2000)

        # Determine page-level author surname BEFORE navigating away
        author_surname = ""
        try:
            html_tmp = page.content()
            soup_tmp = BeautifulSoup(html_tmp, "html.parser")
            for a in soup_tmp.find_all("a", href=RE_AUTHOR_HREF):
                name = a.get_text(strip=True)
                if name and len(name) > 2:
                    parts = name.split()
                    author_surname = parts[-1] if parts else ""
                    log_queue.put(f"[+] Автор: {name}")
                    break
        except Exception:
            pass

        if not author_surname:
            log_queue.put("[!] Не удалось определить автора, скоринг будет без фильтра")

        # Navigate to content edit page
        def _check_edit_page():
            try:
                return page.locator("#content-add").is_visible(timeout=2000)
            except Exception:
                return False

        edit_opened = _check_edit_page()

        # Click the pencil icon in the Содержание section on the book page
        if not edit_opened:
            try:
                pencil = page.locator(
                    "li.bc-info__item_with_sections a[href*='contents']"
                ).first
                if pencil.is_visible(timeout=3000):
                    pencil.click()
                    page.wait_for_timeout(3000)
                    edit_opened = _check_edit_page()
                    if edit_opened:
                        log_queue.put("[+] Открыто через карандаш в секции Содержание")
            except Exception:
                pass

        # Fallback: ask user to click manually
        if not edit_opened:
            log_queue.put("[!] Нажмите на карандашик рядом с 'Содержание' вручную...")
            t0 = time.time()
            while time.time() - t0 < 120:
                if cancel_event.is_set():
                    break
                page.wait_for_timeout(3000)
                if _check_edit_page():
                    edit_opened = True
                    break

        if not edit_opened:
            log_queue.put("[!] Время ожидания истекло")
            log_queue.put("__DONE__")
            return

        def _close_popup():
            try:
                page.locator("a.a-close").first.click(timeout=2000)
            except Exception:
                page.evaluate(
                    "var e=document.getElementById('content0');if(e)e.innerHTML='';"
                )
            page.wait_for_timeout(500)

        log_queue.put("[+] Страница редактирования готова")

        log_queue.put(f"[*] Поиск {len(works)} пунктов...\n")

        search_results = []
        total = len(works)

        for idx, item in enumerate(works, 1):
            if cancel_event.is_set():
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                score_title = item.get("score_title", search_title).strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_text = item.get("is_text", False)
            else:
                search_title = str(item).strip()
                score_title = search_title
                item_author = ""
                item_translator = ""
                is_separator = False
                is_text = False

            if is_separator or is_text or not search_title:
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": is_separator,
                        "is_text": is_text,
                        "options": [],
                        "best_match": None,
                    }
                )
                continue

            log_queue.put(f"[{idx}/{total}] {search_title}")

            try:
                page.locator("#content-add").click()
                page.wait_for_timeout(1500)

                page.locator("input[name='content\\[is_section\\]'][value='0']").check()
                page.wait_for_timeout(1000)

                search_inp = page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(search_title.replace("ё", "е").replace("Ё", "Е"))
                page.wait_for_timeout(300)

                page.locator("#searchbtn").click()
                page.wait_for_timeout(3000)

                filter_author = ""
                if item_author:
                    parts = item_author.split()
                    filter_author = parts[-1] if parts else ""
                elif author_surname:
                    filter_author = author_surname

                options_list = []
                try:
                    page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    opts = page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    )
                    opt_count = opts.count()

                    for oi in range(min(opt_count, 8)):
                        txt = (opts.nth(oi).text_content() or "").strip()
                        val = opts.nth(oi).get_attribute("data-value") or ""
                        sc = _score_content_option(
                            txt, score_title, filter_author, item_translator
                        )
                        options_list.append({"text": txt, "value": val, "score": sc})

                    options_list.sort(key=lambda x: -x["score"])
                except Exception:
                    pass

                best = options_list[0] if options_list else None
                # Reject best match if author is known but score is too low
                if best and filter_author and best["score"] < 1000:
                    best = None
                # Global minimum: reject obviously bad matches
                if best and best["score"] < 0:
                    best = None

                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "options": options_list[:5],
                        "best_match": best,
                    }
                )

                if best:
                    log_queue.put(
                        f"  [+] {len(options_list)} вариантов, лучший: {best['text'][:60]}"
                    )
                elif options_list:
                    log_queue.put(
                        f"  [-] {len(options_list)} вариантов, но нет совпадения по автору"
                    )
                else:
                    log_queue.put(f"  [-] Ничего не найдено")

                _close_popup()

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "options": [],
                        "best_match": None,
                    }
                )
                try:
                    _close_popup()
                except Exception:
                    pass

        result_holder["search_results"] = search_results
        log_queue.put(f"\n[+] Поиск завершён: {len(search_results)} пунктов")
        _send_telegram_notification(
            f"✅ Премодерация завершена: {len(search_results)} пунктов"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        _send_telegram_notification(f"❌ Ошибка премодерации: {e}")
        log_queue.put("__DONE__")
    finally:
        try:
            ctx.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass


def _switch_to_standard_list(page, log_queue):
    """Click 'Стандартный список' toggle to load year/publisher metadata via AJAX."""
    try:
        toggle = page.locator("a.lists__toggle--large")
        if toggle.count() > 0 and toggle.first.is_visible(timeout=2000):
            toggle.first.click()
            # Wait for content to reload with metadata
            page.wait_for_timeout(2000)
            try:
                page.locator("td.book-item-edition__col1").first.wait_for(
                    state="attached", timeout=5000
                )
            except Exception:
                pass
            return True
    except Exception:
        pass
    return False


def run_author_parser(url, log_queue, result_holder, cancel_event):
    """Parse all books from an author listing page (with pagination)."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put(f"[*] Открываю страницу автора...")
        sess.start(interactive=False)
        html = sess.fetch(url, cancel_event=cancel_event)
        raw = sess.get_raw_html(url)
        soup = BeautifulSoup(raw or html, "html.parser")

        # Author name
        author_name = ""
        h1 = soup.find("h1")
        if h1:
            author_name = h1.get_text(strip=True)

        total_pages = get_author_page_count(soup)
        log_queue.put(f"[+] Найдено страниц: {total_pages}")

        # Switch to "Стандартный список" to load year/publisher via AJAX
        page = sess.page
        switched = _switch_to_standard_list(page, log_queue)
        if switched:
            log_queue.put("[+] Переключено на стандартный список")
            html = page.content()
        else:
            log_queue.put(
                "[!] Не удалось переключить вид, метаданные могут отсутствовать"
            )

        # Parse first page from DOM (after AJAX loaded metadata)
        all_books = parse_author_page_books(BeautifulSoup(html, "html.parser"))
        # Fallback merge with raw if DOM parsing missed year/publisher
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

        # Parse remaining pages
        base_url = url.rstrip("/").split("~")[0].rstrip("/")
        for page_no in range(2, total_pages + 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем.")
                log_queue.put("__DONE__")
                return
            page_url = f"{base_url}/~{page_no}"
            sess.fetch(page_url, cancel_event=cancel_event)
            # Switch to standard list on each page
            _switch_to_standard_list(page, log_queue)
            pg_html = page.content()
            pg_raw = sess.get_raw_html(page_url)
            page_books = parse_author_page_books(BeautifulSoup(pg_html, "html.parser"))
            # Merge with raw
            if pg_raw:
                raw_pg = parse_author_page_books(BeautifulSoup(pg_raw, "html.parser"))
                raw_map = {b["url"]: b for b in raw_pg}
                for b in page_books:
                    if not b["year"] or not b["publisher"]:
                        fb = raw_map.get(b["url"], {})
                        b["year"] = b["year"] or fb.get("year", "")
                        b["publisher"] = b["publisher"] or fb.get("publisher", "")
            all_books.extend(page_books)
            log_queue.put(
                f"[{page_no}/{total_pages}] Страница {page_no} — {len(page_books)} книг"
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


def _parse_source_content(sess, url, log_queue, cancel_event):
    """Parse active content items from a book page for copying."""
    html = sess.fetch(url, cancel_event=cancel_event)
    pw_page = sess.page

    # Expand content accordion if collapsed — try multiple approaches
    try:
        # Approach 1: <details> element
        closed = pw_page.locator("li.bc-info__item_with_sections details:not([open])")
        if closed.count() > 0:
            closed.first.locator("summary").click(timeout=2000)
            pw_page.wait_for_timeout(2000)
            html = pw_page.content()
    except Exception:
        pass

    try:
        # Approach 2: Clickable header/toggle that loads content via AJAX
        toggle = pw_page.locator("li.bc-info__item_with_sections .bc-info__header")
        if toggle.count() > 0:
            # Check if content is already loaded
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

    # Wait for any AJAX content to finish loading
    try:
        pw_page.locator("li.bc-info__item_with_sections .bc-info__content").wait_for(
            state="attached", timeout=5000
        )
        pw_page.wait_for_timeout(1000)
        html = pw_page.content()
    except Exception:
        pass

    # Walk the DOM with a state machine to collect ALL content items:
    # 1) <a href="/work/..."> → works (with author + translator metadata)
    # 2) text nodes matching ----...---- → separators
    # 3) standalone text entries → non-work items ("не произведение")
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

                let state = 'idle';
                let cur = null;
                let brCount = 0;

                function flush() {
                    if (cur && cur.title) {
                        const key = cur.title.toLowerCase();
                        if (!seen.has(key) && !garbageRe.test(key)) {
                            seen.add(key);
                            // Build full_text: title + metadata as shown on site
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
                    // Separator pattern
                    if (sepRe.test(text)) {
                        flush();
                        const clean = text.replace(/^-+/, '').replace(/-+$/, '').trim();
                        if (clean) {
                            items.push({
                                title: clean,
                                is_work: false,
                                is_separator: true,
                                author: '',
                                translator: ''
                            });
                            seen.add(clean.toLowerCase());
                        }
                        return;
                    }
                    // Inside work metadata
                    if (state === 'in_work' && cur) {
                        cur.meta.push(text);
                        const tm = text.match(transRe);
                        if (tm) { cur.translator = tm[1].trim(); return; }
                        if (text.startsWith(',') || genreRe.test(text)) return;
                        // Short metadata-like text (genre suffix, page numbers)
                        if (text.length < 30 && /^[,.0-9 ]/.test(text)) return;
                        // If text looks like a standalone entry after work metadata,
                        // only treat as new item if we had 2+ breaks
                        return;
                    }
                    // In idle state: standalone text = non-work content item
                    if (state === 'idle' && text.length > 1) {
                        if (!garbageRe.test(text) && !/^[0-9]+$/.test(text)) {
                            flush();
                            items.push({
                                title: text,
                                is_work: false,
                                is_separator: false,
                                author: '',
                                translator: ''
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
                            // Block-level elements also delimit items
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
                                            meta: []
                                        };
                                        state = 'in_work';
                                    }
                                } else if (/^\\/author\\//.test(href) && state === 'in_work' && cur) {
                                    cur.author = child.textContent.trim();
                                    cur.meta.push(cur.author);
                                }
                                // Don't recurse into links
                            } else {
                                // Check if this element contains work links
                                const hasWork = child.querySelector('a[href^="/work/"]');
                                if (hasWork) {
                                    walk(child);
                                } else {
                                    // Leaf element without work links — treat as text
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

    GARBAGE = {"произведение", "смотреть", "развернуть", "свернуть", "содержание"}
    for raw in items_raw:
        title = raw.get("title", "").strip()
        if not title or len(title) < 2:
            continue
        normalized = title.lower()
        if any(normalized.startswith(g) for g in GARBAGE):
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
                if any(normalized.startswith(g) for g in GARBAGE):
                    continue
                if RE_GARBAGE_LOOK.match(normalized):
                    continue
                # Extract work_id from href
                href = wl.get("href", "")
                wid_m = re.search(r"/work/(\d+)", href)
                wid = wid_m.group(1) if wid_m else ""
                items.append(
                    {
                        "search_title": title,
                        "title": title,
                        "is_separator": False,
                        "is_work": True,
                        "author": "",
                        "translator": "",
                        "work_id": wid,
                        "full_text": title,
                    }
                )
            if items:
                break

    return items


def run_update_content(book_url, items, log_queue, result_holder, cancel_event):
    """Delete all existing content and re-fill with updated items."""
    from playwright.sync_api import sync_playwright

    ensure_chromium(log_queue)
    log_queue.put("[*] Запускаю браузер...")

    pw = sync_playwright().start()
    os.makedirs(PW_PROFILE_DIR, exist_ok=True)

    try:
        ctx = pw.chromium.launch_persistent_context(
            PW_PROFILE_DIR, headless=False, channel="chrome"
        )
    except Exception:
        ctx = pw.chromium.launch_persistent_context(PW_PROFILE_DIR, headless=False)

    page = ctx.pages[0] if ctx.pages else ctx.new_page()

    _last_alert = [None]

    def _on_dialog(dialog):
        _last_alert[0] = dialog.message
        dialog.accept()

    page.on("dialog", _on_dialog)

    try:
        # Navigate to LiveLib
        log_queue.put("[*] Открываю livelib.ru...")
        page.goto(BASE_URL, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        if _is_blocked_html(page.content()):
            log_queue.put("[!] DDoS-Guard. Пройдите проверку в окне браузера...")
            t0 = time.time()
            while time.time() - t0 < 180:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if not _is_blocked_html(page.content()):
                    break

        # Login check
        login_sel = page.locator("a:has-text('Войти'), button:has-text('Войти')").first
        needs_login = False
        try:
            needs_login = login_sel.is_visible(timeout=5000)
        except Exception:
            pass

        if needs_login:
            log_queue.put("[*] Вход на LiveLib...")
            login_sel.click()
            page.wait_for_timeout(2000)
            try:
                page.locator(
                    "button:has-text('Войти по почте'), a:has-text('Войти по почте')"
                ).first.click()
            except Exception:
                page.get_by_text("Войти по почте или логину").click()
            page.wait_for_timeout(2000)
            try:
                pwd_input = page.locator("input[type='password']").first
                pwd_input.wait_for(state="visible", timeout=5000)
                all_inputs = page.locator("input[type='text'], input[type='email']")
                ll_login, ll_password = _get_credentials()
                for i in range(all_inputs.count()):
                    inp = all_inputs.nth(i)
                    if inp.is_visible():
                        inp.fill(ll_login)
                        break
                pwd_input.fill(ll_password)
            except Exception as e:
                log_queue.put(f"[!] Ошибка заполнения формы: {e}")
            page.wait_for_timeout(500)
            try:
                page.locator(
                    "button[type='submit']:has-text('Войти'), button:has-text('Войти')"
                ).last.click()
            except Exception:
                pass
            page.wait_for_timeout(4000)

            still_needs_login = False
            try:
                still_needs_login = page.locator(
                    "a:has-text('Войти'), button:has-text('Войти')"
                ).first.is_visible(timeout=3000)
            except Exception:
                pass

            if still_needs_login:
                log_queue.put("[!] Войдите вручную в окне браузера (3 мин)...")
                t0 = time.time()
                while time.time() - t0 < 180:
                    if cancel_event.is_set():
                        log_queue.put("__DONE__")
                        return
                    page.wait_for_timeout(3000)
                    try:
                        if not page.locator(
                            "a:has-text('Войти'), button:has-text('Войти')"
                        ).first.is_visible(timeout=1000):
                            break
                    except Exception:
                        break
            log_queue.put("[+] Вход выполнен!")
        else:
            log_queue.put("[+] Уже авторизован")

        # Open book page
        log_queue.put("[*] Открываю страницу книги...")
        page.goto(book_url, timeout=60000, wait_until="domcontentloaded")
        page.wait_for_timeout(2000)

        if _is_blocked_html(page.content()):
            log_queue.put("[!] DDoS-Guard на странице книги...")
            t0 = time.time()
            while time.time() - t0 < 180:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if not _is_blocked_html(page.content()):
                    break

        # Determine author surname BEFORE navigating away from book page
        author_surname = ""
        try:
            html_tmp = page.content()
            soup_tmp = BeautifulSoup(html_tmp, "html.parser")
            for a in soup_tmp.find_all("a", href=RE_AUTHOR_HREF):
                name = a.get_text(strip=True)
                if name and len(name) > 2:
                    parts = name.split()
                    author_surname = parts[-1] if parts else ""
                    log_queue.put(f"[+] Автор: {name}")
                    break
        except Exception:
            pass

        # Navigate to edit page
        log_queue.put("[*] Перехожу к редактированию содержания...")

        def _check_edit_page():
            try:
                return page.locator(
                    "a:has-text('Добавить новый пункт'), "
                    "span:has-text('Добавить новый пункт')"
                ).first.is_visible(timeout=3000)
            except Exception:
                return False

        edit_opened = _check_edit_page()

        if not edit_opened:
            try:
                pencil = page.locator(
                    "li.bc-info__item_with_sections a[href*='contents']"
                ).first
                if pencil.is_visible(timeout=3000):
                    pencil.click()
                    page.wait_for_timeout(3000)
                    edit_opened = _check_edit_page()
            except Exception:
                pass

        if not edit_opened:
            log_queue.put("[!] Нажмите на карандашик рядом с 'Содержание' вручную...")
            t0 = time.time()
            while time.time() - t0 < 120:
                if cancel_event.is_set():
                    log_queue.put("__DONE__")
                    return
                page.wait_for_timeout(3000)
                if _check_edit_page():
                    edit_opened = True
                    break

        if not edit_opened:
            log_queue.put("[!] Время ожидания истекло")
            log_queue.put("__DONE__")
            return

        log_queue.put("[+] Страница редактирования содержания готова")

        # === PHASE 1: Read existing content rows from edit page ===
        log_queue.put("[*] Читаю текущее содержание на сайте...")

        existing_rows = page.evaluate(
            """
            () => {
                const trs = document.querySelectorAll('#content-table tr[name="drag_content"]');
                return Array.from(trs).map((tr, idx) => {
                    const id = tr.id.replace('content-tr', '');
                    const workLink = tr.querySelector('a[href*="/work/"]');
                    const wm = workLink ? (workLink.getAttribute('href') || '').match(/\\/work\\/(\\d+)/) : null;
                    const workId = wm ? wm[1] : '';
                    const titleTd = tr.querySelectorAll('td.p')[0];
                    let title = '';
                    if (workLink) {
                        title = workLink.textContent.trim();
                    } else if (titleTd) {
                        title = titleTd.textContent.trim().replace(/\\n/g, ' ').replace(/\\s+/g, ' ');
                    }
                    return { content_id: id, work_id: workId, title: title, is_section: !workLink, position: idx };
                });
            }
            """
        )

        log_queue.put(f"[+] На сайте {len(existing_rows)} пунктов")
        for er in existing_rows:
            tag = "Р" if er["is_section"] else "П"
            log_queue.put(
                f"  [{tag}] {er['title'][:60]} (cid={er['content_id']}, wid={er['work_id']})"
            )

        # === PHASE 2: Match final items to existing rows ===
        log_queue.put("[*] Сравниваю с желаемым содержанием...")

        # Build maps for matching
        wid_to_existing = {}
        for er in existing_rows:
            if er["work_id"]:
                wid_to_existing[er["work_id"]] = er

        title_to_existing = {}
        for er in existing_rows:
            if er["is_section"]:
                # Normalize section titles for comparison (strip dashes, spaces)
                norm = er["title"].strip().strip("-").strip()
                title_to_existing[norm.lower()] = er

        # Match each final item
        matched_content_ids = set()
        final_actions = []  # list of (action, item, existing_row_or_None)

        for item in items:
            if isinstance(item, dict):
                wid = item.get("work_id", "")
                is_sep = item.get("is_separator", False)
                is_txt = item.get("is_text", False)
                search_title = item.get("search_title", "").strip()
                is_original = item.get("_original", False)
            else:
                wid = ""
                is_sep = False
                is_txt = False
                search_title = str(item).strip()
                is_original = False

            # Item wants to be non-work (separator or text)
            item_wants_nonwork = is_sep or is_txt

            matched = None

            # Try matching by work_id first (only if item is still a work)
            if wid and not item_wants_nonwork and wid in wid_to_existing:
                er = wid_to_existing[wid]
                if er["content_id"] not in matched_content_ids:
                    matched = er
                    matched_content_ids.add(er["content_id"])

            # Try matching sections by title (only if item is separator/text AND existing is also section)
            if matched is None and item_wants_nonwork and search_title:
                norm = search_title.strip().strip("-").strip().lower()
                if norm in title_to_existing:
                    er = title_to_existing[norm]
                    if er["content_id"] not in matched_content_ids:
                        matched = er
                        matched_content_ids.add(er["content_id"])

            if matched:
                final_actions.append(("keep", item, matched))
            else:
                final_actions.append(("add", item, None))

        # Rows to delete: existing rows not matched
        to_delete = [
            er for er in existing_rows if er["content_id"] not in matched_content_ids
        ]

        kept = sum(1 for a, _, _ in final_actions if a == "keep")
        to_add_count = sum(1 for a, _, _ in final_actions if a == "add")
        log_queue.put(
            f"[+] Без изменений: {kept}, добавить: {to_add_count}, удалить: {len(to_delete)}"
        )

        # === PHASE 3: Delete rows that are not in the final list ===
        deleted = 0
        if to_delete:
            log_queue.put(f"[*] Удаляю {len(to_delete)} пунктов...")
            for er in to_delete:
                if cancel_event.is_set():
                    log_queue.put("\n[!] Отменено")
                    log_queue.put("__DONE__")
                    return
                try:
                    del_url = (
                        f"https://www.livelib.ru/content/delete/{er['content_id']}"
                    )
                    log_queue.put(f"  [-] Удаляю: {er['title'][:60]}")
                    page.goto(del_url, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)
                    deleted += 1
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка удаления {er['content_id']}: {e}")

            log_queue.put(f"[+] Удалено {deleted} пунктов")

            # After deletions, make sure we're on the edit page
            try:
                if not page.locator("#content-add").is_visible(timeout=3000):
                    # Navigate back to edit page
                    edit_url = book_url.rstrip("/") + "/contents"
                    page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)
            except Exception:
                edit_url = book_url.rstrip("/") + "/contents"
                page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(2000)

        # === PHASE 4: Add new items ===
        items_to_add = [
            (i, item)
            for i, (action, item, _) in enumerate(final_actions)
            if action == "add"
        ]

        def _close_popup():
            try:
                page.locator("a.a-close").first.click(timeout=2000)
            except Exception:
                page.evaluate(
                    "var e=document.getElementById('content0');if(e)e.innerHTML='';"
                )
            page.wait_for_timeout(500)

        def _add_as_text(display_title):
            page.locator("input[name='content\\[is_section\\]'][value='1']").check()
            page.wait_for_timeout(500)
            name_inp = page.locator("input[name='content\\[name\\]']")
            name_inp.wait_for(state="visible", timeout=3000)
            name_inp.fill(display_title)
            page.wait_for_timeout(300)
            author_inp = page.locator("input[name='content\\[author\\]']")
            try:
                if author_inp.is_visible(timeout=1000):
                    author_inp.fill("")
            except Exception:
                pass
            _last_alert[0] = None
            page.locator("input[name='btn_save']").click()
            page.wait_for_timeout(2000)

        added_works = 0
        added_text = 0
        failed = 0
        # Map final_pos → newly added content_id (for reordering later)
        added_content_ids = {}

        if items_to_add:
            log_queue.put(f"\n[*] Добавляю {len(items_to_add)} новых пунктов...")

        for final_pos, item in items_to_add:
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                display_title = item.get("title", search_title).strip()
                score_title = item.get("score_title", search_title).strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_text = item.get("is_text", False)
                premod_value = item.get("_premod_value", "")
                force_text = item.get("_force_text", False)
                item_work_id = item.get("work_id", "")
            else:
                search_title = str(item).strip()
                display_title = search_title
                score_title = search_title
                item_author = ""
                item_translator = ""
                is_separator = False
                is_text = False
                premod_value = ""
                force_text = False
                item_work_id = ""

            if not search_title and not display_title:
                continue

            log_queue.put(f"[+] Добавляю: {search_title[:60]}")

            try:
                page.locator("#content-add").click()
                page.wait_for_timeout(1500)

                if is_separator:
                    sep_name = f"----{search_title}----"
                    try:
                        _add_as_text(sep_name)
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                    continue

                if is_text:
                    try:
                        _add_as_text(search_title)
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                    continue

                if force_text:
                    try:
                        _add_as_text(search_title)
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass
                    continue

                page.locator("input[name='content\\[is_section\\]'][value='0']").check()
                page.wait_for_timeout(1000)

                search_inp = page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(search_title.replace("ё", "е").replace("Ё", "Е"))
                page.wait_for_timeout(300)
                page.locator("#searchbtn").click()
                page.wait_for_timeout(3000)

                filter_author = ""
                if item_author:
                    parts = item_author.split()
                    filter_author = parts[-1] if parts else ""
                elif author_surname:
                    filter_author = author_surname

                found_work = False
                item_skipped = False
                try:
                    page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    options = page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    )
                    opt_count = options.count()

                    if opt_count > 0:
                        best = None
                        # Try by work_id or premod_value first
                        target_wid = premod_value or item_work_id
                        if target_wid:
                            for oi in range(opt_count):
                                val = options.nth(oi).get_attribute("data-value") or ""
                                if val == target_wid:
                                    best = oi
                                    break

                        # Fallback: score-based selection
                        if best is None:
                            scores = []
                            for oi in range(opt_count):
                                txt = options.nth(oi).text_content() or ""
                                sc = _score_content_option(
                                    txt, score_title, filter_author, item_translator
                                )
                                scores.append((sc, oi, txt))
                            scores.sort(key=lambda x: -x[0])

                            best_score, best_idx, best_txt = scores[0]
                            if filter_author and best_score < 1000:
                                best = None
                            elif best_score < 0:
                                best = None
                            else:
                                best = best_idx

                        if best is not None:
                            sel_text = (options.nth(best).text_content() or "").strip()

                            page.locator("div.current-select-work").click()
                            page.wait_for_timeout(500)
                            options.nth(best).scroll_into_view_if_needed()
                            options.nth(best).click(force=True)
                            page.wait_for_timeout(800)

                            _last_alert[0] = None
                            page.locator("input[name='btn_save']").click()
                            page.wait_for_timeout(2000)

                            if _last_alert[0] and "уже" in _last_alert[0].lower():
                                log_queue.put("  [=] Уже в содержании, пропускаю")
                                item_skipped = True
                                _close_popup()
                            else:
                                found_work = True
                                added_works += 1
                                log_queue.put(f"  [+] {sel_text[:80]}")

                except Exception as e:
                    log_queue.put(f"  [!] Ошибка результатов: {e}")

                if not found_work and not item_skipped:
                    try:
                        _add_as_text(search_title)
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            _close_popup()
                        except Exception:
                            pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                failed += 1
                try:
                    _close_popup()
                except Exception:
                    pass

        # === PHASE 5: Reorder if needed ===
        if (kept > 0 or added_works + added_text > 0) and not cancel_event.is_set():
            log_queue.put("\n[*] Проверяю порядок строк...")

            # Re-read current rows after deletions/additions
            current_rows = page.evaluate(
                """
                () => {
                    const trs = document.querySelectorAll('#content-table tr[name="drag_content"]');
                    return Array.from(trs).map(tr => {
                        const id = tr.id.replace('content-tr', '');
                        const workLink = tr.querySelector('a[href*="/work/"]');
                        const wm = workLink ? (workLink.getAttribute('href') || '').match(/\\/work\\/(\\d+)/) : null;
                        const workId = wm ? wm[1] : '';
                        const titleTd = tr.querySelectorAll('td.p')[0];
                        let title = '';
                        if (workLink) { title = workLink.textContent.trim(); }
                        else if (titleTd) { title = titleTd.textContent.trim().replace(/\\n/g, ' ').replace(/\\s+/g, ' '); }
                        return { content_id: id, work_id: workId, title: title };
                    });
                }
                """
            )

            # Build desired order of content_ids from final_actions
            # For 'keep' items, we know the content_id
            # For 'add' items, we need to find them in current_rows by work_id or title
            desired_cids = []
            current_wid_map = {}
            current_title_map = {}
            for cr in current_rows:
                if cr["work_id"]:
                    current_wid_map[cr["work_id"]] = cr["content_id"]
                norm_t = cr["title"].strip().strip("-").strip().lower()
                if norm_t:
                    current_title_map[norm_t] = cr["content_id"]

            for action, item, matched_er in final_actions:
                if action == "keep" and matched_er:
                    desired_cids.append(matched_er["content_id"])
                elif action == "add":
                    # Find the newly added row
                    wid = ""
                    if isinstance(item, dict):
                        wid = item.get("work_id", "") or item.get("_premod_value", "")
                        stitle = item.get("search_title", "").strip()
                        is_sep = item.get("is_separator", False)
                    else:
                        stitle = str(item).strip()
                        is_sep = False

                    cid = None
                    if wid and wid in current_wid_map:
                        cid = current_wid_map[wid]
                    if cid is None and stitle:
                        norm = stitle.strip().strip("-").strip().lower()
                        # Also try with separator dashes
                        for try_key in [norm, f"----{norm}----"]:
                            if try_key in current_title_map:
                                cid = current_title_map[try_key]
                                break
                    if cid:
                        desired_cids.append(cid)

            current_cids = [cr["content_id"] for cr in current_rows]

            # Check if reorder needed
            if desired_cids == current_cids[: len(desired_cids)]:
                log_queue.put("[+] Порядок строк уже правильный")
            else:
                log_queue.put("[*] Переставляю строки в нужном порядке...")
                reorder_count = 0
                for target_pos, desired_cid in enumerate(desired_cids):
                    if cancel_event.is_set():
                        break
                    # Re-read current order (it changes after each drag)
                    cur_cids = page.evaluate(
                        """
                        () => Array.from(document.querySelectorAll(
                            '#content-table tr[name="drag_content"]'
                        )).map(tr => tr.id.replace('content-tr', ''))
                        """
                    )
                    if target_pos >= len(cur_cids):
                        break
                    if cur_cids[target_pos] == desired_cid:
                        continue
                    # Find current position of desired_cid
                    try:
                        cur_pos = cur_cids.index(desired_cid)
                    except ValueError:
                        continue
                    # Drag from cur_pos to target_pos
                    try:
                        source = page.locator(
                            f"#content-tr{desired_cid} .handle-drag-content"
                        )
                        target_cid = cur_cids[target_pos]
                        target = page.locator(
                            f"#content-tr{target_cid} .handle-drag-content"
                        )
                        source.drag_to(target)
                        page.wait_for_timeout(1000)
                        reorder_count += 1
                    except Exception as e:
                        log_queue.put(f"  [!] Ошибка перемещения: {e}")

                if reorder_count:
                    log_queue.put(f"[+] Перемещено {reorder_count} строк")
                else:
                    log_queue.put("[+] Перестановка не потребовалась")

        log_queue.put(f"\n[+] Обновление завершено!")
        log_queue.put(f"    Без изменений: {kept}")
        log_queue.put(f"    Удалено: {deleted}")
        log_queue.put(f"    Добавлено произведений: {added_works}")
        log_queue.put(f"    Добавлено как текст: {added_text}")
        if failed:
            log_queue.put(f"    Ошибок: {failed}")
        _send_telegram_notification(
            f"✅ Обновление содержания завершено\n"
            f"Без изменений: {kept}, удалено: {deleted}, произв.: {added_works}, текст: {added_text}, ошибок: {failed}"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        _send_telegram_notification(f"❌ Ошибка обновления: {e}")
        log_queue.put("__DONE__")
    finally:
        try:
            ctx.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass


def run_copy_content(source_url, target_url, log_queue, result_holder, cancel_event):
    """Copy active content from source book to target book."""
    sess = BrowserSession(log_queue)
    try:
        # Step 1: Parse source content
        log_queue.put("[*] Читаю содержание книги-источника...")
        sess.start(interactive=False)
        items = _parse_source_content(sess, source_url, log_queue, cancel_event)
        sess.close()

        if cancel_event.is_set():
            log_queue.put("__DONE__")
            return

        if not items:
            log_queue.put("[!] Содержание в книге-источнике не найдено")
            log_queue.put("__DONE__")
            return

        log_queue.put(f"[+] Найдено {len(items)} пунктов содержания")
        for i, it in enumerate(items, 1):
            prefix = "[Р]" if it["is_separator"] else "[П]"
            log_queue.put(f"  {i}. {prefix} {it['title']}")

        # Step 2: Fill target book using existing content filler logic
        log_queue.put(f"\n[*] Заполняю содержание книги-получателя...")

        # Add required fields for content filler
        for it in items:
            it.setdefault("author", "")
            it.setdefault("score_title", it["search_title"])
            it.setdefault("translator", "")
            it.setdefault("original", it["title"])

        run_content_filler(
            target_url,
            items,
            log_queue,
            result_holder,
            cancel_event,
            clear_existing=True,
        )

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        log_queue.put("__DONE__")


# Хранилище активных задач
tasks = {}


def cleanup_old_tasks():
    """Удаляет задачи старше TASK_EXPIRY_SECONDS."""
    now = time.time()
    expired = [
        k for k, v in tasks.items() if now - v.get("created", 0) > TASK_EXPIRY_SECONDS
    ]
    for k in expired:
        del tasks[k]


@app.after_request
def add_no_cache(response):
    if response.content_type and "text/html" in response.content_type:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.route("/")
def index():
    return render_template("index.html", version=APP_VERSION)


@app.route("/settings", methods=["GET"])
def get_settings():
    s = _load_settings()
    # Don't expose password in full
    pwd = s.get("livelib_password", "")
    s["livelib_password_masked"] = ("*" * len(pwd)) if pwd else ""
    return jsonify(s)


@app.route("/settings", methods=["POST"])
def save_settings():
    body = request.json or {}
    current = _load_settings()
    if "livelib_login" in body:
        current["livelib_login"] = body["livelib_login"].strip()
    if "livelib_password" in body and body["livelib_password"] != current.get(
        "livelib_password_masked", ""
    ):
        current["livelib_password"] = body["livelib_password"]
    if "telegram_chat_id" in body:
        current["telegram_chat_id"] = body["telegram_chat_id"].strip()
    _save_settings(current)
    return jsonify({"ok": True})


@app.route("/parse", methods=["POST"])
def start_parse():
    url = request.json.get("url", "").strip()
    if not url or "livelib.ru" not in url:
        return jsonify({"error": "Некорректный URL"}), 400

    cleanup_old_tasks()

    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}

    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_parser, args=(url, log_q, result, cancel_evt), daemon=True
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/parse_books", methods=["POST"])
def start_parse_books():
    urls = request.json.get("urls", [])
    # Validate
    clean = []
    bad = []
    for i, u in enumerate(urls, 1):
        u = u.strip()
        if not u:
            continue
        u = u.split("?")[0].split("#")[0]
        if RE_BOOK_URL.match(u):
            clean.append(u)
        else:
            bad.append(str(i))
    if bad:
        return (
            jsonify(
                {
                    "error": f"Некорректные ссылки (строки {', '.join(bad)}). Формат: https://www.livelib.ru/book/1234567890-название"
                }
            ),
            400,
        )
    if len(clean) < 2:
        return jsonify({"error": "Нужно минимум 2 корректные ссылки на книги"}), 400
    if len(clean) > 20:
        return jsonify({"error": "Максимум 20 ссылок"}), 400

    cleanup_old_tasks()

    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}

    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_books_parser, args=(clean, log_q, result, cancel_evt), daemon=True
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/parse_author", methods=["POST"])
def start_parse_author():
    url = request.json.get("url", "").strip()
    if not url or not RE_AUTHOR_URL.match(url):
        return (
            jsonify(
                {
                    "error": "Некорректный URL автора. Формат: https://www.livelib.ru/author/12345/latest/paper-... или /top/paper-..."
                }
            ),
            400,
        )

    cleanup_old_tasks()

    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}

    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_author_parser, args=(url, log_q, result, cancel_evt), daemon=True
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/normalize_content", methods=["POST"])
def api_normalize_content():
    body = request.json or {}
    raw_text = body.get("text", "")
    if not raw_text.strip():
        return jsonify({"error": "Текст пуст"}), 400
    items = normalize_content_list(raw_text)
    return jsonify({"items": items})


@app.route("/fill_content", methods=["POST"])
def start_fill_content():
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return (
            jsonify(
                {
                    "error": "Некорректный URL книги. Формат: https://www.livelib.ru/book/1234567890-название"
                }
            ),
            400,
        )

    # items is list of {search_title, title, type, author}
    if not items:
        return jsonify({"error": "Список произведений пуст"}), 400

    cleanup_old_tasks()

    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}

    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_content_filler,
        args=(book_url, items, log_q, result, cancel_evt),
        daemon=True,
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/search_content", methods=["POST"])
def start_search_content():
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400
    if not items:
        return jsonify({"error": "Список пуст"}), 400

    cleanup_old_tasks()
    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}
    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }
    thread = threading.Thread(
        target=run_content_search,
        args=(book_url, items, log_q, result, cancel_evt, task_id),
        daemon=True,
    )
    thread.start()
    return jsonify({"task_id": task_id})


@app.route("/research_items", methods=["POST"])
def research_items():
    """Re-search one or more items: open fresh browser, navigate to edit page, search each, close."""
    body = request.json or {}
    book_url = body.get("book_url", "").strip()
    items = body.get("items", [])

    if not book_url or not items:
        return jsonify({"error": "book_url и items обязательны", "results": {}})

    log_q = queue.Queue()
    results = {}

    try:
        pw, ctx, page = _init_browser(log_q, headless=False, persistent=True)
    except Exception as e:
        return jsonify({"error": f"Не удалось запустить браузер: {e}", "results": {}})

    try:
        fetch_page(page, book_url, log_q, interactive=True)
        page.wait_for_timeout(2000)

        # Determine author surname BEFORE navigating away from book page
        author_surname = ""
        try:
            author_el = page.locator("a[href*='/author/']").first
            if author_el.is_visible(timeout=1000):
                a_text = author_el.text_content() or ""
                parts = a_text.strip().split()
                if parts:
                    author_surname = parts[-1]
        except Exception:
            pass

        # Navigate to content edit page — same as run_content_search
        pencil = page.locator(
            "li.bc-info__item_with_sections a[href*='contents']"
        ).first
        try:
            if pencil.is_visible(timeout=3000):
                pencil.click()
                page.wait_for_timeout(3000)
        except Exception:
            pass

        def _close_popup():
            try:
                page.locator("a.a-close").first.click(timeout=2000)
            except Exception:
                page.evaluate(
                    "var e=document.getElementById('content0');if(e)e.innerHTML='';"
                )
            page.wait_for_timeout(500)

        # Clear any existing content form
        try:
            _close_popup()
        except Exception:
            pass

        for item in items:
            idx = item.get("idx")
            search_title = item.get("search_title", "").strip()
            score_title = item.get("score_title", search_title).strip()
            item_author = item.get("author", "")
            item_translator = item.get("translator", "")

            if not search_title:
                results[str(idx)] = {"options": [], "best_match": None}
                continue

            try:
                page.locator("#content-add").click()
                page.wait_for_timeout(1500)

                page.locator("input[name='content\\[is_section\\]'][value='0']").check()
                page.wait_for_timeout(1000)

                search_inp = page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(search_title.replace("ё", "е").replace("Ё", "Е"))
                page.wait_for_timeout(300)

                page.locator("#searchbtn").click()
                page.wait_for_timeout(3000)

                filter_author = ""
                if item_author:
                    parts = item_author.split()
                    filter_author = parts[-1] if parts else ""
                elif author_surname:
                    filter_author = author_surname

                options_list = []
                try:
                    page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    opts = page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    )
                    opt_count = opts.count()

                    for oi in range(min(opt_count, 8)):
                        txt = (opts.nth(oi).text_content() or "").strip()
                        val = opts.nth(oi).get_attribute("data-value") or ""
                        sc = _score_content_option(
                            txt, score_title, filter_author, item_translator
                        )
                        options_list.append({"text": txt, "value": val, "score": sc})

                    options_list.sort(key=lambda x: -x["score"])
                except Exception:
                    pass

                _close_popup()

                best = options_list[0] if options_list else None
                # If author filter set but best has no author match, reject
                if best and filter_author and best["score"] < 1000:
                    best = None
                # Global minimum: reject obviously bad matches
                if best and best["score"] < 0:
                    best = None
                results[str(idx)] = {
                    "options": options_list[:5],
                    "best_match": best,
                }

            except Exception:
                results[str(idx)] = {"options": [], "best_match": None}
                try:
                    _close_popup()
                except Exception:
                    pass

    except Exception as e:
        return jsonify({"error": str(e), "results": results})
    finally:
        try:
            ctx.close()
        except Exception:
            pass
        try:
            pw.stop()
        except Exception:
            pass

    return jsonify({"results": results})


def run_load_content(book_url, log_queue, result_holder, cancel_event):
    """Background task: load existing content from book page + dump editing page."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put("[*] Запускаю браузер...")
        sess.start(interactive=True)

        log_queue.put("[*] Загружаю содержание со страницы книги...")
        items = _parse_source_content(sess, book_url, log_queue, cancel_event)

        if cancel_event.is_set():
            log_queue.put("[!] Отменено")
            log_queue.put("__DONE__")
            return

        if not items:
            log_queue.put("[!] Содержание не найдено на странице книги")
            result_holder["items"] = []
            log_queue.put("__DONE__")
            return

        # Add required fields
        for it in items:
            it.setdefault("author", "")
            it.setdefault("score_title", it["search_title"])
            it.setdefault("translator", "")
            it.setdefault("original", it["title"])
            it.setdefault("work_id", "")
            it.setdefault("full_text", it["title"])
            # If not a work and not a separator → it's plain text
            if not it.get("is_work") and not it.get("is_separator"):
                it["is_text"] = True

        log_queue.put(f"[+] Загружено {len(items)} пунктов содержания")

        result_holder["items"] = items
        log_queue.put("[+] Готово!")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        result_holder["items"] = []
    finally:
        sess.close()

    log_queue.put("__DONE__")


@app.route("/load_active_content", methods=["POST"])
def load_active_content():
    """Start background task to load existing content from book page."""
    body = request.json or {}
    book_url = body.get("url", "").strip()

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400

    cleanup_old_tasks()
    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}
    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_load_content,
        args=(book_url, log_q, result, cancel_evt),
        daemon=True,
    )
    thread.start()
    return jsonify({"task_id": task_id})


@app.route("/update_content", methods=["POST"])
def start_update_content():
    """Delete all existing content items and re-fill with updated list."""
    body = request.json or {}
    book_url = body.get("url", "").strip()
    items = body.get("items", [])
    premod_results = body.get("premod_results", [])

    if not book_url or not RE_BOOK_URL.match(book_url.split("?")[0].split("#")[0]):
        return jsonify({"error": "Некорректный URL книги"}), 400
    if not items:
        return jsonify({"error": "Список пуст"}), 400

    cleanup_old_tasks()
    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}
    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    # Build final items using premod_results (same as fill_content)
    final_items = []
    for i, item in enumerate(items):
        fi = dict(item)
        if premod_results and i < len(premod_results):
            pr = premod_results[i]
            if pr.get("best_match"):
                fi["_premod_value"] = pr["best_match"].get("value", "")
                fi["_premod_text"] = pr["best_match"].get("text", "")
            # If item was searched but no match found → force add as text
            if pr.get("searched") and not pr.get("best_match"):
                fi["_force_text"] = True
        # For unchanged works with known work_id: use work_id as _premod_value
        # so the filler selects the exact same work instead of re-searching
        if not fi.get("_premod_value") and not fi.get("_force_text"):
            wid = fi.get("work_id", "")
            if wid and fi.get("is_work"):
                fi["_premod_value"] = wid
        final_items.append(fi)

    thread = threading.Thread(
        target=run_update_content,
        args=(book_url, final_items, log_q, result, cancel_evt),
        daemon=True,
    )
    thread.start()
    return jsonify({"task_id": task_id})


@app.route("/copy_content", methods=["POST"])
def start_copy_content():
    body = request.json or {}
    source_url = body.get("source_url", "").strip()
    target_url = body.get("target_url", "").strip()

    for label, url in [("источника", source_url), ("получателя", target_url)]:
        if not url or not RE_BOOK_URL.match(url.split("?")[0].split("#")[0]):
            return (
                jsonify(
                    {
                        "error": f"Некорректный URL книги-{label}. Формат: https://www.livelib.ru/book/1234567890-название"
                    }
                ),
                400,
            )

    cleanup_old_tasks()

    task_id = str(int(time.time() * 1000))
    log_q = queue.Queue()
    result = {}

    cancel_evt = threading.Event()
    tasks[task_id] = {
        "queue": log_q,
        "result": result,
        "cancel": cancel_evt,
        "created": time.time(),
    }

    thread = threading.Thread(
        target=run_copy_content,
        args=(source_url, target_url, log_q, result, cancel_evt),
        daemon=True,
    )
    thread.start()

    return jsonify({"task_id": task_id})


@app.route("/stream/<task_id>")
def stream(task_id):
    if task_id not in tasks:
        return "Task not found", 404

    def generate():
        log_q = tasks[task_id]["queue"]
        while True:
            try:
                msg = log_q.get(timeout=60)
                if msg == "__DONE__":
                    yield f"data: __DONE__\n\n"
                    break
                yield f"data: {msg}\n\n"
            except queue.Empty:
                yield f"data: [timeout]\n\n"
                break

    return Response(
        generate(),
        mimetype="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.route("/cancel/<task_id>", methods=["POST"])
def cancel_task(task_id):
    if task_id in tasks:
        tasks[task_id]["cancel"].set()
    return jsonify({"ok": True})


@app.route("/results/<task_id>")
def get_results(task_id):
    if task_id not in tasks:
        return jsonify({"error": "Task not found"}), 404
    result = tasks[task_id]["result"]
    return jsonify(result)


# ===== FUN FACTS =====

FUN_FACTS = [
    (
        "\U0001f4da",
        "Самая длинная книга — «В поисках утраченного времени» Пруста: ~1,2 млн слов в 7 томах.",
    ),
    (
        "\U0001f30d",
        "Библия — самая переводимая книга: доступна на более чем 700 языках.",
    ),
    (
        "\U0001f4d6",
        "Слово «бестселлер» впервые появилось в 1889 году в газете The Kansas Times & Star.",
    ),
    (
        "\u270d\ufe0f",
        "Толстой переписывал «Войну и мир» вручную минимум 8 раз. Жена Софья помогала с перепиской.",
    ),
    ("\U0001f3f0", "В Британской библиотеке хранится более 170 миллионов экземпляров."),
    (
        "\U0001f4a1",
        "Агата Кристи — самый переводимый автор художественной литературы: 103 языка.",
    ),
    (
        "\U0001f4d5",
        "Первая печатная книга в России — «Апостол» Ивана Фёдорова, 1564 год.",
    ),
    ("\U0001f4ad", "Гоголь сжёг второй том «Мёртвых душ» за 10 дней до смерти."),
    (
        "\u23f3",
        "Средняя скорость чтения — 200–250 слов/мин, скорочтецы читают до 1000.",
    ),
    (
        "\U0001f4da",
        "Самая маленькая книга в мире — «Цветы четырёх сезонов» — 0,74 × 0,75 мм.",
    ),
    ("\u2615", "Пушкин писал «Евгения Онегина» 7 лет. Роман содержит 5541 строку."),
    (
        "\U0001f3a8",
        "Достоевский написал «Игрока» за 26 дней, диктуя стенографистке, на которой потом женился.",
    ),
    (
        "\U0001f9e0",
        "Чтение снижает стресс на 68% — эффективнее музыки или прогулки (Университет Сассекса).",
    ),
    (
        "\U0001f4dc",
        "«Дон Кихот» Сервантеса (1605) считается первым современным романом.",
    ),
    ("\U0001f989", "Гарри Поттер переведён на 80 языков. Продано более 500 млн копий."),
    (
        "\U0001f3b5",
        "Чехов говорил: «Краткость — сестра таланта». Его рассказы — эталон короткой прозы.",
    ),
    ("\U0001f30a", "Жюль Верн предсказал подводные лодки, видеосвязь и полёт на Луну."),
    ("\U0001f48e", "Самая дорогая книга — Codex Leicester да Винчи: $30,8 млн (1994)."),
    (
        "\U0001f4d6",
        "В Японии есть жанр «библиомистерия» — детективы в библиотеках и книжных.",
    ),
    (
        "\U0001f30f",
        "Финляндия — самая читающая страна: 17 книг из библиотеки на человека в год.",
    ),
    (
        "\U0001f4dd",
        "Бальзак выпивал до 50 чашек кофе в день во время написания «Человеческой комедии».",
    ),
    (
        "\U0001f56f\ufe0f",
        "Брэдбери написал «451 по Фаренгейту» за 9 дней на арендованной машинке в библиотеке.",
    ),
    (
        "\U0001f47b",
        "Кинг выбросил рукопись «Кэрри» в мусорку. Жена достала и убедила дописать.",
    ),
    (
        "\U0001f6a2",
        "Жюль Верн никогда не был под водой, но описал подводный мир с поразительной точностью.",
    ),
    (
        "\U0001f3ad",
        "Шекспир придумал более 1700 английских слов, включая «assassination» и «lonely».",
    ),
    (
        "\U0001f5fa\ufe0f",
        "Толкин потратил 12 лет на «Властелина колец» и создал для книги несколько языков.",
    ),
    (
        "\U0001f4da",
        "В Средневековье книги приковывали цепями к полкам — настолько они были ценны.",
    ),
    (
        "\U0001f4a1",
        "Маркес 18 месяцев не выходил из дома, пока писал «Сто лет одиночества».",
    ),
    (
        "\u2708\ufe0f",
        "Экзюпери написал «Маленького принца» в Нью-Йорке, тоскуя по оккупированной Франции.",
    ),
    (
        "\U0001f3af",
        "Набоков писал на карточках и хранил их в коробках из-под обуви. Так создана «Лолита».",
    ),
    (
        "\U0001f9d9",
        "Роулинг придумала Гарри Поттера в задержавшемся поезде Манчестер–Лондон.",
    ),
    (
        "\U0001f4d6",
        "Виктор Гюго написал «Отверженных» за 12 лет. Роман содержит 530 000 слов.",
    ),
    (
        "\U0001f3ad",
        "Марк Твен — первый автор, сдавший рукопись, напечатанную на пишущей машинке (1883).",
    ),
    (
        "\U0001f50d",
        "Конан Дойл хотел убить Шерлока Холмса, но читатели заставили его воскресить.",
    ),
    (
        "\U0001f3b6",
        "Пастернак получил Нобелевскую премию за «Доктора Живаго», но отказался под давлением.",
    ),
    (
        "\U0001f30c",
        "Айзек Азимов написал или редактировал более 500 книг за свою жизнь.",
    ),
    (
        "\u2764\ufe0f",
        "Джейн Остин писала романы тайком, прикрывая рукопись промокашкой при гостях.",
    ),
    (
        "\U0001f3f0",
        "Кафка завещал сжечь все свои рукописи. Друг Макс Брод не выполнил завещание.",
    ),
    ("\U0001f30a", "Хемингуэй переписывал финал «Прощай, оружие!» 47 раз."),
    (
        "\U0001f3ad",
        "Мольер умер на сцене во время исполнения своей же пьесы «Мнимый больной» (1673).",
    ),
    (
        "\U0001f4dc",
        "В Древнем Риме книги писались на свитках папируса длиной до 10 метров.",
    ),
    (
        "\U0001f9ea",
        "Мэри Шелли написала «Франкенштейна» в 18 лет, на спор с Байроном и мужем.",
    ),
    (
        "\U0001f30d",
        "«Маленький принц» — третья по переводимости книга: после Библии и «Дон Кихота».",
    ),
    (
        "\U0001f4a1",
        "Оруэлл написал «1984» на острове Джура, будучи тяжело больным туберкулёзом.",
    ),
    (
        "\u2615",
        "Вольтер выпивал до 40 чашек кофе и шоколада в день для стимуляции мозга.",
    ),
    ("\U0001f3a8", "Оскар Уайльд провёл 2 года в тюрьме, где написал «De Profundis»."),
    (
        "\U0001f4d6",
        "Диккенс публиковал романы еженедельными выпусками — прообраз современных сериалов.",
    ),
    (
        "\U0001f50e",
        "Эдгар По считается изобретателем детективного жанра — «Убийство на улице Морг» (1841).",
    ),
    (
        "\U0001f3af",
        "Мураками начал писать во время бейсбольного матча, когда его «осенило».",
    ),
    (
        "\U0001f4ad",
        "Булгаков сжёг первую версию «Мастера и Маргариты». «Рукописи не горят» — его фраза.",
    ),
    ("\U0001f30c", "Рэй Брэдбери боялся летать и никогда не водил машину."),
    (
        "\U0001f3b5",
        "Лермонтов написал «Героя нашего времени» в 25 лет, за год до гибели на дуэли.",
    ),
    (
        "\U0001f30a",
        "Джек Лондон писал по 1000 слов в день без исключений — даже в путешествиях.",
    ),
    ("\U0001f4dd", "Пруст работал по ночам в пробковой комнате, защищённой от шума."),
    (
        "\U0001f3f0",
        "В Александрийской библиотеке хранилось до 700 000 свитков. Она была уничтожена.",
    ),
    (
        "\U0001f9e0",
        "Чтение художественной литературы развивает эмпатию — доказано нейроучёными.",
    ),
    (
        "\u2708\ufe0f",
        "Экзюпери пропал без вести в 1944 году. Обломки его самолёта нашли лишь в 2004.",
    ),
    (
        "\U0001f3ad",
        "Данте написал «Божественную комедию» в изгнании из Флоренции. Он так и не вернулся.",
    ),
    (
        "\U0001f4dc",
        "Гутенберг напечатал Библию около 1455 года — начало эпохи книгопечатания.",
    ),
    (
        "\U0001f50d",
        "Умберто Эко собрал библиотеку в 50 000 томов и говорил, что не прочёл и трети.",
    ),
    (
        "\U0001f3b6",
        "Тургенев и Толстой поссорились так, что чуть не стрелялись на дуэли.",
    ),
    (
        "\U0001f30f",
        "В Норвегии каждая изданная книга рассылается в 1000 библиотек бесплатно.",
    ),
    (
        "\U0001f4a1",
        "Харпер Ли написала всего один роман — «Убить пересмешника» — и стала классиком.",
    ),
    (
        "\U0001f9ea",
        "Кэрролл был математиком и придумал «Алису» для дочери друга на прогулке.",
    ),
    (
        "\u2764\ufe0f",
        "Шарлотта Бронте опубликовала «Джейн Эйр» под мужским псевдонимом Каррер Белл.",
    ),
    (
        "\U0001f4d5",
        "Самая издаваемая книга в СССР — «Мать» Горького. Тираж превысил 10 млн.",
    ),
    (
        "\U0001f4ad",
        "Набоков ловил бабочек — он был энтомологом и открыл несколько видов.",
    ),
    (
        "\U0001f30c",
        "Станислав Лем продал более 45 млн книг. «Солярис» переведён на 40+ языков.",
    ),
    (
        "\U0001f4da",
        "В древнем Египте писцы были элитой — освобождались от налогов и армии.",
    ),
    (
        "\U0001f56f\ufe0f",
        "Рукопись «Алисы в Стране чудес» продана на аукционе за $1,5 млн.",
    ),
    (
        "\u2615",
        "Борхес, ослепнув, продолжал руководить Национальной библиотекой Аргентины.",
    ),
    (
        "\U0001f4dd",
        "Бабель переписывал рассказы до 20 раз, стремясь к идеальной краткости.",
    ),
    (
        "\U0001f30a",
        "Сименон написал более 400 романов, иногда завершая книгу за 11 дней.",
    ),
    (
        "\U0001f48e",
        "Первое издание «Алисы в Стране чудес» (1865) стоит сейчас более $3 млн.",
    ),
    (
        "\U0001f3ad",
        "Хемингуэй работал стоя — у него был специальный стоячий стол для письма.",
    ),
    (
        "\U0001f9e0",
        "Регулярно читающие живут на 2 года дольше — Йельское исследование, 3635 участников.",
    ),
    (
        "\U0001f50e",
        "Конан Дойл был врачом. К нему не пришёл ни один пациент — и он начал писать.",
    ),
    (
        "\U0001f3b5",
        "Ахматова заучивала стихи наизусть во время репрессий, боясь обысков.",
    ),
    (
        "\U0001f5fa\ufe0f",
        "Толкин и К.С. Льюис были друзьями и членами литературного клуба «Инклинги».",
    ),
    (
        "\U0001f30d",
        "«Тысяча и одна ночь» складывалась веками из персидских, арабских и индийских источников.",
    ),
    (
        "\U0001f4d5",
        "Первый книжный магазин в мире открылся в Лиссабоне в 1732 году — Livraria Bertrand.",
    ),
    (
        "\U0001f30c",
        "Азимов придумал слово «робототехника» (robotics) в рассказе 1941 года.",
    ),
    (
        "\U0001f4da",
        "Китай изобрёл бумагу около 105 года н.э. До этого писали на бамбуке и шёлке.",
    ),
    (
        "\U0001f47b",
        "Мэри Шелли хранила сердце мужа Перси в письменном столе до конца жизни.",
    ),
    ("\U0001f3af", "Стивен Кинг пишет по 2000 слов каждый день, включая Рождество."),
    (
        "\U0001f4dd",
        "Толстой в старости отказался от авторских прав на все свои произведения.",
    ),
    ("\U0001f3f0", "В средневековой Ирландии за кражу книги могли казнить."),
    (
        "\U0001f50d",
        "Агата Кристи работала фармацевтом — поэтому так хорошо разбиралась в ядах.",
    ),
    (
        "\U0001f30a",
        "Буковски начал публиковаться только в 49 лет, а до этого 20 лет работал на почте.",
    ),
    (
        "\U0001f4d6",
        "В Исландии в канун Рождества дарят книги и читают их вечером — «jólabókaflóð».",
    ),
    (
        "\U0001f48e",
        "Первое издание «Великого Гэтсби» провалилось. Фицджеральд умер, считая себя неудачником.",
    ),
    (
        "\U0001f4da",
        "За жизнь среднестатистический человек успевает прочитать около 4600 книг.",
    ),
    (
        "\u23f3",
        "Средний россиянин читает 7,1 книги в год — выше среднемирового показателя.",
    ),
    (
        "\U0001f30f",
        "В Аргентине больше книжных на душу населения, чем в любой другой стране.",
    ),
    (
        "\U0001f4a1",
        "Сервантес и Шекспир умерли в один день — 23 апреля 1616 года (по разным календарям).",
    ),
    (
        "\U0001f3ad",
        "Диккенс всегда спал головой на север — верил, что это улучшает творчество.",
    ),
    (
        "\U0001f4d6",
        "Достоевский проиграл в рулетку деньги за «Игрока» — роман, написанный о рулетке.",
    ),
    (
        "\U0001f3b5",
        "Марк Твен родился в год кометы Галлея (1835) и умер при её следующем появлении (1910).",
    ),
    (
        "\U0001f30c",
        "Филип Дик написал 44 романа и вдохновил фильмы от «Бегущего по лезвию» до «Матрицы».",
    ),
    (
        "\u2615",
        "Бальзак описал 2472 персонажа в «Человеческой комедии» — некоторые кочуют между романами.",
    ),
    (
        "\U0001f3f0",
        "Книги Гарри Поттера запрещались в некоторых школах США за «пропаганду колдовства».",
    ),
    ("\U0001f4da", "В Средние века одна книга стоила как стадо коров или целый дом."),
    (
        "\U0001f48e",
        "Рукописная Библия Гутенберга оценивается в $25–35 млн. Сохранилось 49 экземпляров.",
    ),
    (
        "\U0001f3af",
        "Маркес начал «Сто лет одиночества» с фразы, которую обдумывал 15 лет.",
    ),
    (
        "\U0001f30a",
        "Мелвилл при жизни продал лишь 3000 экземпляров «Моби Дика». Славу книга обрела в 1920-х.",
    ),
    (
        "\U0001f4dc",
        "Первый известный автор — жрица Энхедуанна из Шумера (2285 до н.э.).",
    ),
    (
        "\U0001f3a8",
        "Гюго отправил издателю письмо: «?». Тот ответил: «!». Книга продавалась отлично.",
    ),
    (
        "\U0001f9ea",
        "Мэри Шелли придумала «Франкенштейна» после кошмарного сна — в «год без лета» (1816).",
    ),
    (
        "\U0001f4d5",
        "Чехов был врачом и говорил: «Медицина — моя законная жена, а литература — любовница».",
    ),
    (
        "\U0001f4a1",
        "Роулинг была отвергнута 12 издательствами, прежде чем Bloomsbury взялся за Поттера.",
    ),
    (
        "\U0001f3b6",
        "Воннегут присвоил каждому сюжету форму графика — от «Золушки» до «Кафки».",
    ),
    (
        "\U0001f50e",
        "В XIX веке в Англии отравления мышьяком выросли после популярности детективов.",
    ),
    (
        "\U0001f3f0",
        "Птолемей III брал книги «в аренду» у Афин и возвращал копии, оставляя оригиналы.",
    ),
    (
        "\U0001f30c",
        "Артур Кларк предсказал геостационарные спутники связи в 1945 — за 12 лет до спутника.",
    ),
    (
        "\u2615",
        "В Вене есть «литературные кафе», где Фрейд, Цвейг и Музиль обсуждали произведения.",
    ),
    (
        "\U0001f3ad",
        "Уайльд на таможне США заявил: «Мне нечего декларировать, кроме моей гениальности».",
    ),
    (
        "\U0001f9e0",
        "Чтение перед сном улучшает качество сна на 42% по сравнению с экранами.",
    ),
    (
        "\U0001f3af",
        "Дэн Браун висит вниз головой на тренажёре, чтобы стимулировать вдохновение.",
    ),
    (
        "\U0001f4ad",
        "Кинг настолько боялся клоунов, что написал «Оно» — роман о клоуне из канализации.",
    ),
    (
        "\U0001f4d5",
        "Библиотека Тринити-колледжа хранит Келлскую книгу (800 г. н.э.) — шедевр средневековья.",
    ),
    (
        "\U0001f4dc",
        "Самый длинный роман на русском — «Тихий Дон» Шолохова: ~1500 страниц.",
    ),
    ("\U0001f30f", "В Исландии 1 из 10 жителей опубликует книгу хотя бы раз в жизни."),
    (
        "\U0001f4a1",
        "Хемингуэй поспорил, что напишет рассказ в 6 слов: «For sale: baby shoes, never worn».",
    ),
    ("\U0001f50d", "Шерлок Холмс — самый экранизируемый персонаж: 250+ фильмов."),
    (
        "\U0001f3b5",
        "Бродский сочинял стихи, работая кочегаром, грузчиком и санитаром в морге.",
    ),
    (
        "\u2764\ufe0f",
        "Переписка Чехова с Ольгой Книппер — один из самых трогательных эпистолярных романов.",
    ),
    (
        "\U0001f3f0",
        "В средневековых монастырях переписчик за год мог скопировать лишь 3–4 книги.",
    ),
    (
        "\U0001f30c",
        "Лем предсказал интернет, электронные книги и виртуальную реальность в 1960-х.",
    ),
    (
        "\U0001f4d6",
        "В XVIII веке романы считались вредными для женщин — врачи предостерегали от чтения.",
    ),
    (
        "\U0001f3ad",
        "Чехов: «Если в первом акте на стене висит ружьё, в последнем оно должно выстрелить».",
    ),
    (
        "\U0001f4dd",
        "Кафка просил друга уничтожить его произведения. Благодаря неповиновению мы знаем Кафку.",
    ),
    (
        "\U0001f9e0",
        "Мозг при чтении активирует те же зоны, что и при реальном переживании событий.",
    ),
    ("\U0001f4da", "Маяковский читал стихи так громко, что у соседей тряслись стены."),
    (
        "\U0001f3af",
        "Капоте утверждал, что написал «Хладнокровное убийство» по памяти, без диктофона.",
    ),
    (
        "\U0001f3b6",
        "Есенин написал последнее стихотворение кровью: «До свиданья, друг мой, до свиданья».",
    ),
    (
        "\U0001f30d",
        "Самая переводимая авторская книга — «Маленький принц»: 382 языка и диалекта.",
    ),
    (
        "\U0001f4dc",
        "«Эпос о Гильгамеше» — старейшее литературное произведение: ~2100 год до н.э.",
    ),
    (
        "\U0001f47b",
        "По женился на 13-летней кузине. Он умер при загадочных обстоятельствах в 40 лет.",
    ),
    (
        "\U0001f4d6",
        "В Южной Корее есть «книжные кафе» — библиотеки, где можно читать за чашкой кофе.",
    ),
    (
        "\U0001f3b6",
        "Высоцкий не был официально признан поэтом — его не принимали в Союз писателей.",
    ),
    (
        "\U0001f9d9",
        "Ле Гуин придумала мир Земноморья раньше, чем Толкин стал популярен в Америке.",
    ),
    (
        "\U0001f3a8",
        "Тютчев не считал себя поэтом и относился к стихам как к несерьёзному хобби.",
    ),
    (
        "\U0001f4ad",
        "Островский диктовал «Как закалялась сталь», будучи слепым и парализованным.",
    ),
    ("\U0001f4d5", "Первая публичная библиотека открылась в Риме в 39 году до н.э."),
    (
        "\U0001f48e",
        "«Птицы» Аристофана (414 до н.э.) — одна из первых утопий в мировой литературе.",
    ),
    (
        "\U0001f30a",
        "«Моби Дик» начинается знаменитой фразой «Call me Ishmael» — три слова стали культурным кодом.",
    ),
    (
        "\U0001f4da",
        "Слово «роман» происходит от старофранцузского «romanz» — «на народном языке».",
    ),
    ("\U0001f3a8", "Пикассо иллюстрировал книги Овидия, Бальзака и Аристофана."),
    (
        "\U0001f4dc",
        "В Древней Греции авторы соревновались в трагедиях — это был чемпионат среди драматургов.",
    ),
]


@app.route("/api/fun-fact")
def api_fun_fact():
    """Return a random literary fun fact."""
    icon, text = random.choice(FUN_FACTS)
    return jsonify({"icon": icon, "text": text})


# ===== SAVED RESULTS =====


@app.route("/saved")
def list_saved():
    """List all saved results (metadata only)."""
    items = []
    for fname in os.listdir(SAVED_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(SAVED_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            items.append(
                {
                    "id": data["id"],
                    "name": data.get("name", ""),
                    "url": data.get("url", ""),
                    "mode": data.get("mode", "editions"),
                    "edition_count": len(data.get("editions", [])),
                    "created_at": data.get("created_at", ""),
                    "updated_at": data.get("updated_at", ""),
                }
            )
        except Exception:
            continue
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return jsonify(items)


@app.route("/save", methods=["POST"])
def save_results():
    """Save or update parsed results."""
    body = request.json
    editions = body.get("editions", [])
    save_id = body.get("id") or str(int(time.time() * 1000))
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    created_at = now
    old_data = {}
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                old_data = json.load(f)
            created_at = old_data.get("created_at", now)
        except Exception:
            pass

    # For new saves, editions are required
    if not editions and not old_data:
        return jsonify({"error": "Нет данных для сохранения"}), 400

    new_name = body.get("name", "").strip()
    record = {
        "id": save_id,
        "name": new_name or old_data.get("name", ""),
        "url": body.get("url", "") or old_data.get("url", ""),
        "mode": body.get("mode") or old_data.get("mode", "editions"),
        "editions": editions if editions else old_data.get("editions", []),
        "created_at": created_at,
        "updated_at": now,
    }
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)

    return jsonify({"id": save_id, "updated_at": now})


@app.route("/saved/<save_id>/rename", methods=["POST"])
def rename_saved(save_id):
    """Rename a saved result."""
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return jsonify({"error": "Не найдено"}), 404
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return jsonify({"ok": True})


@app.route("/saved/<save_id>")
def load_saved(save_id):
    """Load full saved result."""
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return jsonify({"error": "Не найдено"}), 404
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return jsonify(data)


@app.route("/saved/<save_id>", methods=["DELETE"])
def delete_saved(save_id):
    """Delete a saved result."""
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)
    return jsonify({"ok": True})


# ===== SAVED VISUALIZATIONS =====


@app.route("/viz/list")
def viz_list():
    """List all saved visualizations (metadata only)."""
    items = []
    for fname in os.listdir(VIZ_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(VIZ_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            items.append(
                {
                    "id": data["id"],
                    "name": data.get("name", ""),
                    "author_name": data.get("author_name", ""),
                    "source_url": data.get("source_url", ""),
                    "book_count": len(data.get("books", [])),
                    "created_at": data.get("created_at", ""),
                    "updated_at": data.get("updated_at", ""),
                }
            )
        except Exception:
            continue
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return jsonify(items)


@app.route("/viz/save", methods=["POST"])
def viz_save():
    """Save or update a visualization."""
    body = request.json
    books = body.get("books", [])
    save_id = body.get("id") or str(int(time.time() * 1000))
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    created_at = now
    old_data = {}
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                old_data = json.load(f)
            created_at = old_data.get("created_at", now)
        except Exception:
            pass

    if not books and not old_data:
        return jsonify({"error": "Нет данных для сохранения"}), 400

    new_name = body.get("name", "").strip()
    record = {
        "id": save_id,
        "name": new_name or old_data.get("name", ""),
        "author_name": body.get("author_name", "") or old_data.get("author_name", ""),
        "source_url": body.get("source_url", "") or old_data.get("source_url", ""),
        "books": books if books else old_data.get("books", []),
        "created_at": created_at,
        "updated_at": now,
    }
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)

    return jsonify({"id": save_id, "updated_at": now})


@app.route("/viz/<save_id>")
def viz_load(save_id):
    """Load full saved visualization."""
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return jsonify({"error": "Не найдено"}), 404
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return jsonify(data)


@app.route("/viz/<save_id>", methods=["DELETE"])
def viz_delete(save_id):
    """Delete a saved visualization."""
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)
    return jsonify({"ok": True})


@app.route("/viz/<save_id>/rename", methods=["POST"])
def viz_rename(save_id):
    """Rename a saved visualization."""
    body = request.json
    new_name = body.get("name", "").strip()
    if not new_name:
        return jsonify({"error": "Укажите название"}), 400
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return jsonify({"error": "Не найдено"}), 404
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return jsonify({"ok": True})


def run_with_tray(port):
    """Run Flask server with a system tray icon for clean shutdown."""
    import pystray
    from PIL import Image, ImageDraw

    # Create a simple book icon
    def create_icon_image():
        img = Image.new("RGB", (64, 64), "#6c5ce7")
        d = ImageDraw.Draw(img)
        # Book shape
        d.rectangle([12, 10, 52, 54], fill="#fff", outline="#4a3fb5", width=2)
        d.line([32, 10, 32, 54], fill="#4a3fb5", width=2)
        d.rectangle([14, 14, 30, 20], fill="#e4e6f0")
        d.rectangle([34, 14, 50, 20], fill="#e4e6f0")
        d.rectangle([14, 24, 30, 30], fill="#e4e6f0")
        d.rectangle([34, 24, 50, 30], fill="#e4e6f0")
        return img

    def open_browser(icon, item):
        webbrowser.open(f"http://127.0.0.1:{port}")

    def quit_app(icon, item):
        icon.stop()
        # Cancel all running parser tasks
        for tid, t in tasks.items():
            cancel_evt = t.get("cancel")
            if cancel_evt:
                cancel_evt.set()
        # Kill any remaining child processes (Playwright browsers, etc.)
        import signal

        try:
            os.kill(os.getpid(), signal.SIGTERM)
        except Exception:
            pass
        os._exit(0)

    icon = pystray.Icon(
        "LiveLibCompare",
        create_icon_image(),
        "LiveLib Compare",
        menu=pystray.Menu(
            pystray.MenuItem("Открыть в браузере", open_browser, default=True),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Остановить и выйти", quit_app),
        ),
    )

    # Start Flask in a background thread
    flask_thread = threading.Thread(
        target=lambda: app.run(host="127.0.0.1", port=port, threaded=True),
        daemon=True,
    )
    flask_thread.start()
    time.sleep(0.5)
    webbrowser.open(f"http://127.0.0.1:{port}")

    # Tray icon runs on main thread (required by Windows)
    icon.run()


if __name__ == "__main__":
    port = 5000
    is_exe = getattr(sys, "_MEIPASS", None) is not None
    if is_exe:
        run_with_tray(port)
    else:
        app.run(debug=True, port=port, threaded=True)
