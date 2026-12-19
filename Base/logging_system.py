"""
Persistent file logging with size-based rotation.

Writes all task log messages to a rotating log file.
Max size: 5 MB per file, keeps 2 backup files.
"""

import logging
import os
import sys
import datetime
from logging.handlers import RotatingFileHandler

from config import APP_VERSION
from diagnostics_sanitizer import sanitize_text, sanitize_value

LOG_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "logs",
)
os.makedirs(LOG_DIR, exist_ok=True)

LOG_FILE = os.path.join(LOG_DIR, "livelib_compare.log")
MAX_LOG_SIZE = 5 * 1024 * 1024  # 5 MB
BACKUP_COUNT = 2

class _SanitizingFormatter(logging.Formatter):
    """Очищает финальную строку лога, включая rendered traceback."""

    def format(self, record):
        return sanitize_text(super().format(record))


def _safe_log_value(value):
    """Очищает значение для лога, не допуская падения logging из-за данных."""
    try:
        return sanitize_value(value)
    except Exception:
        return "<unserializable>"


# ── Logger setup ──

_logger = logging.getLogger("LiveLibCompare")
_logger.setLevel(logging.DEBUG)

_handler = RotatingFileHandler(
    LOG_FILE, maxBytes=MAX_LOG_SIZE, backupCount=BACKUP_COUNT, encoding="utf-8"
)
_handler.setLevel(logging.DEBUG)
_formatter = _SanitizingFormatter("%(asctime)s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
_handler.setFormatter(_formatter)
_logger.addHandler(_handler)

# Also log to stderr for dev
_stderr_handler = logging.StreamHandler(sys.stderr)
_stderr_handler.setLevel(logging.WARNING)
_stderr_handler.setFormatter(_formatter)
_logger.addHandler(_stderr_handler)


def log_startup():
    """Log application startup."""
    _logger.info("=" * 60)
    _logger.info(f"LiveLib Compare v{APP_VERSION} started")
    _logger.info("=" * 60)


def log_task_start(task_id, task_type, params=None):
    """Log the start of a background task."""
    safe_params = _safe_log_value(params) if params else None
    _logger.info(f"[TASK {task_id}] START {task_type}" + (f" | {safe_params}" if safe_params else ""))


def log_task_message(task_id, message):
    """Log a single task log message (from log_queue)."""
    _logger.info(f"[TASK {task_id}] {_safe_log_value(message)}")


def log_task_end(task_id, task_type=""):
    """Log the end of a background task."""
    _logger.info(f"[TASK {task_id}] END {task_type}")


def log_error(context, error):
    """Log an error."""
    _logger.error(f"[ERROR] {_safe_log_value(context)}: {_safe_log_value(error)}")


def log_info(message):
    """Log a general info message."""
    _logger.info(_safe_log_value(message))


def log_debug(message):
    """Log a debug message."""
    _logger.debug(_safe_log_value(message))


def get_log_file_path():
    """Return the path to the current log file."""
    return LOG_FILE


def get_all_log_files():
    """Return list of all log files (current + backups), sorted newest first."""
    files = []
    if os.path.exists(LOG_FILE):
        files.append(LOG_FILE)
    for i in range(1, BACKUP_COUNT + 1):
        bak = f"{LOG_FILE}.{i}"
        if os.path.exists(bak):
            files.append(bak)
    return files


def get_log_size_info():
    """Return total size of all log files in bytes."""
    total = 0
    for f in get_all_log_files():
        try:
            total += os.path.getsize(f)
        except OSError:
            pass
    return total


def export_logs_combined():
    """Read and combine all log files into a single string (newest first)."""
    parts = []
    for f in get_all_log_files():
        try:
            with open(f, "r", encoding="utf-8") as fh:
                parts.append(fh.read())
        except Exception:
            pass
    return "\n".join(parts)
