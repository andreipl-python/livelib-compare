# -*- coding: utf-8 -*-
"""ISBN: валидация контрольной цифры и конверсия 10↔13.

Зачем: ISBN на fantlab бывает с опечатками — поиск битого ISBN гарантированно
пуст и даёт ложное «издания нет, надо создавать» (риск дубля в базе LiveLib).
LiveLib может хранить ISBN в любом из двух форматов, поэтому ищем обе.
"""
import re

_CLEAN_RE = re.compile(r"[\s\-–—]+")


def normalize(isbn):
    """Цифры без разделителей, X верхним регистром; пусто при мусоре."""
    cleaned = _CLEAN_RE.sub("", (isbn or "").strip()).upper()
    if re.fullmatch(r"(\d{9}[\dX]|\d{13})", cleaned):
        return cleaned
    return ""


def valid_checksum(isbn):
    """Контрольная цифра ISBN-10/ISBN-13."""
    digits = normalize(isbn)
    if not digits:
        return False
    if len(digits) == 10:
        total = sum((10 - i) * (10 if ch == "X" else int(ch)) for i, ch in enumerate(digits))
        return total % 11 == 0
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(digits))
    return total % 10 == 0


def to_isbn13(isbn):
    digits = normalize(isbn)
    if len(digits) != 10:
        return digits or None
    core = "978" + digits[:9]
    check = (10 - sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(core)) % 10) % 10
    return core + str(check)


def to_isbn10(isbn):
    digits = normalize(isbn)
    if len(digits) != 13 or not digits.startswith("978"):
        return digits or None
    core = digits[3:12]
    total = sum((10 - i) * int(c) for i, c in enumerate(core))
    check = (11 - total % 11) % 11
    return core + ("X" if check == 10 else str(check % 11 if check == 11 else check))


def both_forms(isbn):
    """Обе формы для поиска (дедуплицированные); пусто при битом ISBN."""
    digits = normalize(isbn)
    if not digits:
        return []
    other = to_isbn13(digits) if len(digits) == 10 else to_isbn10(digits)
    out = [digits]
    if other and other != digits:
        out.append(other)
    return out


def repair_forms(isbn):
    """Формы поиска для ISBN-10 с неверной контрольной цифрой.

    Инцидент 24.12.2026 (fantlab edition263276): «5-88528-511-7» — к
    10-значному номеру приписана контрольная цифра от 13-значной формы
    (верно: 5-88528-511-X / 978-5-88528-511-7). Первые 9 цифр
    (издательство + номер книги) несут всю идентичность, контрольная —
    лишь проверка; по пересчитанным формам LiveLib находит издание.
    ISBN-13 с битой контрольной не ремонтируется — там ошибка может
    сидеть в любой цифре.
    """
    digits = normalize(isbn)
    if len(digits) != 10 or valid_checksum(digits):
        return []
    core = digits[:9]
    total = sum((10 - i) * int(c) for i, c in enumerate(core))
    check = (11 - total % 11) % 11
    fixed10 = core + ("X" if check == 10 else str(check))
    return [to_isbn13(fixed10), fixed10]
