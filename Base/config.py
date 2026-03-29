"""
Centralized configuration: constants, regex patterns, paths, settings management.
"""

import os
import re
import json
import sys


def resource_path(relative_path):
    """Get absolute path to resource, works for dev and for PyInstaller."""
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.abspath(os.path.dirname(__file__)), relative_path)


APP_VERSION = "3.1.9"
BASE_URL = "https://www.livelib.ru"
TASK_EXPIRY_SECONDS = 600
MAX_PARALLEL_TABS = 4

# ── Directories ──

SAVED_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "LiveLibCompare", "saved"
)
os.makedirs(SAVED_DIR, exist_ok=True)

VIZ_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "viz",
)
os.makedirs(VIZ_DIR, exist_ok=True)

PW_PROFILE_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "pw_profile",
)

BROWSERS_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "ms-playwright"
)
# Force Playwright to use system AppData, not _MEIPASS
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = BROWSERS_PATH

SETTINGS_FILE = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "settings.json",
)

_DEFAULT_TELEGRAM_BOT_TOKEN = "8615485194:AAGBqf4qtaKLpkMJcLqpYIuG6eBr0s0Zyyw"

# ── Pre-compiled regex patterns ──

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
# Base genre stems — matching uses \w* suffix to catch plural/case forms
_GENRE_TAGS = {
    "стихотворени",
    "поэм",
    "отрывок",
    "отрывки",
    "рассказ",
    "рассказы",
    "повесть",
    "повести",
    "роман",
    "романы",
    "пьеса",
    "пьесы",
    "сказка",
    "сказки",
    "эссе",
    "очерк",
    "очерки",
    "цикл",
    "баллада",
    "баллады",
    "песня",
    "песни",
    "миниатюра",
    "миниатюры",
    "новелла",
    "новеллы",
    "статья",
    "статьи",
    "микрорассказ",
    "драма",
    "драмы",
    "ода",
    "оды",
    "басня",
    "басни",
    "сонет",
    "сонеты",
    "элегия",
    "элегии",
    "притча",
    "притчи",
    "фрагмент",
    "фрагменты",
}
RE_ROMAN_PREFIX = re.compile(r"^[IVXLCDM]+\.\s+")
RE_AUTHOR_FULLNAME = re.compile(
    r"^([А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z][а-яёa-z]+){1,2})\.\s*(.+)$"
)
RE_AUTHOR_INITIALS = re.compile(
    r"^((?:[А-ЯЁA-Z]\.\s*){1,2}[А-ЯЁA-Z][а-яёa-z]+)\.\s*(.+)$"
)
RE_PAGE_REF = re.compile(r",?\s*стр\.\s*\d+(?:\s*[-–—]\s*\d+)?")
RE_TRAILING_PAGE = re.compile(r"[\s.…·,*]{2,}\d{1,4}\s*$")
RE_ANGLE_BRACKETS = re.compile(r"<([^>]+)>")
RE_ASTERISKS = re.compile(r"\s*\*+\s*")
RE_DOT_LEADERS = re.compile(r"\s*(?:\.{3,}|…)[\s.…·]*\d*\s*$")
RE_SPACED_YEAR_LINE = re.compile(
    r"^\s*\d{1,2}(?:\s+\d{1,2}){2,}(?:\s*[—–-]\s*\d{1,2}(?:\s+\d{1,2}){2,})?\s*$"
)
RE_SPACED_YEAR_PREFIX = re.compile(r"^(\d{1,2}(?:\s+\d{1,2}){2,})\s+")
RE_TRANSLATOR = re.compile(
    r"(?:перевод(?:чик)?|пер\.|п\.)\s+"
    r"(?:с\s+[а-яё]+\s+)?"
    r"((?:[А-ЯЁ]\.\s*){0,2}[А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё]+)?)",
    re.IGNORECASE,
)
RE_INCIPIT_PAREN = re.compile(r"\(«([^»]+)»\)")
RE_QUOTED_START = re.compile(r'^[«"„]')

_NONFICTION_GENRES = {
    "статья",
    "статьи",
    "очерк",
    "очерки",
    "эссе",
    "предисловие",
    "послесловие",
    "рецензия",
    "комментарии",
}

GARBAGE_WORDS = {"произведение", "смотреть", "развернуть", "свернуть", "содержание"}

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


# ── Settings management ──


def load_settings():
    """Load settings from JSON file."""
    defaults = {
        "livelib_login": "",
        "livelib_password": "",
        "telegram_chat_id": "",
        "telegram_bot_token": _DEFAULT_TELEGRAM_BOT_TOKEN,
    }
    try:
        if os.path.exists(SETTINGS_FILE):
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            defaults.update(data)
    except Exception:
        pass
    return defaults


def save_settings(data):
    """Save settings to JSON file."""
    os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_credentials():
    """Get LiveLib login/password from settings."""
    s = load_settings()
    return s.get("livelib_login", ""), s.get("livelib_password", "")


def send_telegram_notification(message):
    """Send a Telegram notification to the configured chat."""
    s = load_settings()
    chat_id = s.get("telegram_chat_id", "").strip()
    token = s.get("telegram_bot_token", _DEFAULT_TELEGRAM_BOT_TOKEN).strip()
    if not chat_id or not token:
        return
    try:
        import urllib.request
        import urllib.parse

        url = (
            f"https://api.telegram.org/bot{token}/sendMessage?"
            + urllib.parse.urlencode(
                {"chat_id": chat_id, "text": message, "parse_mode": "HTML"}
            )
        )
        urllib.request.urlopen(url, timeout=10)
    except Exception:
        pass
