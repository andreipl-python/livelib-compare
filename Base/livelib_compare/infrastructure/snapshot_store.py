"""Snapshot/execution report хранилище destructive content workflows (LLC-057).

Перед write operations destructive workflows сохраняют snapshot текущего
содержания книги, после завершения — execution report фактических результатов.
Это основа аудита и анализа/восстановления, но НЕ гарантированный rollback:
LiveLib не предоставляет обратную операцию для delete.

Persistence contract:
- JSON files в `%LOCALAPPDATA%/LiveLibCompare/content_snapshots/`;
- snapshot: kind="content_snapshot", rows текущего содержания + metadata;
- report: kind="execution_report", per-phase фактические результаты
  (cancellation/error не скрывают уже выполненные действия — partial report
  пишется из finally worker);
- всё содержимое проходит centralized diagnostics sanitizer — секреты
  не попадают в storage;
- retention: хранятся последние MAX_STORED_FILES файлов, старее — pruning.

Модуль не выполняет файловых операций при импорте; каталог создаётся лениво
при первом сохранении.
"""

import json
import os
import re
import threading
from datetime import datetime, timezone

SCHEMA_VERSION = 1
MAX_STORED_FILES = 50

DEFAULT_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "content_snapshots",
)

_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9_.-]+")


def _sanitize_filename_part(text):
    return _UNSAFE_FILENAME_CHARS.sub("_", text)[:80] or "unknown"


def _book_slug(book_url):
    match = re.search(r"/book/(\d+)", book_url or "")
    return match.group(1) if match else _sanitize_filename_part(book_url or "unknown")


class ContentSnapshotStore:
    """Файловое хранилище snapshots и execution reports."""

    def __init__(self, base_dir=None):
        self._base_dir = base_dir or DEFAULT_DIR
        self._lock = threading.Lock()

    @property
    def base_dir(self):
        return self._base_dir

    def _ensure_dir(self):
        os.makedirs(self._base_dir, exist_ok=True)

    def _write_json(self, kind, payload, book_url, task_type):
        """Atomic-ish write: tmp file + replace, под lock.

        Sanitization применяется ко всему payload до сериализации —
        секреты не должны попадать в storage даже из legacy данных.
        """
        from diagnostics_sanitizer import sanitize_value

        clean = sanitize_value(payload)
        self._ensure_dir()
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        filename = (
            f"{kind}-{_book_slug(book_url)}-{_sanitize_filename_part(task_type)}"
            f"-{timestamp}.json"
        )
        path = os.path.join(self._base_dir, filename)
        with self._lock:
            from livelib_compare.infrastructure.json_store import atomic_write_json

            atomic_write_json(path, clean, indent=2)
            self._prune()
        return path

    def save_snapshot(self, book_url, rows, task_type, task_id=None):
        """Сохраняет snapshot содержания книги перед write operations.

        `rows` — legacy dicts из read_existing_rows; сохраняются как есть
        (после sanitization) — это точка восстановления/анализа.
        Возвращает путь к файлу.
        """
        payload = {
            "schema_version": SCHEMA_VERSION,
            "kind": "content_snapshot",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "book_url": book_url,
            "task_type": task_type,
            "task_id": task_id,
            "rollback_notice": (
                "snapshot НЕ является гарантированным rollback: LiveLib не "
                "предоставляет обратную операцию для delete"
            ),
            "rows": list(rows),
        }
        return self._write_json("snapshot", payload, book_url, task_type)

    def save_report(self, book_url, report, task_type, task_id=None):
        """Сохраняет execution report фактических результатов workflow.

        `report` — dict произвольной структуры worker; обязательные поля
        добавляются здесь (kind/schema/timestamps). Partial report при
        cancellation/error — нормальный контракт, не exceptional case.
        """
        payload = {
            "schema_version": SCHEMA_VERSION,
            "kind": "execution_report",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "book_url": book_url,
            "task_type": task_type,
            "task_id": task_id,
            "atomic": False,  # LiveLib не поддерживает атомарность — явно
            "report": report,
        }
        return self._write_json("report", payload, book_url, task_type)

    def list_files(self):
        """Список файлов storage (newest first) для анализа/recovery UI."""
        if not os.path.isdir(self._base_dir):
            return []
        paths = [
            os.path.join(self._base_dir, n)
            for n in os.listdir(self._base_dir)
            if n.endswith(".json") and not n.endswith(".tmp")
        ]
        # Сортировка по mtime, а не по имени: lexicographic ordering имён
        # хронологичен только внутри одного префикса kind — `snapshot-` всегда
        # выше `report-`, из-за чего reports вытеснялись pruning'ом независимо
        # от фактического времени создания.
        paths.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        return paths

    def load(self, path):
        """Читает сохранённый snapshot/report. Невалидный JSON → None."""
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def list_snapshots(self, book_url=None):
        """Structured listing сохранённых snapshots для restore UI (LLC-093).

        Возвращает newest-first список dicts: path/created_at/task_type/
        row_count/book_url. Фильтр по book_url если передан. Reports не
        включаются — восстановление возможно только из snapshots.
        """
        entries = []
        for path in self.list_files():
            name = os.path.basename(path)
            if not name.startswith("snapshot-"):
                continue
            # префиксное совпадение slug-должности: подстрока «111» искала по
            # всему имени файла включая timestamp и ловила чужие книги, когда
            # микросекунды содержали цифры slug — флаки гейта (22.12.2026)
            if book_url and not name.startswith(f"snapshot-{_book_slug(book_url)}-"):
                continue
            data = self.load(path)
            if not data or data.get("kind") != "content_snapshot":
                continue
            entries.append(
                {
                    "path": path,
                    "created_at": data.get("created_at", ""),
                    "task_type": data.get("task_type", ""),
                    "book_url": data.get("book_url", ""),
                    "row_count": len(data.get("rows") or []),
                }
            )
        return entries

    def is_path_inside(self, path):
        """True если path находится внутри storage каталога.

        Security boundary для endpoints, принимающих path от клиента:
        arbitrary file read недопустим даже в local-first приложении.
        """
        try:
            base = os.path.realpath(self._base_dir)
            target = os.path.realpath(path)
            return target.startswith(base + os.sep) and os.path.isfile(target)
        except (OSError, ValueError):
            return False

    def _prune(self):
        """Retention: хранятся последние MAX_STORED_FILES файлов."""
        try:
            files = self.list_files()
            for stale in files[MAX_STORED_FILES:]:
                try:
                    os.remove(stale)
                except OSError:
                    pass
        except OSError:
            pass


_default_store = None
_default_lock = threading.Lock()


def get_snapshot_store():
    """Ленивый singleton production storage."""
    global _default_store
    if _default_store is None:
        with _default_lock:
            if _default_store is None:
                _default_store = ContentSnapshotStore()
    return _default_store
