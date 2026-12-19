# -*- coding: utf-8 -*-
"""Offline regression gate (LLC-082): единый критерий, категории, offline purity."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
GATE = ROOT / "tests" / "run_offline_gate.py"


def test_gate_runner_covers_required_categories():
    """DoD inventory: unit/integration/API/storage/parser/frontend smoke."""
    src = GATE.read_text(encoding="utf-8")
    for category in ("api", "storage", "parser", "frontend", "domain", "browser"):
        assert f'"{category}"' in src, category


def test_gate_has_no_retry_masking():
    """Flaky не маскируются: нет retry/rerun логики в gate."""
    src = GATE.read_text(encoding="utf-8")
    assert "rerun" not in src
    assert "--lf" not in src and "--ff" not in src


def test_offline_suite_has_no_live_network_access():
    """Offline tests не содержат прямых обращений к LiveLib/сети в своём коде."""
    offenders = []
    for f in sorted((ROOT / "tests" / "offline").glob("test_*.py")):
        src = f.read_text(encoding="utf-8")
        # прямые сетевые вызовы в самих тестах (app-код мокируется)
        if re.search(r"requests\.(get|post)\(", src):
            offenders.append((f.name, "requests"))
        if re.search(r"urllib\.request\.urlopen\((?!f)", src) and "postbuild" not in f.name:
            # postbuild_smoke test проверяет localhost exe — допустимо
            offenders.append((f.name, "urlopen"))
        if "livelib.ru/book" in src and "fixture" not in src.lower():
            # упоминание URL в fixtures допустимо; прямой fetch — нет
            if re.search(r"(get|post|fetch)\(['\"]https?://(www\.)?livelib", src):
                offenders.append((f.name, "live fetch"))
    assert not offenders, f"network access в offline tests: {offenders}"


def test_every_test_module_marked_offline():
    """Все offline модули несут pytestmark offline — гарантия категории."""
    missing = []
    for f in sorted((ROOT / "tests" / "offline").glob("test_*.py")):
        src = f.read_text(encoding="utf-8")
        if "pytestmark" not in src or "offline" not in src.split("pytestmark")[1][:120]:
            missing.append(f.name)
    assert not missing, f"нет pytestmark offline: {missing}"


def test_gate_report_from_real_run_exists():
    """Junit report реального прогона gate существует и структурно валиден.

    Зелёность отчёта НЕ проверяется: во время прогона файл содержит результат
    ПРЕДЫДУЩЕГО запуска (junitxml пишется в конце) — проверка failures была бы
    самоссылочной и нестабильной. Критерий зелёности — exit code самого gate.
    """
    report = ROOT / "tests" / "artifacts" / "offline_gate_report.xml"
    if not report.exists():
        pytest.skip("gate ещё не выполнялся — будет создан при первом запуске")
    content = report.read_text(encoding="utf-8", errors="ignore")
    assert "<testsuite" in content
    assert "tests=" in content


def test_documentation_mentions_gate():
    """tests/README документирует единый gate как критерий готовности."""
    readme = (ROOT / "tests" / "README.md").read_text(encoding="utf-8")
    assert "run_offline_gate" in readme
