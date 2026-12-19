"""Normalization пользовательского текста содержания в structured items (domain).

Перенесено из legacy `text_processing.py` без изменения поведения (LLC-035).
Regex constants остаются в `config` — они являются чистыми данными, а не
infrastructure side effects.
"""

import re

from config import (
    _GENRE_TAGS,
    _NONFICTION_GENRES,
    RE_ANGLE_BRACKETS,
    RE_ASTERISKS,
    RE_AUTHOR_CAPS_TITLE,
    RE_AUTHOR_FULLNAME,
    RE_AUTHOR_INITIALS,
    RE_DOT_LEADERS,
    RE_INCIPIT_PAREN,
    RE_PAGE_REF,
    RE_QUOTED_START,
    RE_ROMAN_PREFIX,
    RE_SPACED_YEAR_LINE,
    RE_SPACED_YEAR_PREFIX,
    RE_TRAILING_PAGE,
    RE_TRANSLATOR,
)

from .scoring import surname_to_nominative


def normalize_content_list(raw_text):
    """Parse raw user text into structured content items.

    Returns list of dicts: {original, author, title, search_title, translator, is_separator}
    """
    items = []
    for line in raw_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue

        if RE_SPACED_YEAR_LINE.match(stripped):
            continue

        original = stripped

        # ── Phase 1: pre-clean the line ──
        cleaned = stripped
        m_year = RE_SPACED_YEAR_PREFIX.match(cleaned)
        if m_year:
            digits = re.sub(r"\s+", "", m_year.group(1))
            if digits.isdigit() and 1000 <= int(digits) <= 2100:
                cleaned = cleaned[m_year.end() :]
        cleaned = RE_DOT_LEADERS.sub("", cleaned)
        cleaned = RE_PAGE_REF.sub("", cleaned)
        cleaned = RE_TRAILING_PAGE.sub("", cleaned)
        cleaned = RE_ASTERISKS.sub(" ", cleaned)
        cleaned = RE_ANGLE_BRACKETS.sub(r"\1", cleaned)
        cleaned = cleaned.strip()
        parts = cleaned.split(None, 1)
        if len(parts) == 2 and parts[0].isupper() and len(parts[0]) >= 2:
            if parts[1].lower().startswith(parts[0].lower()):
                cleaned = parts[1]
        if not cleaned:
            continue

        # ── Phase 2: extract translator ──
        translator = ""
        tr_match = RE_TRANSLATOR.search(cleaned)
        if tr_match:
            raw_name = tr_match.group(1).strip()
            # Extract surname: strip initials like "П." or "Л." even if
            # glued to surname without space (e.g. "Л.Шапиро")
            surname_raw = re.sub(r"^(?:[А-ЯЁA-Z]\.\s*)+", "", raw_name)
            if not surname_raw:
                surname_raw = raw_name.split()[-1]
            translator = surname_to_nominative(surname_raw)
            # Remove the whole ". Перевод ..." segment from cleaned text
            # so it doesn't leak into title / search_title
            start = tr_match.start()
            # Also strip preceding dot + optional space
            if start > 0 and cleaned[start - 1] == " ":
                start -= 1
            if start > 0 and cleaned[start - 1] == ".":
                start -= 1
            cleaned = cleaned[:start].strip()

        # ── Phase 3: extract author ──
        author = ""
        title = cleaned

        m = RE_AUTHOR_FULLNAME.match(cleaned)
        if not m:
            m = RE_AUTHOR_INITIALS.match(cleaned)
        if not m:
            # Автор без точки перед КАПС-названием: «Борис Горбатов ОБЫКНОВЕННАЯ
            # АРКТИКА» — в антологиях точку после фамилии часто не ставят.
            # КАПС-остаток — сильный сигнал, что первые 2-3 слова имя, а не часть
            # названия (обычные названия так не выглядят).
            m = RE_AUTHOR_CAPS_TITLE.match(cleaned)
        if m:
            author = m.group(1)
            title = m.group(2).strip()

        # ── Phase 4: build search_title from title ──
        search = title
        search = RE_ROMAN_PREFIX.sub("", search)

        had_nonfiction_genre = False
        for g in _GENRE_TAGS:
            pattern = r"\s*\(" + re.escape(g) + r"\w*\)"
            if re.search(pattern, search, re.IGNORECASE):
                if g in _NONFICTION_GENRES:
                    had_nonfiction_genre = True
                search = re.sub(pattern, "", search, flags=re.IGNORECASE)

        search = RE_PAGE_REF.sub("", search)
        search = search.strip()

        # Capture subtitle in parentheses BEFORE stripping it
        search_alt = ""
        incipit_match = RE_INCIPIT_PAREN.search(search)

        if RE_QUOTED_START.match(search):
            close_map = {"«": "»", "\u201c": "\u201d", "\u201e": "\u201c", '"': '"'}
            close = close_map.get(search[0], "»")
            idx = search.find(close, 1)
            if idx > 0:
                # Save full text as search_alt before trimming to quoted part
                full_before = search
                search = search[: idx + 1]
                remainder = full_before[idx + 1 :].strip().rstrip(",;.")
                if remainder and len(remainder) >= 3:
                    search_alt = full_before
        elif incipit_match:
            main_part = search[: incipit_match.start()].strip().rstrip(",;.")
            # Save full text as search_alt for fallback
            search_alt = search
            if main_part and len(main_part) >= 2:
                search = main_part
            else:
                search = incipit_match.group(1)
                search = re.sub(r"[.…]+$", "", search).strip()
        else:
            paren = search.find("(")
            if paren > 0:
                # Save the part with subtitle for fallback search
                subtitle = search[paren + 1 :].rstrip(")")
                if subtitle and len(subtitle) >= 3:
                    search_alt = search[:paren].strip().rstrip(",;.") + " " + subtitle
                search = search[:paren]

        search = search.strip().rstrip(",;.")
        # Strip trailing punctuation that may confuse LiveLib search
        score_title = search
        search_clean = re.sub(r"[!?…]+$", "", search).strip()

        if had_nonfiction_genre and author:
            search_clean = author + ". " + search_clean

        items.append(
            {
                "original": original,
                "author": author,
                "title": title,
                "search_title": search_clean,
                "score_title": score_title,
                "search_alt": search_alt,
                "translator": translator,
                "is_separator": False,
            }
        )

    # ── Секционное наследование автора ──
    # Антологии и сборники устроены секциями: строка «Автор. НАЗВАНИЕ» —
    # заголовок раздела, а следующие за ней безавторные строки (главы/рассказы)
    # принадлежат тому же автору. Без наследования скоринг глав шёл без
    # author-фильтра: чужие одноимённые произведения не получали -2000 и
    # побеждали правильные (live-валидация: «Дружба», «Разговор», «Поединок»
    # Горбатова заменялись чужими работами).
    def _is_caps(text):
        alpha = [c for c in text if c.isalpha()]
        return len(alpha) >= 3 and sum(1 for c in alpha if c.isupper()) / len(alpha) > 0.7

    section_author = ""
    for item in items:
        is_section_header = bool(item["author"]) and _is_caps(item["title"])
        if is_section_header:
            section_author = item["author"]
        elif not item["author"] and section_author:
            item["author"] = section_author
            item["author_inherited"] = True

    return items
