# -*- coding: utf-8 -*-
"""Clean Windows validation (LLC-081): structural coverage harness и checklist."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def test_validation_harness_exists_and_readonly():
    """validate_clean_env.py — read-only, без LiveLib writes и destructive ops."""
    src = (ROOT / "Base" / "validate_clean_env.py").read_text(encoding="utf-8")
    for write_ep in ("/update_content", "/fill_content", "/copy_content", "/edit_content"):
        assert write_ep not in src
    assert "rmtree" not in src
    # изоляция clean env через LOCALAPPDATA redirect
    assert 'env["LOCALAPPDATA"]' in src
    # report для diagnostic review
    assert "clean_validation_report.json" in src


def test_validation_report_exists_from_real_run():
    """Отчёт реального прогона зелёный, если harness выполнялся.

    Отчёт живёт в tests/artifacts и появляется после первого build+validate
    цикла; его отсутствие после cleanup — валидное состояние, не failure.
    """
    report = ROOT / "tests" / "artifacts" / "clean_validation_report.json"
    if not report.exists():
        pytest.skip("validate_clean_env.py ещё не выполнялся после cleanup; отчёт появится при следующей build validation")
    import json
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["results"], "пустой отчёт"
    failed = [r for r in data["results"] if not r["ok"]]
    assert not failed, f"failed checks: {failed}"
    # ключевые проверки присутствуют
    labels = {r["check"] for r in data["results"]}
    assert "cold start serves index" in labels
    assert "restart in same env is stable" in labels


def test_checklist_covers_dod_scenarios():
    """Documented checklist покрывает все сценарии DoD задачи."""
    doc = (ROOT / "docs" / "CLEAN_WINDOWS_VALIDATION.md").read_text(encoding="utf-8")
    for scenario in ("first run", "Chromium download", "restart", "uninstall",
                     "non-destructive", "diagnostic bundle review",
                     "Simulated failure", "антивирус"):
        assert scenario.lower() in doc.lower(), scenario
    # чек-лист явно фиксирует: никаких ручных технических зависимостей
    assert "ручной установки технических зависимостей" in doc


def test_manual_steps_documented_as_pending():
    """Честный статус: VM-проверка задокументирована как manual pending."""
    doc = (ROOT / "docs" / "CLEAN_WINDOWS_VALIDATION.md").read_text(encoding="utf-8")
    assert "пока не проверено на реальной VM" in doc
