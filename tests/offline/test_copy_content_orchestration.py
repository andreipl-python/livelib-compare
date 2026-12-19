"""Contract tests copy content orchestration (LLC-054).

Mock source/target sequence: orchestration тестируется без браузера/сети,
порты чтения/заполнения заменены fakes.
"""

import threading
from queue import Queue

import pytest

pytestmark = pytest.mark.offline


def make_orchestrator(read_items=None, calls=None):
    from livelib_compare.application.copy_content import CopyContentOrchestrator

    def read_source(url, log, cancel):
        calls.append(("read", url))
        return [dict(it) for it in (read_items or [])]

    def fill_target(url, items, log, result, cancel, clear_existing):
        calls.append(("fill", url, items, clear_existing))

    return CopyContentOrchestrator(read_source, fill_target)


def run(orchestrator, cancel=None):
    log = Queue()
    result = {}
    cancel = cancel or threading.Event()
    out = orchestrator.execute(
        "https://www.livelib.ru/book/1-source",
        "https://www.livelib.ru/book/2-target",
        log,
        result,
        cancel,
    )
    return out, log, result, cancel


SAMPLE = [
    {
        "title": "Повесть",
        "search_title": "Повесть",
        "is_work": True,
        "work_id": "12345",
        "pages": "3-60",
    },
    {"title": "Раздел", "is_separator": True},
    {"title": "Заметка", "is_text": True, "is_work": False},
]


def test_sequence_read_then_fill():
    """Порядок фаз: чтение источника строго до заполнения target."""
    calls = []
    orch = make_orchestrator(SAMPLE, calls)
    out, *_ = run(orch)
    assert calls[0][0] == "read"
    assert calls[1][0] == "fill"
    assert calls[0][1].endswith("1-source")
    assert calls[1][1].endswith("2-target")
    assert out is not None


def test_clear_existing_destructive_semantics_preserved():
    """DESTRUCTIVE contract: fill всегда вызывается с clear_existing=True."""
    calls = []
    orch = make_orchestrator(SAMPLE, calls)
    run(orch)
    fill_call = [c for c in calls if c[0] == "fill"][0]
    assert fill_call[3] is True


def test_pages_and_work_ids_preserved():
    """DoD: work_id/pages источника доходят до fill без потерь."""
    calls = []
    orch = make_orchestrator(SAMPLE, calls)
    run(orch)
    items = [c for c in calls if c[0] == "fill"][0][2]
    work = items[0]
    assert work["work_id"] == "12345"
    assert work["pages"] == "3-60"


def test_enrichment_defaults_applied():
    calls = []
    orch = make_orchestrator(SAMPLE, calls)
    run(orch)
    items = [c for c in calls if c[0] == "fill"][0][2]
    for it in items:
        assert "author" in it
        assert "score_title" in it
        assert "translator" in it
        assert "original" in it


def test_enrichment_does_not_mutate_source_items():
    source = [dict(it) for it in SAMPLE]
    calls = []
    orch = make_orchestrator(source, calls)
    run(orch)
    assert "score_title" not in source[0]  # оригинал не мутирован


def test_empty_source_skips_fill():
    """Пустое содержание источника: заполнение не запускается."""
    calls = []
    orch = make_orchestrator([], calls)
    out, log, *_ = run(orch)
    assert out is None
    assert not any(c[0] == "fill" for c in calls)
    messages = []
    while not log.empty():
        messages.append(log.get())
    assert any("не найдено" in m for m in messages)


def test_cancellation_between_phases():
    """Отмена после чтения: заполнение не запускается."""
    calls = []
    cancel = threading.Event()
    cancel.set()  # отменено до/во время чтения

    from livelib_compare.application.copy_content import CopyContentOrchestrator

    def read_source(url, log, c):
        calls.append(("read", url))
        return list(SAMPLE)

    def fill_target(url, items, log, result, c, clear_existing):
        calls.append(("fill", url))

    orch = CopyContentOrchestrator(read_source, fill_target)
    out, log, result, _ = run(orch, cancel=cancel)
    assert out is None
    assert not any(c[0] == "fill" for c in calls)


def test_describe_items_legacy_format():
    """Legacy log format: нумерованный список с типами пунктов."""
    log = Queue()
    from livelib_compare.application.copy_content import CopyContentOrchestrator

    CopyContentOrchestrator.describe_items(SAMPLE, log)
    lines = []
    while not log.empty():
        lines.append(log.get())
    assert lines[0].startswith("[+] Найдено 3")
    assert "[П:work/12345]" in lines[1]
    assert "стр.3-60" in lines[1]
    assert "[Р]" in lines[2]
    assert "[Т]" in lines[3]
