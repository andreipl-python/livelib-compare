"""
Browser infrastructure: Playwright session management, page fetching,
DDoS-Guard/captcha handling, resource blocking.
"""

import os
import re
import time

from browser_runtime import BrowserRuntimeError, get_browser_runtime_manager
from config import (
    BLOCKED_DOMAINS,
    BLOCKED_RESOURCE_TYPES,
    PW_PROFILE_DIR,
)


from livelib_compare.infrastructure.navigation_guard import (
    CaptchaRequired as _GuardCaptchaRequired,
    NavigationGuard,
    is_blocked_html,
    is_redirect_page,
    page_is_blocked,
)


CaptchaRequired = _GuardCaptchaRequired


def ensure_chromium(log_queue=None, runtime_manager=None):
    """Проверяет и при необходимости восстанавливает совместимый Chromium."""
    def progress(message):
        if log_queue:
            log_queue.put(message)

    try:
        manager = runtime_manager or get_browser_runtime_manager()
        return manager.ensure_ready(progress_callback=progress, verify_launch=True)
    except BrowserRuntimeError as exc:
        if log_queue:
            suffix = ""
            if "продолжат работать" not in str(exc):
                suffix = " Функции приложения, которым браузер не нужен, продолжат работать."
            log_queue.put(f"[!] Не удалось подготовить браузер: {exc}{suffix}")
        raise


def _is_blocked_html(html: str) -> bool:
    """Check whether HTML is an anti-bot challenge page (делегирует guard)."""
    return is_blocked_html(html)

def setup_page(pw_page):
    """Block images, CSS, fonts and trackers — we only need HTML text.

    When the page is on a DDoS-Guard / captcha challenge, allow ALL
    resources so the user can see and solve the captcha (images, etc.).
    """

    def handle_route(route):
        # On captcha/blocked pages let everything through
        try:
            page_url = route.request.frame.url.lower()
        except Exception:
            page_url = ""
        if (
            "ddos-guard" in page_url
            or "ddg-captcha" in page_url
            or "ratelimitcaptcha" in page_url
        ):
            route.continue_()
            return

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
    return page_is_blocked(pw_page, html)

def _is_redirect_page(html):
    """Check if page is the LiveLib JS redirect ('Пожалуйста, подождите...')."""
    return is_redirect_page(html)
def fetch_page(pw_page, url, log_queue, interactive=False, cancel_event=None):
    """Navigate to URL, handle rate-limit / DDoS-Guard, return HTML.

    Реализация — `NavigationGuard` (LLC-042): anti-bot эпизоды фиксируются
    diagnostics events; поведение не изменено.
    """
    return NavigationGuard(log_queue).fetch(
        pw_page, url, interactive=interactive, cancel_event=cancel_event
    )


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

    # Прямой запуск браузера вне application factory (live tests, ручные утилиты)
    # сохраняет прежнее поведение runtime paths/environment.
    from config import init_runtime_paths

    init_runtime_paths()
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
        if headless:
            # В headless-режиме установленный Chrome на текущей машине регулярно
            # не успевает/не может подключиться к Playwright и каждый раз добавляет
            # 30 секунд timeout перед рабочим bundled Chromium. Сначала используем
            # совместимый Chromium с тем же persistent profile; visible-режим не
            # меняем, чтобы не влиять на ручную верификацию пользователя.
            strategies = [
                ("профиль + Chromium", PW_PROFILE_DIR, {}),
                ("профиль + Chrome", PW_PROFILE_DIR, {"channel": "chrome"}),
                ("чистый профиль", tmp_dir, {}),
            ]
        else:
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


# BrowserSession перенесён в infrastructure adapter (LLC-041) с lifecycle
# hardening; имя re-exported для совместимости legacy consumers.
from livelib_compare.infrastructure.browser_adapter import (
    BrowserSession,
    ManagedBrowserSession,
)

