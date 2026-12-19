"""Reusable offline harness for parser HTML fixtures.

The fakes here implement only the small session/page surface used by parser
functions. They never open a browser and never perform network I/O.
"""

import json
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures" / "parser"


def load_manifest():
    return json.loads((FIXTURE_DIR / "manifest.json").read_text(encoding="utf-8"))


def fixture_path(name):
    fixtures = load_manifest()["fixtures"]
    if name not in fixtures:
        raise KeyError(f"Unknown parser fixture: {name}")
    return FIXTURE_DIR / name


def load_fixture(name):
    return fixture_path(name).read_text(encoding="utf-8")


def fixture_type(name):
    return load_manifest()["fixtures"][name]["type"]


class NullLocator:
    """Minimal non-matching Playwright locator used by parser retry/expand code."""

    def count(self):
        return 0

    @property
    def first(self):
        return self

    def locator(self, _selector):
        return self

    def click(self, **_kwargs):
        return None

    def wait_for(self, **_kwargs):
        return None

    def is_visible(self, **_kwargs):
        return False


class FakePage:
    """Minimal Playwright page facade for offline parser tests."""

    def __init__(self, html, evaluate_items=None):
        self._html = html
        self.evaluate_items = list(evaluate_items or [])
        self.evaluate_calls = 0
        self.wait_timeouts = []

    def locator(self, _selector):
        return NullLocator()

    def wait_for_timeout(self, milliseconds):
        self.wait_timeouts.append(milliseconds)

    def content(self):
        return self._html

    def evaluate(self, _script):
        self.evaluate_calls += 1
        return list(self.evaluate_items)


class FakeParserSession:
    """Minimal session facade with fetch() and page used by parser functions."""

    def __init__(self, html, evaluate_items=None, page_html=None, html_by_url=None):
        self.html = html
        self.html_by_url = dict(html_by_url or {})
        self.page = FakePage(page_html if page_html is not None else html, evaluate_items)
        self.fetched_urls = []

    def fetch(self, url, cancel_event=None):
        self.fetched_urls.append(url)
        return self.html_by_url.get(url, self.html)
