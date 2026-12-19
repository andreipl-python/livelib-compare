# -*- coding: utf-8 -*-
"""Task stream module (LLC-067): node tests + structural integration."""

import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def test_task_stream_node_unit_tests():
    """tests/js/test_task_stream.js: parser, classification, labels, lifecycle."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "test_task_stream.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout


def test_app_js_delegates_stream_infrastructure():
    """startStream использует controller; прямого EventSource/onmessage нет."""
    src = (ROOT / "Base" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "LLC.taskStream.createController" in src
    assert "new EventSource" not in src
    assert "evtSource.onmessage" not in src


def test_mode_specific_result_loading_in_explicit_handler():
    """DoD: mode-specific loading находится в explicit handleTaskDone."""
    src = (ROOT / "Base" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "function handleTaskDone(taskId,terminal){" in src
    # все mode branches сохранены
    for mode in ("edit_load", "content_search", "content"):
        assert f"currentMode==='{mode}'" in src
    assert "loadVizResults(taskId)" in src
    assert "loadResults(taskId)" in src


def test_task_stream_loaded_before_app_bundle():
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    stream_pos = html.index("task-stream.js")
    bundle_pos = html.index("js/app.js")
    assert stream_pos < bundle_pos


def test_cancellation_through_controller():
    """stopParsing использует controller.cancel — единая точка cancellation."""
    src = (ROOT / "Base" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "currentEvtSource.cancel()" in src
    # direct cancel fetch не должен остаться в stopParsing контексте
    assert "fetch(`/cancel/" not in src


def test_task_stream_syntax_valid():
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    for js_file in ("task-stream.js", "app.js", "api-client.js"):
        result = subprocess.run(
            [node, "--check", str(ROOT / "Base" / "static" / "js" / js_file)],
            capture_output=True,
            timeout=15,
        )
        assert result.returncode == 0, f"{js_file}: {result.stderr!r}"
