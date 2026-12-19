# Policy matrix: Smart Merge vs Update (LLC-033)

Источник истины: characterization tests `test_smart_merge_matching_baseline.py` (54)
и `test_update_content_matching_baseline.py` (37), которые фиксируют **observed
behavior**, а не желаемое. Классификация: `intentional` — осознанное различие
политик; `defect` — известный дефект; `open` — требует решения пользователя.

## 1. Matching: work candidates (linked works)

| Аспект | Smart Merge | Update | Классификация |
|--------|-------------|--------|---------------|
| work_id в matching | **игнорируется полностью** — matching только по title, даже когда work_id совпадает; title match побеждает даже при разных work_id | **primary key** — exact work_id match независимо от title | `intentional`? → **open Q1** |
| Fuzzy title matching | exact → substr → prefix → word-overlap (все с thresholds) | **нет fuzzy вообще** | `intentional` |
| Порядок matching | row-order-first: первая подходящая строка выигрывает, даже если позже есть точнее (fuzzy row beats later exact; same-type fuzzy beats later cross-type exact) | n/a (exact keys) | `defect` (Smart Merge) — **open Q2** |
| Same-type preference | pass 1 same-type, pass 2 cross-type exact (text↔section в обе стороны) | нет cross-type: work title не матчит nonwork row, nonwork title не матчит linked row | `intentional` |
| Дубликаты | source duplicates consume existing row once; existing duplicates — first match wins | same work_id consumed once; existing duplicate work_id — **later** row wins | `defect`? inconsistent first/later — **open Q3** |
| Пустые normalized titles | never match | (n/a — work по work_id) | `intentional` |

## 2. Matching: non-work items (text/separators)

| Аспект | Smart Merge | Update | Классификация |
|--------|-------------|--------|---------------|
| Нормализация | `_normalize_title_for_match`: lower, quotes/ellipsis variants, separator padding, year ranges, unicode quotes | только trim/lower/ASCII-hyphen stripping; em-dash НЕ stripping; punctuation/ё/space НЕ нормализуются | `intentional`? степени нормализации разные — **open Q4** |
| Типовой фильтр | same-type по `is_separator`(source)↔`is_section`(existing); cross-type exact разрешён | exact title только против existing `is_section=True` | `intentional` |
| `is_text`/`is_work`/`_force_text`/`_premod_value` flags | не влияют на classification | не используются в matching вовсе (`_force_text` + work_id всё равно keep linked row; nonwork type + work_id bypasses work_id matching) | `defect`? flags есть, но игнорируются — **open Q5** |
| String items (legacy) | поддерживаются как text | трактуются как **works** и никогда не title-match | `defect` (Update) — **open Q6** |

## 3. Decisions: keep/replace/add/delete/reorder

| Аспект | Smart Merge | Update | Классификация |
|--------|-------------|--------|---------------|
| KEEP condition | match + source без pages | match (pages не влияют вообще) | `intentional` |
| Pages при match | source pages (даже whitespace-only!) → REPLACE = **delete + re-add** | игнорируются; keep независимо от pages; pages передаются только при add unmatched text | Smart Merge whitespace pages — `defect`; replace-стратегия — **open Q7** (см. LLC-032 ниже) |
| ADD unmatched source | да | да (deletion phase precedes additions) | `intentional` |
| DELETE unmatched existing | **нет — preserved** (несмотря на устаревший docstring в коде) | **да — все unmatched existing удаляются независимо от типа**; пустой items = удаление всего содержимого | **`intentional` ключевое различие** — но destructive semantics требуют подтверждения пользователя — **open Q8** |
| Reorder | drag-and-drop до exact source order | **нет reorder** | `intentional`? — **open Q9** |
| merge_report | формируется; `rows` дублирует extra rows после последней matched row | `result_holder` остаётся пустым — результата нет | duplicates в report — `defect` — **open Q10** |
| Пустой search_title | — | counts as add, но skipped | `defect` (noise) |

## 4. Известные observed defects Smart Merge matching (LLC-005)

- false-positive prefix match для коротких generic titles («Песня»);
- single long shared word вызывает word-overlap false positive;
- row-order-first вместо global best match.

## 5. Влияние LLC-032 (in-place editing supported)

Платформа поддерживает in-place update существующей строки (`content[pages]`
в edit form + POST `/content/save` с `content[content_id]`, server заменяет row
in-place). Это делает REPLACE=delete+re-add технически ненужным для pages-only
изменений. **Решение о переходе на in-place update — за пользователем (open Q7)**:
вопросы сохранения content_id стабильности, comments, истории.

## Open questions для пользователя (сводка)

- **Q1**: должен ли Smart Merge использовать work_id когда он известен (как Update)?
- **Q2**: исправлять ли row-order-first на global-best-match в Smart Merge?
- **Q3**: unify first/later wins при duplicate keys?
- **Q4**: унифицировать ли нормализацию non-work titles между политиками?
- **Q5**: должны ли `_force_text`/`is_work`/`_premod_value` влиять на matching?
- **Q6**: string items в Update — works или text? (сейчас works — вероятный дефект)
- **Q7**: pages update strategy: оставить delete+re-add (Smart Merge) или перейти
  на in-place update (LLC-032)? Учесть comments/content_id stability.
- **Q8**: подтвердить destructive semantics Update (delete всех unmatched) и
  non-destructive Smart Merge — это intentional?
- **Q9**: нужен ли reorder в Update?
- **Q10**: merge_report duplicates — исправить или зафиксировать как есть?

До ответов пользователя поведение не меняется; матрица — единый источник
истины для domain policy implementation (LLC-034+).
