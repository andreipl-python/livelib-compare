# -*- coding: utf-8 -*-
"""Documentation consistency (LLC-085): карта не описывает устаревшее как текущее."""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
MAP = (ROOT / "docs" / "PROJECT_MAP.md").read_text(encoding="utf-8")
GUIDE = (ROOT / "docs" / "DEVELOPMENT_GUIDELINES.md").read_text(encoding="utf-8")


def test_build_section_reflects_current_pipeline():
    """Секция сборки описывает build.py/onedir, а не устаревший onefile процесс."""
    build = MAP.split("### 4.2")[1].split("### 4.3")[0]
    assert "build.py" in build
    assert "onedir" in build
    assert "portable ZIP" in build
    # устаревшие утверждения отсутствуют как текущее состояние
    assert "не полностью переносим" not in build
    assert "официальная инструкция сборки в репозитории отсутствует" not in build


def test_frontend_documented_as_modular():
    """Frontend описан модульным, не монолитным index.html."""
    assert "Один большой vanilla HTML/CSS/JS SPA" not in MAP
    assert "static/js/bindings.js" in MAP or "bindings.js" in MAP
    assert "static/js/api-client.js" in MAP or "api-client" in MAP


def test_fixed_issues_not_described_as_current():
    """Исправленные проблемы не описаны как текущее поведение в quick-reference."""
    quickref = MAP.split("Где что искать")[-1] if "Где что искать" in MAP else MAP
    assert "path traversal validation отсутствует" not in quickref
    assert "не использует `premod_results`" not in quickref
    assert "masked password bug" not in quickref
    assert "plaintext storage" not in quickref


def test_guidelines_reference_gates_and_modules():
    """Guidelines: offline gate обязателен, UI chain идёт через static/js."""
    assert "run_offline_gate" in GUIDE
    assert "static/js" in GUIDE
    assert "LIVE_RELEASE_GATE" in GUIDE


def test_no_contradiction_with_code_structure():
    """Ключевые файлы, названные в карте активными, существуют."""
    for path in ("Base/static/js/bindings.js", "Base/static/js/api-client.js",
                 "Base/build.py", "Base/postbuild_smoke.py", "Base/installer.iss",
                 "Base/livelib_compare/application/content_workflows.py",
                 "Base/livelib_compare/domain/matching.py"):
        assert (ROOT / path).exists(), path


def test_backlog_statuses_consistent():
    """Backlog: нет задач со статусом in_progress без движения; planned — осознанно."""
    backlog = (ROOT / "docs" / "REFACTORING_BACKLOG.md").read_text(encoding="utf-8")
    assert "in_progress" not in backlog
