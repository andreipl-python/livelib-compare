# -*- coding: utf-8 -*-
"""Regression coverage консолидации logging (LLC-090).

Решение задачи — documented retention: legacy plaintext file logging сохраняется
как единственный durable (переживающий перезапуск) troubleshooting pipeline.
Гарантии:
- весь вывод проходит через sanitization;
- файлы ограничены rotation (bounded security surface);
- tap point сообщений задач единственный (drain в tasks.py);
- diagnostics остаётся структурированным operational pipeline.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parent.parent.parent


def test_all_log_output_is_sanitized():
    src = (ROOT / "Base" / "logging_system.py").read_text(encoding="utf-8")
    assert "_SanitizingFormatter" in src
    assert "sanitize_text" in src and "sanitize_value" in src
    # каждая публичная функция записи использует _safe_log_value или formatter sanitization
    for func in ("log_task_message", "log_error", "log_info", "log_debug", "log_task_start"):
        m = re.search(rf"def {func}\(.*?\n(.*?)(?=\n\ndef )", src, re.S)
        assert m, f"не найдена функция {func}"
        assert "_safe_log_value" in m.group(1), f"{func} пишет без sanitization"


def test_log_files_bounded_by_rotation():
    src = (ROOT / "Base" / "logging_system.py").read_text(encoding="utf-8")
    assert "RotatingFileHandler" in src
    assert re.search(r"maxBytes=MAX_LOG_SIZE", src)
    assert re.search(r"backupCount=BACKUP_COUNT", src)
    # разумные пределы: не более 10MB на файл и не более 5 backup
    size = int(re.search(r"MAX_LOG_SIZE\s*=\s*(\d+)\s*\*\s*1024\s*\*\s*1024", src).group(1))
    backups = int(re.search(r"BACKUP_COUNT\s*=\s*(\d+)", src).group(1))
    assert size <= 10 and backups <= 5


def test_task_message_tap_point_is_single():
    """Сообщения задач попадают в file log только через drain в tasks.py — нет размазанных вызовов."""
    offenders = []
    for path in (ROOT / "Base").rglob("*.py"):
        if "logging_system.py" in path.name or "tasks.py" == path.name:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "log_task_message" in text:
            offenders.append(str(path))
    assert offenders == [], f"log_task_message вызывается вне единого tap point: {offenders}"


def test_logging_decision_documented():
    doc = (ROOT / "docs" / "PROJECT_MAP.md").read_text(encoding="utf-8")
    assert "logging" in doc.lower() or (ROOT / "docs" / "LOGGING_DECISION.md").exists()
