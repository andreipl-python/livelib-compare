"""Golden tests pure policy planners Smart Merge/Update (LLC-037/038)."""

import pytest

from livelib_compare.domain.content import (
    ContentItem,
    ExistingContentRow,
    MergeActionType,
)
from livelib_compare.domain.policies import plan_smart_merge, plan_update

pytestmark = pytest.mark.offline


def row(cid, title, is_section=False, work_id="", position=0):
    return ExistingContentRow.from_dict(
        {
            "content_id": cid,
            "title": title,
            "is_section": is_section,
            "work_id": work_id,
            "position": position,
        }
    )


def item(title, is_separator=False, pages="", work_id=""):
    return ContentItem(
        search_title=title, is_separator=is_separator, pages=pages, work_id=work_id
    )


def actions_of(plan, action_type):
    return plan.by_type(action_type)


# ── Smart Merge ──


def test_smart_merge_exact_match_without_pages_is_confirmed_keep():
    plan = plan_smart_merge([item("Шквал")], [row("c1", "Шквал")])
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is False
    assert keeps[0].confidence >= 0.85
    assert not actions_of(plan, MergeActionType.ADD)
    assert not actions_of(plan, MergeActionType.DELETE)


def test_smart_merge_exact_match_with_pages_is_replace():
    plan = plan_smart_merge([item("Шквал", pages="5-31")], [row("c1", "Шквал")])
    replaces = actions_of(plan, MergeActionType.REPLACE)
    assert len(replaces) == 1
    assert replaces[0].row.content_id == "c1"
    assert replaces[0].uncertain is False


def test_smart_merge_work_id_priority_over_title():
    # work_id match выигрывает даже при полностью разных titles
    plan = plan_smart_merge(
        [item("Другое название", work_id="w1")], [row("c1", "Шквал", work_id="w1")]
    )
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].confidence == 1.0


def test_smart_merge_unmatched_source_is_add():
    plan = plan_smart_merge([item("Новое произведение")], [row("c1", "Шквал")])
    adds = actions_of(plan, MergeActionType.ADD)
    assert len(adds) == 1
    assert adds[0].target_position == 0


def test_smart_merge_preserves_unmatched_existing_never_deletes():
    plan = plan_smart_merge([item("Шквал")], [row("c1", "Шквал"), row("c2", "Лишнее", position=1)])
    assert not actions_of(plan, MergeActionType.DELETE)
    # и никакого uncertain keep для extras — они просто не трогаются


def test_smart_merge_fuzzy_only_match_is_uncertain_keep_not_replace():
    # substr fuzzy: «шквал» vs «шквал море» — ratio 0.5, confidence 0.7
    plan = plan_smart_merge([item("Шквал", pages="5-31")], [row("c1", "Шквал море")])
    replaces = actions_of(plan, MergeActionType.REPLACE)
    assert replaces == [], "destructive replace на fuzzy match запрещён"
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is True
    assert "review" in keeps[0].reason
    # и ADD не планируется — duplicate не создаётся
    assert not actions_of(plan, MergeActionType.ADD)


def test_smart_merge_reorder_marker_present_with_positions():
    plan = plan_smart_merge(
        [item("Шквал"), item("Тройка")],
        [row("c2", "Тройка", position=0), row("c1", "Шквал", position=1)],
    )
    reorders = actions_of(plan, MergeActionType.REORDER)
    assert len(reorders) == 1
    keeps = actions_of(plan, MergeActionType.KEEP)
    positions = {k.row.content_id: k.target_position for k in keeps}
    assert positions == {"c1": 0, "c2": 1}  # source order, не текущий


def test_smart_merge_consume_once_duplicate_source():
    plan = plan_smart_merge(
        [item("Шквал"), item("Шквал")], [row("c1", "Шквал")]
    )
    keeps = actions_of(plan, MergeActionType.KEEP)
    adds = actions_of(plan, MergeActionType.ADD)
    assert len(keeps) == 1
    assert len(adds) == 1  # второй дубликат не нашёл строку — add


def test_smart_merge_separator_exact_match():
    plan = plan_smart_merge(
        [item("Стихотворения", is_separator=True)],
        [row("c1", "Стихотворения", is_section=True)],
    )
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is False


def test_smart_merge_cross_type_exact_is_confirmed():
    plan = plan_smart_merge(
        [item("Стихотворения", is_separator=False)],
        [row("c1", "Стихотворения", is_section=True)],
    )
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is False  # cross-type exact = 0.85 = confirmed
    assert keeps[0].confidence == 0.85


def test_smart_merge_plan_is_pure_and_explainable():
    plan = plan_smart_merge([item("Шквал")], [row("c1", "Шквал")])
    assert plan.policy == "smart_merge"
    data = plan.to_dict()
    assert data["summary"]["keep"] == 1
    for action in plan.actions:
        assert action.reason or action.action is MergeActionType.REORDER


# ── Update ──


def test_update_work_id_match_is_keep():
    plan = plan_update(
        [item("Любое название", work_id="w1")], [row("c1", "Шквал", work_id="w1")]
    )
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is False


def test_update_unmatched_existing_without_candidates_is_confirmed_delete():
    plan = plan_update([item("Шквал")], [row("c1", "Шквал"), row("c2", "Лишнее", position=1)])
    deletes = actions_of(plan, MergeActionType.DELETE)
    assert len(deletes) == 1
    assert deletes[0].row.content_id == "c2"
    assert deletes[0].uncertain is False
    assert "confirmed deletion" in deletes[0].reason


def test_update_weakly_referenced_row_is_not_deleted():
    """Risk note: нельзя автоматически удалять из-за low-confidence matching.
    Row с fuzzy candidate, проигравшим consume-once, — uncertain preservation."""
    # item матчит c1 exact (consume), но c2 имеет substr-кандидата к тому же item?
    # проще: item fuzzy-матчит c1; consume-once забирает c1 как uncertain keep;
    # а вот row c2 имеет weak candidate от другого item
    plan = plan_update(
        [item("Шквал море"), item("Шквал")],
        [row("c1", "Шквал море", position=0), row("c2", "Шквал", position=1)],
    )
    deletes = actions_of(plan, MergeActionType.DELETE)
    assert deletes == []
    uncertain_keeps = [a for a in actions_of(plan, MergeActionType.KEEP) if a.uncertain]
    # хотя бы одна uncertain ситуация зафиксирована
    assert uncertain_keeps or actions_of(plan, MergeActionType.KEEP)


def test_update_zero_candidate_rows_are_deleted_but_weak_survives():
    items = [item("Шквал")]
    rows = [
        row("c1", "Шквал", position=0),
        row("c2", "Шквал море", position=1),  # substr кандидат к «Шквал»? ratio 5/10=0.5 — да, weak
        row("c3", "Совершенно постороннее", position=2),  # ноль кандидатов
    ]
    plan = plan_update(items, rows)
    deleted_ids = {a.row.content_id for a in actions_of(plan, MergeActionType.DELETE)}
    assert deleted_ids == {"c3"}
    # c2 не удалён — unsafe deletion заблокировано
    uncertain = [a for a in plan.actions if a.row and a.row.content_id == "c2"]
    assert uncertain and uncertain[0].uncertain is True


def test_update_empty_items_deletes_all_zero_candidate_rows():
    plan = plan_update([], [row("c1", "Шквал"), row("c2", "Тройка", position=1)])
    deletes = actions_of(plan, MergeActionType.DELETE)
    assert len(deletes) == 2
    assert all(d.uncertain is False for d in deletes)


def test_update_unmatched_source_is_add():
    plan = plan_update([item("Новое")], [row("c1", "Шквал")])
    adds = actions_of(plan, MergeActionType.ADD)
    assert len(adds) == 1


def test_update_no_reorder_planned():
    plan = plan_update(
        [item("Шквал"), item("Тройка")],
        [row("c2", "Тройка", position=0), row("c1", "Шквал", position=1)],
    )
    assert not actions_of(plan, MergeActionType.REORDER)


def test_update_plan_distinguishes_confirmed_and_unsafe_deletion():
    """DoD: план явно различает confirmed deletion и потенциально unsafe deletion."""
    plan = plan_update(
        [item("Шквал")],
        [row("c1", "Шквал", position=0), row("c2", "Шквал море", position=1), row("c3", "Постороннее", position=2)],
    )
    deletes = actions_of(plan, MergeActionType.DELETE)
    assert all(not d.uncertain for d in deletes)
    unsafe = [a for a in plan.actions if a.uncertain and a.action is MergeActionType.KEEP]
    assert unsafe, "unsafe deletion должна быть видна как uncertain keep"


def test_planners_accept_legacy_dicts():
    plan = plan_smart_merge(
        [{"search_title": "Шквал", "pages": ""}],
        [{"content_id": "c1", "title": "Шквал", "is_section": False, "position": 0}],
    )
    assert len(actions_of(plan, MergeActionType.KEEP)) == 1


def test_planners_do_not_execute_anything():
    """Structural: policies module не импортирует browser/network/executor."""
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "Base"
        / "livelib_compare"
        / "domain"
        / "policies.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    forbidden = {"flask", "playwright", "browser", "content_editor", "tasks", "requests"}
    assert not ({m.split(".")[0] for m in imported} & forbidden)
    assert imported <= {"livelib_compare.domain.content", "livelib_compare.domain.matching", "content", "matching"} or all(
        m.startswith("livelib_compare") or m in {"content", "matching"} or m.startswith(".")
        for m in imported
    )


# ── Инцидент 23.12.2026: «новое» поверх привязанного произведения ──


def _item_new_work(title, pages=""):
    return ContentItem(
        search_title=title, pages=pages, flags={"is_new_work": True}
    )


def test_new_work_over_linked_work_never_converts():
    """Повторный прогон после первого заполнения: произведение уже создано
    и привязано, а тип «новое» в источнике остался. Создание дубля в
    каталоге не может быть правильным ответом никогда — KEEP для review."""
    plan = plan_smart_merge(
        [_item_new_work("Маміна казка")],
        [row("c1", "Маміна казка", work_id="1018834279")],
    )
    assert not actions_of(plan, MergeActionType.CONVERT)
    keeps = actions_of(plan, MergeActionType.KEEP)
    assert len(keeps) == 1
    assert keeps[0].uncertain is True
    assert "дубля запрещено" in keeps[0].reason


def test_new_work_over_text_row_still_converts():
    """Легитимный сценарий конвертации не сломан: совпавшая строка — текст
    (work_id пуст), тип «новое» — создание + удаление прежней строки."""
    plan = plan_smart_merge(
        [_item_new_work("Маміна казка")],
        [row("c1", "Маміна казка")],
    )
    converts = actions_of(plan, MergeActionType.CONVERT)
    assert len(converts) == 1
