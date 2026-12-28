"""Dry-run/preview service для merge/update планов (LLC-039).

Application boundary над domain policies: строит MergePlan без browser
execution и упаковывает его в человеко-читаемый preview. UI только
отображает готовые строки/структуры — domain model не содержит UI текста,
поэтому rendering живёт здесь, а не в domain.
"""

from ..domain.content import MergeActionType
from ..domain.matching import effective_work_id, normalize_author_exact, normalize_title_for_match
from ..domain.normalization import WORK_FORM_LABELS
from ..domain.scoring import same_person_spelling
from ..domain.work_langs import WORK_LANG_LABELS
from ..domain.policies import plan_smart_merge, plan_update

_PLANNERS = {
    "smart_merge": plan_smart_merge,
    "update": plan_update,
}

_ACTION_LABELS = {
    MergeActionType.KEEP: "Оставить",
    MergeActionType.REPLACE: "Обновить",
    MergeActionType.UPDATE_IN_PLACE: "Обновить на месте",
    MergeActionType.ADD: "Добавить",
    MergeActionType.CONVERT: "Заменить текст произведением",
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


def _add_outcome(item):
    """Чем станет новая строка: разделом, текстом, новым или найденным
    произведением; add_search — произведение ещё предстоит найти."""
    if item.is_separator:
        return "add_separator"
    if item.flags.get("is_new_work"):
        return "add_new"
    if item.flags.get("is_text") or item.flags.get("_force_text"):
        return "add_text"
    return "add_link" if effective_work_id(item) else "add_search"


def _outcome(badge, item, row):
    """Итог строки словами интерфейса — точнее технического badge."""
    if badge == "add":
        return _add_outcome(item)
    if badge in ("uncertain", "type_mismatch") and item.flags.get("is_new_work") and row.work_id:
        return "already_exists"
    if badge in ("uncertain", "keep") and _is_linked_elsewhere(item, row):
        return "other_work"
    return "similar" if badge == "uncertain" else badge


def _is_linked_elsewhere(item, row):
    """Строка сайта привязана не к тому произведению, что выбрано."""
    wid = effective_work_id(item)
    return bool(row and wid and row.work_id and wid != row.work_id)


def _author_check(item, row):
    """Написание автора для сверки; пусто — сверка не нужна.

    Совпадение с отображаемым на сайте написанием (у привязанной строки)
    означает, что на странице авторов уже всё в порядке для пользователя:
    ехать туда только ради внутренней структуры связки — лишние запросы
    и риск без видимого результата.
    """
    if not item.flags.get("_author_touched"):
        return ""
    # текст и разделители остаются текстом на сайте — карточки произведения
    # у них нет, сверять нечего (флаг мог остаться от размножения «вниз»,
    # сделанного до смены типа строки)
    if item.flags.get("is_text") or item.flags.get("is_separator"):
        return ""
    # новое произведение создаётся сразу с заданным написанием автора —
    # показывать бейдж сверки нечего: автор и так виден в описании строки
    # (замечание архивариуса 28.12.2026). Сама посточистка edition-мусора,
    # который сервер создаёт при несовпадении написания с каноном, идёт
    # в фазе карточек и в превью отдельно не анонсируется
    if item.flags.get("is_new_work"):
        return ""
    want = (item.flags.get("author") or "").strip()
    if not want:
        return ""
    if row is not None and row.work_id and row.author:
        # пропуск — только посимвольное совпадение (е/ё различаем!):
        # мусорная edition-строка отображает написание с точной буквой
        # пользователя, и е/ё-эквивалентность пропускала мусор
        if normalize_author_exact(row.author) == normalize_author_exact(want):
            return ""
    return want


def _option_translator(text):
    """Переводчик из варианта поиска «Автор. «Название», Л. Жданов , рассказ».

    Пусто — в карточке не указан; None — строка другого вида, судить не по чему.
    """
    _, quote, tail = (text or "").rpartition("»")
    if not quote or (tail.strip() and not tail.lstrip().startswith(",")):
        return None
    # формы пишутся со строчной буквы, имена — с прописной
    return ", ".join(p for p in (" ".join(x.split()) for x in tail.split(",")) if p[:1].isupper())


def _translator_check(item, row):
    """Сверка переводчика для предпросмотра: {} либо want, site, status.

    status: update — написание будет заменено, conflict — на сайте другой
    человек, multi — их несколько (в обоих случаях карточка не меняется),
    unknown — что стоит на сайте, выяснится при заполнении.
    """
    flags = item.flags
    want = " ".join((flags.get("translator") or "").split())
    if not want or not flags.get("_translator_touched") or item.is_separator or any(
        flags.get(k) for k in ("is_text", "_force_text", "is_new_work")
    ):
        return {}
    # вариант из поиска описывает выбранное произведение, а не то, что на сайте
    site = None if _is_linked_elsewhere(item, row) else _option_translator(flags.get("_premod_text"))
    if site == want:
        return {}
    if site is None:
        status = "unknown"
    elif "," in site:
        status = "multi"
    else:
        status = "update" if not site or same_person_spelling(site, want) else "conflict"
    return {"want": want, "site": site or "", "status": status}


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
                "row_work_id": row.work_id,
                "outcome": "extra",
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
            "orig_lang": WORK_LANG_LABELS.get(item.flags.get("orig_lang", ""), ""),
            "content_id": str(row.content_id) if row else "",
            "row_title": row.title if row else "",
            "row_pages": (row.pages or "") if row else "",
            "row_is_work": bool(row.work_id) if row else False,
            "row_work_id": row.work_id if row else "",
            # произведение, выбранное при проверке, и форма, которую ему допишут
            "match_text": item.flags.get("_premod_text", ""),
            "add_form": "" if _is_linked_elsewhere(item, row)
            else WORK_FORM_LABELS.get(item.flags.get("_add_form", ""), ""),
            # ручное написание автора будет сверено с карточкой произведения:
            # при расхождении автор заменяется по алгоритму архивариуса.
            # Не показывается, когда строка уже привязана и отображаемое
            # на сайте написание совпадает — сверка заведомо ничего не найдёт
            "author_check": _author_check(item, row),
            "translator_check": _translator_check(item, row),
            "title_differs": bool(row) and (
                normalize_title_for_match(item.search_title) != normalize_title_for_match(row.title)
            ),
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
        base["outcome"] = _outcome(base["badge"], item, row)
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
        marker = " [проверьте]" if action.uncertain else ""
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
