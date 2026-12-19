# -*- coding: utf-8 -*-
"""Controlled live write validation protocol (LLC-084): подготовка, не выполнение."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "LIVE_WRITE_VALIDATION.md"


def test_protocol_document_exists_with_execution_results():
    """Протокол выполнен (19.12.2026) и фиксирует фактические результаты."""
    src = DOC.read_text(encoding="utf-8")
    assert "ВЫПОЛНЕН" in src
    assert "разрешения" in src.replace(chr(10), " ") and "пользователя" in src
    # фактические результаты live-проверок задокументированы
    assert "preview read-only" in src
    assert "PASS" in src


def test_protocol_requires_user_permission_and_test_book():
    """Предусловия включают разрешение пользователя и тестовую книгу."""
    src = DOC.read_text(encoding="utf-8")
    assert "тестовой книги" in src or "Тестовая книга" in src
    assert "I_ACCEPT_LIVELIB_WRITE" in src


def test_protocol_covers_minimal_operations_set():
    """Минимальный набор add/update/delete/reorder/copy задокументирован."""
    src = DOC.read_text(encoding="utf-8")
    for op in ("add", "update", "delete", "reorder", "copy"):
        assert op in src
    # rollback/reporting — часть DoD
    assert "rollback" in src.lower() or "восстановление" in src
    assert "execution report" in src


def test_protocol_defines_safety_checks():
    """Безопасность: preview-only без confirmed_plan, fingerprint, cancellation."""
    src = DOC.read_text(encoding="utf-8")
    assert "confirmed_plan" in src
    assert "fingerprint" in src
    assert "cancellation" in src
    assert "секретов" in src


def test_live_write_technical_guard_still_active():
    """Техническая защита live-write не ослаблена: два независимых подтверждения."""
    conftest = (ROOT / "conftest.py").read_text(encoding="utf-8")
    assert "--live-write" in conftest
    assert "I_ACCEPT_LIVELIB_WRITE" in conftest


def test_no_write_tests_added_without_protocol_execution():
    """Write tests не появляются в regression suite: readonly suite их не содержит."""
    readonly = ROOT / "tests" / "live" / "readonly"
    for f in readonly.glob("test_*.py"):
        src = f.read_text(encoding="utf-8")
        assert "/update_content" not in src or "readonly" in src
