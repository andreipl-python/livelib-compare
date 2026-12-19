"""Contract tests группировки Update plan preview и UI предупреждения (LLC-056)."""

import pytest

pytestmark = pytest.mark.offline


def _rows():
    from livelib_compare.domain.content import ExistingContentRow

    return [
        ExistingContentRow(content_id="1", title="Совпадает", work_id="10", position=0),
        ExistingContentRow(content_id="2", title="Лишнее", work_id="20", position=1),
    ]


def test_groups_present_in_preview():
    from livelib_compare.application.preview import build_merge_preview
    from livelib_compare.domain.content import ContentItem

    items = [
        ContentItem(search_title="Совпадает"),
        ContentItem(search_title="Новинка"),
    ]
    pv = build_merge_preview("update", items, _rows())
    keys = [g["key"] for g in pv["groups"]]
    assert "keep" in keys
    assert "add" in keys
    assert "delete" in keys  # «Лишнее» есть на сайте, но нет в source


def test_groups_fixed_order():
    """Порядок групп фиксирован: keep/add/change/move/delete."""
    from livelib_compare.application.preview import build_merge_preview
    from livelib_compare.domain.content import ContentItem

    items = [ContentItem(search_title="Совпадает"), ContentItem(search_title="Новинка")]
    pv = build_merge_preview("update", items, _rows())
    keys = [g["key"] for g in pv["groups"]]
    order = ["keep", "add", "change", "move", "delete"]
    assert keys == sorted(keys, key=order.index)


def test_group_entries_have_subject_and_reason():
    from livelib_compare.application.preview import build_merge_preview
    from livelib_compare.domain.content import ContentItem

    items = [ContentItem(search_title="Совпадает")]
    pv = build_merge_preview("update", items, _rows())
    delete_group = next(g for g in pv["groups"] if g["key"] == "delete")
    entry = delete_group["entries"][0]
    assert entry["subject"] == "Лишнее"
    assert "reason" in entry
    assert "uncertain" in entry


def test_empty_groups_omitted():
    """Нет действий типа — группа не включается."""
    from livelib_compare.application.preview import build_merge_preview
    from livelib_compare.domain.content import ContentItem

    items = [ContentItem(search_title="Совпадает")]
    rows = [r for r in _rows() if r.title == "Совпадает"]
    pv = build_merge_preview("update", items, rows)
    keys = [g["key"] for g in pv["groups"]]
    assert "delete" not in keys
    assert "add" not in keys


def test_change_group_merges_replace_and_update_in_place():
    """REPLACE и UPDATE_IN_PLACE объединены в одну группу change."""
    from livelib_compare.application.preview import build_action_groups
    from livelib_compare.domain.content import (
        ContentItem,
        MergeAction,
        MergeActionType,
        MergePlan,
    )

    plan = MergePlan(policy="update")
    plan.actions.append(
        MergeAction(action=MergeActionType.REPLACE, item=ContentItem(search_title="A"))
    )
    plan.actions.append(
        MergeAction(
            action=MergeActionType.UPDATE_IN_PLACE, item=ContentItem(search_title="B")
        )
    )
    groups = build_action_groups(plan)
    change = next(g for g in groups if g["key"] == "change")
    assert len(change["entries"]) == 2


# ── UI structural contract ──


def test_stale_update_warning_replaced():
    """Устаревшее предупреждение «все пункты будут удалены и заполнены заново»
    заменено фактически корректным текстом."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "Base"
    # UI = template + JS bundle (после LLC-065 экстракции)
    ui = (root / "templates" / "index.html").read_text(encoding="utf-8")
    ui += (root / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert "Все текущие пункты содержания будут удалены и заполнены заново" not in ui
    # новый текст описывает preview flow и необратимость удаления
    assert "будет показан план" in ui
    assert "восстановлению не подлежат" in ui


def test_update_cannot_bypass_preview_in_ui():
    """DoD: единственный вызов /update_content в UI всегда несёт confirmed_plan."""
    import re
    from pathlib import Path

    js_dir = Path(__file__).resolve().parents[2] / "Base" / "static" / "js"
    # update flow может жить в любом feature module — сканируем объединённый UI
    html = "".join(
        f.read_text(encoding="utf-8") for f in sorted(js_dir.glob("*.js"))
    )
    # /update_content вызывается только в executeUpdateWithPlan — единственная
    # точка authoritative update вне typed client (после миграции на LLC.api)
    direct = re.findall(r"fetch\('/update_content'", html)
    client_calls = re.findall(r"LLC\.api\.updateContent\(", html)
    assert len(direct) == 0, "прямой fetch update_content не должен возвращаться"
    assert len(client_calls) == 1, f"точек вызова update: {len(client_calls)}"
    # и этот вызов передаёт confirmed_plan
    fn_start = html.index("function executeUpdateWithPlan")
    # граница — следующая top-level function (module-independent)
    next_fn = html.find("\nfunction ", fn_start + 10)
    segment = html[fn_start:next_fn if next_fn != -1 else len(html)]
    assert "confirmed_plan" in segment
    # подтверждение плана обязательно precedes execution: вызов executeUpdateWithPlan
    # только из overlay confirm или preview flow
    confirm_idx = html.index("getElementById('update-plan-confirm')")
    assert "executeUpdateWithPlan" in html[confirm_idx : confirm_idx + 300]


def test_grouped_rendering_logic_present():
    """UI рендерит план группами keep/add/change/move/delete."""
    from pathlib import Path

    # update preview flow живёт в edit-content.js после модуляризации (LLC-073)
    js_dir = Path(__file__).resolve().parents[2] / "Base" / "static" / "js"
    html = "".join(f.read_text(encoding="utf-8") for f in sorted(js_dir.glob("*.js")))
    fn_start = html.index("function showUpdatePlanConfirmation")
    fn_end = html.index("function executeUpdateWithPlan", fn_start)
    segment = html[fn_start:fn_end]
    for key in ("keep", "add", "change", "move", "delete"):
        assert key in segment, key
    assert "preview.groups" in segment
