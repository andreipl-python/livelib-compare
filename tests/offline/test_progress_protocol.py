"""Offline tests structured progress protocol (LLC-095).

Wire contract между backend workflows и frontend task-stream:
- фазовые маркеры `[phase:key] текст` — regex зеркалирует JS parser;
- прогресс `[n/m]` — существующий формат, теперь во всех write loops.
"""

import re

import pytest

pytestmark = pytest.mark.offline

# Зеркало regex в Base/static/js/task-stream.js parseMessage
PHASE_RE = re.compile(r"^\[phase:([a-z_]+)\]\s*(.*)$")
PROGRESS_RE = re.compile(r"^\[(\d+)/(\d+)\]")


def _wf_source():
    with open(
        "Base/livelib_compare/application/content_workflows.py", encoding="utf-8"
    ) as fh:
        return fh.read()


def test_phase_markers_match_frontend_parser():
    src = _wf_source()
    # все phase-маркеры в workflows соответствуют JS-формату
    markers = re.findall(r'log_queue\.put\(f?"(\[phase:[^\]]+\][^"]*)"', src)
    assert len(markers) >= 4, f"ожидалось >= 4 фазовых маркера, найдено {len(markers)}"
    keys = set()
    for m in markers:
        # маркеры могут содержать f-string interpolations в текстовой части
        match = PHASE_RE.match(m)
        assert match, f"маркер не парсится frontend-форматом: {m}"
        keys.add(match.group(1))
    # ключевые фазы write pipeline присутствуют
    assert {"delete", "add", "reorder", "search"} <= keys


def test_progress_counters_in_write_loops():
    src = _wf_source()
    # delete loop update workflow
    assert "[{del_i}/{len(to_delete)}]" in src
    # update add loop
    assert "[{add_i}/{len(items_to_add)}]" in src
    # research per-item progress
    assert "[{res_i}/{len(items)}]" in src
    # fill loop (существовал)
    assert "[{idx}/{total}]" in src


def test_progress_format_parses():
    # sample строки в wire-формате парсятся JS-зеркалом
    m = PROGRESS_RE.match("[3/9] Удаляю: Повесть")
    assert m and m.group(1) == "3" and m.group(2) == "9"
    m = PHASE_RE.match("[phase:delete] Удаление — 9 пунктов")
    assert m and m.group(1) == "delete" and "Удаление" in m.group(2)
    # фазовый маркер НЕ матчит progress regex (порядок проверок в parser важен,
    # но и форматы не пересекаются)
    assert not PROGRESS_RE.match("[phase:delete] Удаление")
