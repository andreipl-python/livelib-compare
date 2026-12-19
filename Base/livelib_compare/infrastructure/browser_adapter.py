"""Infrastructure adapter управления browser lifecycle (LLC-041).

`ManagedBrowserSession` — единая точка lifecycle браузера: persistent и
non-persistent режимы, interactive fallback при captcha, resource blocking,
response capture, tab management и гарантированный cleanup.

Гарантии:

- `close()` идемпотентен и безопасен при частично инициализированном состоянии;
- context manager (`with`) гарантирует close при success/error/cancel;
- tabs трекинг: созданные через `create_tab` вкладки учитываются в
  `session_state()` и закрываются вместе с browser в `close()`;
- interactive/persistent режимы не упрощены: fallback при CaptchaRequired
  сохраняет прежнюю semantics visible restart.
"""


class ManagedBrowserSession:
    """Managed browser session with response capture and auto-reconnect.

    Совместим по поведению с legacy `browser.BrowserSession` — реализация
    перенесена сюда без изменения semantics, плюс lifecycle hardening.
    """

    def __init__(self, log_queue):
        self.log_queue = log_queue
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None
        self.interactive = False
        self._block_resources = True
        self._raw_responses = {}
        self._tabs = []
        self._closed = False

    # ── lifecycle ──

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        # close гарантирован при любом исходе: success/error/cancel
        self.close()
        return False

    def start(self, interactive=False, visible=False, persistent=None):
        self.interactive = interactive or visible
        use_persistent = self.interactive if persistent is None else bool(persistent)
        self._block_resources = (
            not interactive
        )  # parsers block resources even when visible
        self.close()
        self._closed = False
        self._raw_responses = {}
        from browser import init_browser, setup_page

        self.pw, self.browser, self.context, self.page = init_browser(
            self.log_queue,
            headless=not self.interactive,
            persistent=use_persistent,
        )
        if self._block_resources and self.interactive:
            # visible parser mode: init_browser skips setup_page, apply it here
            setup_page(self.page)
        self._setup_response_capture()

    def close(self):
        """Идемпотентный cleanup: tabs + browser + playwright."""
        for tab in self._tabs:
            try:
                if not tab.is_closed():
                    tab.close()
            except Exception:
                pass
        self._tabs = []
        if self.browser or self.pw:
            from browser import close_browser

            close_browser(self.pw, self.browser)
        self.pw = None
        self.browser = None
        self.context = None
        self.page = None
        self._closed = True

    # ── state probes ──

    def is_alive(self):
        """Check if browser/page is still responsive."""
        if not self.page or not self.browser:
            return False
        try:
            self.page.evaluate("1+1")
            return True
        except Exception:
            return False

    def session_state(self):
        """Snapshot lifecycle state для diagnostics/API: без sensitive data."""
        return {
            "alive": self.is_alive(),
            "interactive": self.interactive,
            "closed": self._closed,
            "open_tabs": len([t for t in self._tabs if not t.is_closed()]),
        }

    def is_authenticated(self):
        """Позитивный признак авторизации в текущей странице.

        False — не доказательство анонимности (страница может быть не
        загружена); используется как pre-flight probe перед browser-heavy
        operations.
        """
        if not self.page:
            return False
        try:
            content = self.page.content().lower()
        except Exception:
            return False
        return "logout" in content or "выйти" in content

    def ensure_alive(self, interactive=False):
        """Restart browser if it's dead or unresponsive."""
        if not self.is_alive():
            self.log_queue.put("[*] Браузер не отвечает, перезапускаю...")
            self.start(interactive=interactive)

    # ── response capture ──

    def _setup_response_capture(self):
        """Capture raw server HTML before JS modifies the DOM."""
        from browser import _is_blocked_html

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

    # ── tabs ──

    def create_tab(self):
        """Create a new page (tab) in the same browser context.

        Returns a new Playwright page with resource blocking set up.
        The tab shares cookies/session with the main page. Tab трекинг
        включён: вкладка закрывается вместе с session или явно через
        `close_tab`.
        """
        if not self.context:
            self.start(interactive=False)
        new_page = self.context.new_page()
        if self._block_resources:
            from browser import setup_page

            setup_page(new_page)
        self._tabs.append(new_page)
        return new_page

    def close_tab(self, pw_page):
        """Явно закрывает tab, созданную через create_tab."""
        try:
            if pw_page in self._tabs:
                self._tabs.remove(pw_page)
            if not pw_page.is_closed():
                pw_page.close()
        except Exception:
            pass

    # ── navigation ──

    def fetch(self, url, cancel_event=None):
        if not self.page:
            self.start(interactive=False)
        return self.fetch_with_page(self.page, url, cancel_event=cancel_event)

    def fetch_with_page(self, pw_page, url, cancel_event=None):
        """Fetch a URL using a specific page/tab."""
        from browser import CaptchaRequired, fetch_page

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


# Compatibility alias: legacy имя сохраняется для постепенной миграции consumers.
BrowserSession = ManagedBrowserSession
