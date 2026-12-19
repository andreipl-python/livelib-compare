"""Append-only JSONL-хранилище диагностических событий.

Модуль намеренно не выполняет файловых операций при импорте. Хранилище
по умолчанию создаётся лениво при первом обращении.
"""

import importlib.metadata
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

from diagnostics_sanitizer import (
    REDACTED,
    is_sensitive_key,
    sanitize_event_payload,
    sanitize_value,
)


DIAGNOSTICS_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "diagnostics",
)
DIAGNOSTICS_FILE = os.path.join(DIAGNOSTICS_DIR, "browser-events.jsonl")

SCHEMA_VERSION = 1
MAX_FILE_BYTES = 10 * 1024 * 1024
ROTATED_FILES_COUNT = 5
RETENTION_DAYS = 180
MAX_READ_LIMIT = 1000
DEFAULT_READ_LIMIT = 100

MAX_TYPE_LENGTH = 80
MAX_FIELD_LENGTH = 160
MAX_MESSAGE_LENGTH = 2000
MAX_CONTEXT_BYTES = 4096
MAX_EVENT_BYTES = 8192

EVENT_TYPE_RE = re.compile(r"^[a-z0-9]+(?:[._-][a-z0-9]+)*$")
ROTATED_FILE_RE_TEMPLATE = r"^{base}\.(\d+)$"

# Рекомендуемый словарь типов событий. Хранилище также проверяет формат
# пользовательских типов, поэтому будущие browser/runtime события не требуют
# изменения схемы.
EVENT_TYPE_CAPTCHA_DETECTED = "captcha_detected"
EVENT_TYPE_CAPTCHA_RESOLVED = "captcha_resolved"
EVENT_TYPE_CAPTCHA_TIMEOUT = "captcha_timeout"
EVENT_TYPE_DDOS_GUARD_DETECTED = "ddos_guard_detected"
EVENT_TYPE_DDOS_GUARD_RESOLVED = "ddos_guard_resolved"
EVENT_TYPE_DDOS_GUARD_TIMEOUT = "ddos_guard_timeout"
EVENT_TYPE_AUTH_REQUIRED = "auth_required"
EVENT_TYPE_AUTH_FAILED = "auth_failed"
EVENT_TYPE_AUTH_SUCCEEDED = "auth_succeeded"
EVENT_TYPE_RATE_LIMITED = "rate_limited"
EVENT_TYPE_SITE_UNAVAILABLE = "site_unavailable"
EVENT_TYPE_NAVIGATION_TIMEOUT = "navigation_timeout"
EVENT_TYPE_NAVIGATION_FAILURE = "navigation_failure"
EVENT_TYPE_DOM_STRUCTURE_CHANGED = "dom_structure_changed"
EVENT_TYPE_SELECTOR_MISSING = "selector_missing"
EVENT_TYPE_BROWSER_LAUNCH_FAILED = "browser_launch_failed"
EVENT_TYPE_BROWSER_CRASHED = "browser_crashed"
EVENT_TYPE_CHROMIUM_RUNTIME_MISSING = "chromium_runtime_missing"
EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_STARTED = "chromium_runtime_install_started"
EVENT_TYPE_CHROMIUM_RUNTIME_INSTALL_RETRY = "chromium_runtime_install_retry"
EVENT_TYPE_CHROMIUM_RUNTIME_VERIFIED = "chromium_runtime_verified"
EVENT_TYPE_CHROMIUM_DOWNLOAD_FAILED = "chromium_download_failed"
EVENT_TYPE_CHROMIUM_VERIFICATION_FAILED = "chromium_verification_failed"
EVENT_TYPE_BROWSER_OPERATION_FAILED = "browser_operation_failed"
EVENT_TYPE_SAVE_RESULT_UNKNOWN = "save_result_unknown"
EVENT_TYPE_SAVE_FAILED = "save_failed"

_ALLOWED_FIELDS = {
    "type",
    "operation",
    "stage",
    "result",
    "duration_ms",
    "error_category",
    "message",
    "task_id",
    "context",
}

_TECHNICAL_VERSIONS_CACHE = None


def utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _reject_json_constant(value):
    raise ValueError(f"non-standard JSON constant {value}")


def _technical_versions():
    global _TECHNICAL_VERSIONS_CACHE
    if _TECHNICAL_VERSIONS_CACHE is None:
        try:
            playwright_version = importlib.metadata.version("playwright")
        except importlib.metadata.PackageNotFoundError:
            playwright_version = "unknown"
        from config import APP_VERSION

        _TECHNICAL_VERSIONS_CACHE = {
            "app_version": APP_VERSION,
            "python_version": ".".join(map(str, sys.version_info[:3])),
            "platform": sys.platform,
            "playwright_version": playwright_version,
        }
    return dict(_TECHNICAL_VERSIONS_CACHE)


def _validate_context(value, path="context", active_containers=None):
    if active_containers is None:
        active_containers = set()
    if isinstance(value, dict):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError(f"{path} содержит циклическую ссылку")
        active_containers.add(container_id)
        try:
            for key, child in value.items():
                if not isinstance(key, str):
                    raise ValueError(f"{path} содержит нестроковый ключ")
                if is_sensitive_key(key):
                    # Sanitizer обычно заменяет такие значения до validation. Эта
                    # проверка является defence-in-depth: bool/None/пустая строка
                    # не содержат секрет, а всё остальное должно быть уже redact.
                    unsafe_secret_value = (
                        isinstance(child, str) and child not in {"", REDACTED}
                    ) or (
                        child is not None and not isinstance(child, (str, bool))
                    )
                    if unsafe_secret_value:
                        raise ValueError(f"{path}.{key} содержит неочищенное секретное значение")
                _validate_context(child, f"{path}.{key}", active_containers)
        finally:
            active_containers.remove(container_id)
        return
    if isinstance(value, list):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError(f"{path} содержит циклическую ссылку")
        active_containers.add(container_id)
        try:
            for index, child in enumerate(value):
                _validate_context(child, f"{path}[{index}]", active_containers)
        finally:
            active_containers.remove(container_id)
        return
    if value is None or isinstance(value, (str, int, float, bool)):
        return
    raise ValueError(f"{path} содержит не-JSON значение типа {type(value).__name__}")


def _optional_string(payload, key, max_length=MAX_FIELD_LENGTH):
    if key not in payload:
        return None
    value = payload[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} должно быть строкой")
    value = value.strip()
    if len(value) > max_length:
        raise ValueError(f"{key} превышает {max_length} символов")
    return value or None


def normalize_event(payload):
    """Проверяет и обогащает одно диагностическое событие.

    Идентификатор, время и версия схемы задаются только серверной стороной:
    вызывающий код не может передать id, timestamp или schema_version.
    """
    if not isinstance(payload, dict):
        raise ValueError("диагностическое событие должно быть JSON object")
    if any(not isinstance(key, str) for key in payload):
        raise ValueError("диагностическое событие содержит нестроковый top-level ключ")

    # Все diagnostics events проходят единую фильтрацию до validation и записи.
    payload = sanitize_event_payload(payload)

    unknown = sorted(set(payload) - _ALLOWED_FIELDS)
    if unknown:
        raise ValueError("неподдерживаемые поля диагностического события: " + ", ".join(unknown))

    event_type = payload.get("type")
    if not isinstance(event_type, str) or not event_type.strip():
        raise ValueError("type обязателен")
    event_type = event_type.strip()
    if len(event_type) > MAX_TYPE_LENGTH:
        raise ValueError(f"type превышает {MAX_TYPE_LENGTH} символов")
    if not EVENT_TYPE_RE.match(event_type):
        raise ValueError("type должен быть lowercase snake/dot/dash alphanumeric")

    context = payload.get("context", {})
    if not isinstance(context, dict):
        raise ValueError("context должен быть object")
    _validate_context(context)
    try:
        context_json = json.dumps(context, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"context не сериализуется в JSON: {exc}") from exc
    if len(context_json.encode("utf-8")) > MAX_CONTEXT_BYTES:
        raise ValueError(f"context превышает {MAX_CONTEXT_BYTES} байт")

    event = {
        "schema_version": SCHEMA_VERSION,
        "id": uuid.uuid4().hex,
        "timestamp": utc_now_iso(),
        "type": event_type,
    }

    for key in ("operation", "stage", "result", "error_category", "task_id"):
        value = _optional_string(payload, key)
        if value is not None:
            event[key] = value

    message = _optional_string(payload, "message", MAX_MESSAGE_LENGTH)
    if message is not None:
        event["message"] = message

    if "duration_ms" in payload:
        duration = payload["duration_ms"]
        if isinstance(duration, bool) or not isinstance(duration, (int, float)):
            raise ValueError("duration_ms должно быть неотрицательным числом")
        if duration < 0:
            raise ValueError("duration_ms должно быть неотрицательным числом")
        event["duration_ms"] = duration

    event["context"] = context
    event.update(_technical_versions())

    try:
        serialized = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"event не сериализуется в JSON: {exc}") from exc
    if len(serialized.encode("utf-8")) > MAX_EVENT_BYTES:
        raise ValueError(f"event превышает {MAX_EVENT_BYTES} байт")
    return event


class DiagnosticsStore:
    """Небольшое потокобезопасное append-only JSONL-хранилище с ротацией и retention."""

    def __init__(
        self,
        file_path=DIAGNOSTICS_FILE,
        max_file_bytes=MAX_FILE_BYTES,
        rotated_files_count=ROTATED_FILES_COUNT,
        retention_days=RETENTION_DAYS,
    ):
        if max_file_bytes <= 0:
            raise ValueError("max_file_bytes должен быть положительным")
        if rotated_files_count < 0:
            raise ValueError("rotated_files_count должен быть неотрицательным")
        if retention_days <= 0:
            raise ValueError("retention_days должен быть положительным")
        self.file_path = os.path.abspath(file_path)
        self.max_file_bytes = max_file_bytes
        self.rotated_files_count = rotated_files_count
        self.retention_days = retention_days
        self._lock = threading.RLock()
        os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
        self._enforce_retention()

    def append_event(self, payload):
        event = normalize_event(payload)
        line = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
        line_size = len(line.encode("utf-8"))
        if line_size > self.max_file_bytes:
            raise ValueError("диагностическое событие превышает настроенный максимальный размер файла")

        with self._lock:
            os.makedirs(os.path.dirname(self.file_path), exist_ok=True)
            self._enforce_retention()
            if os.path.exists(self.file_path):
                active_size = os.path.getsize(self.file_path)
                if active_size > 0 and active_size + line_size > self.max_file_bytes:
                    self._rotate_locked()
            with open(self.file_path, "a", encoding="utf-8", newline="") as handle:
                handle.write(line)
                handle.flush()
        return event

    def read_events(self, limit=DEFAULT_READ_LIMIT, event_type=None):
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError("limit должен быть целым числом")
        if limit < 1 or limit > MAX_READ_LIMIT:
            raise ValueError(f"limit должен быть от 1 до {MAX_READ_LIMIT}")
        if event_type is not None and not isinstance(event_type, str):
            raise ValueError("event_type должен быть строкой")

        events = []
        scanned_lines = 0
        corrupted_lines = 0
        files = []
        with self._lock:
            existing_files = self._existing_files_newest_first()
            files = list(existing_files)
            for path in existing_files:
                try:
                    with open(path, "r", encoding="utf-8", errors="replace") as handle:
                        lines = handle.read().splitlines()
                except OSError:
                    continue
                for line in reversed(lines):
                    scanned_lines += 1
                    if not line.strip():
                        corrupted_lines += 1
                        continue
                    try:
                        event = json.loads(line, parse_constant=_reject_json_constant)
                    except ValueError:
                        corrupted_lines += 1
                        continue
                    if not isinstance(event, dict):
                        corrupted_lines += 1
                        continue
                    # Повторная санитизация при чтении защищает от старых или
                    # вручную изменённых JSONL rows, созданных до появления
                    # обязательной фильтрации на записи.
                    event = sanitize_value(event)
                    if event_type and event.get("type") != event_type:
                        continue
                    if len(events) < limit:
                        events.append(event)
            total_bytes = self.get_total_size()

        return {
            "events": events,
            "count": len(events),
            "stats": {
                "scanned_lines": scanned_lines,
                "corrupted_lines": corrupted_lines,
                "file_count": len(files),
                "total_bytes": total_bytes,
            },
        }

    def get_total_size(self):
        with self._lock:
            total = 0
            for path in self._existing_files_newest_first():
                try:
                    total += os.path.getsize(path)
                except OSError:
                    pass
            return total

    def _rotated_path(self, index):
        return f"{self.file_path}.{index}"

    def _existing_files_newest_first(self):
        files = []
        if os.path.exists(self.file_path):
            files.append(self.file_path)
        for index in range(1, self.rotated_files_count + 1):
            path = self._rotated_path(index)
            if os.path.exists(path):
                files.append(path)
        return files

    def _rotate_locked(self):
        if self.rotated_files_count == 0:
            try:
                os.remove(self.file_path)
            except FileNotFoundError:
                pass
            return
        for index in range(self.rotated_files_count - 1, 0, -1):
            source = self._rotated_path(index)
            destination = self._rotated_path(index + 1)
            if os.path.exists(source):
                os.replace(source, destination)
        if os.path.exists(self.file_path):
            os.replace(self.file_path, self._rotated_path(1))

    def _enforce_retention(self):
        directory = os.path.dirname(self.file_path)
        if not os.path.isdir(directory):
            return
        cutoff = time.time() - self.retention_days * 86400
        base_name = os.path.basename(self.file_path)
        rotated_re = re.compile(ROTATED_FILE_RE_TEMPLATE.format(base=re.escape(base_name)))
        for fname in os.listdir(directory):
            match = rotated_re.match(fname)
            if not match:
                continue
            index = int(match.group(1))
            path = os.path.join(directory, fname)
            try:
                if index > self.rotated_files_count or os.path.getmtime(path) < cutoff:
                    os.remove(path)
            except OSError:
                pass


_DEFAULT_STORE = None
_DEFAULT_STORE_LOCK = threading.Lock()


def get_diagnostics_store():
    global _DEFAULT_STORE
    if _DEFAULT_STORE is None:
        with _DEFAULT_STORE_LOCK:
            if _DEFAULT_STORE is None:
                _DEFAULT_STORE = DiagnosticsStore()
    return _DEFAULT_STORE


def append_diagnostic_event(payload):
    return get_diagnostics_store().append_event(payload)
