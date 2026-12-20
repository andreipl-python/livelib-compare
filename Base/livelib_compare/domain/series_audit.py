"""Аудит самосогласованности индекса издательской серии.

Чистые функции без IO: принимают собранные карточки серии
(`extract_series_cards`) и метаданные страницы, возвращают структурированный
отчёт об аномалиях. Это первая ценность эпика упорядочивания серий —
работает без внешнего эталона и без write-операций.
"""

from collections import Counter

import re

# Латинские гомоглифы, визуально неотличимые от кириллицы: типичная грязь
# ручного ввода («Мастацкая лiтаратура» с латинской i вместо беларускай і).
_HOMOGLYPHS = str.maketrans({
    "a": "а", "c": "с", "e": "е", "i": "і", "o": "о", "p": "р",
    "x": "х", "y": "у", "h": "һ", "k": "к", "m": "м", "t": "т",
})


def normalize_publisher_name(name):
    """Нормализованный ключ написания издательства для кластеризации вариантов.

    Схлопывает регистр, пунктуацию, пробелы, латинские гомоглифы и пару
    бел./рус. «и/і» — варианты набора одного издательства дают один ключ.
    Не претендует на лингвистику: сокращения и переводы не сливаются.
    """
    t = (name or "").lower().translate(_HOMOGLYPHS)
    t = t.replace("и", "і")
    return re.sub(r"[^0-9a-zа-яёіў]+", "", t)


def audit_series_index(cards, declared_count=None):
    """Строит отчёт самосогласованности по списку карточек серии.

    Проверки:
    - расхождение заявленного в H1 числа книг с фактическим числом карточек;
    - нумерация: пропуски, дубликаты, карточки без номера;
    - дубликаты изданий и ISBN внутри серии;
    - издательства: распределение и карточки не основного издательства;
    - карточки без ISBN / года издания.
    """
    cards = list(cards or [])
    report = {
        "actual_count": len(cards),
        "declared_count": declared_count,
        "counter_diff": None,
        "numbering": {},
        "publishers": {},
        "missing": {},
    }
    if declared_count is not None:
        report["counter_diff"] = declared_count - len(cards)

    # --- нумерация ---
    numbered = [(c["number"], c) for c in cards if c.get("number")]
    unnumbered = [c for c in cards if not c.get("number")]
    numbers = [n for n, _ in numbered]
    dup_numbers = {}
    for n in sorted(set(numbers)):
        if numbers.count(n) > 1:
            dup_numbers[n] = [c.get("edition_id") for num, c in numbered if num == n]
    gaps = []
    max_number = max(numbers) if numbers else 0
    if numbers:
        present = set(numbers)
        gaps = [n for n in range(1, max_number + 1) if n not in present]
    report["numbering"] = {
        "with_number": len(numbered),
        "without_number": len(unnumbered),
        "without_number_editions": [c.get("edition_id") for c in unnumbered],
        "max_number": max_number,
        "gaps": gaps,
        "duplicate_numbers": dup_numbers,
    }

    # --- дубликаты изданий и ISBN ---
    edition_counter = Counter(c.get("edition_id") for c in cards if c.get("edition_id"))
    dup_editions = {e: n for e, n in edition_counter.items() if n > 1}
    isbn_counter = Counter(c.get("isbn") for c in cards if c.get("isbn"))
    dup_isbns = {i: n for i, n in isbn_counter.items() if n > 1}

    # --- издательства ---
    pub_counter = Counter((c.get("publisher") or "не указано") for c in cards)
    majority_publisher = ""
    if pub_counter:
        majority_publisher = pub_counter.most_common(1)[0][0]
    foreign = [
        {"edition_id": c.get("edition_id"), "title": c.get("title"), "publisher": c.get("publisher")}
        for c in cards
        if majority_publisher and (c.get("publisher") or "не указано") != majority_publisher
    ]
    # --- варианты написания одного издательства ---
    clusters = {}
    for c in cards:
        raw = c.get("publisher") or ""
        key = normalize_publisher_name(raw)
        if not key:
            continue
        clusters.setdefault(key, []).append(c)
    variants = []
    for key, group in clusters.items():
        spell_counter = Counter((c.get("publisher") or "не указано") for c in group)
        if len(spell_counter) < 2:
            continue
        canonical = spell_counter.most_common(1)[0][0]
        noncanon = {raw: cnt for raw, cnt in spell_counter.items() if raw != canonical}
        noncanon_ids = [
            c.get("edition_id")
            for c in group
            if (c.get("publisher") or "не указано") != canonical
        ]
        variants.append({
            "canonical": canonical,
            "spellings": dict(spell_counter.most_common()),
            "noncanonical": noncanon,
            "noncanonical_editions": noncanon_ids,
        })
    variants.sort(key=lambda v: -sum(v["noncanonical"].values()))

    report["publishers"] = {
        "distribution": dict(pub_counter.most_common()),
        "majority": majority_publisher,
        "foreign": foreign,
        "duplicate_editions": dup_editions,
        "duplicate_isbns": dup_isbns,
        "variants": variants,
    }

    # --- пропущенные поля ---
    no_isbn = [c.get("edition_id") for c in cards if not c.get("isbn")]
    no_year = [c.get("edition_id") for c in cards if not c.get("year")]
    report["missing"] = {
        "no_isbn": no_isbn,
        "no_year": no_year,
    }
    return report


def audit_summary_lines(report):
    """Человекочитаемые строки сводки для UI/логов по отчёту аудита."""
    lines = []
    actual = report["actual_count"]
    declared = report.get("declared_count")
    if declared is not None:
        diff = report["counter_diff"]
        if diff:
            lines.append(
                f"[!] Счётчик серии: заявлено {declared}, фактически собрано {actual} "
                f"(расхождение {diff:+d})"
            )
        else:
            lines.append(f"[ok] Счётчик серии сходится: {actual} книг")
    else:
        lines.append(f"Собрано карточек: {actual}")

    num = report["numbering"]
    if num["gaps"]:
        lines.append(f"[!] Пропущенные номера ({len(num['gaps'])}): {_fmt_nums(num['gaps'])}")
    if num["duplicate_numbers"]:
        for n, eds in sorted(num["duplicate_numbers"].items()):
            lines.append(f"[!] Номер №{n} встречается несколько раз: {', '.join(eds)}")
    if num["without_number"]:
        lines.append(f"[!] Карточек без номера в серии: {num['without_number']}")
    if not num["gaps"] and not num["duplicate_numbers"] and num["with_number"]:
        lines.append(f"[ok] Нумерация непрерывна: 1..{num['max_number']}")

    pub = report["publishers"]
    dist = pub["distribution"]
    if len(dist) > 1:
        parts = ", ".join(f"{name}: {cnt}" for name, cnt in dist.items())
        lines.append(f"[!] В серии несколько издательств — {parts}")
        for item in pub["foreign"][:20]:
            lines.append(
                f"    не основного издательства: {item['edition_id']} "
                f"«{item['title']}» ({item['publisher'] or 'не указано'})"
            )
    for v in pub.get("variants") or []:
        vars_str = ", ".join(
            f"«{raw}» ({cnt})" for raw, cnt in v["spellings"].items()
        )
        lines.append(
            f"[!] Издательство «{v['canonical']}» записано по-разному: {vars_str}"
        )
    if pub["duplicate_editions"]:
        lines.append(f"[!] Издания-дубликаты в серии: {', '.join(pub['duplicate_editions'])}")
    if pub["duplicate_isbns"]:
        lines.append(f"[!] ISBN встречаются повторно: {', '.join(pub['duplicate_isbns'])}")

    mis = report["missing"]
    if mis["no_isbn"]:
        lines.append(f"Без ISBN: {len(mis['no_isbn'])} карточек")
    if mis["no_year"]:
        lines.append(f"Без года издания: {len(mis['no_year'])} карточек")
    return lines


def _fmt_nums(nums):
    """Компактный вывод списка номеров: первые значения и многоточие."""
    if len(nums) <= 15:
        return ", ".join(str(n) for n in nums)
    head = ", ".join(str(n) for n in nums[:15])
    return f"{head}, …"
