# -*- coding: utf-8 -*-
"""Diagnostics UI (LLC-074): node smoke tests + structural integration."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def test_diagnostics_node_smoke_tests():
    """tests/js/test_diagnostics_ui.js: empty/error/queued states, XSS safety."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "test_diagnostics_ui.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout


def test_diagnostics_module_isolated():
    """diagnostics.js существует, синтаксически валиден, load order корректен."""
    module = ROOT / "Base" / "static" / "js" / "diagnostics.js"
    assert module.exists()
    node = shutil.which("node")
    if node:
        result = subprocess.run(
            [node, "--check", str(module)], capture_output=True, text=True, timeout=15
        )
        assert result.returncode == 0, result.stderr
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    assert "js/diagnostics.js" in template
    # после api-client — панель использует typed client
    assert template.index("js/api-client.js") < template.index("js/diagnostics.js")


def test_no_raw_secrets_in_diagnostics_ui():
    """DoD: diagnostics UI не показывает секреты — только sanitized summary/queue."""
    src = (ROOT / "Base" / "static" / "js" / "diagnostics.js").read_text(encoding="utf-8")
    assert "password" not in src
    assert "token" not in src.lower().replace("tokens не отображаются", "").replace(
        "без паролей и токенов", ""
    ), "упоминание секретов вне документирующих комментариев"


def test_export_uses_backend_sanitized_endpoint():
    """Export идёт через backend endpoint, который санитизирует bundle."""
    src = (ROOT / "Base" / "static" / "js" / "diagnostics.js").read_text(encoding="utf-8")
    assert "/diagnostics/export" in src
    # raw файлы events не читаются frontend напрямую
    assert "/diagnostics/events" not in src


def test_panel_uses_typed_client():
    """Summary и queue через typed client — единая обработка ошибок."""
    src = (ROOT / "Base" / "static" / "js" / "diagnostics.js").read_text(encoding="utf-8")
    assert "LLC.api.diagnosticsSummary" in src
    assert "LLC.api.queueState" in src


def test_settings_overlay_contains_diagnostics_section():
    """Settings shell содержит diagnostics section с panel и export button."""
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    overlay_start = template.index('id="settings-overlay"')
    overlay_end = template.index('id="screen-input"', overlay_start)
    overlay = template[overlay_start:overlay_end]
    assert 'id="diag-panel"' in overlay
    assert 'data-action="download-diagnostics"' in overlay
    assert "Экспорт диагностики" in overlay


def test_panel_non_blocking_resilience():
    """Отказоустойчивость: allSettled — один failing endpoint не ломает другой."""
    src = (ROOT / "Base" / "static" / "js" / "diagnostics.js").read_text(encoding="utf-8")
    assert "allSettled" in src
    assert re.search(r"Не удалось загрузить", src)
