# -*- coding: utf-8 -*-
"""Controlled live write validation на реальном LiveLib (LLC-084).

Выполняется ТОЛЬКО при двойном подтверждении:
    pytest tests/live/write --live-write --live-write-confirm=I_ACCEPT_LIVELIB_WRITE

Сценарий самовосстанавливающийся: добавляет одну separator-строку в конец
содержания тестовой книги и удаляет её обратно через production workflows
(`run_update_preview` / `run_update_content`). Финальное состояние проверяется
на побайтовое совпадение с начальным (content_ids сохраняются).

Валидация покрывает протокол `docs/LIVE_WRITE_VALIDATION.md`:
- preview НЕ выполняет write operations;
- stale fingerprint блокирует destructive execution;
- add/delete проходят через confirmed-plan contract;
- execution report и snapshot создаются и не содержат секретов;
- состояние книги восстанавливается.
"""

import json
import os
import queue
import re
import threading
import time
from pathlib import Path

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

pytestmark = [pytest.mark.live_write, pytest.mark.live_write_controlled]

BOOK_URL = os.environ.get(
    "LIVELIB_LIVE_WRITE_BOOK_URL", "https://www.livelib.ru/book/1008005947"
)
# уникальный невинный маркер: после добавления обрамляется em-dashes редактором
MARKER = "validation-separator-084"

MAX_WORKER_SECONDS = 600


@pytest.fixture(autouse=True)
def _no_telegram(monkeypatch):
    """Уведомления не являются объектом валидации — отключаем побочный эффект."""
    from livelib_compare.application import content_workflows

    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *a, **k: None
    )


def _drain(log_queue):
    logs = []
    while True:
        try:
            logs.append(log_queue.get_nowait())
        except queue.Empty:
            break
    return logs


def _run_worker(fn, *args, **kwargs):
    """Синхронно прогоняет worker с контролем времени."""
    log_queue = queue.Queue()
    result_holder = {}
    cancel_event = threading.Event()
    started = time.monotonic()
    fn(*args, log_queue, result_holder, cancel_event, **kwargs)
    elapsed = time.monotonic() - started
    assert elapsed < MAX_WORKER_SECONDS, f"worker завис: {elapsed:.0f}s"
    return result_holder, _drain(log_queue)


def _read_rows(book_url):
    """Прямое чтение rows редактора через production adapter."""
    from livelib_compare.infrastructure.content_editor_live import ContentEditor

    log_queue = queue.Queue()
    editor = ContentEditor(book_url, log_queue, threading.Event())
    try:
        if not editor.start():
            pytest.skip("browser session недоступна")
        if not editor.open_edit_page():
            pytest.skip("editor page недоступна (нет авторизации?)")
        return editor.read_existing_rows()
    finally:
        editor.close()


def _reconstruct_items(rows):
    """Items, соответствующие текущему состоянию — keep без writes.

    Делегирует shared implementation с dashed-title matching для separators —
    книга с separator/text rows больше не является блокером.
    """
    from live_write_support import reconstruct_items

    return reconstruct_items(rows)


def _separator_item():
    return {
        "search_title": MARKER,
        "title": MARKER,
        "work_id": "",
        "is_separator": True,
        "is_text": False,
        "author": "",
        "translator": "",
        "pages": "",
    }


def _run_preview(book_url, items):
    from livelib_compare.application.content_workflows import run_update_preview

    holder, logs = _run_worker(run_update_preview, book_url, items)
    preview = holder.get("update_preview") or {}
    assert "error" not in preview, f"preview failed: {preview.get('error')}"
    return preview, logs


def _run_update(book_url, items, confirmed_plan):
    from livelib_compare.application.content_workflows import run_update_content

    holder, logs = _run_worker(
        run_update_content, book_url, items, confirmed_plan=confirmed_plan
    )
    return holder, logs


def _marker_cids(rows):
    return [
        str(r["content_id"])
        for r in rows
        if MARKER.lower() in (r["title"] or "").lower()
    ]


def _rows_signature(rows):
    return [(str(r["content_id"]), r["title"], str(r.get("work_id", ""))) for r in rows]


def _delete_actions(preview):
    return [
        a
        for a in (preview.get("plan", {}) or {}).get("actions", [])
        if a.get("action") == "delete"
    ]


def _add_actions(preview):
    return [
        a
        for a in (preview.get("plan", {}) or {}).get("actions", [])
        if a.get("action") == "add"
    ]


def test_preview_is_readonly_on_live_site():
    """Протокол: preview без confirmed_plan не выполняет destructive actions."""
    initial = _read_rows(BOOK_URL)
    if not initial:
        pytest.skip("книга пуста или недоступна")
    items = _reconstruct_items(initial) + [_separator_item()]

    preview, _logs = _run_preview(BOOK_URL, items)
    assert preview.get("state_fingerprint"), "preview должен содержать fingerprint"

    after = _read_rows(BOOK_URL)
    assert _rows_signature(after) == _rows_signature(initial), (
        "preview изменил состояние сайта — КРИТИЧЕСКИЙ дефект read-only границы"
    )


def test_stale_fingerprint_blocks_destructive_execution():
    """Протокол: устаревший план (fingerprint mismatch) останавливает execution."""
    initial = _read_rows(BOOK_URL)
    if not initial:
        pytest.skip("книга пуста или недоступна")
    if _marker_cids(initial):
        pytest.skip("маркер прошлой валидации остался — сначала очистить вручную")
    items = _reconstruct_items(initial)

    preview, _logs = _run_preview(BOOK_URL, items)
    # портим fingerprint: execution обязан остановиться до любых writes
    corrupted = json.loads(json.dumps(preview))
    corrupted["state_fingerprint"] = corrupted["state_fingerprint"][:-1]

    holder, logs = _run_update(BOOK_URL, items, corrupted)
    assert holder.get("stale_plan") is True, "stale план не был отклонён"
    assert holder.get("update_error") == "stale_plan"

    after = _read_rows(BOOK_URL)
    assert _rows_signature(after) == _rows_signature(initial), (
        "stale execution изменил состояние сайта"
    )


def test_add_delete_separator_roundtrip_restores_state():
    """Основной сценарий: add separator → delete separator → состояние восстановлено."""
    initial = _read_rows(BOOK_URL)
    if not initial:
        pytest.skip("книга пуста или недоступна")
    if _marker_cids(initial):
        pytest.skip("маркер прошлой валидации остался — сначала очистить вручную")

    items_keep = _reconstruct_items(initial)
    items_add = items_keep + [_separator_item()]
    report_paths = []

    try:
        # ── фаза 1: add через confirmed plan ──
        preview_add, _logs = _run_preview(BOOK_URL, items_add)
        assert not _delete_actions(preview_add), (
            "план добавления не должен содержать удалений существующих rows"
        )

        holder, logs = _run_update(BOOK_URL, items_add, preview_add)
        if holder.get("execution_report_path"):
            report_paths.append(holder["execution_report_path"])
        assert not holder.get("stale_plan"), "свежий план ошибочно отклонён"

        after_add = _read_rows(BOOK_URL)
        marker_rows = _marker_cids(after_add)
        assert len(marker_rows) == 1, (
            f"маркер не добавлен или продублирован: {marker_rows}; "
            f"logs: {[str(m) for m in logs][-15:]}"
        )
        assert len(after_add) == len(initial) + 1, (
            "количество rows после add отличается от ожидаемого"
        )
        # существующие rows не тронуты: все начальные cid на месте
        initial_cids = {str(r["content_id"]) for r in initial}
        after_cids = {str(r["content_id"]) for r in after_add}
        assert initial_cids <= after_cids, "начальные rows потеряны при add"

        # ── фаза 2: delete через confirmed plan ──
        preview_del, _logs = _run_preview(BOOK_URL, items_keep)
        deletes = _delete_actions(preview_del)
        assert len(deletes) == 1, (
            f"план удаления должен содержать ровно маркер, actions: {deletes}"
        )
        assert str(deletes[0].get("content_id")) in marker_rows

        holder, logs = _run_update(BOOK_URL, items_keep, preview_del)
        if holder.get("execution_report_path"):
            report_paths.append(holder["execution_report_path"])
        assert not holder.get("stale_plan")

        # ── фаза 3: восстановление ──
        final = _read_rows(BOOK_URL)
        assert not _marker_cids(final), "маркер не удалён"
        assert _rows_signature(final) == _rows_signature(initial), (
            "финальное состояние отличается от начального — roundtrip не восстановил книгу"
        )

    finally:
        # best-effort cleanup: маркер не должен остаться даже при падении mid-way
        try:
            rows = _read_rows(BOOK_URL)
            leftover = _marker_cids(rows)
            if leftover:
                items = _reconstruct_items(
                    [r for r in rows if str(r["content_id"]) not in leftover]
                )
                plan = {
                    "state_fingerprint": [
                        {
                            "content_id": str(r["content_id"]),
                            "title": r["title"],
                            "work_id": str(r.get("work_id", "") or ""),
                        }
                        for r in rows
                    ],
                    "plan": {
                        "actions": [
                            {"action": "delete", "content_id": cid} for cid in leftover
                        ]
                    },
                }
                _run_update(BOOK_URL, items, plan)
                pytest.fail(
                    "маркер остался после сценария и удалён cleanup-путём — "
                    "основной delete flow требует расследования"
                )
        except Exception:
            pass

    # ── протокол: execution reports и snapshots ──
    assert report_paths, "execution report не зафиксирован"
    for path in report_paths:
        text = Path(path).read_text(encoding="utf-8")
        payload = json.loads(text)
        assert payload["kind"] == "execution_report"
        report = payload["report"]
        assert report["phases"]["add"]["planned"] >= 0
        assert not re.search(r"(?i)password|token|secret", text), (
            "execution report содержит секреты"
        )
