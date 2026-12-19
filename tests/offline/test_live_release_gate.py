# -*- coding: utf-8 -*-
"""Live read-only release gate protocol (LLC-083): structural offline coverage."""

from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "LIVE_RELEASE_GATE.md"


def test_gate_protocol_document_exists_and_complete():
    """Документ определяет mandatory suite, классификацию и порядок обработки."""
    src = DOC.read_text(encoding="utf-8")
    # mandatory suite состав
    assert "test_public_pages.py" in src
    assert "test_editor_readonly.py" in src
    assert "test_live_readonly_infrastructure.py" in src
    # классификация исходов
    for status in ("passed", "failed", "blocked", "external_outage"):
        assert f"`{status}`" in src
    # verdicts и exit codes
    for verdict in ("compatible", "regressions_detected", "inconclusive"):
        assert verdict in src
    # ключевой принцип риска: outage не блокирует release без классификации
    assert "не парализует" in src or "не заблокирован" in src


def test_gate_runner_runs_entire_readonly_suite():
    """Gate runner покрывает весь tests/live/readonly без фильтрации."""
    src = (ROOT / "scripts" / "live_regression_gate.py").read_text(encoding="utf-8")
    assert "tests/live/readonly" in src
    assert "-k " not in src and "--deselect" not in src


def test_results_archived_in_diagnostics_and_artifacts():
    """DoD: результаты архивируются и в artifacts, и в diagnostics store."""
    src = (ROOT / "scripts" / "live_regression_gate.py").read_text(encoding="utf-8")
    assert "artifacts" in src and "regression_gate" in src
    assert "live_regression_gate" in src
    assert "append_diagnostic_event" in src or "diagnostics" in src


def test_blocked_outage_not_classified_as_regression():
    """Риск задачи: outage/blocked не считаются regression в report logic."""
    import sys
    sys.path.insert(0, str(ROOT / "tests" / "live"))
    try:
        from regression_gate_report import build_report
    finally:
        sys.path.pop(0)
    # outage-only → inconclusive, не regressions
    report = build_report([
        {"test": "x", "status": "external_outage", "detail": "timeout", "duration": 1.0},
    ])
    assert report["verdict"] == "inconclusive"
    # blocked-only → тоже inconclusive
    report = build_report([
        {"test": "x", "status": "blocked", "detail": "captcha", "duration": 1.0},
    ])
    assert report["verdict"] == "inconclusive"
    # один failed среди passed → regressions_detected
    report = build_report([
        {"test": "a", "status": "passed", "detail": "", "duration": 1.0},
        {"test": "b", "status": "failed", "detail": "contract broken", "duration": 1.0},
    ])
    assert report["verdict"] == "regressions_detected"


def test_mandatory_suite_files_exist():
    """Все файлы обязательного suite реально существуют."""
    for name in ("test_public_pages.py", "test_editor_readonly.py",
                 "test_live_readonly_infrastructure.py"):
        assert (ROOT / "tests" / "live" / "readonly" / name).exists(), name


def test_documentation_linked_from_tests_readme():
    """Gate discoverable: tests/README ссылается на протокол."""
    readme = (ROOT / "tests" / "README.md").read_text(encoding="utf-8")
    assert "live_regression_gate" in readme
