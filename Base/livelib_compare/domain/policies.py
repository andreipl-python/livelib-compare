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
from .matching import effective_work_id, find_candidates

# exact/work_id/cross-type exact — confirmed; fuzzy — uncertainty zone.
CONFIRMED_THRESHOLD = 0.85


def _as_item(item):
    return item if isinstance(item, ContentItem) else ContentItem.from_legacy(item)


def _as_row(row):
    return row if isinstance(row, ExistingContentRow) else ExistingContentRow.from_dict(row)


def _match_items(items, rows):
    """Сопоставляет items с rows через engine с consume-once semantics.

    Позиционное выравнивание: предпочитаются кандидаты ВПЕРЕДИ последней
    consume-нутой позиции — сценарий прерванного заполнения (existing =
    префикс source в том же порядке) выравнивается монотонно, а повторяющиеся
    названия не перескакивают на уже пройденные строки. Если forward-кандидатов
    нет, разрешается любой — порядок existing мог быть изменён вручную.
    Возвращает {item_index: best_candidate}, all_candidates для uncertainty
    анализа и список нормализованных rows.
    """
    rows = [_as_row(r) for r in rows]
    used = set()
    best = {}
    all_candidates = {}
    last_pos = -1
    # сначала точные произведения: иначе пункт с похожим названием, стоящий
    # раньше, забрал бы чужую строку
    by_work_id = {}
    for index, item in enumerate(items):
        work_id = effective_work_id(_as_item(item))
        row = next(
            (r for r in rows if work_id and r.work_id == work_id and r.content_id not in used),
            None,
        )
        if row is not None:
            by_work_id[index] = row
            used.add(row.content_id)
    for index, raw_item in enumerate(items):
        own = by_work_id.get(index)
        candidates = (
            find_candidates(raw_item, [own]) if own is not None
            else find_candidates(raw_item, rows, used_content_ids=used)
        )
        all_candidates[index] = candidates
        if candidates:
            forward = [c for c in candidates if c.row.position > last_pos]
            chosen = (forward or candidates)[0]
            best[index] = chosen
            used.add(chosen.row.content_id)
            last_pos = max(last_pos, chosen.row.position)
    return best, all_candidates, rows



def _pages_differ(source_pages, row_pages):
    """Pages считаются различающимися только по факту: нормализованное
    сравнение (пробелы/тире/префикс «с.» не значимы). Пустые pages строки при
    непустых source — расхождение: страницу надо проставить."""
    def _norm(p):
        # без regex: domain-слой не должен тащить stdlib re (purity gate)
        return "".join(
            ch for ch in (p or "").replace("–", "-").replace("—", "-")
            if ch.isdigit() or ch == "-"
        )
    return _norm(source_pages) != _norm(row_pages)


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
                    reason="на сайте такой строки нет",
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
                        f"похоже, но не точно: {candidate.reason} — строка на сайте "
                        "не меняется, новая не добавляется"
                    ),
                )
            )
            continue

        # конвертация в НОВОЕ произведение: архивариус пометил строку типом
        # «новое» — произведение создаётся в каталоге, а совпавшая строка
        # получателя удаляется. Только confirmed и только над ТЕКСТОВОЙ
        # строкой. Инцидент 23.12.2026: повторный прогон того же источника
        # после первого заполнения — созданные произведения уже привязаны,
        # а тип «новое» в источнике остался; конвертация поверх гиперссылки
        # создала 9 дублей в каталоге и заменила правильные строки дублями.
        # Если строка получателя уже привязанное произведение — намерение
        # «новое» исполнено: создание дубля не может быть правильным ответом
        # никогда. Строка не трогается, тип источника устарел — бейдж для
        # review, чтобы архивариус снял тип «новое» или проверил привязку.
        if item.flags.get("is_new_work"):
            if candidate.row.work_id:
                plan.actions.append(
                    MergeAction(
                        action=MergeActionType.KEEP,
                        item=item,
                        row=candidate.row,
                        target_position=index,
                        confidence=candidate.score,
                        uncertain=True,
                        reason=(
                            "строка уже привязана к произведению, хотя в источнике "
                            "стоит тип «новое» — создание дубля запрещено; "
                            "вероятно, тип устарел (произведение создано прошлым "
                            "прогоном)"
                        ),
                    )
                )
                continue
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.CONVERT,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    reason=(
                        "совпадает по названию со строкой на сайте — будет "
                        "создано произведение в каталоге, прежняя строка удалена"
                    ),
                )
            )
            continue

        # конвертация текст→произведение: строка получателя — не произведение,
        # а источник знает точный work_id. CONVERT поглощает обновление страниц:
        # пересозданная строка-гиперссылка несёт pages сразу.
        # work_id может прийти из премодерации как _premod_value (enrichment
        # не дублирует его в work_id) — оба источника равнозначны.
        item_is_work = bool(effective_work_id(item))
        row_is_work = bool(candidate.row.work_id)
        if item_is_work and not row_is_work:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.CONVERT,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    reason=(
                        "на сайте записано текстом, произведение найдено — "
                        "текст заменится ссылкой"
                    ),
                )
            )
            continue

        if not item_is_work and row_is_work and not item.is_separator:
            # обратное несовпадение типа: в получателе гиперссылка, в источнике
            # текст — действия нет (из ряда вон выходящий случай), только бейдж
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.KEEP,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    uncertain=True,
                    reason=(
                        "на сайте ссылка на произведение, в списке текст — "
                        "строка на сайте не меняется"
                    ),
                )
            )
            continue

        if item.pages and _pages_differ(item.pages, candidate.row.pages):
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.REPLACE,
                    item=item,
                    row=candidate.row,
                    target_position=index,
                    confidence=candidate.score,
                    reason=(
                        f"{candidate.reason}; обновление страниц: "
                        f"«{candidate.row.pages or '—'}» → «{item.pages}»"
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
                    reason=(
                        candidate.reason
                        + (", страницы совпадают" if item.pages else "")
                    ),
                )
            )

    # лишние строки получателя: явные KEEP entries — preview показывает их
    # с бейджом «нет в источнике», пользователь может переключить в delete.
    # Smart Merge сам по себе DELETE не планирует никогда.
    matched_row_ids = {c.row.content_id for c in best.values()}
    for row in rows:
        if row.content_id not in matched_row_ids:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.KEEP,
                    row=row,
                    reason="строки нет в источнике — сохраняется",
                )
            )

    # reorder до source order: positions уже проставлены target_position в
    # действиях выше; явное REORDER действие не нужно, если execution читает
    # target_position — фиксируем финальным маркером для ясности плана.
    if any(a.action in (MergeActionType.KEEP, MergeActionType.REPLACE, MergeActionType.ADD) for a in plan.actions):
        plan.actions.append(
            MergeAction(
                action=MergeActionType.REORDER,
                reason="строки встанут в порядке списка",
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
                    reason="на сайте такой строки нет",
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
                    candidate.reason
                    + ("" if confirmed else " — совпадение неточное, проверьте")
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
                        "похожа на строку из списка, но не точно — "
                        "на всякий случай не удаляется, проверьте"
                    ),
                )
            )
        else:
            plan.actions.append(
                MergeAction(
                    action=MergeActionType.DELETE,
                    row=row,
                    confidence=1.0,
                    reason="в списке такой строки нет — удаление",
                )
            )
    return plan
