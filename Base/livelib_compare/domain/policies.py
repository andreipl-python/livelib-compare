"""Pure policy planners Smart Merge / Update (LLC-037/038).

Planners возвращают объяснимый MergePlan и ничего не исполняют: никаких
browser/network/destructive операций. Решения основаны на candidates
domain matching engine (LLC-036) и POLICY_MATRIX.

Ключевые правила консервативного design:

- confidence >= CONFIRMED_THRESHOLD (work_id/exact/cross-type exact) —
  confirmed match, решения принимаются автоматически;
- fuzzy candidates ниже порога — uncertainty: destructive действия на их
  основе не планируются, решение помечается `uncertain=True` для review;
- Smart Merge никогда не планирует DELETE (extras preservation);
- Update планирует DELETE только для rows без единого candidate —
  rows с weak candidates помечаются uncertain preservation, а не deletion
  (risk note: нельзя автоматически удалять из-за low-confidence matching).
"""

from .content import (
    ContentItem,
    ExistingContentRow,
    MatchKind,
    MergeAction,
    MergeActionType,
    MergePlan,
)
from .matching import find_candidates

# exact/work_id/cross-type exact — confirmed; fuzzy — uncertainty zone.
CONFIRMED_THRESHOLD = 0.85


def _as_item(item):
    return item if isinstance(item, ContentItem) else ContentItem.from_legacy(item)


def _as_row(row):
    return row if isinstance(row, ExistingContentRow) else ExistingContentRow.from_dict(row)


def _match_items(items, rows):
    """Сопоставляет items с rows через engine с consume-once semantics.

    Выбор кандидата: best-confidence доступный; при равной confidence —
    меньшая position (стабильность обеспечена сортировкой engine).
    Возвращает {item_index: best_candidate}, all_candidates для uncertainty
    анализа и список нормализованных rows.
    """
    rows = [_as_row(r) for r in rows]
    used = set()
    best = {}
    all_candidates = {}
    for index, raw_item in enumerate(items):
        candidates = find_candidates(raw_item, rows, used_content_ids=used)
        all_candidates[index] = candidates
        if candidates:
            best[index] = candidates[0]
            used.add(candidates[0].row.content_id)
    return best, all_candidates, rows


def plan_smart_merge(items, rows):
    """Pure planner консервативного Smart Merge.

    - KEEP: confirmed match без source pages;
    - REPLACE: confirmed match + source pages (execution strategy — delete+add
      или in-place — решается отдельно, POLICY_MATRIX Q7);
    - fuzzy-only match: uncertain KEEP — существующая строка не трогается,
      duplicate не добавляется, решение помечается для review;
    - ADD: source item без кандидатов;
    - unmatched existing: сохраняются (DELETE не планируется никогда);
    - REORDER: target positions по source order для matched/added items.
    """
    items = [_as_item(i) for i in items]
    best, _all, rows = _match_items(items, rows)
    plan = MergePlan(policy="smart_merge")

    for index, item in enumerate(items):
        candidate = best.get(index)
        if candidate is None:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.ADD,
                    item=item,
                    target_position=index,
                    reason="нет кандидатов среди existing rows",
                )
            )
            continue

        confirmed = candidate.score >= CONFIRMED_THRESHOLD
        if not confirmed:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.KEEP,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    uncertain=True,
                    reason=(
                        f"только fuzzy match ({candidate.kind.value}, "
                        f"confidence {candidate.score:.2f}) — destructive replace "
                        "не планируется, требуется review"
                    ),
                )
            )
            continue

        if item.pages:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.REPLACE,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    reason=(
                        f"confirmed match ({candidate.kind.value}) + source pages — "
                        "обновление pages"
                    ),
                )
            )
        else:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.KEEP,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    reason=f"confirmed match ({candidate.kind.value}), source без pages",
                )
            )

    # reorder до source order: positions уже проставлены target_position в
    # действиях выше; явное REORDER действие не нужно, если execution читает
    # target_position — фиксируем финальным маркером для ясности плана.
    if any(a.action in (MergeActionType.KEEP, MergeActionType.REPLACE, MergeActionType.ADD) for a in plan.actions):
        plan.actions.append(
            MergeAction(
                action=MergeActionType.REORDER,
                reason="целевой порядок = source order (target_position действий)",
            )
        )
    return plan


def plan_update(items, rows):
    """Pure planner authoritative sync (Update).

    - confirmed match → KEEP (pages в Update не влияют, POLICY_MATRIX);
    - unmatched source → ADD;
    - existing rows БЕЗ единого candidate → DELETE confirmed;
    - existing rows только с weak candidates, не выигравших consume-once, —
      uncertain preservation (не deletion!), требуется review;
    - reorder не планируется (текущее поведение Update, POLICY_MATRIX Q9 open).
    """
    items = [_as_item(i) for i in items]
    rows = [_as_row(r) for r in rows]
    best, all_candidates, rows = _match_items(items, rows)
    plan = MergePlan(policy="update")

    matched_row_ids = set()
    for index, item in enumerate(items):
        candidate = best.get(index)
        if candidate is None:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.ADD,
                    item=item,
                    reason="нет кандидатов среди existing rows",
                )
            )
            continue
        matched_row_ids.add(candidate.row.content_id)
        confirmed = candidate.score >= CONFIRMED_THRESHOLD
        plan.actions.append(
            MergeAction(
                action=MergeActionType.KEEP,
                item=item,
                row=candidate.row,
                confidence=candidate.score,
                uncertain=not confirmed,
                reason=(
                    f"match {candidate.kind.value} (confidence {candidate.score:.2f})"
                    + ("" if confirmed else " — low-confidence, review перед sync")
                ),
            )
        )

    # deletion analysis: rows, которые не consume-нуты confirmed/fuzzy matches
    weakly_referenced = set()
    for index, candidates in all_candidates.items():
        for c in candidates:
            if c.row.content_id not in matched_row_ids:
                weakly_referenced.add(c.row.content_id)

    for row in rows:
        if row.content_id in matched_row_ids:
            continue
        if row.content_id in weakly_referenced:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.KEEP,
                    row=row,
                    uncertain=True,
                    reason=(
                        "строка не выиграла consume-once, но имеет weak candidates — "
                        "unsafe deletion заблокировано, требуется review"
                    ),
                )
            )
        else:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.DELETE,
                    row=row,
                    confidence=1.0,
                    reason="нет ни одного match candidate — confirmed deletion",
                )
            )
    return plan
