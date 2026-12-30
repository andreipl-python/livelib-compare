# -*- coding: utf-8 -*-
"""Поиск произведений LiveLib прямым HTTP без браузера.

Endpoint `/content/searchwork` — тот же, что использует popup редактора
содержания (`#searchbtn`): POST form-encoded `text=<запрос>`, ответ JSON
с HTML опций внутри. Требует авторизации — cookies из браузерного профиля
приложения (см. series_workflows.fetch_livelib_cookies).

Добыто экспериментом 20.12.2026: выдача идентична popup-вариантам, но без
браузерной возни — поиск 77 пунктов занимает минуту вместо восьми.

Ограничения:
- AND-матчинг по словам запроса: каждое слово сужает выдачу вплоть до нуля.
- В HTML приходит до ~50 опций; читаем первые 8 — паритет с browser-путём.
"""

import html as html_lib
import json
import os
import re

import requests

from logging_system import log_info

SEARCHWORK_URL = "https://www.livelib.ru/content/searchwork"

_RE_OPTION = re.compile(
    r'<span[^>]*class="select-option"[^>]*data-value="(\d+)"[^>]*>(.*?)</span>',
    re.S,
)
_RE_TAGS = re.compile(r"<[^>]+>")
_RE_COUNT = re.compile(r"Найдено\s+(\d+)")


class WorkSearchError(Exception):
    """Сбой HTTP-поиска произведений (сеть, формат, авторизация).

    `status` — HTTP-код ответа, если сбой именно ответный (404/403 ddos-guard);
    None для сетевых и форматных ошибок. По статусу вызывающий отличает
    протухший clearance (лечится browser-refresh) от прочих сбоев.
    """

    def __init__(self, message, status=None, blockage=None):
        super().__init__(message)
        self.status = status
        self.blockage = blockage


def make_session(cookies, user_agent=""):
    """requests.Session с cookies профиля LiveLib.

    user_agent — UA браузерного профиля: ddos-guard clearance привязан к
    fingerprint браузера, requests с чужим UA бесполезен даже со свежими
    cookies (инцидент 21.12.2026: проверка «пройдена», а запросы продолжали
    падать с 404). Fallback — полноценный Chrome UA: усечённая строка
    «Mozilla/5.0 (…)» без product tokens сама по себе бот-сигнатура.
    """
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": user_agent or (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/145.0.0.0 Safari/537.36"
            ),
            "X-Requested-With": "XMLHttpRequest",
        }
    )
    for c in cookies:
        session.cookies.set(c["name"], c["value"], domain=c.get("domain", ""))
    return session


def _warmup(session):
    """Прогрев ddos-guard clearance: GET главной подхватывает свежие
    __ddg*-cookies в сессию. ddos-guard нередко отвечает 404 на первые
    POST-запросы свежей сессии и «отпускает» после обновления cookies —
    наблюдалось в живом прогоне 20.12.2026 (первые ~8 пунктов подряд)."""
    try:
        session.get("https://www.livelib.ru/", timeout=15)
    except requests.RequestException:
        pass


def classify_response(resp):
    """Классификация ответа searchwork — инцидент 21.12.2026 показал, что
    «HTTP 404» скрывает три совершенно разных состояния с разным лечением:

    - ddos-guard challenge: маленькая interstitial-страница проверки —
      лечится прохождением проверки в браузере;
    - ratelimit: собственная rate-limit captcha LiveLib (маркер
      ratelimitcaptcha в разметке) — IP/сессия ограничены за частоту
      запросов, ddos-окна бесполезны;
    - anon 404: LiveLib отдаёт обычную 404-страницу «не найдено» на POST
      searchwork для НЕавторизованных — endpoint спрятан от анонимов
      (проверено живьём: анонимный POST — 404, авторизованный — 200 JSON).
      Лечение — вход в аккаунт, а не проверки.

    Авторизованность различается по разметке самой страницы: у анонима
    есть ссылка «войти», у авторизованного — logout.
    """
    html = resp.text or ""
    low = html.lower()
    head = low[:2000]
    if (resp.text or "").lstrip().startswith("{"):
        return "json"
    if "ddos-guard" in head or "check.ddos-guard.net" in head:
        return "ddos-guard"
    if "ratelimitcaptcha" in low:
        return "ratelimit"
    if "logout" in low or "выйти" in low:
        return "html-404 (авторизован)"
    if "войти" in low:
        return "html-404 (АНОНИМ — нет логина!)"
    return "html/прочее"


def _describe_response(resp):
    """Безопасная диагностика ответа: статус, размер, тип содержимого —
    без секретов и персональных данных в логе."""
    size = len(resp.text or "")
    return f"HTTP {resp.status_code}, {size}б, {classify_response(resp)}"


def dump_blocked_response(resp, query):
    """Полный дамп заблокированного ответа в logs — классификация по
    косвенным признакам гадает, а файл можно просто прислать (инцидент
    21.12.2026: три гипотезы о содержимом 404-страницы без возможности
    проверить). Пишется один раз за запуск — файл перезаписывается."""
    try:
        import time as _time

        from logging_system import LOG_DIR

        stamp = _time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(LOG_DIR, f"blocked_response_{stamp}.html")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(resp.text or "")
        return path
    except Exception:
        return None


def searchwork(query, session, max_options=8, retries=2, log_queue=None):
    """Поиск произведения по запросу. Возвращает (options, total_count).

    options — список {"text", "value"} в порядке выдачи сайта (первые
    max_options); total_count — заявленное число результатов («Найдено N»).

    Непред-200 ответы и сетевые сбои ретраятся с прогревом сессии и backoff —
    транзиентные 404 ddos-guard не должны обрывать поиск пункта.

    Диагностика каждой попытки пишется в log_queue (если передан): статус,
    размер, тип ответа и время — инцидент 21.12.2026 показал, что «HTTP 404»
    без деталей не отличает ddos-guard challenge от rate-limit и прочего.
    """
    import time

    last_exc = None
    for attempt in range(retries + 1):
        if attempt:
            time.sleep(1.5 * attempt)
            _warmup(session)
        t0 = time.time()
        try:
            resp = session.post(
                SEARCHWORK_URL,
                data={"text": query},
                headers={
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            last_exc = WorkSearchError(f"сеть: {exc}")
            if log_queue is not None:
                log_queue.put(f"  [diag] попытка {attempt + 1}: сеть — {exc}")
            continue
        elapsed_ms = int((time.time() - t0) * 1000)
        if log_queue is not None:
            log_queue.put(
                f"  [diag] попытка {attempt + 1}: "
                f"{_describe_response(resp)}, {elapsed_ms}мс"
            )
        if resp.status_code == 200:
            break
        kind = classify_response(resp)
        dump_path = dump_blocked_response(resp, query)
        if dump_path and log_queue is not None:
            log_queue.put(f"  [diag] дамп ответа сохранён: {dump_path}")
        log_info(
            f"[searchwork] blocked dump: {dump_path} kind={kind} "
            f"status={resp.status_code}"
        )
        last_exc = WorkSearchError(
            f"HTTP {resp.status_code}", status=resp.status_code, blockage=kind
        )
    else:
        raise last_exc
    try:
        payload = json.loads(resp.text)
    except ValueError as exc:
        raise WorkSearchError("ответ не JSON — вероятно, нет авторизации") from exc
    if payload.get("error_code") not in (0, None):
        if log_queue is not None:
            log_queue.put(
                f"  [diag] error_code={payload.get('error_code')}: "
                f"{payload.get('message', '')}"
            )
        raise WorkSearchError(f"error_code={payload.get('error_code')}: "
                              f"{payload.get('message', '')}")
    html = payload.get("content", "")
    options = []
    for value, text_html in _RE_OPTION.findall(html):
        if value == "0":
            continue
        # html.unescape обязателен: LiveLib кодирует апостроф как &#039;
        # прямо в HTML опций («Іван ды Мар&#039;я») — без раскодирования
        # entity ехала в UI как есть и отображалась машинным кодом (22.12.2026)
        text = html_lib.unescape(_RE_TAGS.sub("", text_html)).strip()
        options.append({"text": text, "value": value})
        if len(options) >= max_options:
            break
    count_m = _RE_COUNT.search(html)
    total = int(count_m.group(1)) if count_m else 0
    return options, total


def parse_book_authors_html(html):
    """Авторы книги из HTML страницы /book/<id> — общий парсер для HTTP и browser путей.

    Две вёрстки LiveLib:
    - новая (Next.js, ~2025+): авторы — ссылки с классом `*BookAuthorLink`
      (хеш-префикс CSS-модуля меняется от деплоя к деплою, устойчивая часть —
      суффикс), класс `.bc-header` отсутствует вовсе (21.12.2026);
    - legacy: только ссылки /author/ внутри .bc-header — на странице полно
      посторонних /author/ ссылок из рекомендаций и breadcrumbs.
    """
    import re

    from bs4 import BeautifulSoup

    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")

    authors = []
    for a in soup.select('a[class*="BookAuthorLink"]'):
        name = a.get_text(strip=True)
        if name and len(name) > 2 and name not in authors:
            authors.append(name)
    if authors:
        return authors

    header = soup.select_one(".bc-header")
    if header is None:
        return []
    re_href = re.compile(r"^(?:https?://(?:www\.)?livelib\.ru)?/author/\d+")
    for a in header.find_all("a", href=re_href):
        name = a.get_text(strip=True)
        if name and len(name) > 2 and name not in authors:
            authors.append(name)
    return authors


def parse_book_title_html(html):
    """Название книги из HTML страницы /book/<id> — h1, как в редакторе."""
    if not html:
        return ""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.select_one("h1")
    if not h1:
        return ""
    t = h1.get_text(strip=True)
    # служебный хвост h1 «| Издательство: …» — оформление страницы,
    # а не часть названия книги (1.1.2027)
    cut = t.find(" | Издательство:")
    return t[:cut].strip() if cut > 0 else t


def parse_book_details_html(html):
    """Характеристики издания со страницы /book/<id>: издательство, год, ISBN
    — для «пинов» в шапке книги, как в потоке fantlab-импорта (1.1.2027).

    Разметка — строки DetailedInfoRow «метка: / значение»; хэш-префикс
    css-модулей нестабилен, поэтому ищем по тексту меток, а не по классам.
    """
    out = {"publisher": "", "year": "", "isbn": ""}
    if not html:
        return out
    import re as _re

    rows = _re.findall(
        r'DetailedInfoRow[^>]*><p[^>]*>(.*?)</p><p[^>]*>(.*?)</p>', html, _re.S
    )
    clean = lambda t: _re.sub(
        r"\s+", " ", _re.sub(r"<[^>]+>|<!-- -->", "", t)
    ).strip()
    for label, val in rows:
        label, val = clean(label).rstrip(":").strip(), clean(val)
        if label == "Издательство":
            out["publisher"] = val
        elif label == "Год издания":
            out["year"] = val
        elif label == "ISBN":
            # у переизданий список ISBN через запятую — берём первый,
            # как в карточке fantlab-импорта
            out["isbn"] = val.split(",")[0].strip()
    return out


def fetch_book_head(book_url, session):
    """Авторы + название книги одним GET — для контуров, которым нужно и то,
    и другое (премодерация показывает ссылку на книгу с названием, 23.12.2026).
    """
    empty = {"authors": [], "title": ""}
    try:
        resp = session.get(book_url, timeout=20)
    except requests.RequestException:
        return empty
    if resp.status_code != 200:
        return empty
    details = parse_book_details_html(resp.text)
    return {
        "authors": parse_book_authors_html(resp.text),
        "title": parse_book_title_html(resp.text),
        **details,
    }


def fetch_book_authors(book_url, session):
    """Авторы книги со страницы /book/<id> простым HTTP.

    Возвращает [] при любой неудаче: ddos-guard отдаёт 403-challenge на GET
    страниц книги даже когда поисковый POST проходит (21.12.2026) — тогда
    вызывающий код использует fetch_book_authors_browser.
    """
    return fetch_book_head(book_url, session)["authors"]


def fetch_book_head_browser(book_url, log_queue, cancel_event=None):
    """Авторы + название через браузерный профиль — см. fetch_book_head."""
    try:
        from livelib_compare.infrastructure.browser_adapter import (
            ManagedBrowserSession,
        )
    except Exception as exc:
        log_info(f"[authors] browser adapter unavailable: {exc}")
        return {"authors": [], "title": ""}

    log_queue.put("[*] Страница книги недоступна по HTTP — читаю авторов через браузер...")
    try:
        with ManagedBrowserSession(log_queue) as bs:
            html = bs.fetch(book_url, cancel_event=cancel_event)
    except Exception as exc:
        log_info(f"[authors] browser fetch error: {exc}")
        log_queue.put(f"  [!] Не удалось прочитать страницу книги: {exc}")
        return {"authors": [], "title": ""}
    authors = parse_book_authors_html(html or "")
    if not authors:
        log_queue.put("  [!] Авторы не найдены в разметке страницы книги")
    details = parse_book_details_html(html or "")
    return {"authors": authors, "title": parse_book_title_html(html or ""), **details}


def fetch_book_authors_browser(book_url, log_queue, cancel_event=None):
    """Авторы книги через браузерный профиль — fallback при blocked HTTP.

    Браузер проходит ddos-guard там, где простой GET бессилен. Headless-first;
    при captcha ManagedBrowserSession сам эскалирует в interactive режим.
    """
    return fetch_book_head_browser(book_url, log_queue, cancel_event)["authors"]


class BrowserSearchSession:
    """Сессия-адаптер: выполняет запросы поиска внутри браузера приложения.

    Когда HTTP-слой бессилен даже после прохождения ddos-guard (инцидент
    21.12.2026: проверка «пройдена», cookies свежие — а POST searchwork
    продолжает падать с 404), единственное окружение, которому ddos-guard
    доверяет, — сам браузер: fetch() из контекста страницы неотличим от
    запросов живого редактора (те же cookies, TLS, fingerprint, referer).

    Интерфейс совместим с requests.Session для нужд searchwork/_warmup:
    post(url, data, headers, timeout) и get(url, timeout).
    """

    class _Resp:
        def __init__(self, status, text, url=""):
            self.status_code = status
            self.text = text
            self.url = url

    def __init__(self, log_queue, cancel_event=None):
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self._bs = None
        self._page_ready = False

    def _ensure_page(self):
        """Браузер на странице livelib — fetch same-origin, как из редактора.

        Персистентный профиль обязателен: в свежем контексте нет auth-cookies,
        и endpoint отвечает tologin (дефект первой версии адаптера).
        """
        if self._bs is None:
            from livelib_compare.infrastructure.browser_adapter import (
                ManagedBrowserSession,
            )

            self._bs = ManagedBrowserSession(self.log_queue)
            self._bs.start(interactive=False, persistent=True)
        if not self._page_ready:
            self._bs.fetch("https://www.livelib.ru/", cancel_event=self.cancel_event)
            self._page_ready = True
        return self._bs.page

    def post(self, url, data=None, headers=None, timeout=None):
        page = self._ensure_page()
        result = page.evaluate(
            """async ({url, data}) => {
                try {
                    const resp = await fetch(url, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                            'X-Requested-With': 'XMLHttpRequest',
                        },
                        body: new URLSearchParams(data).toString(),
                        credentials: 'include',
                    });
                    const text = await resp.text();
                    return {status: resp.status, text};
                } catch (e) {
                    return {status: 0, text: String(e)};
                }
            }""",
            {"url": url, "data": data or {}},
        )
        return self._Resp(result["status"], result["text"])

    def get(self, url, timeout=None, headers=None):
        """GET через fetch() в контексте страницы — same-origin, как из браузера.

        Раньше был успешным пустым shim под нужды _warmup; настоящий GET
        понадобился контуру импорта fantlab: поиск изданий /find/books/
        при заблокированном HTTP (23.12.2026). Для warmup лишний fetch
        главной безвреден.
        """
        page = self._ensure_page()
        result = page.evaluate(
            """async (url) => {
                try {
                    const resp = await fetch(url, {credentials: 'include'});
                    const text = await resp.text();
                    return {status: resp.status, text, url: resp.url};
                } catch (e) {
                    return {status: 0, text: String(e), url: ''};
                }
            }""",
            url,
        )
        resp = self._Resp(result["status"], result["text"], result.get("url") or "")
        low_url = resp.url.lower()
        if "ratelimitcaptcha" in low_url or "ratelimitcaptcha" in (resp.text or "").lower():
            # rate-limit captcha LiveLib: fetch() её не пройдёт — переходим
            # на страницу настоящей навигацией: NavigationGuard сначала ждёт
            # авто-перенаправления, затем открывает видимое окно и ждёт, пока
            # человек введёт капчу (инцидент 24.12.2026)
            try:
                html = self._bs.fetch(url, cancel_event=self.cancel_event)
                resp = self._Resp(200, html or "", self._bs.page.url or "")
            except Exception as exc:
                log_info(f"[browser-search] навигация через капчу не удалась: {exc}")
        return resp

    def close(self):
        try:
            if self._bs is not None:
                self._bs.close()
        except Exception:
            pass
        self._bs = None
        self._page_ready = False


class ClearanceSession:
    """HTTP-сессия поиска с самолечением протухшего ddos-guard clearance.

    Сценарий протухания: clearance-cookies профиля устарели или не выданы —
    тогда ВСЕ запросы бьются о 404/403 и пункты ложно помечаются «не найдено»
    (живой прогон 20.12.2026: 4 пункта подряд с 404). Лечение — прохождение
    проверки видимым браузером и пересоздание сессии из свежих cookies.
    """

    def __init__(self, session, log_queue, cancel_event=None, max_refreshes=2):
        self.session = session
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.refreshes_left = max_refreshes
        self._browser_mode = isinstance(session, BrowserSearchSession)

    def run_with_retry(self, fn):
        """fn(session) с эскалацией при clearance-сбоях.

        Ступени самолечения:
        1. retry после browser-refresh clearance — повторный запрос сам
           проверка: нештатное завершение refresh (закрытое окно) НЕ
           отменяет retry, cookies могут быть свежими и в этом случае;
        2. если и после refresh запросы падают — HTTP-слой для этого
           окружения бесперспективен (инцидент 21.12.2026: проверка
           «пройдена», cookies свежие, а 404 продолжаются) — поиск
           переезжает внутрь браузера (BrowserSearchSession), которому
           ddos-guard доверяет. Сессия заменяется перманентно: следующие
           пункты задачи идут браузерным путём без повторных падений.
        """
        # guard — страховка от бесконечного цикла; на практике бюджет
        # refresh и одноразовость browser-эскалации завершают цикл раньше
        refreshed_in_call = False
        for _guard in range(self.refreshes_left + 3):
            try:
                return fn(self.session)
            except Exception as exc:
                status = getattr(exc, "status", None)
                if status in (403, 404) and not self._browser_mode:
                    blockage = getattr(exc, "blockage", None) or ""
                    if "АНОНИМ" in blockage:
                        # endpoint searchwork спрятан от анонимов за 404 —
                        # никакие проверки не помогут, нужен вход в аккаунт
                        self.log_queue.put(
                            "[!] Профиль браузера НЕ авторизован на LiveLib — "
                            "поиск произведений требует входа в аккаунт. "
                            "Откройте окно верификации и войдите в свой аккаунт"
                        )
                    elif blockage == "ratelimit":
                        # rate-limit LiveLib — ddos-окна бесполезны, лечится
                        # капчей или паузой; сразу эскалация в браузер
                        self.refreshes_left = 0
                        self.log_queue.put(
                            "[!] LiveLib ограничил частоту запросов с этого IP "
                            "(rate-limit captcha) — типично при VPN или после "
                            "массового сканирования"
                        )
                    # в рамках одного пункта refresh один раз: если и после
                    # него 404 — повторное окно не поможет, эскалация честнее
                    if self.refreshes_left and not refreshed_in_call:
                        refreshed_in_call = True
                        self.refreshes_left -= 1
                        self.log_queue.put(
                            "[!] Запросы бьются о проверку ddos-guard — "
                            "прохожу её в окне браузера"
                        )
                        try:
                            refresh_clearance_via_browser(
                                self.log_queue, self.cancel_event
                            )
                        except Exception as refresh_exc:
                            log_info(f"[clearance] refresh error: {refresh_exc}")
                        try:
                            from livelib_compare.application.series_workflows import (
                                fetch_livelib_session_data,
                            )

                            cookies, ua = fetch_livelib_session_data()
                            self.session = make_session(cookies, user_agent=ua)
                        except Exception as rebuild_exc:
                            log_info(f"[clearance] session rebuild error: {rebuild_exc}")
                        continue
                    # refresh не помог (или бюджет исчерпан раньше), а
                    # clearance не отпускает — HTTP-слой для этого окружения
                    # бесперспективен (инцидент 21.12.2026): поиск переезжает
                    # в браузер; бюджет обнуляем — новые окна бессмысленны
                    self.refreshes_left = 0
                    self._browser_mode = True
                    self.log_queue.put(
                        "[!] HTTP-поиск недоступен даже после проверки — "
                        "переезжаю в браузер (медленнее, но надёжно)"
                    )
                    self.close()
                    self.session = BrowserSearchSession(
                        self.log_queue, self.cancel_event
                    )
                    continue
                raise
        return None

    def close(self):
        """Освобождает браузер, если поиск переехал в него."""
        try:
            if isinstance(self.session, BrowserSearchSession):
                self.session.close()
        except Exception:
            pass


def _looks_like_normal_livelib_page(html):
    """Страница с нормальным содержимым LiveLib, а не interstitial проверки.

    После прохождения ddos-guard на страницах остаются строки «ddos-guard»
    в служебных скриптах — чисто строковый детект is_blocked_html даёт
    ложное срабатывание (инцидент 21.12.2026: браузер прошёл проверку,
    страница нормальная, а automation считал её blocked и перезагружал).
    Interstitial проверки — маленькая страница без разметки LiveLib;
    реальные страницы — сотни килобайт с фирменным <title>.
    """
    if not html or len(html) < 30000:
        return False
    low = html.lower()
    return "livelib" in low and "<title" in low


def _page_passed(page):
    """Проверка состояния страницы: True, если проверка пройдена.

    None — состояние неизвестно (страница в переходе или закрыта).
    ratelimitcaptcha — собственная captcha LiveLib, крупная брендированная
    страница: эвристика «большая страница = нормальная» на ней неприменима,
    она проверяется по маркеру до size-эвристики.
    """
    try:
        html = page.content()
    except Exception:
        return None
    low = (html or "").lower()
    try:
        url = (page.url or "").lower()
    except Exception:
        url = ""
    if "ratelimitcaptcha" in low or "ratelimitcaptcha" in url:
        return False
    if _looks_like_normal_livelib_page(html):
        return True
    try:
        from livelib_compare.infrastructure.navigation_guard import is_blocked_html

        return not is_blocked_html(html)
    except Exception:
        return False


def refresh_clearance_via_browser(log_queue, cancel_event=None):
    """Обновление ddos-guard clearance через видимый браузер приложения.

    Сценарий: HTTP-поиск бьётся о persistent 404/403 — clearance-cookies в
    профиле протухли или не выданы (простой GET-прогрев challenge не проходит,
    нужен настоящий браузер с JS). Видимый браузер проходит JS-challenge
    автоматически, свежие __ddg*-cookies оседают в persistent-профиле —
    после этого HTTP-сессию надо пересоздать из новых cookies профиля.

    Возвращает True, если страница распознана как пройденная. Все ошибки
    изолированы: функция никогда не бросает исключений — вызывающий код
    в любом случае выполняет retry, который и есть настоящая проверка.
    """
    try:
        return _refresh_clearance_inner(log_queue, cancel_event)
    except Exception as exc:
        log_info(f"[clearance] refresh isolated error: {exc}")
        try:
            log_queue.put(f"  [!] Окно проверки закрыто с ошибкой: {exc}")
        except Exception:
            pass
        return False


def _refresh_clearance_inner(log_queue, cancel_event):
    import time as _time

    try:
        from browser import init_browser, close_browser
    except Exception as exc:
        log_queue.put(f"  [!] Не удалось поднять браузер для проверки: {exc}")
        return False

    log_queue.put("[*] Обновляю проверку ddos-guard через браузер...")
    pw = ctx = None
    try:
        pw, ctx, _, page = init_browser(log_queue, headless=False, persistent=True)
    except Exception as exc:
        log_queue.put(f"  [!] Браузер не запустился: {exc}")
        return False
    try:
        try:
            page.goto(
                "https://www.livelib.ru/", timeout=60000, wait_until="domcontentloaded"
            )
            page.wait_for_timeout(2000)
        except Exception:
            pass

        nudges = 0
        manual_prompted = False
        t0 = _time.time()
        while _time.time() - t0 < 120:
            if cancel_event is not None and cancel_event.is_set():
                return False
            passed = _page_passed(page)
            if passed is True:
                log_queue.put("[+] Проверка пройдена, продолжаю поиск")
                return True
            if passed is None:
                # страница в переходе или окно закрыто пользователем —
                # cookies уже могут быть свежими, выходим без шума
                try:
                    if page.is_closed():
                        log_queue.put("[*] Окно проверки закрыто — продолжаю поиск")
                        return False
                except Exception:
                    return False
                page.wait_for_timeout(2000)
                continue
            # страница распознана как challenge — перезагружаем независимо
            # от размера: большая страница проверки застревает так же, как
            # маленькая (дефект 23.12.2026: окно висело, пока пользователь
            # сам не нажимал F5). Единственное исключение — ratelimitcaptcha,
            # собственная captcha LiveLib: её перезагрузка сбрасывает ввод,
            # там нужен человек. Здоровая страница сюда не попадает —
            # _page_passed отвечает True раньше (инцидент 21.12.2026).
            if nudges < 2 and not manual_prompted and _time.time() - t0 >= 12 * (nudges + 1):
                try:
                    low_html = (page.content() or "").lower()
                except Exception:
                    low_html = ""
                try:
                    low_url = (page.url or "").lower()
                except Exception:
                    low_url = ""
                is_captcha = "ratelimitcaptcha" in low_html or "ratelimitcaptcha" in low_url
                if not is_captcha:
                    nudges += 1
                    log_queue.put("[*] Проверка не движется — перезагружаю страницу...")
                    try:
                        page.reload(wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(2000)
                    except Exception:
                        pass
                    continue
            if nudges >= 2 and not manual_prompted:
                manual_prompted = True
                log_queue.put("[*] Пройдите проверку в окне браузера...")
            page.wait_for_timeout(3000)
        log_queue.put("[!] Проверка не пройдена за отведённое время")
        return False
    finally:
        try:
            close_browser(pw, ctx)
        except Exception:
            pass

