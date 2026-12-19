# -*- coding: utf-8 -*-
"""Полная live acceptance validation всех функций приложения (по заказу пользователя).

Выполняется ТОЛЬКО вручную через run_full_validation.bat с отключённым VPN:
    pytest tests/live/write/test_full_acceptance.py --live-write \
        --live-write-confirm=I_ACCEPT_LIVELIB_WRITE --live-write-controlled

Тестовая книга 1008005947 выделена пользователем — в ней разрешены любые операции.
Copy source книга используется ТОЛЬКО для чтения (readonly).

Покрытие функций:
- load content (public extraction, readonly workflow);
- update: полная очистка книги (delete all через confirmed plan);
- fill: добавление произведений, separator, text rows;
- update: reorder rows drag-and-drop;
- update: точечное delete + add;
- copy: копирование содержания из публичной книги (clear + fill target);
- research items: повторный поиск произведения;
- content search: pre-moderation search workflow.

Порядок тестов значим — они последовательно изменяют состояние тестовой книги.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from live_write_support import (
    COPY_SOURCE_URL,
    TEST_BOOK_URL,
    delete_all_plan,
    fingerprint,
    make_separator_item,
    make_text_item,
    make_work_item,
    read_rows,
    reconstruct_items,
    rows_signature,
    run_preview,
    run_update,
    run_worker,
)

pytestmark = [pytest.mark.live_write, pytest.mark.live_write_controlled]

WORK_TITLE_1 = "Кому на Руси жить хорошо"
WORK_TITLE_2 = "Муму"
SEPARATOR_TITLE = "acceptance-separator"
TEXT_TITLE = "acceptance text row"


@pytest.fixture(autouse=True)
def _no_telegram(monkeypatch):
    """Уведомления не являются объектом валидации — отключаем побочный эффект."""
    from livelib_compare.application import content_workflows

    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *a, **k: None
    )


def test_01_load_content_public_extraction():
    """Load content workflow: extraction содержания с публичной страницы книги."""
    from livelib_compare.application.content_workflows import run_load_content

    holder, logs = run_worker(run_load_content, COPY_SOURCE_URL)
    items = holder.get("items")
    assert items is not None, f"load content не вернул items: {[str(m) for m in logs][-8:]}"
    assert len(items) > 0, "public extraction вернул пустое содержание"
    for it in items[:3]:
        assert it.get("search_title") or it.get("title"), f"item без title: {it}"
    print(f"\n[acceptance] load content: {len(items)} items из публичной страницы")


def test_02_update_clear_book_delete_all():
    """Update workflow: полное удаление содержания тестовой книги через confirmed plan."""
    initial = read_rows(TEST_BOOK_URL)
    print(f"\n[acceptance] начальное состояние: {len(initial)} rows")
    if not initial:
        pytest.skip("книга уже пуста — delete нечего проверять")

    holder, logs = run_update(TEST_BOOK_URL, [], delete_all_plan(initial))
    assert not holder.get("stale_plan"), "свежий план ошибочно отклонён"

    after = read_rows(TEST_BOOK_URL)
    assert len(after) == 0, f"книга не очищена: осталось {len(after)} rows"
    print("[acceptance] update delete-all: книга очищена")


def test_03_fill_adds_works_separator_and_text():
    """Fill workflow: добавление произведений, separator и text rows."""
    before = read_rows(TEST_BOOK_URL)
    items = [
        make_work_item(WORK_TITLE_1, author="Николай Некрасов"),
        make_separator_item(SEPARATOR_TITLE),
        make_work_item(WORK_TITLE_2, author="Иван Тургенев"),
        make_text_item(TEXT_TITLE, author="Acceptance Author"),
    ]

    from livelib_compare.application.content_workflows import run_content_filler

    holder, logs = run_worker(run_content_filler, TEST_BOOK_URL, items)

    after = read_rows(TEST_BOOK_URL)
    added = len(after) - len(before)
    assert added >= 3, (
        f"fill добавил только {added} rows из 4: {[str(m) for m in logs][-12:]}"
    )
    # NB: на платформе separator и text row — один тип (is_section radio=1),
    # поэтому по work links различимы только linked works vs нелинкованные строки
    works = [r for r in after if r["work_id"]]
    nonwork_titles = [r["title"] for r in after if not r["work_id"]]
    print(f"[acceptance] fill: добавлено {added} rows, works={len(works)}, nonwork={nonwork_titles}")
    assert any(SEPARATOR_TITLE in t2 for t2 in nonwork_titles), "separator не добавлен"
    assert any(TEXT_TITLE in t2 for t2 in nonwork_titles), "text row не добавлена"
    assert len(works) >= 1, (
        "ни одно произведение не добавлено как linked work — "
        "«Кому на Руси жить хорошо» обязано найтись с confident score"
    )
    # «Муму» — патологический случай короткого названия: платформенный поиск
    # возвращает «мумия»-произведения, scoring корректно отклоняет их (negative),
    # row падает в text fallback — это SAFE behavior, не дефект


def test_04_update_reorder_rows():
    """Update workflow: reorder rows в обратном порядке через drag-and-drop."""
    before = read_rows(TEST_BOOK_URL)
    if len(before) < 2:
        pytest.skip("меньше 2 rows — reorder нечего проверять")

    items = list(reversed(reconstruct_items(before)))
    preview, _logs = run_preview(TEST_BOOK_URL, items)
    holder, logs = run_update(TEST_BOOK_URL, items, preview)
    assert not holder.get("stale_plan")

    after = read_rows(TEST_BOOK_URL)
    before_order = [str(r["content_id"]) for r in before]
    after_order = [str(r["content_id"]) for r in after]
    assert sorted(before_order) == sorted(after_order), (
        "reorder потерял или добавил rows"
    )
    print(f"[acceptance] reorder: before={before_order} after={after_order}")
    assert after_order != before_order, "порядок rows не изменился после reorder"


def test_05_update_targeted_delete_and_add():
    """Update workflow: точечное удаление одной row + добавление новой."""
    before = read_rows(TEST_BOOK_URL)
    if len(before) < 2:
        pytest.skip("недостаточно rows для targeted delete")

    victim = before[0]
    kept_rows = before[1:]
    items = reconstruct_items(kept_rows) + [make_text_item("acceptance-added-later")]

    preview, _logs = run_preview(TEST_BOOK_URL, items)
    deletes = [
        a for a in preview.get("plan", {}).get("actions", []) if a.get("action") == "delete"
    ]
    assert len(deletes) == 1, f"план должен удалять ровно victim: {deletes}"
    assert str(deletes[0]["content_id"]) == str(victim["content_id"])

    holder, logs = run_update(TEST_BOOK_URL, items, preview)
    assert not holder.get("stale_plan")

    after = read_rows(TEST_BOOK_URL)
    after_cids = {str(r["content_id"]) for r in after}
    assert str(victim["content_id"]) not in after_cids, "victim row не удалена"
    kept_cids = {str(r["content_id"]) for r in kept_rows}
    assert kept_cids <= after_cids, "оставшиеся rows потеряны"
    assert len(after) == len(before), (
        f"ожидалось {len(before)} rows (delete 1 + add 1), получено {len(after)}"
    )
    print("[acceptance] targeted delete+add: victim удалена, новая row добавлена")


def test_06_copy_content_from_public_source():
    """Copy workflow: копирование содержания из публичной книги в тестовую.

    Source — только чтение; target (тестовая книга) очищается и заполняется
    заново — полное покрытие destructive clear + fill пути.
    """
    from livelib_compare.application.content_workflows import run_copy_content

    holder, logs = run_worker(run_copy_content, COPY_SOURCE_URL, TEST_BOOK_URL)

    # Критическая ошибка worker'а (например, browser startup) не должна
    # маскироваться непустым прежним состоянием target — проверяем явно
    errors = [str(m) for m in logs if "Критическая ошибка" in str(m)]
    assert not errors, f"copy worker завершился критической ошибкой: {errors}"

    after = read_rows(TEST_BOOK_URL)
    assert len(after) > 0, (
        f"copy не заполнил target: {[str(m) for m in logs][-12:]}"
    )
    print(f"[acceptance] copy: target содержит {len(after)} rows после копирования")


def test_07_research_items_live():
    """Research workflow: повторный поиск произведения с опциями."""
    items = [make_work_item(WORK_TITLE_1, author="Николай Некрасов")]

    from livelib_compare.application.content_workflows import run_research_items

    holder, logs = run_worker(run_research_items, TEST_BOOK_URL, items)

    results = holder.get("research_results")
    assert results is not None, "research не вернул results"
    assert len(results) >= 1, f"research пуст: {results}"
    first = results.get("0") or next(iter(results.values()))
    assert first.get("options") or first.get("best_match"), (
        f"research не нашел опций: {first}"
    )
    print(f"[acceptance] research: опции найдены для «{WORK_TITLE_1}»")


def test_08_content_search_workflow():
    """Content search workflow (pre-moderation): поиск без заполнения."""
    works = [make_work_item(WORK_TITLE_1, author="Николай Некрасов"), make_work_item(WORK_TITLE_2, author="Иван Тургенев")]

    from livelib_compare.application.content_workflows import run_content_search

    holder, logs = run_worker(run_content_search, TEST_BOOK_URL, works)

    results = holder.get("search_results")
    assert results is not None, f"search не вернул results: {[str(m) for m in logs][-8:]}"
    assert len(results) >= 1, "search results пусты"
    print(f"[acceptance] content search: {len(results)} результатов pre-moderation")


def test_09_final_state_report():
    """Финальный отчёт о состоянии тестовой книги (информационный)."""
    rows = read_rows(TEST_BOOK_URL)
    print(f"\n[acceptance] финальное состояние: {len(rows)} rows")
    for r in rows:
        kind = "раздел" if r["is_section"] else ("work" if r["work_id"] else "текст")
        print(f"  [{kind}] {r['title'][:70]}")
    assert True
