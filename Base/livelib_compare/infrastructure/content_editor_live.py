"""Live browser adapter редактора содержания LiveLib (LLC-058).

Перенесено из монолитного `content_editor.py` без изменения поведения:
unified `ContentEditor` class (login/navigation/search/scoring/popup) и
matching helpers. Все DOM-операции и browser interaction живут здесь;
application workflows находятся в `livelib_compare.application.content_workflows`.
"""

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
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError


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
from livelib_compare.domain.scoring import score_content_option_detailed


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


class _WorkLocked(Exception):
    """Карточка произведения закрыта для правки модератором."""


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
        self.page_authors = []
        self.page_author_ids = {}
        self._verified_author_ids = set()
        self._warned_mismatch_authors = set()
        self.book_title = ""
        self._last_alert = [None]
        # для итогового отчёта: причина отказа и тревога последнего создания
        self.last_refusal = ""
        self.last_create_alert = ""
        self._content_check_removed = False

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

        # Navigate directly to the book page: login check выполняется по
        # sitewide header на любой странице, поэтому заход на главную —
        # лишняя полная загрузка страницы (~2-4 секунды на каждый worker)
        self.log_queue.put("[*] Открываю страницу книги...")
        self.page.goto(self.book_url, timeout=60000, wait_until="domcontentloaded")
        self.page.wait_for_timeout(2000)

        # DDoS-Guard check
        if not self._wait_ddos_guard():
            return False

        # Login
        if not self._login():
            return False

        # После интерактивного login страница могла измениться — возвращаемся
        # на страницу книги; если логин не требовался, уже на ней.
        # Сравнение по book id: canonical redirect нормализует slug в URL
        _m_target = re.search(r"/book/(\d+)", self.book_url or "")
        _m_current = re.search(r"/book/(\d+)", self.page.url or "")
        if not (_m_target and _m_current and _m_target.group(1) == _m_current.group(1)):
            self.page.goto(self.book_url, timeout=60000, wait_until="domcontentloaded")
            self.page.wait_for_timeout(2000)
            if not self._wait_ddos_guard():
                return False

        # Extract author surname BEFORE navigating away
        self._extract_author()

        return True

    def close(self):
        """Close browser and Playwright."""
        self.restore_content_check()
        close_browser(self.pw, self.ctx)
        self.pw = None
        self.ctx = None
        self.page = None

    # ── DDoS / Login ──

    def _wait_ddos_guard(self):
        """Wait for DDoS-Guard to clear. Returns True if cleared.

        JS-challenge иногда «засыпает»: страница проверки открыта, но авторазрешение
        не запускается — окно висит без движения (наблюдалось вживую 21.12.2026).
        Перезагрузка перезапускает challenge, и он проходит автоматически —
        поэтому каждые ~12 секунд блокировки делается reload-nudge (не более двух),
        прежде чем ждать ручного прохождения.
        """
        if not _is_blocked_html(self.page.content()):
            return True
        self.log_queue.put("[!] DDoS-Guard. Пройдите проверку в окне браузера...")
        t0 = time.time()
        nudges = 0
        last_nudge = time.time()
        while time.time() - t0 < 180:
            if self.cancel_event.is_set():
                return False
            self.page.wait_for_timeout(3000)
            if not _is_blocked_html(self.page.content()):
                return True
            if nudges < 2 and time.time() - last_nudge >= 12:
                nudges += 1
                last_nudge = time.time()
                self.log_queue.put("[*] Проверка не движется — перезагружаю страницу...")
                try:
                    self.page.reload(wait_until="domcontentloaded", timeout=30000)
                    self.page.wait_for_timeout(2000)
                except Exception:
                    pass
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
        """Extract author surname(s) from the current book page.

        Авторы извлекаются только из шапки книги (.bc-header): на странице
        множество посторонних /author/ ссылок из рекомендаций и подборок —
        для безавторных книг первая такая ссылка давала чужую фамилию
        в фильтр скоринга. Для многовторых сборников сохраняем всех авторов
        в page_authors — fallback-фильтр используется только когда автор один.
        """
        try:
            html_tmp = self.page.content()
            soup_tmp = BeautifulSoup(html_tmp, "html.parser")
            header = soup_tmp.select_one(".bc-header") or soup_tmp
            # название книги — языковое свидетельство для голосования языка
            # новых произведений (apply_book_title_lang_vote, 22.12.2026)
            try:
                h1 = soup_tmp.select_one("h1")
                self.book_title = h1.get_text(strip=True) if h1 else ""
            except Exception:
                self.book_title = ""
            authors = []
            for a in header.find_all("a", href=RE_AUTHOR_HREF):
                name = a.get_text(strip=True)
                if name and len(name) > 2 and name not in authors:
                    authors.append(name)
                    # id автора из href (/author/306754-ivan-naumenko) — нужен
                    # пост-верификации создания: серверная связка идёт по точному
                    # имени, и ошибка создаёт НОВОГО автора; сверка id созданного
                    # произведения с id автора книги ловит это сразу
                    mid = re.search(r"/author/(\d+)", a.get("href", ""))
                    self.page_author_ids[name] = mid.group(1) if mid else ""
            self.page_authors = authors
            if authors:
                parts = authors[0].split()
                self.author_surname = parts[-1] if parts else ""
                if len(authors) == 1:
                    self.log_queue.put(f"[+] Автор: {authors[0]}")
                else:
                    self.log_queue.put(
                        f"[+] Соавторы ({len(authors)}): "
                        f"{', '.join(authors[:5])}{'...' if len(authors) > 5 else ''}"
                    )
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

        def _add_visible():
            try:
                return self.page.locator(
                    "a:has-text('Добавить новый пункт'), "
                    "span:has-text('Добавить новый пункт')"
                ).first.is_visible(timeout=3000)
            except Exception:
                return False

        def _check():
            # с отметкой «Содержание проверено» кнопка добавления скрыта,
            # но страница та же: без этого ждали нажатия карандаша 2 минуты
            return self._content_check_state() == "on" or _add_visible()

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

    # ── Отметка «Содержание проверено» (28.12.2026) ──

    def _content_check_state(self):
        """on | off; пусто — на странице нет переключателя."""
        try:
            return self.page.evaluate(
                """() => {
                    const a = document.querySelector("a[onclick*='contents_check']");
                    return a ? (a.classList.contains('checked') ? 'on' : 'off') : '';
                }"""
            )
        except Exception:
            return ""

    def _switch_content_check(self, target):
        """Переключает отметку и подтверждает это перечитыванием страницы."""
        self._last_alert[0] = None
        m = re.search(r"/book/(\d+)", self.book_url or "")
        url = f"https://www.livelib.ru/book/{m.group(1)}/contents" if m else self.page.url
        for _ in range(2):
            try:
                self.page.goto(url, timeout=30000, wait_until="domcontentloaded")
                state = self._content_check_state()
                if state and state != target:
                    with self.page.expect_response("**/content/check", timeout=15000):
                        self.page.locator("a[onclick*='contents_check']").first.evaluate(
                            "e => e.click()"
                        )
                    self.page.wait_for_timeout(500)
                    self.page.goto(url, timeout=30000, wait_until="domcontentloaded")
                    state = self._content_check_state()
                if state == target:
                    self._wait_page_ready(timeout=8000)
                    return True
            except Exception as e:
                self._last_alert[0] = self._last_alert[0] or str(e).splitlines()[0]
        return False

    def remove_content_check(self):
        """Снимает отметку перед правкой. False — снять не удалось, править нельзя."""
        if self._content_check_state() != "on":
            return True
        self.log_queue.put("[*] Стоит отметка «Содержание проверено» — снимаю на время правки...")
        # запоминается до нажатия: сбой посередине тоже обязан вернуть отметку
        self._content_check_removed = True
        if self._switch_content_check("off"):
            self.log_queue.put("[+] Отметка снята, верну после заполнения")
            return True
        self.log_queue.put(
            "[!] Снять отметку «Содержание проверено» не удалось, содержание не менялось: "
            f"{self._last_alert[0] or 'сайт не подтвердил'}"
        )
        return False

    def restore_content_check(self):
        """Возвращает снятую отметку: restored | failed; пусто — не снималась."""
        if not self._content_check_removed or self.page is None:
            return ""
        self._content_check_removed = False
        if self._switch_content_check("on"):
            self.log_queue.put("[+] Отметка «Содержание проверено» возвращена")
            return "restored"
        self.log_queue.put(
            "[!] Вернуть отметку «Содержание проверено» не удалось — поставьте её вручную"
        )
        return "failed"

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

    def is_add_popup_open(self):
        """True если popup добавления пункта уже открыт и интерактивен."""
        try:
            return self.page.locator(
                "input[name='content\\[is_section\\]']"
            ).first.is_visible(timeout=500)
        except Exception:
            return False

    def ensure_add_popup(self):
        """Открывает popup добавления, если он ещё не открыт.

        Ключевой примитив оптимизации: popup переиспользуется между пунктами
        batch и между fallback-попытками поиска вместо close+reopen циклов —
        каждый такой цикл это лишние ~2 секунды и видимое пользователю
        открытие/закрытие окна. Returns True если popup готов к работе.
        """
        if self.is_add_popup_open():
            return True
        self.page.locator("#content-add").click()
        try:
            self.page.locator(
                "input[name='content\\[is_section\\]']"
            ).first.wait_for(state="visible", timeout=5000)
            return True
        except Exception:
            self.page.wait_for_timeout(1500)
            return self.is_add_popup_open()

    def _reset_popup_after_save(self):
        """Закрывает popup после успешного save, если он остался открыт.

        После AJAX-save форма остаётся в transitional state: переключение
        radio перестаёт корректно скрывать/показывать секции (зафиксировано
        live-прогоном — timeout поля названия при text add, шедшем после
        work save в переиспользованном popup). Если страница перезагрузилась,
        popup уже закрыт и проверка завершается мгновенно.
        """
        try:
            if self.is_add_popup_open():
                self.close_popup()
        except Exception:
            pass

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
                self._reset_popup_after_save()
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

    def create_new_work(
        self, title, author, translator="", genre_id="", lang_alias="", pages="",
        retries=1, dry_run=False,
    ):
        """Создаёт произведение, которого нет на LiveLib. Returns True if added.

        Воспроизводит пользовательский путь (live probe 21.12.2026): radio
        «Произведение» → штатная ll_content_new_work() раскрывает секции
        формы создания (название/автор/переводчик/форма/язык/страницы) →
        save_content. Прямое заполнение полей без ll_content_new_work() не
        включает скрытые секции формы — переход через клиентский JS сайта
        обязателен, а не cosmetic.
        """
        self.last_refusal = ""
        self.last_create_alert = ""
        if not (author or "").strip():
            self.last_refusal = "не указан автор произведения"
            # пустой автор = гарантированный сбой связки или анонимное
            # произведение: в многоавторских сборниках без inline-автора
            # автора создания знать нельзя — отказ, пусть архивариус
            # укажет автора явно (инцидент 22.12.2026)
            self.log_queue.put(
                f"  [!] ОТКАЗ создания {title!r}: не указан автор произведения. "
                f"Укажите автора в строке списка явно."
            )
            return False
        # превентивный страж: автор, не совпадающий точно ни с одним автором
        # книги — зона риска. Серверная связка идёт по точному имени, и
        # любое расхождение с написанием в каталоге создаёт НОВОГО автора
        # (инцидент 22.12.2026). Не блокируем: в многоавторских сборниках
        # и при вводных статьях чужой автор легитимен — но архивариус
        # должен видеть предупреждение в логе и сверить написание
        # предупреждение — один раз на автора за книгу (решение 23.12.2026):
        # в многоавторских сборниках почти каждый автор «чужой», и красная
        # строка на каждое произведение только пугает и размывает внимание;
        # защитное значение (заметить ОПЕЧАТКУ в написании) полностью
        # сохраняется первым показом — дальше повторы информации не несут
        if (
            self.page_authors
            and author.strip() not in self.page_authors
            and author.strip() not in self._warned_mismatch_authors
        ):
            self._warned_mismatch_authors.add(author.strip())
            self.log_queue.put(
                f"  [!] ВНИМАНИЕ: автор {author!r} не совпадает с автором книги "
                f"({'; '.join(self.page_authors[:3])}). Если написание не совпадёт "
                f"точно с каталогом — будет создан НОВЫЙ автор. Сверьте написание! "
                f"(дальше для этого автора не повторяю)"
            )
        for attempt in range(retries + 1):
            try:
                self.page.locator(
                    "input[name='content\\[is_section\\]'][value='0']"
                ).check()
                self.page.wait_for_timeout(500)

                self.page.evaluate("() => ll_content_new_work()")
                self.page.wait_for_timeout(500)

                name_inp = self.page.locator("input[name='content\\[name\\]']")
                name_inp.wait_for(state="visible", timeout=3000)
                name_inp.fill(title)
                self.page.wait_for_timeout(200)

                author_inp = self.page.locator("input[name='content\\[author\\]']")
                # поле предзаполнено автором книги (одноавторные) — fill()
                # полностью заменяет значение точным автором из программы.
                # Автодополнения на сайте НЕТ (зонд 22.12.2026): связка с
                # каталогом серверная, по точному совпадению имени — опечатка
                # или фамилия вместо полного имени создают НОВОГО автора
                # (инцидент 22.12.2026: «Навуменка» породила мусорного автора
                # с 14 произведениями). Поэтому после fill — обязательный
                # readback: любое расхождение = отказ создания.
                author_inp.fill(author)
                self.page.wait_for_timeout(200)
                actual_author = author_inp.input_value()
                if actual_author != author:
                    self.last_refusal = (
                        f"поле автора не приняло «{author}» — произведение не создано"
                    )
                    self.log_queue.put(
                        f"  [!] ОТКАЗ: поле автора не приняло точное значение — "
                        f"ожидали {author!r}, в поле {actual_author!r}. "
                        f"Произведение НЕ создано (защита от мусорных авторов)."
                    )
                    self.close_popup()
                    return False

                if translator:
                    self.page.locator(
                        "input[name='content\\[translator\\]']"
                    ).fill(translator)
                    self.page.wait_for_timeout(200)

                if genre_id:
                    try:
                        self.page.select_option(
                            "select[name='content\\[genre_id\\]']", value=str(genre_id)
                        )
                    except Exception as e:
                        self.log_queue.put(f"  [!] Форма {genre_id} не выбрана: {e}")

                if lang_alias:
                    try:
                        self.page.select_option(
                            "select[name='content\\[lang_alias\\]']", value=lang_alias
                        )
                    except Exception as e:
                        self.log_queue.put(f"  [!] Язык {lang_alias} не выбран: {e}")

                if pages:
                    try:
                        self.page.locator(
                            "input[name='content\\[pages\\]']"
                        ).fill(pages)
                    except Exception:
                        pass

                # снимок формы ДО сохранения — и для тестового режима, и для
                # журнала успешного создания: архивариус должен видеть в логе,
                # ЧТО именно создано (форма/язык словами), а не голый номер
                # строки (замечание 23.12.2026)
                readback = {}
                try:
                    readback = self.page.evaluate(
                        """
                      () => {
                        const gv = (sel) => { const el = document.querySelector(sel); return el ? el.value : ''; };
                        const gt = (sel) => { const el = document.querySelector(sel); return el ? (el.options[el.selectedIndex]||{}).text || '' : ''; };
                        return {
                          genre: gt("select[name='content[genre_id]']"),
                          lang: gt("select[name='content[lang_alias]']"),
                          translator: gv("input[name='content[translator]']"),
                        };
                      }
                    """
                    ) or {}
                except Exception:
                    readback = {}

                if dry_run:
                    readback = self.page.evaluate(
                        """
                      () => {
                        const gv = (sel) => { const el = document.querySelector(sel); return el ? el.value : ''; };
                        const gt = (sel) => { const el = document.querySelector(sel); return el ? (el.options[el.selectedIndex]||{}).text || '' : ''; };
                        return {
                          name: gv("input[name='content[name]']"),
                          author: gv("input[name='content[author]']"),
                          translator: gv("input[name='content[translator]']"),
                          genre: gt("select[name='content[genre_id]']"),
                          lang: gt("select[name='content[lang_alias]']"),
                          pages: gv("input[name='content[pages]']"),
                        };
                      }
                    """
                    )
                    self.log_queue.put(
                        "  [ТЕСТ] форма заполнена, НЕ сохраняю: "
                        f"название={readback.get('name','')!r}, "
                        f"автор={readback.get('author','')!r}, "
                        f"переводчик={readback.get('translator','')!r}, "
                        f"форма={readback.get('genre','')!r}, "
                        f"язык={readback.get('lang','')!r}, "
                        f"страницы={readback.get('pages','')!r}"
                    )
                    self.close_popup()
                    return True

                self._last_alert[0] = None
                self.page.locator("input[name='btn_save']").click()
                self.page.wait_for_timeout(1500)

                if self._last_alert[0]:
                    # любой alert при создании — отказ сайта (валидация формы,
                    # обязательность автора и т.п.): текст важен для разбора
                    self.last_refusal = f"сайт не принял: {self._last_alert[0][:150]}"
                    self.log_queue.put(
                        f"  [!] Сайт не принял новое произведение: {self._last_alert[0][:150]}"
                    )
                    self.close_popup()
                    return False
                self._wait_page_ready(timeout=8000)
                self._reset_popup_after_save()
                details = [f"автор {author}"]
                for label, key in (("форма", "genre"), ("язык", "lang"), ("перевод", "translator")):
                    val = (readback.get(key) or "").strip()
                    if val and not val.startswith("—"):
                        details.append(f"{label} {val}")
                if pages:
                    details.append(f"стр. {pages}")
                self.log_queue.put(
                    f"  [N] Создано новое произведение «{title}» — {', '.join(details)}"
                )
                self._verify_created_author(title, author)
                return True
            except Exception as e:
                if attempt < retries:
                    self.log_queue.put(f"  [!] Повтор создания произведения: {e}")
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

    @staticmethod
    def _norm_author_name(name):
        # сравнение имён авторов: регистр, лишние пробелы и е/ё роли не
        # играют — поиск LiveLib их сам не различает, поэтому «Гумилев»
        # и «Гумилёв» для сверки одно написание, а не повод для замены
        return " ".join((name or "").split()).lower().replace("ё", "е")

    def _read_setauthors(self, page):
        """Авторы произведения на странице /book/<id>/setauthors.

        [{id, scope, name, display, real}] — id авторской записи, scope
        привязки (book — «для всей связки», edition — «только для этого
        произведения»). Разметка подтверждена recon 27.12.2026: hidden
        input real-name на странице НЕ существует; у строки с переопределённым
        именем текст ссылки — «Отображаемое (Каноническое)», поэтому display
        и real разбираются из скобок. name — полный текст ссылки (для отчёта),
        display — видимое в содержании написание, real — каноническое имя
        записи (пусто, если совпадает с display — скобок нет).
        """
        rows = page.evaluate(
            r"""() => [...document.querySelectorAll("[id$=-inforow]")]
                .filter(r => /author/.test(r.id))
                .map(r => {
                    const m = r.id.match(/^(book|edition)-author-(\d+)-inforow$/) || ["", "book", ""];
                    const a = r.querySelector("a[id*=author-name-], a[href*='/author/']:not(.arow-avatar)");
                    return {
                        id: m[2],
                        scope: m[1],
                        name: a ? a.textContent.trim().replace(/\s+/g, " ") : "",
                    };
                }).filter(x => x.name)"""
        )
        for r in rows:
            # «Н.С. Гумилев (Николай Гумилёв)» → display «Н.С. Гумилев»,
            # real «Николай Гумилёв»; без скобок display — весь текст
            m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", r["name"])
            if m and m.group(2).strip():
                # «(Николай Гумилёв)» — имя на языке издания пустое: такую
                # запись сервер добавляет сам при создании произведения.
                # Показывается каноническое имя. Без этого фамилия читалась
                # как «гумилёв)», и каждое новое произведение получало
                # ложное «другие авторы» (28.12.2026)
                r["real"] = m.group(2).strip()
                r["display"] = m.group(1).strip() or r["real"]
            else:
                r["display"] = r["name"]
                r["real"] = ""
        return rows

    def replace_work_author(self, page, work_id, want, dry_run=False):
        """Приводит авторов произведения к одной строке с именем `want`.

        Алгоритм архивариуса (27.12.2026): целевое состояние — ровно одна
        строка «для всей связки» с заданным написанием. Если такая строка
        есть — остальные удаляются; если нет — запись ищется в каталоге
        (совпадение точное, е/ё значимы) и добавляется, затем лишние строки
        удаляются. Запись НЕ создаётся: автор не найден — эскалация
        (`not_found`). Строки с чужой фамилией (соавторство, чужое
        произведение) не трогаются — эскалация `multi`. Добавление всегда
        идёт до удаления, чтобы произведение не осталось без автора.

        Возвращает dict: status
        (same|cleaned|replaced|not_found|multi|dry_run|failed), old — прежние
        написания, отличные от заданного, через «; », detail. cleaned — видимое
        имя уже было верным, убрана только лишняя запись.
        """
        result = {"status": "failed", "old": "", "detail": ""}
        want_key = self._norm_author_name(want)
        want_surname = want_key.split()[-1].replace("э", "е") if want_key else ""

        def is_target(row):
            # целевая строка — «для всей связки» с заданным ВИДИМЫМ написанием:
            # в содержании пользователь видит display, а не каноническое имя
            return row["scope"] == "book" and self._norm_author_name(row["display"]) == want_key

        def row_surname(row):
            # фамилия для эскалации multi — по КАНОНИЧЕСКОМУ имени записи:
            # edition-строка «Н.С. Гумилев (Николай Гумилёв)» — тот же автор
            # (display override той же записи), а не соавтор. Инцидент
            # 27.12.2026: фамилия по отображаемому тексту давала «гумилёв)»
            # со скобкой и ложную эскалацию multi — ничего не менялось
            base = self._norm_author_name(row["real"] or row["display"])
            # э/е — варианты транслитерации: «Бредбери» и «Брэдбери»
            return base.split()[-1].replace("э", "е") if base else ""

        try:
            page.goto(
                f"https://www.livelib.ru/book/{work_id}/setauthors",
                timeout=45000, wait_until="domcontentloaded",
            )
            page.wait_for_selector("#input-search-book", timeout=15000)
            rows = self._read_setauthors(page)
            from livelib_compare.domain.matching import normalize_author_exact

            exact_want = normalize_author_exact(want)
            result["old"] = "; ".join(dict.fromkeys(
                r["display"] for r in rows
                if normalize_author_exact(r["display"]) != exact_want
            ))
            if len(rows) == 1 and is_target(rows[0]):
                result["status"] = "same"
                return result
            # тот же номер записи — тот же человек, как бы ни было записано имя
            own_ids = {r["id"] for r in rows if row_surname(r) == want_surname}
            foreign = [
                r["display"] for r in rows
                if row_surname(r) and row_surname(r) != want_surname
                and not (r["id"] and r["id"] in own_ids)
            ]
            if foreign:
                result["status"] = "multi"
                result["detail"] = (
                    "на сайте указаны и другие авторы: "
                    + ", ".join(dict.fromkeys(foreign)) + " — проверьте вручную"
                )
                return result

            if not any(is_target(r) for r in rows):
                # целевой строки нет — поиск записи в каталоге
                page.locator("#input-search-book").fill(want)
                page.locator("#btn-search-new").click()
                try:
                    page.wait_for_function(
                        r"""() => document.querySelector("[id^=found-author-]")
                            || (document.body.textContent.includes("Авторы не найдены"))""",
                        timeout=10000,
                    )
                except Exception:
                    pass
                def read_found_id():
                    # два прохода: сначала точное посимвольное совпадение,
                    # затем е/ё-нечувствительное. В каталоге бывают дубликаты
                    # записей с разницей только в е/ё (мусор от прошлых
                    # серверных связок) — заданное написание пользователя
                    # точнее указывает нужную запись (28.12.2026)
                    return page.evaluate(
                        r"""want => {
                            const exact = x => x.trim().replace(/\s+/g, " ").toLowerCase();
                            const fold = x => exact(x).replace(/ё/g, "е");
                            const rows = [...document.querySelectorAll("[id^=author-name-found-]")].map(a => {
                                const id = a.id.replace("author-name-found-", "");
                                const real = document.getElementById("real-name-found-" + id);
                                const names = [a.textContent];
                                if (real) names.push(real.value);
                                return {id, names};
                            });
                            for (const key of [exact(want), fold(want)]) {
                                const norm = key === exact(want) ? exact : fold;
                                for (const r of rows) {
                                    if (r.names.some(n => norm(n) === key)) return r.id;
                                }
                            }
                            return "";
                        }""",
                        want,
                    )
                found_id = read_found_id()
                if not found_id:
                    # выдача может отставать от wait_for_function (контейнер
                    # уже есть от прошлого поиска, а ссылки ещё не дорисованы):
                    # один повтор через паузу — иначе ложная эскалация not_found
                    page.wait_for_timeout(1500)
                    found_id = read_found_id()
                if dry_run:
                    result["status"] = "dry_run"
                    result["detail"] = (
                        f"запись найдена (id {found_id})" if found_id
                        else "запись не найдена — эскалация"
                    )
                    return result
                if not found_id:
                    result["status"] = "not_found"
                    result["detail"] = (
                        f"авторская запись «{want}» не найдена в каталоге — "
                        f"изменить автора невозможно"
                    )
                    return result
                # добавление: тип привязки по умолчанию уже «для всей связки»
                page.locator(
                    f"#found-author-{found_id} a[onclick*='author_add_to_book']"
                ).click()
                page.wait_for_timeout(1800)
                page.goto(
                    f"https://www.livelib.ru/book/{work_id}/setauthors",
                    timeout=45000, wait_until="domcontentloaded",
                )
                page.wait_for_timeout(800)
                rows = self._read_setauthors(page)
                if not any(is_target(r) for r in rows):
                    result["detail"] = "автор не привязался"
                    return result
            elif dry_run:
                result["status"] = "dry_run"
                result["detail"] = "целевая строка есть, лишние будут удалены"
                return result

            # удаление нецелевых строк — только после того, как целевая есть
            removed = []
            for _ in range(len(rows) + 2):
                rows = self._read_setauthors(page)
                junk = [r for r in rows if not is_target(r)]
                if not junk:
                    break
                r = junk[0]
                page.evaluate(
                    f"window.confirm = () => true; author_delete_from_book({r['id']}, {work_id}, '{r['scope']}')"
                )
                removed.append(r["name"])
                page.wait_for_timeout(1500)
                page.reload(timeout=45000, wait_until="domcontentloaded")
                page.wait_for_timeout(800)
            final = self._read_setauthors(page)
            if len(final) == 1 and is_target(final[0]):
                result["status"] = "replaced" if result["old"] else "cleaned"
            elif any(is_target(r) for r in final):
                result["detail"] = "нужная запись есть, но лишние не удалились"
            else:
                result["detail"] = "после удаления целевая строка потеряна"
        except Exception as e:
            result["detail"] = str(e)[:150]
        return result

    def update_work_card(
        self, work_id, lang="", translated=False, original="", genre_id="",
        force_lang=False, force_original=False, author="", force_author=False,
        translator="", check_translator=False, translator_manual=False, rename="",
        dry_run=False,
    ):
        """Пересохраняет карточку произведения с языком и языком оригинала.

        LiveLib показывает язык в изданиях, только если карточка сохранена
        через форму правки: указать язык при создании недостаточно
        (27.12.2026). Поэтому форма сохраняется всегда, даже если значения
        уже стоят. Указанное на сайте меняется, только если архивариус выбрал
        язык сам (`force_lang`, `force_original`). Пустой язык берётся из
        `lang`, пустой оригинал — из `original`, без него у непереводного
        произведения это тот же язык, а у перевода остаётся пустым: язык
        оригинала неизвестен. `genre_id` дополняет пустую форму.

        `author` + `force_author` — ручное написание автора: оно сверяется
        со связкой произведения, при расхождении автор заменяется или
        создаётся (replace_work_author).

        Возвращает dict: status (saved|dry_run|failed), detail, lang, original —
        подписи языков, form_status (""|added|exists), form — подпись формы,
        changes — что в языках стоит отметить в отчёте, author_status
        (""|same|cleaned|replaced|not_found|multi|dry_run|failed), author_old,
        translator_status (""|same|replaced|conflict|multi|dry_run|failed),
        translator_old, title_status (""|same|replaced|conflict|dry_run|failed),
        title_old, forbidden — правка карточки запрещена сайтом.
        Работает в отдельной вкладке, страница содержания остаётся на месте.
        """
        url = f"https://www.livelib.ru/work/edit/{work_id}"
        names = {"genre": "genre_id", "lang": "lang_alias", "original": "lang_original"}
        read_js = """names => {
            const out = {};
            for (const [key, name] of Object.entries(names)) {
                const e = document.querySelector(`#edit-form select[name='work[${name}]']`);
                out[key] = [e.value, (e.options[e.selectedIndex] || {}).text || ''];
            }
            const t = document.querySelector("#edit-form input[name='work[translators]']");
            out.translators = t ? t.value.trim() : '';
            const title = document.querySelector("#edit-form input[name='work[name]']");
            out.title = title ? title.value.trim() : '';
            return out;
        }"""
        alert = []
        result = {"status": "failed", "detail": "", "lang": "", "original": "",
                  "form_status": "", "form": "", "changes": [],
                  "author_status": "", "author_old": "",
                  # failed, пока сохранение не подтверждено: иначе сбой карточки
                  # попадал в журнал и счётчик как состоявшаяся замена
                  "translator_status": "failed" if translator_manual and translator.strip() else "",
                  "translator_old": "", "forbidden": False,
                  "title_status": "failed" if rename else "", "title_old": ""}
        page = self.ctx.new_page()

        def _on_dialog(dialog):
            alert.append(dialog.message)
            dialog.accept()

        def _open():
            page.goto(url, timeout=45000, wait_until="domcontentloaded")
            if "/editchecked/" in page.url:
                # проверенное произведение: сайт сам уводит на страницу, где
                # доступны только жанры, — ждать форму незачем
                raise _WorkLocked()
            page.locator("#edit-form select[name='work[lang_alias]']").wait_for(
                state="attached", timeout=15000
            )
            return page.evaluate(read_js, names)

        def _describe(card):
            result["lang"] = card["lang"][1].strip() if card["lang"][0] else ""
            result["original"] = card["original"][1].strip() if card["original"][0] else ""

        page.on("dialog", _on_dialog)
        try:
            before = _open()
            action = page.locator("#edit-form").get_attribute("action") or ""
            if not action.rstrip("/").endswith(f"/work/save/{work_id}"):
                result["detail"] = "открылась форма другого произведения"
                return result
            # сверка переводчика (28.12.2026): ручное написание архивариуса
            # против поля «Переводчики» карточки. Переписывается ТОЛЬКО
            # написание того же человека — «Л. Жданов» → «Лев Жданов»; другой
            # человек (или несколько переводчиков) не трогается: на LiveLib
            # разные переводы одного произведения существуют отдельными
            # карточками, и перезапись чужого имени портила бы данные
            # (инцидент с «Земляничным окошком» — варианты Н. Галь и
            # Л. Жданова живут как два разных произведения)
            tr_write = ""
            if check_translator and translator.strip():
                from livelib_compare.domain.scoring import translator_decision

                decision = translator_decision(
                    before["translators"], translator, translator_manual
                )
                if decision != "same":
                    result["translator_old"] = " ".join(before["translators"].split())
                if decision == "update":
                    tr_write = " ".join(translator.split())
                else:
                    result["translator_status"] = decision
            title_write = ""
            if rename:
                from livelib_compare.domain.poem_titles import (
                    LINE, NAME, classify_card, split_poem_title,
                )
                from livelib_compare.domain.scoring import _normalize_for_compare

                # rename — dict {from, to} либо голая строка-цель (старый путь)
                rename_to = rename["to"] if isinstance(rename, dict) else rename
                rename_from = rename.get("from", "") if isinstance(rename, dict) else ""

                # решение принималось по выдаче поиска: перед записью название
                # сверяется с тем, что стоит в карточке сейчас
                if before["title"] == rename_to:
                    result["title_status"] = "same"
                else:
                    # логика допуска — в domain.poem_titles (тестируется офлайн)
                    from livelib_compare.domain.poem_titles import rename_write_allowed
                    if rename_write_allowed(before["title"], rename):
                        title_write = rename_to
                        result["title_old"] = before["title"]
                    else:
                        result["title_status"] = "conflict"
                        result["title_old"] = before["title"]
            wanted = {"lang": (force_lang and lang) or before["lang"][0] or lang}
            wanted["original"] = (
                (force_original and original) or before["original"][0] or original
                or ("" if translated or before["translators"] else wanted["lang"])
            )
            if genre_id:
                if before["genre"][0] in ("", "0"):
                    wanted["genre"] = str(genre_id)
                else:
                    result["form_status"] = "exists"
                    result["form"] = before["genre"][1].strip()
            if not wanted["lang"]:
                result["detail"] = "язык произведения неизвестен"
                return result

            def _fill():
                for key, value in wanted.items():
                    if value:
                        page.select_option(
                            f"#edit-form select[name='work[{names[key]}]']", value=value
                        )
                if tr_write:
                    page.fill("#edit-form input[name='work[translators]']", tr_write)
                if title_write:
                    page.fill("#edit-form input[name='work[name]']", title_write)

            _fill()
            if dry_run:
                _describe(page.evaluate(read_js, names))
                result["status"] = "dry_run"
                if tr_write:
                    result["translator_status"] = "dry_run"
                if title_write:
                    result["title_status"] = "dry_run"
                return result
            # сайт иногда не отвечает на сохранение (28.12.2026: «451°» висела
            # 56 секунд). Повтор безопасен: форма отправляется с теми же
            # значениями. Нажатие — из самой страницы: обычный click ждёт
            # ответа сайта и падает раньше, чем истечёт срок навигации
            for attempt in (1, 2):
                try:
                    with page.expect_navigation(
                        wait_until="domcontentloaded", timeout=20000
                    ) as nav:
                        page.locator("#edit-form input[type='submit']").first.evaluate(
                            "e => e.click()"
                        )
                    break
                except PlaywrightTimeoutError:
                    if alert:
                        break
                    if attempt == 2:
                        result["detail"] = "сайт не ответил на сохранение карточки (2 попытки по 20 с)"
                        return result
                    self.log_queue.put("  [!] Сайт не отвечает на сохранение — повторяю...")
                    _open()
                    _fill()
            if alert:
                result["detail"] = alert[-1][:150]
                return result
            if nav.value and nav.value.status >= 400:
                result["detail"] = f"сайт ответил ошибкой {nav.value.status}"
                return result
            after = before
            tr_changed = tr_write and tr_write != " ".join(before["translators"].split())
            if tr_changed or title_write or any(value != before[key][0] for key, value in wanted.items()):
                # новые значения подтверждаются повторным чтением: сайт мог
                # отказать молча
                after = _open()
                if any(after[key][0] != value for key, value in wanted.items()):
                    result["detail"] = "сайт не сохранил изменения"
                    return result
                if (tr_changed and " ".join(after["translators"].split()) != tr_write) or (
                    title_write and " ".join(after["title"].split()) != " ".join(title_write.split())
                ):
                    result["detail"] = "сайт не сохранил изменения"
                    return result
            if "genre" in wanted:
                result["form_status"] = "added"
                result["form"] = after["genre"][1].strip()
            _describe(after)
            for key, name in (("lang", "язык произведения"), ("original", "язык оригинала")):
                if before[key][0] and before[key][0] != wanted[key]:
                    result["changes"].append(
                        f"{name} изменён: {before[key][1].strip()} → {result[key]}"
                    )
            if title_write:
                result["title_status"] = "replaced"
                result["changes"].append(f"название изменено: {before['title']} → {title_write}")
            if tr_write:
                result["translator_status"] = "replaced"
                old_tr = " ".join(before["translators"].split())
                result["changes"].append(
                    f"переводчик изменён: {old_tr or '—'} → {tr_write}"
                )
            if original and before["original"][0] == wanted["original"] != original:
                result["changes"].append(
                    f"язык оригинала на LiveLib оставлен прежним: {result['original']}"
                )
            result["status"] = "saved"
            # Ф4 (29.12.2026): запоминаем записанные язык и язык оригинала —
            # при повторном появлении этого произведения в других книгах
            # заход в карточку ради них не нужен. Кэшируются только языки:
            # форма, автор и переводчик видны из содержания и не кэшируются
            try:
                from livelib_compare.infrastructure.work_lang_cache import (
                    get_work_lang_cache,
                )
                # сигнатура запроса, а не итоговые значения формы (1.1.2027):
                # первый заход оставляет карточку в состоянии, которое диктует
                # политика для этой пары языков, — повторный заход с тем же
                # запросом гарантированно холостой. У непереводного без явного
                # оригинала эффективный оригинал — язык произведения
                sig_original = original or ("" if translated else (lang or ""))
                get_work_lang_cache().put(work_id, lang or "", sig_original)
            except Exception:
                pass  # кэш — экономия, его сбой не должен ломать заполнение
        except _WorkLocked:
            result["detail"] = (
                "произведение проверено модератором — сайт разрешает менять только жанры"
            )
            result["forbidden"] = True
        except Exception as e:
            detail = alert[-1] if alert else str(e)
            if not alert and "edit-form" in detail:
                # у части произведений редактирование запрещено модерацией
                # выше архивариуса: страница правки открывается без формы,
                # и ожидание поля языка уходит в таймаут. Архивариусу нужна
                # причина, а не служебный текст playwright (28.12.2026)
                try:
                    if not page.evaluate("() => !!document.querySelector('#edit-form')"):
                        detail = (
                            "редактирование этого произведения запрещено "
                            "модерацией сайта — изменить нельзя"
                        )
                        result["forbidden"] = True
                except Exception:
                    pass
            result["detail"] = detail[:150]
        # авторская связка — отдельная страница, и сбой языка не должен её
        # отменять: замена автора пробуется всегда, когда заказана
        if force_author and author.strip():
            try:
                ar = self.replace_work_author(page, work_id, author.strip(), dry_run=dry_run)
                result["author_status"] = ar["status"]
                result["author_old"] = ar["old"]
                if ar["status"] == "replaced":
                    result["changes"].append(f"автор изменён: {ar['old'] or '—'} → {author.strip()}")
                elif ar["status"] in ("not_found", "multi", "failed"):
                    result["author_detail"] = ar["detail"]
            except Exception as e:
                result["author_status"] = "failed"
                result["author_detail"] = str(e)[:150]
        page.close()
        return result

    # ── Search & Score ──

    def _verify_created_author(self, title, author):
        """Пост-верификация связки созданного произведения с автором каталога.

        Инцидент 22.12.2026: сервер LiveLib связывает автора по ТОЧНОМУ
        совпадению имени, и «Навуменка» вместо «Іван Навуменка» молча породила
        нового мусорного автора с 14 привязанными произведениями. Здесь —
        детектор этого класса сбоев: если автор создания точно совпадает с
        автором книги (id известен из шапки), страница созданного произведения
        ОБЯЗАНА ссылаться на тот же id. Расхождение = создан мусорный автор,
        и чем раньше архивариус узнает, тем дешевле чистка.

        Проверка асимметрична: отсутствие id на странице — верный сбой,
        присутствие — почти верный успех (тот же автор мог случайно
        попасть в рекомендации, что даёт ложный пропуск, а не ложную тревогу).
        Сбои самой проверки (сеть, парсинг) не ломают создание — только лог.

        Оптимизация (решение 22.12.2026): верифицируется только ПЕРВОЕ
        создание данного автора в рамках книги. Механизм серверной связки
        либо работает для данного написания, либо нет — успешная первая
        привязка доказывает механизм, и проверять его 22 раза подряд
        избыточно (~0.5-1 с сети на каждое произведение). Каждый новый
        автор (inline-автора в многоавторских сборниках) получает свою
        первую верификацию независимо — написания независимо рискованны.
        После КРИТИЧНО флаг не ставится: следующие создания продолжают
        проверяться, пока механизм не заработает.
        """
        try:
            expected_id = self.page_author_ids.get(author.strip())
            if not expected_id:
                # автор не из шапки книги (inline-автор многоавторского
                # сборника) — эталонного id нет, строгая сверка невозможна
                return
            if expected_id in self._verified_author_ids:
                return
            rows = self.read_existing_rows()
            norm_title = _normalize_title_for_match(title)
            work_id = ""
            for row in rows:
                if row.get("work_id") and _normalize_title_for_match(row.get("title", "")) == norm_title:
                    work_id = row["work_id"]
                    break
            if not work_id:
                self.log_queue.put(
                    f"  [!] Верификация автора: созданная строка {title[:40]!r} "
                    f"не найдена в содержании — связка не проверена"
                )
                return
            # загрузка страницы произведения — ТОЛЬКО изнутри браузерной
            # страницы (fetch в контексте редактора): служебный
            # context.request.get не проходит ddos-guard и получает 403
            # даже с cookies браузера (боевой прогон 22.12.2026 — все 22
            # верификации слепые). fetch из page.evaluate идёт с полным
            # браузерным fingerprint и clearance-cookies — same-origin,
            # навигация редактора не затрагивается
            result = self.page.evaluate(
                """async (url) => {
                  try {
                    const r = await fetch(url, {credentials: 'include'});
                    return {status: r.status, text: r.ok ? (await r.text()) : ''};
                  } catch (e) {
                    return {status: 0, text: ''};
                  }
                }""",
                f"https://www.livelib.ru/work/{work_id}",
            )
            if not result.get("text"):
                self.log_queue.put(
                    f"  [!] Верификация автора: страница произведения недоступна "
                    f"(HTTP {result.get('status', 0)}) — связка не проверена"
                )
                return
            body = result["text"]
            if f"/author/{expected_id}" not in body:
                self.last_create_alert = (
                    "создано, но не привязано к автору книги — вероятно, "
                    "появился лишний автор, исправьте на LiveLib"
                )
                self.log_queue.put(
                    f"  [!][!] КРИТИЧНО: произведение {title[:40]!r} создано, но "
                    f"НЕ привязано к автору книги (id {expected_id})! Вероятно, "
                    f"создан НОВЫЙ мусорный автор — проверьте произведение "
                    f"https://www.livelib.ru/work/{work_id} и удалите мусорную "
                    f"привязку вручную, пока их не накопилось."
                )
            else:
                self._verified_author_ids.add(expected_id)
                self.log_queue.put(
                    f"  [✓] Верификация: произведение привязано к автору книги "
                    f"(id {expected_id}); дальнейшие создания этого автора "
                    f"в рамках книги идут без повторной проверки"
                )
        except Exception as e:
            self.log_queue.put(f"  [!] Верификация автора не удалась: {e}")

    def get_filter_author(self, item_author=""):
        """Determine author filter: item-level or page-level.

        If item_author is empty, use page author (same author as book).
        If item_author matches page author, also use page author.
        If item_author is different, use item_author surname.
        """
        if not item_author:
            # Fallback на автора книги только когда он единственный: у многовторых
            # сборников подстановка одного из соавторов давала ложный бонус
            # произведениям одного автора и занижала корректные совпадения остальных
            if len(self.page_authors) <= 1:
                return self.author_surname or ""
            return ""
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

    def _clear_search_results(self):
        """Очищает контейнер результатов поиска в открытом popup.

        Необходимо при переиспользовании popup: без очистки ожидание
        результатов завершится мгновенно на stale-опциях прошлого запроса.
        """
        try:
            self.page.evaluate(
                """(() => {
                var h = document.getElementById('result-work-holder');
                if (h) h.innerHTML = '';
            })()"""
            )
        except Exception:
            pass

    def _do_search_only(self, search_title):
        """Fill search field and click search (popup already open)."""
        self._clear_search_results()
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

    def collect_options(self, score_title, filter_author, translator="", full_author=""):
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
                sc = score_content_option(txt, score_title, filter_author, translator, full_author=full_author)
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
                    self.log_queue.put("  [=] Уже в содержании, добавляю как текст")
                    self.close_popup()
                    return "duplicate"
                # Wait for page to reload after successful save
                self._wait_page_ready(timeout=8000)
                self._reset_popup_after_save()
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
        use_fallbacks=True,
        strict_author=True,
        full_author="",
    ):
        """Unified search: open popup, search, score, fallback.

        Returns (options_list, best_option_or_None, winning_query).
        Popup остаётся открытым во всех случаях — это позволяет caller'у
        переиспользовать его для click_option_and_save, text fallback или
        поиска следующего пункта без лишних open/close циклов.
        """

        def _one_search(s_title):
            # Переиспользуем уже открытый popup: fallback-попытки идут в том же
            # окне — только перезаполнение поля поиска, без close+reopen цикла
            self.ensure_add_popup()
            # Критично при reuse popup: очищаем результаты предыдущего поиска,
            # иначе wait_for(attached) вернётся мгновенно на stale-опциях
            # и scoring прочитает результаты прошлого запроса
            self._clear_search_results()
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
            q = _clean_search_query(s_title)
            search_inp.fill(q)
            self.log_queue.put(f"  [debug] query='{q[:60]}'")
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
                seen_values = set()
                for oi in range(min(opt_count, 8)):
                    txt = (opts.nth(oi).text_content() or "").strip()
                    val = opts.nth(oi).get_attribute("data-value") or ""
                    # Дубликаты work_id в выдаче не нужны: одно произведение
                    # встречается несколько раз с одинаковым score и только
                    # засоряет список вариантов в premod UI
                    if val and val in seen_values:
                        continue
                    if val:
                        seen_values.add(val)
                    detailed = score_content_option_detailed(
                        txt, score_title, filter_author, translator,
                        strict_author=strict_author, full_author=full_author,
                        search_alt=search_alt,
                    )
                    sc = detailed["score"]
                    ol.append({
                        "text": txt, "value": val, "score": sc,
                        "breakdown": detailed["breakdown"],
                    })
                    if oi < 3:
                        parts = " ".join(
                            f"{c}{'+' if pts > 0 else ''}{pts}"
                            for c, pts, _n in detailed["breakdown"]
                        )
                        self.log_queue.put(
                            f"  [debug] opt{oi}: score={sc} ({parts}) text={txt[:80]}"
                        )
                ol.sort(key=lambda x: -x["score"])
            except Exception:
                pass

            b = ol[0] if ol else None
            if b and filter_author and strict_author and b["score"] < 1000:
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

        # LLC-094: кэш подтверждённых соответствий — до fallback-цепочки.
        # Cached work_id должен присутствовать в выдаче самого сайта
        # (независимое подтверждение) — тогда соответствие доверенное
        # даже при низком текущем score: оно подтверждено confident
        # match или ручным выбором пользователя ранее.
        cached_wid = None
        if not best:
            try:
                from livelib_compare.infrastructure.match_cache import (
                    get_match_cache,
                )

                cache = get_match_cache()
                cached_wid = cache.get(score_title, filter_author)
                if cached_wid:
                    for o in options_list:
                        if o["value"] == cached_wid:
                            best = o
                            self.log_queue.put(
                                f"  [cache] подтверждённое соответствие: "
                                f"work_id={cached_wid}"
                            )
                            break
            except Exception:
                # кэш — opportunistic; сбой не должен ломать поиск
                pass

        def _cached_in(options):
            """Cached work_id в выдаче fallback-попытки.

            Для неоднозначных коротких названий правильное произведение
            не появляется в первой выдаче вообще — но fallback-запросы
            (с автором) его находят. Cached соответствие подтверждено
            ранее, поэтому score-порог не применяется: принимаем как есть.
            """
            if not cached_wid:
                return None
            for o in options:
                if o["value"] == cached_wid:
                    return o
            return None

        if best:
            self._cache_confident_match(
                score_title, filter_author, best, strict_author
            )
            return options_list, best, winning_query

        # Fallback 1: alternative search term — в том же открытом popup
        if search_alt and use_fallbacks:
            self.log_queue.put(f"  [~] Повтор с: {search_alt[:60]}")
            alt_options, alt_best = _one_search(search_alt)
            if not alt_best:
                alt_best = _cached_in(alt_options)
                if alt_best:
                    self.log_queue.put(
                        f"  [cache] подтверждённое соответствие в fallback: "
                        f"work_id={cached_wid}"
                    )
            if alt_best:
                self._cache_confident_match(
                    score_title, filter_author, alt_best, strict_author
                )
                return alt_options, alt_best, search_alt

        # Fallback 2: for short titles, prepend author surname
        if use_fallbacks and filter_author and len(search_title) <= 12 and not search_alt:
            retry_q = f"{filter_author} {search_title}"
            self.log_queue.put(f"  [~] Повтор с автором: {retry_q[:60]}")
            retry_options, retry_best = _one_search(retry_q)
            if not retry_best:
                retry_best = _cached_in(retry_options)
                if retry_best:
                    self.log_queue.put(
                        f"  [cache] подтверждённое соответствие в fallback: "
                        f"work_id={cached_wid}"
                    )
            if retry_best:
                self._cache_confident_match(
                    score_title, filter_author, retry_best, strict_author
                )
                return retry_options, retry_best, retry_q

        return options_list, None, winning_query

    def _cache_confident_match(self, score_title, filter_author, best, strict_author):
        """Автозапись в match_cache отключена 22.12.2026.

        Кэш — память решений Архивариуса с экрана премодерации, а не
        автоматики: авто-записи не экономили ни одного запроса (кэш-хит
        проверяется уже после получения выдачи) и закрепляли ошибки скоринга
        намертво — ошибочное «Счастье»→Дмитрий Дударев пережило исправление
        самого скоринга. Оставлена как no-op, чтобы не трогать вызовы.
        """
        return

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

    def update_row_pages_in_place(self, content_id, pages):
        """Обновить страницы существующей строки через popup редактирования,
        без удаления и пересоздания. Возвращает True при успехе."""
        try:
            row = self.page.locator(f"tr#content-tr{content_id}")
            edit_link = row.locator("a.action:has-text('редактировать')").first
            edit_link.click()
            self.page.wait_for_timeout(1000)
            pages_input = self.page.locator(
                "input[name='content\\[pages\\]'], input[name='pages'], #content-pages"
            )
            if not (pages_input.count() > 0 and pages_input.first.is_visible(timeout=1000)):
                self.log_queue.put(f"  [!] Строка {content_id}: поле страниц не найдено в popup")
                self.close_popup()
                return False
            pages_input.first.fill(pages)
            self.page.wait_for_timeout(200)
            self.page.locator("input[name='btn_save']").click()
            self.page.wait_for_timeout(1500)
            return True
        except Exception as e:
            self.log_queue.put(f"  [!] Строка {content_id}: ошибка обновления страниц: {e}")
            try:
                self.close_popup()
            except Exception:
                pass
            return False

    # ── Read existing content rows ──

    def read_existing_rows(self):
        """Read content rows from the edit page. Returns list of dicts.

        Разметка подтверждена recon 21.12.2026 (книга 1000741549): у non-work
        строк td1 = «Название<br>Автор» (автор plain text после <br>) — в title
        попадает только первая строка, иначе exact matching текстовых строк
        ломался об автора и merge плодил дубликаты; td2 = «стр. N-N».
        """
        return self.page.evaluate(
            """
            () => {
                const trs = document.querySelectorAll('#content-table tr[name="drag_content"]');
                return Array.from(trs).map((tr, idx) => {
                    const id = tr.id.replace('content-tr', '');
                    const workLink = tr.querySelector('a[href*="/work/"]');
                    const wm = workLink ? (workLink.getAttribute('href') || '').match(/\\/work\\/(\\d+)/) : null;
                    const workId = wm ? wm[1] : '';
                    const tds = tr.querySelectorAll('td');
                    const titleTd = tr.querySelectorAll('td.p')[0];
                    let title = '';
                    let author = '';
                    if (workLink) {
                        title = workLink.textContent.trim();
                        const authorLink = titleTd ? titleTd.querySelector('a.small') : null;
                        author = authorLink ? authorLink.textContent.trim() : '';
                    } else if (titleTd) {
                        // title — содержимое до первого <br>; автор — после него
                        const before = [], after = [];
                        let seenBr = false;
                        for (const node of titleTd.childNodes) {
                            if (node.nodeName === 'BR') { seenBr = true; continue; }
                            (seenBr ? after : before).push(node.textContent);
                        }
                        title = before.join('').trim().replace(/\\s+/g, ' ');
                        author = after.join('').trim().replace(/\\s+/g, ' ');
                    }
                    const infoTd = tds[2];
                    const typeInfo = infoTd ? infoTd.textContent.trim().replace(/\\s+/g, ' ') : '';
                    let pages = '';
                    const pm = typeInfo.match(/(?:стр\\.|с\\.)\\s*(\\d+(?:\\s*[-–—]\\s*\\d+)?)/)
                             || typeInfo.match(/\\b(\\d+\\s*[-–—]\\s*\\d+)\\b/);
                    if (pm) pages = pm[1].replace(/\\s+/g, '');
                    return {
                        content_id: id, work_id: workId, title: title, author: author,
                        type_info: typeInfo, pages: pages,
                        is_section: !workLink, position: idx
                    };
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


