"""Dry-run/preview service для merge/update планов (LLC-039).

Application boundary над domain policies: строит MergePlan без browser
execution и упаковывает его в человеко-читаемый preview. UI только
отображает готовые строки/структуры — domain model не содержит UI текста,
поэтому rendering живёт здесь, а не в domain.
"""

from ..domain.content import MergeActionType
from ..domain.policies import plan_smart_merge, plan_update

_PLANNERS = {
    "smart_merge": plan_smart_merge,
    "update": plan_update,
}

_ACTION_LABELS = {
    MergeActionType.KEEP: "Оставить",
    MergeActionType.REPLACE: "Заменить (delete+add)",
    MergeActionType.UPDATE_IN_PLACE: "Обновить на месте",
    MergeActionType.ADD: "Добавить",
    MergeActionType.DELETE: "Удалить",
    MergeActionType.REORDER: "Переупорядочить",
}


def available_policies():
    return sorted(_PLANNERS)


# Порядок групп в UI: сначала безопасные, destructive — в конце
_GROUP_ORDER = [
    ("keep", MergeActionType.KEEP, "Без изменений"),
    ("add", MergeActionType.ADD, "Будет добавлено"),
    ("change", None, "Будет изменено"),  # REPLACE + UPDATE_IN_PLACE объединены
    ("move", MergeActionType.REORDER, "Будет перемещено"),
    ("delete", MergeActionType.DELETE, "Будет удалено"),
]


def build_action_groups(plan):
    """Группировка действий плана по типам для preview UI (LLC-056).

    Возвращает list групп в фиксированном порядке keep/add/change/move/delete;
    пустые группы не включаются. Каждая entry: subject, reason, uncertain.
    REPLACE и UPDATE_IN_PLACE объединены в одну группу «change» — для
    пользователя оба означают изменение существующей строки.
    """
    groups = []
    for key, action_type, title in _GROUP_ORDER:
        if key == "change":
            actions = plan.by_type(MergeActionType.REPLACE) + plan.by_type(
                MergeActionType.UPDATE_IN_PLACE
            )
        else:
            actions = plan.by_type(action_type)
        if not actions:
            continue
        entries = []
        for action in actions:
            if action.item is not None:
                subject = action.item.search_title
            elif action.row is not None:
                subject = action.row.title
            else:
                subject = ""
            entries.append(
                {
                    "subject": subject,
                    "reason": action.reason,
                    "uncertain": action.uncertain,
                }
            )
        groups.append({"key": key, "title": title, "entries": entries})
    return groups


def build_merge_preview(policy, items, rows):
    """Строит объяснимый preview плана без исполнения.

    Возвращает dict: policy, human-readable lines для показа пользователю
    до исполнения, destructive counts, uncertainty summary и сериализованный
    plan (пригоден для сохранения в diagnostics/report).
    """
    if policy not in _PLANNERS:
        raise ValueError(
            f"неизвестная policy {policy!r}; доступные: {', '.join(available_policies())}"
        )
    plan = _PLANNERS[policy](items, rows)

    lines = []
    for action in plan.actions:
        if action.action is MergeActionType.REORDER:
            continue  # positional details уже видны в target_position действий
        label = _ACTION_LABELS[action.action]
        subject = ""
        if action.item is not None:
            subject = action.item.search_title
        elif action.row is not None:
            subject = action.row.title
        marker = " [требует review]" if action.uncertain else ""
        lines.append(f"{label}: {subject}{marker} — {action.reason}")

    destructive = plan.destructive_counts
    return {
        "policy": policy,
        "lines": lines,
        "groups": build_action_groups(plan),
        "destructive_counts": destructive,
        "requires_review": destructive["uncertain"] > 0,
        "plan": plan.to_dict(),
    }
