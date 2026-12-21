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
    MergeActionType.CONVERT: "Конвертировать в произведение",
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


def build_fill_badge_rows(plan):
    """Таблица бейджей fill-merge preview: по строке на каждый пункт источника
    и на каждую лишнюю строку получателя.

    Каждая entry — самодостаточное описание для UI: что в источнике, что в
    получателе, что планируется и какое решение можно переключить:
    - decision_key "pages"   → пользователь может отменить обновление страниц;
    - decision_key "convert" → может отменить конвертацию текст→произведение;
    - decision_key "extra"   → может переключить keep/delete лишней строки;
    - None — информационная строка без переключателя.
    """
    entries = []
    for action in plan.actions:
        if action.action is MergeActionType.REORDER:
            continue
        item, row = action.item, action.row

        if item is None and row is not None:
            # лишняя строка получателя — явный KEEP entry planner'а
            entries.append({
                "kind": "extra",
                "badge": "extra",
                "src_index": None,
                "source_title": "",
                "source_pages": "",
                "content_id": str(row.content_id),
                "row_title": row.title,
                "row_pages": row.pages or "",
                "row_is_work": bool(row.work_id),
                "reason": action.reason,
                "uncertain": False,
                "confidence": 0.0,
                "decision_key": "extra",
            })
            continue

        if item is None:
            continue

        base = {
            "kind": "item",
            "src_index": action.target_position,
            "source_title": item.search_title,
            "source_pages": item.pages or "",
            # поля создания — видны в предпросмотре у типа «новое», иначе
            # подтверждение вслепую: архивариус не может проверить, что создастся
            "source_author": item.flags.get("author", ""),
            "work_form": item.flags.get("work_form", ""),
            "work_lang": item.flags.get("work_lang", ""),
            "content_id": str(row.content_id) if row else "",
            "row_title": row.title if row else "",
            "row_pages": (row.pages or "") if row else "",
            "row_is_work": bool(row.work_id) if row else False,
            "reason": action.reason,
            "uncertain": action.uncertain,
            "confidence": action.confidence,
            "decision_key": None,
        }

        if action.action is MergeActionType.ADD:
            base["badge"] = "add"
        elif action.action is MergeActionType.CONVERT:
            # конвертация в новое произведение — отдельный бейдж: механика
            # другая (создание в каталоге + удаление строки), чем текст→ссылка
            base["badge"] = "convert_new" if item.flags.get("is_new_work") else "convert"
            base["decision_key"] = "convert"
        elif action.action is MergeActionType.REPLACE:
            base["badge"] = "pages"
            base["decision_key"] = "pages"
        elif action.uncertain and row is not None and row.work_id and action.confidence >= 0.85:
            # обратное несовпадение типа: гиперссылка в получателе, текст в
            # источнике — confirmed match, uncertain стоит из-за типа, не fuzzy
            base["badge"] = "type_mismatch"
        elif action.uncertain:
            base["badge"] = "uncertain"
        else:
            base["badge"] = "keep"
        entries.append(base)

    # порядок показа: строки источника по target_position, extras в конце —
    # UI сам переставляет extras по row order, если понадобится
    entries.sort(key=lambda e: (e["src_index"] is None, e["src_index"] or 0))
    return entries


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
