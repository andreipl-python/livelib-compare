"""
Browser infrastructure: Playwright session management, page fetching,
DDoS-Guard/captcha handling, resource blocking.
"""

import os
import re
import subprocess
import time

from config import (
    BLOCKED_DOMAINS,
    BLOCKED_RESOURCE_TYPES,
    BROWSERS_PATH,
    PW_PROFILE_DIR,
)


class CaptchaRequired(Exception):
    pass


def ensure_chromium(log_queue=None):
    """Auto-install Playwright Chromium if not present."""
    from playwright._impl._driver import compute_driver_executable, get_driver_env

    if os.path.isdir(BROWSERS_PATH) and any(
        d.startswith("chromium") for d in os.listdir(BROWSERS_PATH)
    ):
        return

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
        pct_match = re.search(r"(\d+)%", line)
        if pct_match:
            pct = int(pct_match.group(1))
            filled = pct // 5
            bar = "#" * filled + "-" * (20 - filled)
            log_queue.put(f"[*] Загрузка: [{bar}] {pct}%")
        elif not line.startswith("("):
            log_queue.put(f"[*] {line}")
    proc.wait()

    if log_queue:
        log_queue.put("[+] Браузер установлен!")


def _is_blocked_html(html: str) -> bool:
    if not html:
        return False
    low = html.lower()
    # DDoS-Guard markers (can appear in body/scripts)
    if "ddos-guard" in low or "ddg-captcha" in low or "ddg-captcha-page" in low:
        return True
    # RateLimitCaptcha — only match if it's in a <title> or is the main page
    # content, not in some random script/link on a normal page
    if "ratelimitcaptcha" in low:
        # Check title specifically
        import re

        title_m = re.search(r"<title[^>]*>(.*?)</title>", low)
        if title_m and "ratelimit" in title_m.group(1):
            return True
        # Check if body has very little content (captcha page is short)
        body_m = re.search(r"<body[^>]*>(.*?)</body>", low, re.DOTALL)
        if body_m and len(body_m.group(1).strip()) < 3000:
            return True
        # Check if URL-like pattern /ratelimitcaptcha appears prominently
        if 'action="/ratelimitcaptcha' in low or 'id="ratelimitcaptcha' in low:
            return True
    return False


def setup_page(pw_page):
    """Block images, CSS, fonts and trackers — we only need HTML text."""

    def handle_route(route):
        req_url = route.request.url
        if "ddos-guard" in req_url or "ddg-" in req_url:
            route.continue_()
        elif route.request.resource_type in BLOCKED_RESOURCE_TYPES:
            route.abort()
        elif any(d in req_url for d in BLOCKED_DOMAINS):
            route.abort()
        else:
            route.continue_()

    pw_page.route("**/*", handle_route)


def _page_is_blocked(pw_page, html=None):
    """Check if page is blocked — by URL first, then by HTML content."""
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
    return _is_blocked_html(html)


def fetch_page(pw_page, url, log_queue, interactive=False, cancel_event=None):
    """Navigate to URL, handle rate-limit / DDoS-Guard, return HTML."""
    pw_page.goto(url, timeout=60000, wait_until="domcontentloaded")
    pw_page.wait_for_timeout(500)

    html = pw_page.content()
    low = html.lower() if html else ""

    # DDoS-Guard challenge
    if "ddos-guard" in low or "ddg-captcha" in low or "ddg-captcha-page" in low:
        log_queue.put("[*] DDoS-Guard проверка, ожидаю...")
        for _attempt in range(3):
            if cancel_event is not None and cancel_event.is_set():
                return html
            try:
                pw_page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass
            pw_page.wait_for_timeout(3000)
            html = pw_page.content()
            if not _page_is_blocked(pw_page, html):
                break
            log_queue.put("[*] Повторная загрузка...")
            pw_page.reload(wait_until="domcontentloaded", timeout=30000)
            pw_page.wait_for_timeout(1500)

        if _page_is_blocked(pw_page, html):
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
                try:
                    pw_page.wait_for_timeout(1000)
                    html = pw_page.content()
                except Exception:
                    break
                if not _page_is_blocked(pw_page, html):
                    break

    # Refresh check after DDoS-Guard handling
    if not _page_is_blocked(pw_page, html):
        return html

    # Rate-limit / captcha check
    low = html.lower() if html else ""
    is_ratelimit = "ratelimitcaptcha" in low or "ratelimitcaptcha" in (
        pw_page.url.lower() if pw_page else ""
    )
    if is_ratelimit:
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
            try:
                pw_page.wait_for_timeout(1000)
                html = pw_page.content()
            except Exception:
                break
            if not _page_is_blocked(pw_page, html):
                break

    return html


def _cleanup_profile_locks(profile_dir=None):
    """Remove Chrome SingletonLock/SingletonCookie files that prevent reuse."""
    target = profile_dir or PW_PROFILE_DIR
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_path = os.path.join(target, lock_name)
        try:
            os.remove(lock_path)
        except OSError:
            pass


def init_browser(log_queue, headless=True, persistent=False):
    """Shared browser init for both parser modes.

    Returns (pw, browser, context, page).  For persistent contexts
    browser IS the context (Playwright API quirk).

    Fallback strategy for persistent mode:
      1) PW_PROFILE_DIR + channel=chrome  (system Chrome + saved session)
      2) PW_PROFILE_DIR + bundled Chromium (no channel)
      3) fresh temp profile + bundled Chromium (bypasses corrupted profile)
      4) non-persistent visible browser    (last resort, no saved session)
    """
    import tempfile

    from playwright.sync_api import sync_playwright

    ensure_chromium(log_queue)
    log_queue.put(
        "[*] Запускаю браузер..." + (" (окно верификации)" if not headless else "")
    )
    pw = sync_playwright().start()
    if persistent:
        os.makedirs(PW_PROFILE_DIR, exist_ok=True)
        _cleanup_profile_locks()

        # Build ordered list of launch strategies
        tmp_dir = os.path.join(
            os.environ.get("LOCALAPPDATA", tempfile.gettempdir()),
            "LiveLibCompare",
            "pw_profile_tmp",
        )
        strategies = [
            ("профиль + Chrome", PW_PROFILE_DIR, {"channel": "chrome"}),
            ("профиль + Chromium", PW_PROFILE_DIR, {}),
            ("чистый профиль", tmp_dir, {}),
        ]

        context = None
        last_err = None
        for label, prof_dir, extra_kw in strategies:
            os.makedirs(prof_dir, exist_ok=True)
            _cleanup_profile_locks(prof_dir)
            try:
                context = pw.chromium.launch_persistent_context(
                    prof_dir, headless=headless, timeout=30000, **extra_kw
                )
                if prof_dir != PW_PROFILE_DIR:
                    log_queue.put(f"[*] Запущен с: {label}")
                break
            except Exception as e:
                last_err = e
                log_queue.put(f"[*] {label}: не удалось — {str(e)[:100]}")
                _cleanup_profile_locks(prof_dir)
                time.sleep(0.5)

        # Fallback 4: non-persistent visible browser (no session, but works)
        if context is None:
            log_queue.put("[*] Запускаю браузер без сохранённого профиля...")
            try:
                browser = pw.chromium.launch(headless=headless)
                ctx = browser.new_context()
                pw_page = ctx.new_page()
                return pw, browser, ctx, pw_page
            except Exception as e2:
                pw.stop()
                raise RuntimeError(
                    f"Не удалось запустить браузер: {last_err}; " f"fallback: {e2}"
                )

        browser = context  # persistent context acts as both
        pw_page = context.pages[0] if context.pages else context.new_page()
    else:
        browser = pw.chromium.launch(headless=headless)
        context = browser.new_context()
        pw_page = context.new_page()

    if headless and not persistent:
        setup_page(pw_page)

    return pw, browser, context, pw_page


def close_browser(pw, browser):
    """Safely close browser and Playwright."""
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


class BrowserSession:
    """Managed browser session with response capture and auto-reconnect."""

    def __init__(self, log_queue):
        self.log_queue = log_queue
        self.pw = None
        self.browser = None
        self.context = None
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

    def is_alive(self):
        """Check if browser/page is still responsive."""
        if not self.page or not self.browser:
            return False
        try:
            self.page.evaluate("1+1")
            return True
        except Exception:
            return False

    def ensure_alive(self, interactive=False):
        """Restart browser if it's dead or unresponsive."""
        if not self.is_alive():
            self.log_queue.put("[*] Браузер не отвечает, перезапускаю...")
            self.start(interactive=interactive)

    def start(self, interactive=False):
        self.interactive = interactive
        self.close()
        self._raw_responses = {}
        self.pw, self.browser, self.context, self.page = init_browser(
            self.log_queue,
            headless=not interactive,
            persistent=interactive,
        )
        self._setup_response_capture()

    def close(self):
        if self.browser or self.pw:
            close_browser(self.pw, self.browser)
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None

    def create_tab(self):
        """Create a new page (tab) in the same browser context.

        Returns a new Playwright page with resource blocking set up.
        The tab shares cookies/session with the main page.
        """
        if not self.context:
            self.start(interactive=False)
        new_page = self.context.new_page()
        if not self.interactive:
            setup_page(new_page)
        return new_page

    def fetch(self, url, cancel_event=None):
        if not self.page:
            self.start(interactive=False)
        return self.fetch_with_page(self.page, url, cancel_event=cancel_event)

    def fetch_with_page(self, pw_page, url, cancel_event=None):
        """Fetch a URL using a specific page/tab."""
        try:
            return fetch_page(
                pw_page,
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
