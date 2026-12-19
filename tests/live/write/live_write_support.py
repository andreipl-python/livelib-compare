# -*- coding: utf-8 -*-
"""Общая поддержка controlled live write validation.

Хелперы синхронного прогона production workers и чтения состояния редактора.
Используются только в live_write проверках — никогда в offline suite.
"""

import queue
import threading
import time

import pytest

TEST_BOOK_URL = "https://www.livelib.ru/book/1008005947"
# источник для copy validation: публичная книга, содержание которой
# подтверждено live readonly gate; чтение source — read-only операция
COPY_SOURCE_URL = "https://www.livelib.ru/book/1002671854"

MAX_WORKER_SECONDS = 900


def drain(log_queue):
    logs = []
    while True:
        try:
            logs.append(log_queue.get_nowait())
        except queue.Empty:
            break
    return logs


def run_worker(fn, *args, **kwargs):
    """Синхронно прогоняет worker, возвращает (result_holder, logs)."""
    log_queue = queue.Queue()
    result_holder = {}
    cancel_event = threading.Event()
    started = time.monotonic()
    fn(*args, log_queue, result_holder, cancel_event, **kwargs)
    elapsed = time.monotonic() - started
    assert elapsed < MAX_WORKER_SECONDS, f"worker завис: {elapsed:.0f}s"
    logs = drain(log_queue)
    # echo для наблюдаемости: с pytest -s логи worker попадают в файл лога
    for entry in logs:
        print(f"[worker] {entry}")
    return result_holder, logs


def read_rows(book_url):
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


def rows_signature(rows):
    return [
        (str(r["content_id"]), r["title"], str(r.get("work_id", "")), bool(r["is_section"]))
        for r in rows
    ]


def reconstruct_items(rows):
    """Items, точно соответствующие текущим rows — keep без writes.

    Separators передаются с полным dashed title для точного keep-matching
    (norm comparison не strip'ает em-dashes).
    """
    items = []
    for r in rows:
        if r["is_section"]:
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": "",
                    "is_separator": True,
                    "is_text": False,
                    "author": "",
                    "translator": "",
                    "pages": r.get("pages", ""),
                }
            )
        elif r["work_id"]:
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": r["work_id"],
                    "is_separator": False,
                    "is_text": False,
                    "author": "",
                    "translator": "",
                    "pages": r.get("pages", ""),
                }
            )
        else:
            items.append(
                {
                    "search_title": r["title"],
                    "title": r["title"],
                    "work_id": "",
                    "is_separator": False,
                    "is_text": True,
                    "author": "",
                    "translator": "",
                    "pages": r.get("pages", ""),
                }
            )
    return items


def fingerprint(rows):
    return [
        {
            "content_id": str(r["content_id"]),
            "title": r["title"],
            "work_id": str(r.get("work_id", "") or ""),
        }
        for r in rows
    ]


def delete_all_plan(rows):
    """Confirmed plan, подтверждающий удаление всех текущих rows."""
    return {
        "state_fingerprint": fingerprint(rows),
        "plan": {
            "actions": [
                {"action": "delete", "content_id": str(r["content_id"])} for r in rows
            ]
        },
    }


def make_work_item(title, author="", pages=""):
    return {
        "search_title": title,
        "title": title,
        "work_id": "",
        "is_separator": False,
        "is_text": False,
        "author": author,
        "translator": "",
        "pages": pages,
    }


def make_separator_item(title):
    return {
        "search_title": title,
        "title": title,
        "work_id": "",
        "is_separator": True,
        "is_text": False,
        "author": "",
        "translator": "",
        "pages": "",
    }


def make_text_item(title, author="", pages=""):
    return {
        "search_title": title,
        "title": title,
        "work_id": "",
        "is_separator": False,
        "is_text": True,
        "author": author,
        "translator": "",
        "pages": pages,
    }


def run_update(book_url, items, confirmed_plan):
    from livelib_compare.application.content_workflows import run_update_content

    return run_worker(run_update_content, book_url, items, confirmed_plan=confirmed_plan)


def run_preview(book_url, items):
    from livelib_compare.application.content_workflows import run_update_preview

    holder, logs = run_worker(run_update_preview, book_url, items)
    preview = holder.get("update_preview") or {}
    assert "error" not in preview, f"preview failed: {preview.get('error')}"
    return preview, logs
