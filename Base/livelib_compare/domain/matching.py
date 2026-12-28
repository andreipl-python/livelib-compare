"""Domain matching engine: объяснимые кандидаты сопоставления (LLC-036).

Engine НЕ принимает решений keep/replace/delete — это обязанность policies
(LLC-037+). Он возвращает всех кандидатов с confidence и reasons, поэтому
greedy first-match текущего browser кода здесь не воспроизводится: выбор
стратегии отбора (row-order-first vs global-best) — осознанное решение
политики, см. POLICY_MATRIX open Q2.

Пороги substr/prefix/word-overlap в точности повторяют текущие helpers
`content_editor` — поведение atomic matchers не изменено.
"""

import re

from .content import (
    ContentItem,
    ExistingContentRow,
    MatchCandidate,
    MatchKind,
)

from .scoring import _incipit_compatible, extract_incipit

_MATCH_PUNCT_RE = re.compile(
    r'[\-–—,;:!?\.…«»"\'\[\](){}\u201c\u201d\u201e\u2018\u2019\u00ab\u00bb/]'
)


def normalize_author_name(name):
    """Нормализация написания автора для сверки.

    Регистр, лишние пробелы и е/ё роли не играют: поиск LiveLib их сам
    не различает, поэтому «Гумилев» и «Гумилёв» — одно написание,
    а не повод для замены (решение 27.12.2026).
    """
    return " ".join((name or "").split()).lower().replace("ё", "е")


def normalize_author_exact(name):
    """Посимвольная нормализация написания автора для пропуска сверки.

    Регистр и лишние пробелы роли не играют, а вот е/ё — играют (решение
    28.12.2026): е/ё-эквивалентность маскировала мусорные связки. Мусорная
    edition-строка создаётся сервером с точным написанием пользователя,
    поэтому расхождение даже только в е/ё — верный признак того, что внутри
    связки может быть лишняя строка, и надо ехать проверять.
    """
    return " ".join((name or "").split()).lower()


def normalize_title_for_match(title):
    """Нормализация title для fuzzy matching (те же правила, что в legacy)."""
    t = title.lower().replace("ё", "е")
    t = re.sub(r"^[-\u2014]{3,}", "", t)
    t = re.sub(r"[-\u2014]{3,}$", "", t)
    t = _MATCH_PUNCT_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def is_substr_match(norm_a, norm_b):
    """Substring match с ограничением длины (>=40% от более длинной)."""
    if len(norm_a) < 3 or len(norm_b) < 3:
        return False
    shorter, longer = sorted([norm_a, norm_b], key=len)
    if shorter not in longer:
        return False
    return len(shorter) / len(longer) >= 0.4


def is_prefix_match(norm_a, norm_b):
    """Один normalized title — префикс другого (min 5+5, значимая часть)."""
    if len(norm_a) < 5 or len(norm_b) < 5:
        return False
    shorter, longer = sorted([norm_a, norm_b], key=len)
    if not longer.startswith(shorter):
        return False
    return len(shorter) >= 8 or len(shorter) / len(longer) >= 0.3


def word_overlap_match(norm_a, norm_b):
    """Word overlap >=70% слов более короткого title; single-word — len>=6."""
    words_a = set(w for w in norm_a.split() if len(w) >= 2)
    words_b = set(w for w in norm_b.split() if len(w) >= 2)
    if not words_a or not words_b:
        return False
    shorter = min(len(words_a), len(words_b))
    if shorter == 1:
        common = words_a & words_b
        if common:
            word = next(iter(common))
            return len(word) >= 6
        return False
    overlap = len(words_a & words_b)
    return overlap / shorter >= 0.7


def overlap_ratio(norm_a, norm_b):
    """Доля пересекающихся слов от меньшего набора — для explainability."""
    words_a = set(w for w in norm_a.split() if len(w) >= 2)
    words_b = set(w for w in norm_b.split() if len(w) >= 2)
    if not words_a or not words_b:
        return 0.0
    return len(words_a & words_b) / min(len(words_a), len(words_b))


# Confidence tiers: отражают силу evidence, а не порядок обхода rows.
# Используются policies для ranking; точные значения — часть engine contract.
CONFIDENCE = {
    MatchKind.WORK_ID: 1.0,
    MatchKind.EXACT: 0.95,
    MatchKind.CROSS_TYPE_EXACT: 0.85,
    MatchKind.SUBSTRING: 0.7,
    MatchKind.PREFIX: 0.6,
    MatchKind.WORD_OVERLAP: 0.5,
}


def effective_work_id(item):
    """Произведение, к которому будет привязан пункт; пусто — неизвестно.

    Номер приходит либо в самом пункте, либо из проверки совпадений
    (`_premod_value`) — оба источника равнозначны (27.12.2026: «Игра» с
    выбранным произведением не узнавала свою же строку «Игра (Драматическая
    сцена)» и планировалась новой строкой рядом с ней).
    """
    flags = item.flags
    if item.is_separator or any(
        flags.get(k) for k in ("is_text", "is_new_work", "_force_text")
    ):
        return ""
    return item.work_id or str(flags.get("_premod_value") or "")


def _is_other_work(item, row):
    """Похожее название, но заведомо другое произведение."""
    src_incipit = extract_incipit(str(item.flags.get("search_alt") or item.flags.get("title") or ""))
    row_incipit = extract_incipit(row.title)
    if src_incipit and row_incipit:
        return not _incipit_compatible(src_incipit, row_incipit)
    work_id = effective_work_id(item)
    if not work_id or not row.work_id or work_id == row.work_id or item.flags.get("_premod_unsure"):
        return False
    # «Дитя Аллаха» и «Дитя Аллаха (Арабская сказка)» — вероятный дубль в
    # каталоге, решает архивариус; «Выбор» и «Выбор веры» — разные вещи
    bare = re.sub(r"\s*\([^()]*\)\s*$", "", row.title)
    return normalize_title_for_match(bare) != normalize_title_for_match(item.search_title)


def find_candidates(source, rows, used_content_ids=None):
    """Возвращает всех кандидатов сопоставления source item с existing rows.

    Каждый candidate содержит kind, confidence score и reason — можно
    объяснить, почему строки совпали. Кандидаты отсортированы по убыванию
    confidence; при равной confidence — по позиции row (стабильность).
    Rows из `used_content_ids` исключаются (consume-once semantics остаётся
    ответственностью вызывающей policy, engine только фильтрует).
    """
    if isinstance(source, dict):
        source = ContentItem.from_legacy(source)
    used = used_content_ids or set()
    src_norm = normalize_title_for_match(source.search_title)
    source_wid = effective_work_id(source)
    candidates = []

    for row in rows:
        if isinstance(row, dict):
            row = ExistingContentRow.from_dict(row)
        if row.content_id in used:
            continue

        # 1. work_id exact — самое сильное evidence (Update-style matching)
        if source_wid and source_wid == row.work_id:
            candidates.append(
                MatchCandidate(
                    row=row,
                    kind=MatchKind.WORK_ID,
                    same_type=not row.is_section,
                    score=CONFIDENCE[MatchKind.WORK_ID],
                    reason=f"то же произведение (work/{source_wid})",
                )
            )
            continue  # work_id match исчерпывающий для этой пары

        if not src_norm:
            continue
        row_norm = normalize_title_for_match(row.title)
        if not row_norm or _is_other_work(source, row):
            continue

        # non-work rows на сайте — единый тип «не произведение»: separators и
        # текстовые строки неразличимы по типу записи (различие — только
        # тире-оформление названия, срезаемое нормализацией). Source item
        # is_separator=False может быть записан текстом (force_text) — поэтому
        # для non-work rows type-совместимость не ограничивает fuzzy.
        row_is_work = bool(row.work_id)
        same_type = source.is_separator == row.is_section
        fuzzy_compatible = same_type or not row_is_work

        # 2. exact normalized title
        if src_norm == row_norm:
            kind = MatchKind.EXACT if same_type else MatchKind.CROSS_TYPE_EXACT
            candidates.append(
                MatchCandidate(
                    row=row,
                    kind=kind,
                    same_type=same_type,
                    score=CONFIDENCE[kind],
                    reason=(
                        "названия совпадают"
                        + ("" if same_type else ", но тип строки другой")
                    ),
                )
            )
            continue

        # fuzzy уровни — same-type либо non-work row (см. комментарий выше)
        if not fuzzy_compatible:
            continue

        if is_substr_match(src_norm, row_norm):
            candidates.append(
                MatchCandidate(
                    row=row,
                    kind=MatchKind.SUBSTRING,
                    same_type=True,
                    score=CONFIDENCE[MatchKind.SUBSTRING],
                    reason="одно название входит в другое",
                )
            )
        elif is_prefix_match(src_norm, row_norm):
            candidates.append(
                MatchCandidate(
                    row=row,
                    kind=MatchKind.PREFIX,
                    same_type=True,
                    score=CONFIDENCE[MatchKind.PREFIX],
                    reason="названия одинаково начинаются",
                )
            )
        elif word_overlap_match(src_norm, row_norm):
            ratio = overlap_ratio(src_norm, row_norm)
            candidates.append(
                MatchCandidate(
                    row=row,
                    kind=MatchKind.WORD_OVERLAP,
                    same_type=True,
                    score=CONFIDENCE[MatchKind.WORD_OVERLAP] * max(ratio, 0.7),
                    reason=f"совпадает {ratio:.0%} слов названия",
                )
            )

    candidates.sort(key=lambda c: (-c.score, c.row.position))
    return candidates
