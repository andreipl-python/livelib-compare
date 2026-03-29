"""
ContentEditor: unified class for all content editing operations on LiveLib.

Extracts shared logic (login, navigation, search, scoring, popup handling)
that was previously duplicated across run_content_filler, run_content_search,
run_update_content, and research_items.
"""

import os
import re
import time

from bs4 import BeautifulSoup


def _clean_search_query(title):
    """Clean a search title for LiveLib search input.

    Strips «», …/..., trailing punctuation — these confuse LiveLib search.
    """
    q = title.replace("ё", "е").replace("Ё", "Е")
    q = (
        q.replace("«", "")
        .replace("»", "")
        .replace('"', "")
        .replace("\u201c", "")
        .replace("\u201d", "")
    )
    q = q.replace("\u2026", " ").replace("...", " ")
    q = re.sub(r"\s+", " ", q).strip().strip(",;.:-!?")
    return q


from browser import (
    BrowserSession,
    close_browser,
    ensure_chromium,
    fetch_page,
    init_browser,
    _is_blocked_html,
)
from config import (
    BASE_URL,
    PW_PROFILE_DIR,
    RE_AUTHOR_HREF,
    get_credentials,
    send_telegram_notification,
)
from logging_system import log_info, log_error
from parsers import parse_source_content
from text_processing import score_content_option


_MATCH_PUNCT_RE = re.compile(
    r'[\-–—,;:!?\.…«»"\'\[\](){}\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb/]'
)


def _normalize_title_for_match(title):
    """Normalize title for fuzzy matching between source and existing content."""
    t = title.lower().replace("ё", "е")
    t = re.sub(r"^[-\u2014]{3,}", "", t)
    t = re.sub(r"[-\u2014]{3,}$", "", t)
    t = _MATCH_PUNCT_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def _is_substr_match(norm_a, norm_b):
    """Substring match with length ratio constraint (>=40% of longer)."""
    if len(norm_a) < 3 or len(norm_b) < 3:
        return False
    shorter, longer = sorted([norm_a, norm_b], key=len)
    if shorter not in longer:
        return False
    return len(shorter) / len(longer) >= 0.4


def _is_prefix_match(norm_a, norm_b):
    """Match if one normalized title starts with the other (min 8 chars)."""
    if len(norm_a) < 5 or len(norm_b) < 5:
        return False
    shorter, longer = sorted([norm_a, norm_b], key=len)
    if not longer.startswith(shorter):
        return False
    # Short prefix must be a meaningful portion (>= 30% of longer)
    return len(shorter) >= 8 or len(shorter) / len(longer) >= 0.3


def _word_overlap_match(norm_a, norm_b):
    """Check if two normalized titles match by word overlap (>=70% of shorter)."""
    words_a = set(w for w in norm_a.split() if len(w) >= 2)
    words_b = set(w for w in norm_b.split() if len(w) >= 2)
    if not words_a or not words_b:
        return False
    shorter = min(len(words_a), len(words_b))
    # For single-word titles: allow match if the word is long (>=6 chars)
    # and is contained in the other set
    if shorter == 1:
        common = words_a & words_b
        if common:
            word = next(iter(common))
            return len(word) >= 6
        return False
    overlap = len(words_a & words_b)
    return overlap / shorter >= 0.7


class ContentEditor:
    """Manages a persistent browser session for content editing on LiveLib."""

    def __init__(self, book_url, log_queue, cancel_event):
        self.book_url = book_url
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.pw = None
        self.ctx = None
        self.page = None
        self.author_surname = ""
        self._last_alert = [None]

    # ── Lifecycle ──

    def start(self):
        """Launch browser, handle DDoS, login, navigate to book page, extract author."""
        try:
            self.pw, self.ctx, _, self.page = init_browser(
                self.log_queue, headless=False, persistent=True
            )
        except Exception as e:
            self.log_queue.put(f"[!] Не удалось запустить браузер: {e}")
            return False

        def _on_dialog(dialog):
            self._last_alert[0] = dialog.message
            dialog.accept()

        self.page.on("dialog", _on_dialog)

        # Navigate to LiveLib
        self.log_queue.put("[*] Открываю livelib.ru...")
        self.page.goto(BASE_URL, timeout=60000, wait_until="domcontentloaded")
        self.page.wait_for_timeout(2000)

        # DDoS-Guard check
        if not self._wait_ddos_guard():
            return False

        # Login
        if not self._login():
            return False

        # Open book page
        self.log_queue.put("[*] Открываю страницу книги...")
        self.page.goto(self.book_url, timeout=60000, wait_until="domcontentloaded")
        self.page.wait_for_timeout(2000)

        if _is_blocked_html(self.page.content()):
            self.log_queue.put("[!] DDoS-Guard на странице книги...")
            if not self._wait_ddos_guard():
                return False

        # Extract author surname BEFORE navigating away
        self._extract_author()

        return True

    def close(self):
        """Close browser and Playwright."""
        close_browser(self.pw, self.ctx)
        self.pw = None
        self.ctx = None
        self.page = None

    # ── DDoS / Login ──

    def _wait_ddos_guard(self):
        """Wait for DDoS-Guard to clear. Returns True if cleared."""
        if not _is_blocked_html(self.page.content()):
            return True
        self.log_queue.put("[!] DDoS-Guard. Пройдите проверку в окне браузера...")
        t0 = time.time()
        while time.time() - t0 < 180:
            if self.cancel_event.is_set():
                return False
            self.page.wait_for_timeout(3000)
            if not _is_blocked_html(self.page.content()):
                return True
        self.log_queue.put("[!] Не удалось пройти DDoS-Guard")
        return False

    def _login(self):
        """Auto-login or wait for manual login. Returns True if logged in."""
        login_sel = self.page.locator(
            "a:has-text('Войти'), button:has-text('Войти')"
        ).first
        needs_login = False
        try:
            needs_login = login_sel.is_visible(timeout=5000)
        except Exception:
            pass

        if not needs_login:
            self.log_queue.put("[+] Уже авторизован")
            return True

        self.log_queue.put("[*] Вход на LiveLib...")
        login_sel.click()
        self.page.wait_for_timeout(2000)

        try:
            self.page.locator(
                "button:has-text('Войти по почте'), a:has-text('Войти по почте')"
            ).first.click()
        except Exception:
            self.page.get_by_text("Войти по почте или логину").click()
        self.page.wait_for_timeout(2000)

        try:
            pwd_input = self.page.locator("input[type='password']").first
            pwd_input.wait_for(state="visible", timeout=5000)
            all_inputs = self.page.locator("input[type='text'], input[type='email']")
            ll_login, ll_password = get_credentials()
            for i in range(all_inputs.count()):
                inp = all_inputs.nth(i)
                if inp.is_visible():
                    inp.fill(ll_login)
                    break
            pwd_input.fill(ll_password)
        except Exception as e:
            self.log_queue.put(f"[!] Ошибка заполнения формы: {e}")

        self.page.wait_for_timeout(500)
        try:
            self.page.locator(
                "button[type='submit']:has-text('Войти'), button:has-text('Войти')"
            ).last.click()
        except Exception:
            pass
        self.page.wait_for_timeout(4000)

        # Verify
        still_needs_login = False
        try:
            still_needs_login = self.page.locator(
                "a:has-text('Войти'), button:has-text('Войти')"
            ).first.is_visible(timeout=3000)
        except Exception:
            pass

        if still_needs_login:
            self.log_queue.put(
                "[!] Автоматический вход не удался. Войдите вручную (3 мин)..."
            )
            t0 = time.time()
            while time.time() - t0 < 180:
                if self.cancel_event.is_set():
                    return False
                self.page.wait_for_timeout(3000)
                try:
                    if not self.page.locator(
                        "a:has-text('Войти'), button:has-text('Войти')"
                    ).first.is_visible(timeout=1000):
                        break
                except Exception:
                    break

        self.log_queue.put("[+] Вход выполнен!")
        return True

    def _extract_author(self):
        """Extract author surname from the current book page."""
        try:
            html_tmp = self.page.content()
            soup_tmp = BeautifulSoup(html_tmp, "html.parser")
            for a in soup_tmp.find_all("a", href=RE_AUTHOR_HREF):
                name = a.get_text(strip=True)
                if name and len(name) > 2:
                    parts = name.split()
                    self.author_surname = parts[-1] if parts else ""
                    self.log_queue.put(f"[+] Автор: {name}")
                    return
        except Exception:
            pass
        if not self.author_surname:
            self.log_queue.put(
                "[!] Не удалось определить автора, скоринг будет без фильтра"
            )

    # ── Navigation ──

    def open_edit_page(self):
        """Navigate to content editing page. Returns True if successful."""
        self.log_queue.put("[*] Перехожу к редактированию содержания...")

        def _check():
            try:
                return self.page.locator(
                    "a:has-text('Добавить новый пункт'), "
                    "span:has-text('Добавить новый пункт')"
                ).first.is_visible(timeout=3000)
            except Exception:
                return False

        if _check():
            self.log_queue.put("[+] Страница редактирования содержания готова")
            return True

        # Click pencil icon
        try:
            pencil = self.page.locator(
                "li.bc-info__item_with_sections a[href*='contents']"
            ).first
            if pencil.is_visible(timeout=3000):
                pencil.click()
                self.page.wait_for_timeout(3000)
                if _check():
                    self.log_queue.put("[+] Открыто через карандаш в секции Содержание")
                    return True
        except Exception:
            pass

        # Fallback: manual
        self.log_queue.put("[!] Нажмите на карандашик рядом с 'Содержание' вручную...")
        t0 = time.time()
        while time.time() - t0 < 120:
            if self.cancel_event.is_set():
                return False
            self.page.wait_for_timeout(3000)
            if _check():
                self.log_queue.put("[+] Обнаружена страница редактирования")
                return True

        self.log_queue.put("[!] Время ожидания истекло")
        return False

    # ── Popup helpers ──

    def close_popup(self):
        """Close the content add/edit popup."""
        try:
            close_btn = self.page.locator("a.a-close")
            if close_btn.count() > 0 and close_btn.first.is_visible(timeout=500):
                close_btn.first.click(timeout=2000)
                self.page.wait_for_timeout(300)
        except Exception:
            pass
        # Force cleanup via JS — clear popup content, remove overlays
        # NOTE: do NOT set display:none — LiveLib JS needs the container visible
        self.page.evaluate(
            """(() => {
            var e = document.getElementById('content0');
            if (e) e.innerHTML = '';
            document.querySelectorAll('.fancybox-overlay, .fancybox-wrap, .fancybox-opened').forEach(
                el => { try { el.remove(); } catch(x){} }
            );
        })()"""
        )
        self.page.wait_for_timeout(300)

    def _wait_page_ready(self, timeout=5000):
        """Wait for content edit page to be interactive after save/reload."""
        try:
            self.page.locator("#content-add").wait_for(state="visible", timeout=timeout)
        except Exception:
            self.page.wait_for_timeout(1500)

    def add_as_text(self, display_title, retries=1, pages="", author=""):
        """Add content item as 'Не произведение' text. Returns True if added."""
        for attempt in range(retries + 1):
            try:
                self.page.locator(
                    "input[name='content\\[is_section\\]'][value='1']"
                ).check()
                self.page.wait_for_timeout(500)

                name_inp = self.page.locator("input[name='content\\[name\\]']")
                name_inp.wait_for(state="visible", timeout=3000)
                name_inp.fill(display_title)
                self.page.wait_for_timeout(300)

                # Fill or clear author field
                author_inp = self.page.locator("input[name='content\\[author\\]']")
                try:
                    if author_inp.is_visible(timeout=1000):
                        author_inp.fill(author if author else "")
                        self.page.wait_for_timeout(200)
                except Exception:
                    pass

                # Fill pages field if provided (e.g. "5-31")
                if pages:
                    try:
                        pages_input = self.page.locator(
                            "input[name='content\\[pages\\]'], "
                            "input[name='pages'], "
                            "#content-pages"
                        )
                        if pages_input.count() > 0 and pages_input.first.is_visible(
                            timeout=1000
                        ):
                            pages_input.first.fill(pages)
                            self.page.wait_for_timeout(300)
                    except Exception:
                        pass

                self._last_alert[0] = None
                self.page.locator("input[name='btn_save']").click()
                self.page.wait_for_timeout(1500)

                if self._last_alert[0] and "уже" in self._last_alert[0].lower():
                    self.log_queue.put("  [=] Уже в содержании, пропускаю")
                    self.close_popup()
                    return False
                # Wait for page to reload after successful save
                self._wait_page_ready(timeout=8000)
                return True
            except Exception as e:
                if attempt < retries:
                    self.log_queue.put(f"  [!] Повтор добавления текста: {e}")
                    try:
                        self.page.reload(timeout=10000)
                        self._wait_page_ready(timeout=8000)
                        self.page.locator("#content-add").click()
                        self.page.wait_for_timeout(1500)
                    except Exception:
                        pass
                else:
                    raise
        return False

    # ── Search & Score ──

    def get_filter_author(self, item_author=""):
        """Determine author filter: item-level or page-level.

        If item_author is empty, use page author (same author as book).
        If item_author matches page author, also use page author.
        If item_author is different, use item_author surname.
        """
        if not item_author:
            # No explicit author → same as page author → use page author
            return self.author_surname or ""
        parts = item_author.split()
        surname = parts[-1] if parts else ""
        if surname and self.author_surname:
            if surname.lower().replace("ё", "е") == self.author_surname.lower().replace(
                "ё", "е"
            ):
                return self.author_surname
        return surname

    def search_work(self, search_title):
        """Open popup, select 'Произведение', fill search, click 'Найти'."""
        self.page.locator("#content-add").click()
        try:
            self.page.locator(
                "input[name='content\\[is_section\\]'][value='0']"
            ).wait_for(state="visible", timeout=5000)
        except Exception:
            self.page.wait_for_timeout(1500)

        self.page.locator("input[name='content\\[is_section\\]'][value='0']").check()
        self.page.wait_for_timeout(500)

        search_inp = self.page.locator("#search-work")
        search_inp.wait_for(state="visible", timeout=5000)
        search_inp.click()
        search_inp.fill(_clean_search_query(search_title))
        self.page.wait_for_timeout(300)

        self.page.locator("#searchbtn").click()
        try:
            self.page.locator(
                "#result-work-holder span.select-option[data-value]"
                ":not([data-value='0'])"
            ).first.wait_for(state="attached", timeout=5000)
        except Exception:
            self.page.wait_for_timeout(1500)

    def _do_search_only(self, search_title):
        """Fill search field and click search (popup already open)."""
        search_inp = self.page.locator("#search-work")
        search_inp.wait_for(state="visible", timeout=5000)
        search_inp.click()
        search_inp.fill("")
        self.page.wait_for_timeout(200)
        search_inp.fill(_clean_search_query(search_title))
        self.page.wait_for_timeout(300)
        self.page.locator("#searchbtn").click()
        try:
            self.page.locator(
                "#result-work-holder span.select-option[data-value]"
                ":not([data-value='0'])"
            ).first.wait_for(state="attached", timeout=5000)
        except Exception:
            self.page.wait_for_timeout(1500)

    def collect_options(self, score_title, filter_author, translator=""):
        """Collect and score search result options. Returns sorted list of dicts."""
        options_list = []
        try:
            self.page.locator(
                "#result-work-holder span.select-option[data-value]"
                ":not([data-value='0'])"
            ).first.wait_for(state="attached", timeout=5000)

            opts = self.page.locator(
                "#result-work-holder span.select-option[data-value]"
                ":not([data-value='0'])"
            )
            opt_count = opts.count()

            for oi in range(min(opt_count, 8)):
                txt = (opts.nth(oi).text_content() or "").strip()
                val = opts.nth(oi).get_attribute("data-value") or ""
                sc = score_content_option(txt, score_title, filter_author, translator)
                options_list.append({"text": txt, "value": val, "score": sc})

            options_list.sort(key=lambda x: -x["score"])
        except Exception:
            pass
        return options_list

    def select_best(self, options_list, filter_author):
        """Select the best option from scored list, applying rejection rules.
        Returns the best option dict or None."""
        if not options_list:
            return None
        best = options_list[0]
        if filter_author and best["score"] < 1000:
            return None
        if best["score"] < 0:
            return None
        return best

    def click_option_and_save(self, target_value, retries=1, pages=""):
        """Click a specific option by data-value and save. Returns True if saved."""
        for attempt in range(retries + 1):
            opts = self.page.locator(
                "#result-work-holder span.select-option[data-value]"
                ":not([data-value='0'])"
            )
            opt_count = opts.count()
            target_idx = None
            for oi in range(opt_count):
                val = opts.nth(oi).get_attribute("data-value") or ""
                if val == target_value:
                    target_idx = oi
                    break

            if target_idx is None:
                return False

            try:
                self.page.locator("div.current-select-work").click()
                self.page.wait_for_timeout(500)
                opts.nth(target_idx).scroll_into_view_if_needed()
                opts.nth(target_idx).click(force=True)
                self.page.wait_for_timeout(800)

                # Fill pages field if provided (e.g. "15-66")
                if pages:
                    try:
                        pages_input = self.page.locator(
                            "input[name='content[pages]'], "
                            "input[name='pages'], "
                            "#content-pages"
                        )
                        if pages_input.count() > 0 and pages_input.first.is_visible(
                            timeout=1000
                        ):
                            pages_input.first.fill(pages)
                            self.page.wait_for_timeout(300)
                    except Exception:
                        pass

                self._last_alert[0] = None
                self.page.locator("input[name='btn_save']").click()
                self.page.wait_for_timeout(1500)

                if self._last_alert[0] and "уже" in self._last_alert[0].lower():
                    self.log_queue.put("  [=] Уже в содержании, пропускаю")
                    self.close_popup()
                    return False
                # Wait for page to reload after successful save
                self._wait_page_ready(timeout=8000)
                return True
            except Exception as e:
                if attempt < retries:
                    self.log_queue.put(f"  [!] Повтор: {e}")
                    try:
                        self.page.reload(timeout=10000)
                        self._wait_page_ready(timeout=8000)
                    except Exception:
                        pass
                else:
                    raise
        return False

    def search_and_score(
        self,
        search_title,
        score_title,
        filter_author,
        translator="",
        search_alt="",
        work_id="",
    ):
        """Unified search: open popup, search, score, fallback.

        Returns (options_list, best_option_or_None, winning_query).
        If best is found the popup is left OPEN with results visible
        so the caller can directly click_option_and_save without
        reopening.  If no match, popup is closed.
        """

        def _one_search(s_title):
            self.page.locator("#content-add").click()
            try:
                self.page.locator(
                    "input[name='content\\[is_section\\]'][value='0']"
                ).wait_for(state="visible", timeout=5000)
            except Exception:
                self.page.wait_for_timeout(1500)
            self.page.locator(
                "input[name='content\\[is_section\\]'][value='0']"
            ).check()
            self.page.wait_for_timeout(500)
            search_inp = self.page.locator("#search-work")
            search_inp.wait_for(state="visible", timeout=5000)
            search_inp.click()
            search_inp.fill(_clean_search_query(s_title))
            self.page.wait_for_timeout(300)
            self.page.locator("#searchbtn").click()
            try:
                self.page.locator(
                    "#result-work-holder span.select-option[data-value]"
                    ":not([data-value='0'])"
                ).first.wait_for(state="attached", timeout=5000)
            except Exception:
                self.page.wait_for_timeout(1500)

            ol = []
            try:
                opts = self.page.locator(
                    "#result-work-holder span.select-option[data-value]"
                    ":not([data-value='0'])"
                )
                opt_count = opts.count()
                for oi in range(min(opt_count, 8)):
                    txt = (opts.nth(oi).text_content() or "").strip()
                    val = opts.nth(oi).get_attribute("data-value") or ""
                    sc = score_content_option(
                        txt, score_title, filter_author, translator
                    )
                    ol.append({"text": txt, "value": val, "score": sc})
                ol.sort(key=lambda x: -x["score"])
            except Exception:
                pass

            b = ol[0] if ol else None
            if b and filter_author and b["score"] < 1000:
                b = None
            if b and b["score"] < 0:
                b = None
            return ol, b

        # Priority 0: if work_id known, try to find it directly after search
        winning_query = search_title
        options_list, best = _one_search(search_title)
        if work_id and not best:
            for o in options_list:
                if o["value"] == work_id:
                    best = o
                    break
        if best:
            # Leave popup open — caller will click_option_and_save directly
            return options_list, best, winning_query
        self.close_popup()

        # Fallback 1: alternative search term
        if search_alt:
            self.log_queue.put(f"  [~] Повтор с: {search_alt[:60]}")
            alt_options, alt_best = _one_search(search_alt)
            if alt_best:
                return alt_options, alt_best, search_alt
            self.close_popup()

        # Fallback 2: for short titles, prepend author surname
        if filter_author and len(search_title) <= 12 and not search_alt:
            retry_q = f"{filter_author} {search_title}"
            self.log_queue.put(f"  [~] Повтор с автором: {retry_q[:60]}")
            retry_options, retry_best = _one_search(retry_q)
            if retry_best:
                return retry_options, retry_best, retry_q
            self.close_popup()

        return options_list, None, winning_query

    def find_by_work_id(self, work_id):
        """Find option with matching work_id (data-value). Returns index or None."""
        opts = self.page.locator(
            "#result-work-holder span.select-option[data-value]"
            ":not([data-value='0'])"
        )
        opt_count = opts.count()
        for oi in range(opt_count):
            val = opts.nth(oi).get_attribute("data-value") or ""
            if val == work_id:
                return oi
        return None

    def select_option_by_index(self, idx, pages=""):
        """Select option by index, click save. Returns (success, text)."""
        opts = self.page.locator(
            "#result-work-holder span.select-option[data-value]"
            ":not([data-value='0'])"
        )
        sel_text = (opts.nth(idx).text_content() or "").strip()

        self.page.locator("div.current-select-work").click()
        self.page.wait_for_timeout(500)
        opts.nth(idx).scroll_into_view_if_needed()
        opts.nth(idx).click(force=True)
        self.page.wait_for_timeout(800)

        # Fill pages field if provided
        if pages:
            try:
                pages_input = self.page.locator(
                    "input[name='content\\[pages\\]'], "
                    "input[name='pages'], "
                    "#content-pages"
                )
                if pages_input.count() > 0 and pages_input.first.is_visible(
                    timeout=1000
                ):
                    pages_input.first.fill(pages)
                    self.page.wait_for_timeout(300)
            except Exception:
                pass

        self._last_alert[0] = None
        self.page.locator("input[name='btn_save']").click()
        self.page.wait_for_timeout(2000)

        if self._last_alert[0] and "уже" in self._last_alert[0].lower():
            self.log_queue.put("  [=] Уже в содержании, пропускаю")
            self.close_popup()
            return False, sel_text
        return True, sel_text

    # ── Read existing content rows ──

    def read_existing_rows(self):
        """Read content rows from the edit page. Returns list of dicts."""
        return self.page.evaluate(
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
                    if (workLink) { title = workLink.textContent.trim(); }
                    else if (titleTd) { title = titleTd.textContent.trim().replace(/\\n/g, ' ').replace(/\\s+/g, ' '); }
                    return { content_id: id, work_id: workId, title: title, is_section: !workLink, position: idx };
                });
            }
            """
        )

    def read_current_cids(self):
        """Read just the content_ids in current order."""
        return self.page.evaluate(
            """
            () => Array.from(document.querySelectorAll(
                '#content-table tr[name="drag_content"]'
            )).map(tr => tr.id.replace('content-tr', ''))
            """
        )


# ══════════════════════════════════════════════════════════════════════════════
# Background task functions (use ContentEditor internally)
# ══════════════════════════════════════════════════════════════════════════════


def _smart_merge_content(
    editor, works, existing_rows, log_queue, cancel_event, result_holder
):
    """Smart merge: compare source items with existing content, apply minimal changes.

    1. Fuzzy-match source items to existing rows by normalized title.
    2. KEEP items that match and source has no pages.
    3. REPLACE items that match but source has pages (delete old, add new with pages).
    4. ADD items not found in existing.
    5. DELETE existing items not matched by any source item.
    6. Reorder via drag-and-drop to match source order exactly.
    """
    log_queue.put(f"[*] На странице уже {len(existing_rows)} пунктов, сравниваю...")
    for er in existing_rows:
        tag = "Р" if er["is_section"] else "П"
        log_queue.put(f"  [{tag}] {er['title'][:60]} (cid={er['content_id']})")

    # ── PHASE 1: Match source items to existing rows ──
    used_cids = set()
    actions = []  # list of (action, source_item, matched_existing_row_or_None)

    for src_idx, item in enumerate(works):
        if isinstance(item, dict):
            src_title = item.get("search_title", "").strip()
            src_is_sep = item.get("is_separator", False)
            src_pages = item.get("pages", "")
        else:
            src_title = str(item).strip()
            src_is_sep = False
            src_pages = ""

        src_norm = _normalize_title_for_match(src_title)
        matched = None

        # Pass 1: same-type exact/substring/prefix/word-overlap match (preferred)
        for er in existing_rows:
            if er["content_id"] in used_cids:
                continue
            er_norm = _normalize_title_for_match(er["title"])
            if not er_norm or not src_norm:
                continue
            same_type = (src_is_sep and er["is_section"]) or (
                not src_is_sep and not er["is_section"]
            )
            if not same_type:
                continue
            if src_norm == er_norm:
                matched = er
                break
            if _is_substr_match(src_norm, er_norm):
                matched = er
                break
            if _is_prefix_match(src_norm, er_norm):
                matched = er
                break
            if _word_overlap_match(src_norm, er_norm):
                matched = er
                break

        # Pass 2: cross-type match (text ↔ section)
        if not matched:
            for er in existing_rows:
                if er["content_id"] in used_cids:
                    continue
                er_norm = _normalize_title_for_match(er["title"])
                if not er_norm or not src_norm:
                    continue
                if src_norm == er_norm:
                    matched = er
                    break
                if _is_substr_match(src_norm, er_norm):
                    matched = er
                    break
                if _is_prefix_match(src_norm, er_norm):
                    matched = er
                    break
                if _word_overlap_match(src_norm, er_norm):
                    matched = er
                    break

        if matched:
            log_queue.put(f"  [=] «{src_title[:40]}» ↔ «{matched['title'][:40]}»")
            used_cids.add(matched["content_id"])
            if src_pages:
                actions.append(("replace", item, matched))
            else:
                actions.append(("keep", item, matched))
        else:
            log_queue.put(
                f"  [?] Не найдено: «{src_title[:50]}» (norm: {src_norm[:40]})"
            )
            actions.append(("add", item, None))

    extra_items = [er for er in existing_rows if er["content_id"] not in used_cids]
    if extra_items:
        for er in extra_items:
            log_queue.put(f"  [i] Не в исходнике (останется): «{er['title'][:50]}»")

    kept = sum(1 for a, _, _ in actions if a == "keep")
    to_replace = sum(1 for a, _, _ in actions if a == "replace")
    to_add = sum(1 for a, _, _ in actions if a == "add")
    log_queue.put(
        f"\n[+] Результат сравнения: без изменений={kept}, "
        f"обновить(стр.)={to_replace}, добавить={to_add}, "
        f"не в исходнике={len(extra_items)}"
    )

    added_works = 0
    added_text = 0
    failed = 0

    if to_replace == 0 and to_add == 0:
        log_queue.put("[+] Содержание полностью совпадает, проверяю порядок...")
        # Skip to reorder phase
    else:
        # ── PHASE 2: Delete only items being replaced (need re-add with pages) ──
        replace_delete = [er for a, _, er in actions if a == "replace"]
        if replace_delete:
            log_queue.put(
                f"\n[*] Удаляю {len(replace_delete)} пунктов для обновления страниц..."
            )
            deleted = 0
            for er in replace_delete:
                if cancel_event.is_set():
                    log_queue.put("[!] Отменено")
                    log_queue.put("__DONE__")
                    return
                try:
                    del_url = (
                        f"https://www.livelib.ru/content/delete/{er['content_id']}"
                    )
                    log_queue.put(f"  [-] {er['title'][:60]}")
                    editor.page.goto(
                        del_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(1500)
                    deleted += 1
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка удаления {er['content_id']}: {e}")
            log_queue.put(f"[+] Удалено {deleted} пунктов")

            # Return to edit page
            try:
                if not editor.page.locator("#content-add").is_visible(timeout=3000):
                    edit_url = editor.book_url.rstrip("/") + "/contents"
                    editor.page.goto(
                        edit_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(2000)
            except Exception:
                edit_url = editor.book_url.rstrip("/") + "/contents"
                editor.page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                editor.page.wait_for_timeout(2000)

        # ── PHASE 3: Add new + replaced items ──
        items_to_add = [
            (i, item)
            for i, (action, item, _) in enumerate(actions)
            if action in ("add", "replace")
        ]

        added_works = 0
        added_text = 0
        failed = 0

        if items_to_add:
            log_queue.put(f"\n[*] Добавляю {len(items_to_add)} пунктов...")

        for _pos, item in items_to_add:
            if cancel_event.is_set():
                log_queue.put("[!] Отменено")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_work = item.get("is_work", True)
                is_text = item.get("is_text", False)
                item_work_id = item.get("work_id", "")
                item_pages = item.get("pages", "")
                score_title = item.get("score_title", search_title).strip()
                search_alt = item.get("search_alt", "").strip()
            else:
                search_title = str(item).strip()
                item_author = ""
                item_translator = ""
                is_separator = False
                is_work = True
                is_text = False
                item_work_id = ""
                item_pages = ""
                score_title = search_title
                search_alt = ""

            if not search_title:
                continue

            log_queue.put(f"  [+] {search_title[:60]}")

            try:
                # Ensure clean state before each item
                editor.close_popup()

                if is_separator:
                    editor.page.locator("#content-add").click()
                    editor.page.wait_for_timeout(1500)
                    sep_name = f"\u2014\u2014\u2014{search_title}\u2014\u2014\u2014"
                    try:
                        editor.add_as_text(sep_name, pages=item_pages)
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        editor.close_popup()
                    continue

                if not is_work or is_text:
                    editor.page.locator("#content-add").click()
                    editor.page.wait_for_timeout(1500)
                    try:
                        if editor.add_as_text(
                            search_title, pages=item_pages, author=item_author
                        ):
                            added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        editor.close_popup()
                    continue

                if item_work_id:
                    # Direct add by work_id — open popup here
                    editor.page.locator("#content-add").click()
                    editor.page.wait_for_timeout(1500)
                    editor.page.locator(
                        "input[name='content\\[is_section\\]'][value='0']"
                    ).check()
                    editor.page.wait_for_timeout(500)
                    search_inp = editor.page.locator("#search-work")
                    search_inp.wait_for(state="visible", timeout=5000)
                    search_inp.click()
                    search_inp.fill(_clean_search_query(search_title))
                    editor.page.wait_for_timeout(300)
                    editor.page.locator("#searchbtn").click()
                    editor.page.wait_for_timeout(3000)

                    wid_idx = editor.find_by_work_id(item_work_id)
                    if wid_idx is not None:
                        ok = editor.click_option_and_save(
                            item_work_id, pages=item_pages
                        )
                        if ok:
                            added_works += 1
                        else:
                            editor.close_popup()
                    else:
                        editor.close_popup()
                        editor.page.locator("#content-add").click()
                        editor.page.wait_for_timeout(1500)
                        try:
                            editor.add_as_text(
                                search_title, pages=item_pages, author=item_author
                            )
                            added_text += 1
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            failed += 1
                            editor.close_popup()
                else:
                    # Search + score — popup left open if best found
                    filter_author = editor.get_filter_author(item_author)
                    options_list, best, win_q = editor.search_and_score(
                        search_title,
                        score_title,
                        filter_author,
                        translator=item_translator,
                        search_alt=search_alt,
                    )
                    if best:
                        # Popup is already open with results — click directly
                        ok = editor.click_option_and_save(
                            best["value"], pages=item_pages
                        )
                        if ok:
                            added_works += 1
                        else:
                            editor.close_popup()
                    else:
                        # No matching work found — add as text
                        editor.page.locator("#content-add").click()
                        editor.page.wait_for_timeout(1500)
                        try:
                            editor.add_as_text(
                                search_title, pages=item_pages, author=item_author
                            )
                            added_text += 1
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            failed += 1
                            editor.close_popup()

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                failed += 1
                try:
                    editor.close_popup()
                except Exception:
                    pass

    # ── PHASE 4: Reorder via drag-and-drop ──
    if not cancel_event.is_set():
        log_queue.put("\n[*] Проверяю порядок строк...")
        current_rows = editor.read_existing_rows()

        # Build desired order: map each source item to a current content_id
        current_wid_map = {}
        current_title_map = {}
        for cr in current_rows:
            if cr["work_id"]:
                current_wid_map[cr["work_id"]] = cr["content_id"]
            norm_t = _normalize_title_for_match(cr["title"])
            if norm_t and norm_t not in current_title_map:
                current_title_map[norm_t] = cr["content_id"]

        current_cids_set = {cr["content_id"] for cr in current_rows}
        desired_cids = []
        used_reorder_cids = set()
        for action, item, matched_er in actions:
            if isinstance(item, dict):
                wid = item.get("work_id", "")
                stitle = item.get("search_title", "").strip()
                is_sep = item.get("is_separator", False)
            else:
                wid = ""
                stitle = str(item).strip()
                is_sep = False

            cid = None
            if action == "keep" and matched_er:
                cid = matched_er["content_id"]
                if cid not in current_cids_set:
                    cid = None

            if cid is None:
                if wid and wid in current_wid_map:
                    cid = current_wid_map[wid]
                if cid is None and stitle:
                    src_norm = _normalize_title_for_match(stitle)
                    # Exact match
                    if src_norm in current_title_map:
                        cid = current_title_map[src_norm]
                    # Separator with padding (old ---- and new ——— formats)
                    if cid is None and is_sep:
                        padded = _normalize_title_for_match(f"----{stitle}----")
                        if padded in current_title_map:
                            cid = current_title_map[padded]
                        else:
                            padded2 = _normalize_title_for_match(
                                f"\u2014\u2014\u2014{stitle}\u2014\u2014\u2014"
                            )
                            if padded2 in current_title_map:
                                cid = current_title_map[padded2]
                    # Fuzzy fallback: substr, prefix, word overlap
                    if cid is None and src_norm and len(src_norm) >= 3:
                        for ct_norm, ct_cid in current_title_map.items():
                            if ct_cid in used_reorder_cids:
                                continue
                            if _is_substr_match(src_norm, ct_norm):
                                cid = ct_cid
                                break
                            if _is_prefix_match(src_norm, ct_norm):
                                cid = ct_cid
                                break
                            if _word_overlap_match(src_norm, ct_norm):
                                cid = ct_cid
                                break

            if cid and cid not in used_reorder_cids:
                desired_cids.append(cid)
                used_reorder_cids.add(cid)

        # Insert extra items at their original relative positions
        # so they don't get pushed around during drag operations
        extra_cids = {er["content_id"] for er in extra_items}
        current_cids_list = [cr["content_id"] for cr in current_rows]
        for ecid in current_cids_list:
            if ecid not in extra_cids or ecid not in current_cids_set:
                continue
            # Find the last source cid that was before this extra item originally
            orig_pos = current_cids_list.index(ecid)
            insert_after = -1
            for p in range(orig_pos - 1, -1, -1):
                prev_cid = current_cids_list[p]
                if prev_cid in used_reorder_cids:
                    try:
                        insert_after = desired_cids.index(prev_cid)
                    except ValueError:
                        pass
                    break
            desired_cids.insert(insert_after + 1, ecid)
            used_reorder_cids.add(ecid)

        current_cids = [cr["content_id"] for cr in current_rows]

        if desired_cids == current_cids[: len(desired_cids)]:
            log_queue.put("[+] Порядок строк уже правильный")
        else:
            log_queue.put("[*] Переставляю строки в нужном порядке...")
            reorder_count = 0
            for target_pos, desired_cid in enumerate(desired_cids):
                if cancel_event.is_set():
                    break
                cur_cids = editor.read_current_cids()
                if target_pos >= len(cur_cids):
                    break
                if cur_cids[target_pos] == desired_cid:
                    continue
                try:
                    cur_pos = cur_cids.index(desired_cid)
                except ValueError:
                    continue
                try:
                    source = editor.page.locator(
                        f"#content-tr{desired_cid} .handle-drag-content"
                    )
                    target_cid = cur_cids[target_pos]
                    target = editor.page.locator(
                        f"#content-tr{target_cid} .handle-drag-content"
                    )
                    source.drag_to(target)
                    editor.page.wait_for_timeout(1000)
                    reorder_count += 1
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка перемещения: {e}")

            if reorder_count:
                log_queue.put(f"[+] Перемещено {reorder_count} строк")
            else:
                log_queue.put("[+] Перестановка не потребовалась")

    log_queue.put(f"\n[+] Умное обновление завершено!")
    log_queue.put(f"    Без изменений: {kept}")
    if to_replace:
        log_queue.put(f"    Обновлено (страницы): {to_replace}")
    if to_add:
        log_queue.put(f"    Добавлено: {to_add}")
    if extra_items:
        log_queue.put(f"    Не в исходнике (осталось): {len(extra_items)}")

    # Build merge report for UI visualization (line-by-line: source ↔ result)
    # Interleave extra items at their original positions relative to matched items
    extra_cids_set = {er["content_id"] for er in extra_items}
    extra_by_cid = {er["content_id"]: er for er in extra_items}
    orig_cid_order = [er["content_id"] for er in existing_rows]

    # Build map: matched_cid → list of extra cids that were between prev match and this
    # Walk original order, collect extras between matched items
    matched_cid_to_action_idx = {}
    for ai, (action, item, matched_er) in enumerate(actions):
        if matched_er:
            matched_cid_to_action_idx[matched_er["content_id"]] = ai

    # For each pair of consecutive matched items in original order,
    # collect extra items between them
    extras_before_action = {}  # action_index -> list of extra ers
    extras_at_end = []  # extras after the last matched item
    last_matched_ai = -1
    for cid in orig_cid_order:
        if cid in matched_cid_to_action_idx:
            last_matched_ai = matched_cid_to_action_idx[cid]
        elif cid in extra_cids_set:
            if last_matched_ai >= 0:
                extras_before_action.setdefault(last_matched_ai, []).append(
                    extra_by_cid[cid]
                )
            else:
                # Extra before any matched item — prepend
                extras_before_action.setdefault(-1, []).append(extra_by_cid[cid])

    # Check for extras after the very last matched item
    if last_matched_ai >= 0:
        last_matched_cid = None
        for ai, (action, item, matched_er) in enumerate(actions):
            if ai == last_matched_ai and matched_er:
                last_matched_cid = matched_er["content_id"]
        if last_matched_cid:
            after_last = False
            for cid in orig_cid_order:
                if cid == last_matched_cid:
                    after_last = True
                    continue
                if after_last and cid in extra_cids_set:
                    extras_at_end.append(extra_by_cid[cid])

    def _extra_row(er):
        return {
            "original": "",
            "site_title": er["title"],
            "action": "extra",
            "is_separator": er["is_section"],
            "is_text": False,
            "pages": "",
        }

    report_rows = []
    # Extras before any matched item
    for er in extras_before_action.get(-1, []):
        report_rows.append(_extra_row(er))

    for ai, (action, item, matched_er) in enumerate(actions):
        if isinstance(item, dict):
            original = item.get("original", "").strip()
            search_title = item.get("search_title", "").strip()
            is_sep = item.get("is_separator", False)
            is_text = item.get("is_text", False)
            pages = item.get("pages", "")
        else:
            original = str(item).strip()
            search_title = original
            is_sep = False
            is_text = False
            pages = ""
        if action in ("keep", "replace") and matched_er:
            site_title = matched_er["title"]
        else:
            site_title = search_title
        report_rows.append(
            {
                "original": original,
                "site_title": site_title,
                "action": action,
                "is_separator": is_sep,
                "is_text": is_text,
                "pages": pages,
            }
        )
        # Insert extras that were after this matched item in original order
        for er in extras_before_action.get(ai, []):
            report_rows.append(_extra_row(er))

    # Extras after the last matched item
    for er in extras_at_end:
        report_rows.append(_extra_row(er))

    result_holder["added_works"] = added_works
    result_holder["added_text"] = added_text
    result_holder["skipped"] = kept
    result_holder["failed"] = failed
    result_holder["merge_report"] = {
        "rows": report_rows,
        "kept": kept,
        "replaced": to_replace,
        "added": to_add,
        "extra": len(extra_items),
    }
    send_telegram_notification(
        f"✅ Умное обновление завершено\n"
        f"Без изменений: {kept}, обновлено: {to_replace}, "
        f"добавлено: {to_add}, не в исходнике: {len(extra_items)}"
    )
    log_queue.put("__DONE__")


def run_content_filler(
    book_url, works, log_queue, result_holder, cancel_event, clear_existing=False
):
    """Automate filling book contents on LiveLib via visible browser."""
    editor = ContentEditor(book_url, log_queue, cancel_event)
    try:
        if not editor.start():
            log_queue.put("__DONE__")
            return

        if not editor.open_edit_page():
            log_queue.put("__DONE__")
            return

        # ── SMART MERGE: compare source with existing content ──
        if not clear_existing:
            existing_rows = editor.read_existing_rows()
            if existing_rows:
                _smart_merge_content(
                    editor, works, existing_rows, log_queue, cancel_event, result_holder
                )
                editor.close()
                return

        # Clear existing content if requested
        if clear_existing:
            log_queue.put("[*] Удаляю существующие пункты содержания...")
            cleared = 0
            for _attempt in range(200):
                if cancel_event.is_set():
                    break
                del_links = editor.page.locator(
                    "a[href*='delete_content'], "
                    "a:has-text('удалить'), "
                    "a.content-delete, "
                    "a[onclick*='delete']"
                )
                count = del_links.count()
                if count == 0:
                    break
                editor._last_alert[0] = None
                try:
                    del_links.first.click(timeout=3000)
                    editor.page.wait_for_timeout(2000)
                    cleared += 1
                except Exception:
                    try:
                        editor.page.reload(timeout=10000)
                        editor.page.wait_for_timeout(2000)
                    except Exception:
                        break
            if cleared:
                log_queue.put(f"[+] Удалено {cleared} пунктов")

        log_queue.put(f"[*] Начинаю добавление {len(works)} пунктов...\n")

        added_works = 0
        added_text = 0
        skipped = 0
        failed = 0
        total = len(works)

        for idx, item in enumerate(works, 1):
            if cancel_event.is_set():
                log_queue.put("\n[!] Отменено пользователем")
                break

            if isinstance(item, dict):
                search_title = item.get("search_title", "").strip()
                display_title = item.get("title", search_title).strip()
                score_title = item.get("score_title", search_title).strip()
                search_alt = item.get("search_alt", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_work = item.get("is_work", True)
                is_text = item.get("is_text", False)
                item_work_id = item.get("work_id", "")
                item_pages = item.get("pages", "")
            else:
                search_title = str(item).strip()
                display_title = search_title
                score_title = search_title
                search_alt = ""
                item_author = ""
                item_translator = ""
                is_separator = False
                is_work = True
                is_text = False
                item_work_id = ""
                item_pages = ""

            if not search_title and not display_title:
                continue

            log_queue.put(f"[{idx}/{total}] {search_title}")

            try:
                if is_separator:
                    editor.page.locator("#content-add").click()
                    editor.page.wait_for_timeout(1500)
                    sep_name = f"\u2014\u2014\u2014{search_title}\u2014\u2014\u2014"
                    try:
                        if editor.add_as_text(sep_name, pages=item_pages):
                            added_text += 1
                        else:
                            skipped += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if not is_work or is_text:
                    editor.page.locator("#content-add").click()
                    editor.page.wait_for_timeout(1500)
                    try:
                        if editor.add_as_text(
                            search_title, pages=item_pages, author=item_author
                        ):
                            added_text += 1
                            pages_info = f" стр.{item_pages}" if item_pages else ""
                            author_info = f" ({item_author})" if item_author else ""
                            log_queue.put(
                                f"  [T] {search_title[:70]}{author_info}{pages_info}"
                            )
                        else:
                            skipped += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                found_work = False
                item_skipped = False

                if item_work_id:
                    # ── Direct add by work_id (copy scenario) ──
                    try:
                        editor.page.locator("#content-add").click()
                        editor.page.wait_for_timeout(1500)
                        editor.page.locator(
                            "input[name='content\\[is_section\\]'][value='0']"
                        ).check()
                        editor.page.wait_for_timeout(500)
                        search_inp = editor.page.locator("#search-work")
                        search_inp.wait_for(state="visible", timeout=5000)
                        search_inp.click()
                        search_inp.fill(_clean_search_query(search_title))
                        editor.page.wait_for_timeout(300)
                        editor.page.locator("#searchbtn").click()
                        editor.page.wait_for_timeout(3000)

                        wid_idx = editor.find_by_work_id(item_work_id)
                        if wid_idx is not None:
                            ok = editor.click_option_and_save(
                                item_work_id, pages=item_pages
                            )
                            if ok:
                                found_work = True
                                added_works += 1
                                pages_info = f" стр.{item_pages}" if item_pages else ""
                                log_queue.put(
                                    f"  [+] work/{item_work_id} {search_title[:60]}{pages_info}"
                                )
                            else:
                                item_skipped = True
                                skipped += 1
                        else:
                            log_queue.put(
                                f"  [-] work/{item_work_id} не найден в результатах"
                            )
                            editor.close_popup()
                    except Exception as e:
                        log_queue.put(f"  [!] Ошибка: {e}")
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

                    # Fallback: add as text if work_id not found
                    if not found_work and not item_skipped:
                        try:
                            editor.page.locator("#content-add").click()
                            editor.page.wait_for_timeout(1500)
                            if editor.add_as_text(
                                search_title, pages=item_pages, author=item_author
                            ):
                                added_text += 1
                                log_queue.put(f"  [T] {search_title[:80]}")
                            else:
                                skipped += 1
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            failed += 1
                            try:
                                editor.close_popup()
                            except Exception:
                                pass
                else:
                    # ── Search + score (autofill scenario, no work_id) ──
                    filter_author = editor.get_filter_author(item_author)

                    try:
                        options_list, best, win_q = editor.search_and_score(
                            search_title,
                            score_title,
                            filter_author,
                            translator=item_translator,
                            search_alt=search_alt,
                            work_id=item_work_id,
                        )

                        if best:
                            # Popup is already open with results — click directly
                            ok = editor.click_option_and_save(
                                best["value"], pages=item_pages
                            )
                            if ok:
                                found_work = True
                                added_works += 1
                                pages_info = f" стр.{item_pages}" if item_pages else ""
                                log_queue.put(f"  [+] {best['text'][:80]}{pages_info}")
                            else:
                                item_skipped = True
                                skipped += 1
                        elif options_list:
                            log_queue.put(
                                f"  [-] {len(options_list)} вариантов, но нет совпадения"
                            )
                        else:
                            log_queue.put(f"  [-] Ничего не найдено")

                    except Exception as e:
                        log_queue.put(f"  [!] Ошибка поиска: {e}")
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

                    if not found_work and not item_skipped:
                        try:
                            editor.page.locator("#content-add").click()
                            editor.page.wait_for_timeout(1500)
                            if editor.add_as_text(
                                search_title, pages=item_pages, author=item_author
                            ):
                                added_text += 1
                            else:
                                skipped += 1
                        except Exception as e2:
                            log_queue.put(f"  [!] Ошибка: {e2}")
                            failed += 1
                            try:
                                editor.close_popup()
                            except Exception:
                                pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                failed += 1
                try:
                    editor.close_popup()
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
        send_telegram_notification(
            f"✅ Заполнение завершено\n"
            f"Произведений: {added_works}, текст: {added_text}, пропущено: {skipped}, ошибок: {failed}"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        send_telegram_notification(f"❌ Ошибка заполнения: {e}")
        log_queue.put("__DONE__")
    finally:
        editor.close()


def run_content_search(
    book_url, works, log_queue, result_holder, cancel_event, task_id=None
):
    """Search all items on LiveLib without filling — for pre-moderation."""
    pw, _browser, _ctx, page = init_browser(log_queue, headless=False, persistent=True)
    try:
        log_queue.put("[*] Открываю страницу книги...")
        fetch_page(
            page, book_url, log_queue, interactive=True, cancel_event=cancel_event
        )
        page.wait_for_timeout(2000)

        # Extract author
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

        # Navigate to edit page
        def _check_edit_page():
            try:
                return page.locator("#content-add").is_visible(timeout=2000)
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
                    if edit_opened:
                        log_queue.put("[+] Открыто через карандаш в секции Содержание")
            except Exception:
                pass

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
                search_alt = item.get("search_alt", "").strip()
                item_author = item.get("author", "")
                item_translator = item.get("translator", "")
                is_separator = item.get("is_separator", False)
                is_text = item.get("is_text", False)
            else:
                search_title = str(item).strip()
                score_title = search_title
                search_alt = ""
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
                        "searched": False,
                    }
                )
                continue

            log_queue.put(f"[{idx}/{total}] {search_title}")

            # Author filter: always use author for scoring
            filter_author = ""
            if item_author:
                parts = item_author.split()
                surname = parts[-1] if parts else ""
                if surname and author_surname:
                    if surname.lower().replace(
                        "ё", "е"
                    ) == author_surname.lower().replace("ё", "е"):
                        filter_author = author_surname
                    else:
                        filter_author = surname
                elif surname:
                    filter_author = surname
            else:
                # No explicit author → same as page author → use page author
                filter_author = author_surname

            if filter_author:
                log_queue.put(f"  [debug] filter_author={filter_author}")

            def _do_search_and_score(s_title):
                """Search and score options. Returns (options_list, best)."""
                page.locator("#content-add").click()
                try:
                    page.locator(
                        "input[name='content\\[is_section\\]'][value='0']"
                    ).wait_for(state="visible", timeout=5000)
                except Exception:
                    page.wait_for_timeout(1500)

                page.locator("input[name='content\\[is_section\\]'][value='0']").check()
                page.wait_for_timeout(500)

                search_inp = page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                q = _clean_search_query(s_title)
                search_inp.fill(q)
                log_queue.put(f"  [debug] query='{q[:60]}'")
                page.wait_for_timeout(300)

                page.locator("#searchbtn").click()
                try:
                    page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)
                except Exception:
                    page.wait_for_timeout(1500)

                ol = []
                try:
                    opts = page.locator(
                        "#result-work-holder span.select-option[data-value]:not([data-value='0'])"
                    )
                    opt_count = opts.count()

                    for oi in range(min(opt_count, 8)):
                        txt = (opts.nth(oi).text_content() or "").strip()
                        val = opts.nth(oi).get_attribute("data-value") or ""
                        sc = score_content_option(
                            txt, score_title, filter_author, item_translator
                        )
                        ol.append({"text": txt, "value": val, "score": sc})
                        if oi < 3:
                            log_queue.put(
                                f"  [debug] opt{oi}: score={sc} " f"text={txt[:80]}"
                            )

                    ol.sort(key=lambda x: -x["score"])
                except Exception:
                    pass

                b = ol[0] if ol else None
                if b and filter_author and b["score"] < 1000:
                    b = None
                if b and b["score"] < 0:
                    b = None
                return ol, b

            try:
                options_list, best = _do_search_and_score(search_title)
                _close_popup()

                # Fallback: retry with alternative search term (subtitle included)
                if not best and search_alt:
                    log_queue.put(f"  [~] Повтор с: {search_alt[:60]}")
                    alt_options, alt_best = _do_search_and_score(search_alt)
                    _close_popup()
                    if alt_best:
                        options_list = alt_options
                        best = alt_best

                # Fallback: for short titles, retry with "author title"
                if (
                    not best
                    and filter_author
                    and len(search_title) <= 12
                    and not search_alt
                ):
                    retry_q = f"{filter_author} {search_title}"
                    log_queue.put(f"  [~] Повтор с автором: {retry_q[:60]}")
                    retry_options, retry_best = _do_search_and_score(retry_q)
                    _close_popup()
                    if retry_options:
                        options_list = retry_options
                        best = retry_best

                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "options": options_list[:5],
                        "best_match": best,
                        "searched": True,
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

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                search_results.append(
                    {
                        "idx": idx - 1,
                        "search_title": search_title,
                        "is_separator": False,
                        "options": [],
                        "best_match": None,
                        "searched": True,
                    }
                )
                try:
                    _close_popup()
                except Exception:
                    pass

        result_holder["search_results"] = search_results
        log_queue.put(f"\n[+] Поиск завершён: {len(search_results)} пунктов")
        send_telegram_notification(
            f"✅ Премодерация завершена: {len(search_results)} пунктов"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"\n[!] Критическая ошибка: {e}")
        send_telegram_notification(f"❌ Ошибка премодерации: {e}")
        log_queue.put("__DONE__")
    finally:
        close_browser(pw, _browser)


def run_update_content(book_url, items, log_queue, result_holder, cancel_event):
    """Update content with diff: keep unchanged, delete removed, add new, reorder."""
    editor = ContentEditor(book_url, log_queue, cancel_event)
    try:
        if not editor.start():
            log_queue.put("__DONE__")
            return

        if not editor.open_edit_page():
            log_queue.put("__DONE__")
            return

        # PHASE 1: Read existing rows
        log_queue.put("[*] Читаю текущее содержание на сайте...")
        existing_rows = editor.read_existing_rows()
        log_queue.put(f"[+] На сайте {len(existing_rows)} пунктов")
        for er in existing_rows:
            tag = "Р" if er["is_section"] else "П"
            log_queue.put(
                f"  [{tag}] {er['title'][:60]} (cid={er['content_id']}, wid={er['work_id']})"
            )

        # PHASE 2: Match
        log_queue.put("[*] Сравниваю с желаемым содержанием...")

        wid_to_existing = {}
        for er in existing_rows:
            if er["work_id"]:
                wid_to_existing[er["work_id"]] = er

        title_to_existing = {}
        for er in existing_rows:
            if er["is_section"]:
                norm = er["title"].strip().strip("-").strip()
                title_to_existing[norm.lower()] = er

        matched_content_ids = set()
        final_actions = []

        for item in items:
            if isinstance(item, dict):
                wid = item.get("work_id", "")
                is_sep = item.get("is_separator", False)
                is_txt = item.get("is_text", False)
                search_title = item.get("search_title", "").strip()
            else:
                wid = ""
                is_sep = False
                is_txt = False
                search_title = str(item).strip()

            item_wants_nonwork = is_sep or is_txt
            matched = None

            if wid and not item_wants_nonwork and wid in wid_to_existing:
                er = wid_to_existing[wid]
                if er["content_id"] not in matched_content_ids:
                    matched = er
                    matched_content_ids.add(er["content_id"])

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

        to_delete = [
            er for er in existing_rows if er["content_id"] not in matched_content_ids
        ]

        kept = sum(1 for a, _, _ in final_actions if a == "keep")
        to_add_count = sum(1 for a, _, _ in final_actions if a == "add")
        log_queue.put(
            f"[+] Без изменений: {kept}, добавить: {to_add_count}, удалить: {len(to_delete)}"
        )

        # PHASE 3: Delete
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
                    editor.page.goto(
                        del_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(1500)
                    deleted += 1
                except Exception as e:
                    log_queue.put(f"  [!] Ошибка удаления {er['content_id']}: {e}")

            log_queue.put(f"[+] Удалено {deleted} пунктов")

            # Return to edit page
            try:
                if not editor.page.locator("#content-add").is_visible(timeout=3000):
                    edit_url = book_url.rstrip("/") + "/contents"
                    editor.page.goto(
                        edit_url, timeout=30000, wait_until="domcontentloaded"
                    )
                    editor.page.wait_for_timeout(2000)
            except Exception:
                edit_url = book_url.rstrip("/") + "/contents"
                editor.page.goto(edit_url, timeout=30000, wait_until="domcontentloaded")
                editor.page.wait_for_timeout(2000)

        # PHASE 4: Add new items
        items_to_add = [
            (i, item)
            for i, (action, item, _) in enumerate(final_actions)
            if action == "add"
        ]

        added_works = 0
        added_text = 0
        failed = 0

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
                item_pages = item.get("pages", "")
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
                item_pages = ""

            if not search_title and not display_title:
                continue

            log_queue.put(f"[+] Добавляю: {search_title[:60]}")

            try:
                editor.page.locator("#content-add").click()
                editor.page.wait_for_timeout(1500)

                if is_separator:
                    sep_name = f"\u2014\u2014\u2014{search_title}\u2014\u2014\u2014"
                    try:
                        editor.add_as_text(sep_name, pages=item_pages)
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if is_text:
                    try:
                        editor.add_as_text(
                            search_title, pages=item_pages, author=item_author
                        )
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                if force_text:
                    try:
                        editor.add_as_text(
                            search_title, pages=item_pages, author=item_author
                        )
                        added_text += 1
                        log_queue.put(f"  [T] {search_title[:80]}")
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass
                    continue

                # Search for work
                editor.page.locator(
                    "input[name='content\\[is_section\\]'][value='0']"
                ).check()
                editor.page.wait_for_timeout(1000)

                search_inp = editor.page.locator("#search-work")
                search_inp.wait_for(state="visible", timeout=5000)
                search_inp.click()
                search_inp.fill(_clean_search_query(search_title))
                editor.page.wait_for_timeout(300)
                editor.page.locator("#searchbtn").click()
                editor.page.wait_for_timeout(3000)

                filter_author = editor.get_filter_author(item_author)
                found_work = False
                item_skipped = False

                try:
                    editor.page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    ).first.wait_for(state="attached", timeout=5000)

                    options = editor.page.locator(
                        "#result-work-holder span.select-option[data-value]"
                        ":not([data-value='0'])"
                    )
                    opt_count = options.count()

                    if opt_count > 0:
                        best_idx = None
                        target_wid = premod_value or item_work_id
                        if target_wid:
                            best_idx = editor.find_by_work_id(target_wid)

                        if best_idx is None:
                            scores = []
                            for oi in range(opt_count):
                                txt = options.nth(oi).text_content() or ""
                                sc = score_content_option(
                                    txt, score_title, filter_author, item_translator
                                )
                                scores.append((sc, oi, txt))
                            scores.sort(key=lambda x: -x[0])
                            bs, bi, bt = scores[0]
                            if filter_author and bs < 1000:
                                best_idx = None
                            elif bs < 0:
                                best_idx = None
                            else:
                                best_idx = bi

                        if best_idx is not None:
                            ok, sel_text = editor.select_option_by_index(
                                best_idx, pages=item_pages
                            )
                            if ok:
                                found_work = True
                                added_works += 1
                                log_queue.put(f"  [+] {sel_text[:80]}")
                            else:
                                item_skipped = True

                except Exception as e:
                    log_queue.put(f"  [!] Ошибка результатов: {e}")

                if not found_work and not item_skipped:
                    try:
                        editor.add_as_text(
                            search_title, pages=item_pages, author=item_author
                        )
                        added_text += 1
                    except Exception as e2:
                        log_queue.put(f"  [!] Ошибка: {e2}")
                        failed += 1
                        try:
                            editor.close_popup()
                        except Exception:
                            pass

            except Exception as e:
                log_queue.put(f"  [!] Ошибка: {e}")
                failed += 1
                try:
                    editor.close_popup()
                except Exception:
                    pass

        # PHASE 5: Reorder
        if (kept > 0 or added_works + added_text > 0) and not cancel_event.is_set():
            log_queue.put("\n[*] Проверяю порядок строк...")

            current_rows = editor.read_existing_rows()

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
                    wid = ""
                    if isinstance(item, dict):
                        wid = item.get("work_id", "") or item.get("_premod_value", "")
                        stitle = item.get("search_title", "").strip()
                    else:
                        stitle = str(item).strip()

                    cid = None
                    if wid and wid in current_wid_map:
                        cid = current_wid_map[wid]
                    if cid is None and stitle:
                        norm = stitle.strip().strip("-").strip().lower()
                        for try_key in [norm, f"----{norm}----"]:
                            if try_key in current_title_map:
                                cid = current_title_map[try_key]
                                break
                    if cid:
                        desired_cids.append(cid)

            current_cids = [cr["content_id"] for cr in current_rows]

            if desired_cids == current_cids[: len(desired_cids)]:
                log_queue.put("[+] Порядок строк уже правильный")
            else:
                log_queue.put("[*] Переставляю строки в нужном порядке...")
                reorder_count = 0
                for target_pos, desired_cid in enumerate(desired_cids):
                    if cancel_event.is_set():
                        break
                    cur_cids = editor.read_current_cids()
                    if target_pos >= len(cur_cids):
                        break
                    if cur_cids[target_pos] == desired_cid:
                        continue
                    try:
                        cur_pos = cur_cids.index(desired_cid)
                    except ValueError:
                        continue
                    try:
                        source = editor.page.locator(
                            f"#content-tr{desired_cid} .handle-drag-content"
                        )
                        target_cid = cur_cids[target_pos]
                        target = editor.page.locator(
                            f"#content-tr{target_cid} .handle-drag-content"
                        )
                        source.drag_to(target)
                        editor.page.wait_for_timeout(1000)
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
        send_telegram_notification(
            f"✅ Обновление содержания завершено\n"
            f"Без изменений: {kept}, удалено: {deleted}, произв.: {added_works}, текст: {added_text}, ошибок: {failed}"
        )
        log_queue.put("__DONE__")

    except Exception as e:
        log_queue.put(f"[!] Ошибка: {e}")
        send_telegram_notification(f"❌ Ошибка обновления: {e}")
        log_queue.put("__DONE__")
    finally:
        editor.close()


def run_load_content(book_url, log_queue, result_holder, cancel_event):
    """Background task: load existing content from book page."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put("[*] Запускаю браузер...")
        sess.start(interactive=True)

        log_queue.put("[*] Загружаю содержание со страницы книги...")
        items = parse_source_content(sess, book_url, log_queue, cancel_event)

        if cancel_event.is_set():
            log_queue.put("[!] Отменено")
            log_queue.put("__DONE__")
            return

        if not items:
            log_queue.put("[!] Содержание не найдено на странице книги")
            result_holder["items"] = []
            log_queue.put("__DONE__")
            return

        for it in items:
            it.setdefault("author", "")
            it.setdefault("score_title", it["search_title"])
            it.setdefault("translator", "")
            it.setdefault("original", it["title"])
            it.setdefault("work_id", "")
            it.setdefault("full_text", it["title"])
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


def run_copy_content(source_url, target_url, log_queue, result_holder, cancel_event):
    """Copy active content from source book to target book."""
    sess = BrowserSession(log_queue)
    try:
        log_queue.put("[*] Читаю содержание книги-источника...")
        sess.start(interactive=False)
        items = parse_source_content(sess, source_url, log_queue, cancel_event)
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
            if it.get("is_separator"):
                prefix = "[Р]"
            elif it.get("is_work") and it.get("work_id"):
                prefix = f"[П:work/{it['work_id']}]"
            elif it.get("is_work"):
                prefix = "[П]"
            else:
                prefix = "[Т]"
            pages_s = f" стр.{it['pages']}" if it.get("pages") else ""
            log_queue.put(f"  {i}. {prefix} {it['title']}{pages_s}")

        log_queue.put(f"\n[*] Заполняю содержание книги-получателя...")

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


def research_items_sync(book_url, items, log_queue):
    """Re-search one or more items synchronously. Returns results dict."""
    log_info(f"[research_items_sync] url={book_url} items={len(items)}")
    results = {}
    pw, _browser, _ctx, page = init_browser(log_queue, headless=False, persistent=True)

    try:
        fetch_page(page, book_url, log_queue, interactive=True)
        page.wait_for_timeout(2000)

        # Extract author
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

        # Navigate to edit page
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
                search_inp.fill(_clean_search_query(search_title))
                page.wait_for_timeout(300)

                page.locator("#searchbtn").click()
                page.wait_for_timeout(3000)

                # Author filter: always use author for scoring
                filter_author = ""
                if item_author:
                    parts = item_author.split()
                    surname = parts[-1] if parts else ""
                    if surname and author_surname:
                        if surname.lower().replace(
                            "ё", "е"
                        ) == author_surname.lower().replace("ё", "е"):
                            filter_author = author_surname
                        else:
                            filter_author = surname
                    elif surname:
                        filter_author = surname
                else:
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
                        sc = score_content_option(
                            txt, score_title, filter_author, item_translator
                        )
                        options_list.append({"text": txt, "value": val, "score": sc})
                        if oi < 3:
                            log_info(
                                f"[research] idx={idx} opt{oi}: score={sc} "
                                f"filter_author={filter_author} text={txt[:80]}"
                            )

                    options_list.sort(key=lambda x: -x["score"])
                except Exception:
                    pass

                _close_popup()

                best = options_list[0] if options_list else None
                if best and filter_author and best["score"] < 1000:
                    best = None
                if best and best["score"] < 0:
                    best = None
                log_info(
                    f"[research] idx={idx} result={'MATCH:'+best['text'][:60] if best else 'NONE'} "
                    f"opts={len(options_list)}"
                )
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

    except Exception:
        pass
    finally:
        close_browser(pw, _browser)

    return results
