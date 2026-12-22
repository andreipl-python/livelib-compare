"""Anti-bot/navigation handling с diagnostics instrumentation (LLC-042).

`NavigationGuard` инкапсулирует detection и recovery flows для DDoS-Guard,
RateLimitCaptcha и LiveLib JS redirect. Компонент НЕ обходит защиту: только
корректное ожидание, ограниченные reload retries в headless и ручное
восстановление в interactive режиме — поведение legacy `browser.fetch_page`
сохранено точно.

Каждый anti-bot эпизод фиксируется diagnostics event: type `browser.antibot`,
outcome/recovery/duration в структурированных полях, без URL и секретов.
"""

import time

from diagnostics_store import append_diagnostic_event


class CaptchaRequired(Exception):
    """Требуется ручная верификация — headless recovery исчерпан."""


def is_blocked_html(html):
    """Проверяет, является ли HTML anti-bot страницей (DDoS-Guard/ratelimit)."""
    if not html:
        return False
    low = html.lower()
    return (
        "ddos-guard" in low
        or "ddg-captcha" in low
        or "ratelimitcaptcha" in low
    )


def is_redirect_page(html):
    """Проверяет, является ли страница LiveLib JS redirect («Пожалуйста, подождите...»)."""
    if not html:
        return False
    low = html.lower()
    return "перенаправление на сайт" in low or ("подождите" in low and len(low) < 3000)


def page_is_blocked(pw_page, html=None):
    """Проверяет blocked state — по URL в первую очередь, затем по HTML."""
    try:
        page_url = pw_page.url.lower()
    except Exception:
        page_url = ""
    if "ratelimitcaptcha" in page_url:
        return True
    if html is None:
        try:
            html = pw_page.content()
        except Exception:
            return False
    return is_blocked_html(html)


def detect_challenge_kind(html, page_url=""):
    """Классификация anti-bot challenge для diagnostics: без чувствительных данных."""
    low = (html or "").lower()
    url = (page_url or "").lower()
    if "ddos-guard" in low or "ddg-captcha" in low or "ddg-captcha-page" in low:
        return "ddos_guard"
    if "ratelimitcaptcha" in low or "ratelimitcaptcha" in url:
        return "ratelimit_captcha"
    return None


class NavigationGuard:
    """Navigation/anti-bot handling с event recorder.

    `record_event` injectable для tests; production default — append-only
    diagnostics store. Ошибки recorder никогда не ломают navigation flow.
    """

    def __init__(self, log_queue, record_event=None):
        self.log_queue = log_queue
        self._record_event = record_event or append_diagnostic_event

    def _emit(self, stage, result, duration_ms, **context):
        try:
            self._record_event(
                {
                    "type": "browser.antibot",
                    "operation": "navigation",
                    "stage": stage,
                    "result": result,
                    "duration_ms": max(0.0, duration_ms),
                    "context": context,
                }
            )
        except Exception:
            pass  # diagnostics не должны ломать navigation

    def fetch(self, pw_page, url, interactive=False, cancel_event=None):
        """Navigate to URL, handle rate-limit / DDoS-Guard, return HTML.

        Поведение идентично legacy `browser.fetch_page`: те же timeouts,
        retries и пользовательские сообщения.
        """
        pw_page.goto(url, timeout=60000, wait_until="domcontentloaded")
        pw_page.wait_for_timeout(500)

        # DDoS-Guard may trigger a client-side redirect right after goto,
        # making page.content() fail with "page is navigating".  Retry a
        # few times, waiting for navigation to settle between attempts.
        html = None
        for _content_try in range(5):
            try:
                html = pw_page.content()
                break
            except Exception:
                # Page is still navigating — wait and retry
                try:
                    pw_page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
                pw_page.wait_for_timeout(1500)
        if html is None:
            html = ""

        # LiveLib JS redirect page ("Пожалуйста, подождите...")
        if is_redirect_page(html):
            redirect_started = time.time()
            recovered = False
            cancelled = False
            for _ in range(10):
                if cancel_event is not None and cancel_event.is_set():
                    cancelled = True
                    break
                try:
                    pw_page.wait_for_load_state("networkidle", timeout=5000)
                except Exception:
                    pass
                pw_page.wait_for_timeout(1500)
                try:
                    html = pw_page.content()
                except Exception:
                    continue
                if not is_redirect_page(html):
                    recovered = True
                    break
            if recovered or cancelled:
                self._emit(
                    "js_redirect",
                    "cancelled" if cancelled else "recovered",
                    (time.time() - redirect_started) * 1000,
                    interactive=interactive,
                )
            if cancelled:
                return html

        low = html.lower() if html else ""

        # DDoS-Guard challenge
        if "ddos-guard" in low or "ddg-captcha" in low or "ddg-captcha-page" in low:
            challenge_started = time.time()
            if interactive:
                # Interactive mode: let the user solve captcha without any
                # automatic reloads that would destroy the captcha form.
                self.log_queue.put(
                    "[*] Требуется ручная проверка в окне браузера. "
                    "Пройдите капчу/проверку..."
                )
                t0 = time.time()
                nudged = False
                while time.time() - t0 < 300:
                    if cancel_event is not None and cancel_event.is_set():
                        self._emit(
                            "ddos_guard",
                            "cancelled",
                            (time.time() - challenge_started) * 1000,
                            interactive=True,
                            recovery="manual",
                        )
                        return html
                    try:
                        pw_page.wait_for_timeout(3000)
                        html = pw_page.content()
                    except Exception:
                        continue
                    if not page_is_blocked(pw_page, html):
                        break
                    # JS-challenge иногда засыпает: страница проверки висит без
                    # движения, reload перезапускает её (21.12.2026). Один ранний
                    # nudge — позднее перезагрузка разрушила бы ручное прохождение.
                    if not nudged and time.time() - t0 >= 15:
                        nudged = True
                        self.log_queue.put("[*] Проверка не движется — перезагружаю страницу...")
                        try:
                            pw_page.reload(wait_until="domcontentloaded", timeout=30000)
                            pw_page.wait_for_timeout(2000)
                        except Exception:
                            pass
                self._emit(
                    "ddos_guard",
                    "recovered",
                    (time.time() - challenge_started) * 1000,
                    interactive=True,
                    recovery="manual",
                )
            else:
                # Headless mode: try automatic retries with reload
                self.log_queue.put("[*] DDoS-Guard проверка, ожидаю...")
                attempts = 0
                for _attempt in range(3):
                    attempts += 1
                    if cancel_event is not None and cancel_event.is_set():
                        self._emit(
                            "ddos_guard",
                            "cancelled",
                            (time.time() - challenge_started) * 1000,
                            interactive=False,
                            recovery="auto_retry",
                            attempts=attempts,
                        )
                        return html
                    try:
                        pw_page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:
                        pass
                    pw_page.wait_for_timeout(3000)
                    try:
                        html = pw_page.content()
                    except Exception:
                        continue
                    if not page_is_blocked(pw_page, html):
                        break
                    self.log_queue.put("[*] Повторная загрузка...")
                    pw_page.reload(wait_until="domcontentloaded", timeout=30000)
                    pw_page.wait_for_timeout(1500)

                if page_is_blocked(pw_page, html):
                    self._emit(
                        "ddos_guard",
                        "failed",
                        (time.time() - challenge_started) * 1000,
                        interactive=False,
                        recovery="auto_retry",
                        attempts=attempts,
                    )
                    raise CaptchaRequired("DDoS-Guard")
                self._emit(
                    "ddos_guard",
                    "recovered",
                    (time.time() - challenge_started) * 1000,
                    interactive=False,
                    recovery="auto_retry",
                    attempts=attempts,
                )

        # Refresh check after DDoS-Guard handling
        if not page_is_blocked(pw_page, html):
            return html

        # Rate-limit / captcha check
        low = html.lower() if html else ""
        is_ratelimit = "ratelimitcaptcha" in low or "ratelimitcaptcha" in (
            pw_page.url.lower() if pw_page else ""
        )
        if is_ratelimit:
            challenge_started = time.time()
            if not interactive:
                self._emit(
                    "ratelimit_captcha",
                    "failed",
                    (time.time() - challenge_started) * 1000,
                    interactive=False,
                    recovery="none",
                )
                raise CaptchaRequired("RateLimitCaptcha")
            self.log_queue.put(
                "[*] Ожидаю проверку в окне браузера: если есть капча — "
                "пройдите её, если страница обычная — ничего делать не нужно, "
                "проверка снимется автоматически"
            )
            t0 = time.time()
            outcome = "recovered"
            nudges = 0
            while time.time() - t0 < 300:
                if cancel_event is not None and cancel_event.is_set():
                    outcome = "cancelled"
                    break
                try:
                    pw_page.wait_for_load_state("networkidle", timeout=2000)
                except Exception:
                    pass
                try:
                    pw_page.wait_for_timeout(1000)
                    html = pw_page.content()
                except Exception:
                    outcome = "failed"
                    break
                if not page_is_blocked(pw_page, html):
                    break
                # rate-limit может истечь сам: captcha-URL начинает отдавать
                # нормальную страницу БЕЗ редиректа, и URL-признак
                # «ratelimitcaptcha» держит это ожидание вечно, хотя контент
                # здоров (инцидент 22.12.2026 — пользователь снимал состояние
                # ручной перезагрузкой). Если контент чист от маркеров блока
                # и достаточно большой — перезагружаем сами: после reload
                # сервер отпускает URL. Маркеры в html — надёжный признак
                # настоящей капчи, тогда reload бессмысленен и вреден.
                if (
                    nudges < 2
                    and html
                    and len(html) > 30000
                    and not is_blocked_html(html)
                ):
                    nudges += 1
                    self.log_queue.put(
                        "[*] Страница выглядит пройденной — обновляю её для снятия проверки..."
                    )
                    try:
                        pw_page.reload(wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        pass
            self._emit(
                "ratelimit_captcha",
                outcome,
                (time.time() - challenge_started) * 1000,
                interactive=True,
                recovery="manual",
            )
            if outcome == "cancelled":
                return html

        return html
