# -*- coding: utf-8 -*-
"""Persistent кэш проставленных языков произведений (29.12.2026, Ф4).

Одно и то же произведение встречается в десятках книг: без памяти программа
заходила в его карточку браузером при каждом заполнении — открыть форму,
переключить язык, пересохранить. Здесь хранится, какие язык и язык
оригинала программа уже записала в карточку: при повторном появлении
произведения с ТЕМИ ЖЕ значениями заход ради языка не нужен. Если в новой
книге язык задан другой — значения не совпадут, заход и перезапись
состоятся как раньше.

Кэшируются ТОЛЬКО языки: форма, автор и переводчик видны из содержания
книги и потому проверяются дёшево, а их кэширование превратило бы память
в бетон.

Persistence contract — как у match_cache: один JSON
`%LOCALAPPDATA%/LiveLibCompare/work_lang_cache.json`, atomic write,
весь IO под lock, eviction самых старых при превышении.
"""

import json
import os
import threading
import time

MAX_ENTRIES = 10000

DEFAULT_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "work_lang_cache.json",
)


class WorkLangCache:
    """Thread-safe persistent кэш work_id → {lang, original, ts}."""

    def __init__(self, path=None):
        self._path = path or DEFAULT_PATH
        self._lock = threading.Lock()
        self._entries = None

    @property
    def path(self):
        return self._path

    def _load(self):
        if self._entries is not None:
            return
        try:
            with open(self._path, encoding="utf-8") as f:
                data = json.load(f)
            self._entries = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            self._entries = {}

    def _save(self):
        os.makedirs(os.path.dirname(self._path), exist_ok=True)
        tmp = self._path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._entries, f, ensure_ascii=False)
        os.replace(tmp, self._path)

    def get(self, work_id):
        """{lang, original} или None."""
        with self._lock:
            self._load()
            entry = self._entries.get(str(work_id))
            if not entry:
                return None
            return {"lang": entry.get("lang", ""), "original": entry.get("original", "")}

    def put(self, work_id, lang, original):
        if not work_id:
            return
        with self._lock:
            self._load()
            self._entries[str(work_id)] = {
                "lang": lang or "", "original": original or "", "ts": time.time(),
            }
            if len(self._entries) > MAX_ENTRIES:
                # eviction самых старых
                ordered = sorted(self._entries.items(), key=lambda kv: kv[1].get("ts", 0))
                for key, _v in ordered[: len(self._entries) - MAX_ENTRIES]:
                    del self._entries[key]
            self._save()


_INSTANCE = None
_INSTANCE_LOCK = threading.Lock()


def get_work_lang_cache():
    global _INSTANCE
    with _INSTANCE_LOCK:
        if _INSTANCE is None:
            _INSTANCE = WorkLangCache()
        return _INSTANCE
