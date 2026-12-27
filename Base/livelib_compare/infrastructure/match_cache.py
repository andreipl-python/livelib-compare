"""Persistent кэш подтверждённых соответствий title+author → work_id (LLC-094).

Источники записи — только подтверждённые соответствия:
- confident auto-match в search_and_score (score >= CONFIDENT_THRESHOLD,
  что на практике означает совпавшего автора — author bonus доминирует);
- ручной выбор пользователя в премодерации (любой best_match в
  premod_results — пользователь видел и подтвердил вариант).

Чтение — в search_and_score до fallback-цепочки: cached work_id ищется
в результатах первого поиска. Наличие в выдаче самого сайта — независимое
подтверждение: кэш не может привязать произведение, которое сайт не вернул
по этому запросу. Cache hit исключает до 2 лишних поисков fallback-цепочки
и устраняет mis-picks при изменении скоринга.

Persistence contract:
- один JSON `%LOCALAPPDATA%/LiveLibCompare/match_cache.json`;
- key: normalized «title|author» (author может быть пустым — см. ниже);
- atomic write через json_store; весь IO под lock;
- eviction: при превышении MAX_ENTRIES удаляются наиболее старые по ts.

Семантика ключей без автора: title-only записи менее надёжны (одинаковые
названия у разных авторов), поэтому чтение строгое: item с автором ищет
только title|author, без автора — только title-only. Перекрёстных lookup нет.
"""

import json
import os
import re
import threading
import time

SCHEMA_VERSION = 1
MAX_ENTRIES = 5000
# Порог confident auto-match — зеркало порога strict в search_and_score.
# Выше него author bonus практически гарантирован, т.е. соответствие надёжно.
CONFIDENT_THRESHOLD = 1000

DEFAULT_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "match_cache.json",
)

_WS = re.compile(r"\s+")


def normalize_key_part(text):
    """Нормализация компонента ключа: lowercase, collapse whitespace, strip.

    ё→е: пользователи и сайт непоследовательны в употреблении ё, а это
    одно и то же произведение.
    """
    return _WS.sub(" ", (text or "").strip().lower().replace("ё", "е"))


def make_key(title, author):
    # author канонизируется к фамилии (последний токен): write path передаёт
    # filter_author-фамилию, research/premod — полное имя; без канонизации
    # ключи одного произведения расходились и кэш не срабатывал.
    # Коллизии однофамильцев смягчены title-компонентом ключа и
    # независимым подтверждением через выдачу сайта при чтении.
    author_norm = normalize_key_part(author)
    if author_norm:
        author_norm = author_norm.split()[-1]
    return normalize_key_part(title) + "|" + author_norm


class MatchCache:
    """Thread-safe persistent кэш соответствий."""

    def __init__(self, path=None):
        self._path = path or DEFAULT_PATH
        self._lock = threading.Lock()
        self._entries = None  # lazy load

    @property
    def path(self):
        return self._path

    def _load(self):
        if self._entries is not None:
            return
        self._entries = {}
        try:
            with open(self._path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict) and data.get("schema_version") == SCHEMA_VERSION:
                entries = data.get("entries")
                if isinstance(entries, dict):
                    self._entries = entries
        except FileNotFoundError:
            pass
        except (json.JSONDecodeError, OSError):
            # corrupt cache не должен ломать workflows — начинаем с пустого;
            # файл перезапишется при первой записи
            pass

    def get(self, title, author):
        """work_id по ключу или None. Обновляет hit-count и ts (LRU).

        Доверие только записям с source=«confirmed» — решениям Архивариуса
        на экране премодерации. Записи без пометки происхождения — наследие
        эпохи автокэширования (до 22.12.2026), непроверенная смесь верных и
        ошибочных совпадений: различить их нельзя, поэтому они инертны.
        Файл при этом не удаляется — новые подтверждения пишутся поверх."""
        key = make_key(title, author)
        with self._lock:
            self._load()
            entry = self._entries.get(key)
            if not entry:
                return None
            if entry.get("source") != "confirmed":
                return None
            work_id = entry.get("work_id")
            if not work_id:
                return None
            entry["hits"] = int(entry.get("hits", 0)) + 1
            entry["ts"] = time.time()
            self._save_locked()
            return str(work_id)

    def put(self, title, author, work_id, matched_text="", source="confirmed"):
        """Запоминает соответствие. Пустые title/work_id игнорируются.

        source — происхождение записи; читаются только «confirmed»."""
        if not (title or "").strip() or not str(work_id or "").strip():
            return
        key = make_key(title, author)
        with self._lock:
            self._load()
            existing = self._entries.get(key)
            self._entries[key] = {
                "work_id": str(work_id),
                "author": (author or "").strip(),
                "title": (title or "").strip(),
                "matched_text": (matched_text or "")[:200],
                "ts": time.time(),
                "hits": int(existing.get("hits", 0)) if existing else 0,
                "source": source,
            }
            self._evict_locked()
            self._save_locked()

    def forget(self, title, author):
        """Забывает соответствие: архивариус решил, что это не то произведение."""
        with self._lock:
            self._load()
            if self._entries.pop(make_key(title, author), None) is not None:
                self._save_locked()

    def _evict_locked(self):
        if len(self._entries) <= MAX_ENTRIES:
            return
        ordered = sorted(
            self._entries.items(), key=lambda kv: kv[1].get("ts", 0)
        )
        for key, _v in ordered[: len(self._entries) - MAX_ENTRIES]:
            del self._entries[key]

    def _save_locked(self):
        from livelib_compare.infrastructure.json_store import atomic_write_json

        payload = {"schema_version": SCHEMA_VERSION, "entries": self._entries}
        try:
            atomic_write_json(self._path, payload)
        except OSError:
            # кэш — opportunistic optimization: ошибка записи не должна
            # прерывать content workflow
            pass

    def stats(self):
        with self._lock:
            self._load()
            total_hits = sum(int(e.get("hits", 0)) for e in self._entries.values())
            return {"entries": len(self._entries), "total_hits": total_hits}


_default_cache = None
_default_lock = threading.Lock()


def get_match_cache():
    global _default_cache
    if _default_cache is None:
        with _default_lock:
            if _default_cache is None:
                _default_cache = MatchCache()
    return _default_cache
