"""Какие карточки произведений уже пересохранены для книги.

Повторное заполнение книги на двести пунктов иначе заново открывало бы все
двести форм правки. Ключ — книга и произведение вместе: язык показывается в
изданиях, поэтому новая книга требует нового сохранения.
"""

import json
import os
import re
import threading

from livelib_compare.infrastructure.json_store import atomic_write_json

DEFAULT_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "work_cards.json",
)


def _book_id(book_url):
    m = re.search(r"/book/(\d+)", book_url or "")
    return m.group(1) if m else ""


class WorkCardStore:
    def __init__(self, path=None):
        self._path = path or DEFAULT_PATH
        self._lock = threading.Lock()

    def _load(self):
        try:
            with open(self._path, encoding="utf-8") as fh:
                data = json.load(fh)
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}  # потеря файла означает лишь повторное сохранение

    def saved_works(self, book_url):
        with self._lock:
            return set(self._load().get(_book_id(book_url), []))

    def mark_saved(self, book_url, work_id):
        book = _book_id(book_url)
        if not book:
            return
        with self._lock:
            data = self._load()
            works = data.setdefault(book, [])
            if str(work_id) in works:
                return
            works.append(str(work_id))
            try:
                atomic_write_json(self._path, data)
            except OSError:
                pass


_default = WorkCardStore()


def get_work_card_store():
    return _default
