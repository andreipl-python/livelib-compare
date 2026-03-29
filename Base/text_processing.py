"""
Text processing: content normalization, scoring, fuzzy surname matching, morphology.
"""

import re

from config import (
    _GENRE_TAGS,
    _NONFICTION_GENRES,
    RE_ANGLE_BRACKETS,
    RE_ASTERISKS,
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

_morph = None


def _get_morph():
    """Lazy-init pymorphy3 — saves ~1-2 sec on cold start."""
    global _morph
    if _morph is None:
        import pymorphy3

        _morph = pymorphy3.MorphAnalyzer()
    return _morph


# Punctuation that should be stripped for comparison
_PUNCT_RE = re.compile(r'[\-–—,;:!?\.…«»"\[\](){}]')


def _normalize_for_compare(text):
    """Strip punctuation, collapse whitespace, lowercase, ё→е."""
    t = text.lower().replace("ё", "е")
    t = _PUNCT_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


def surname_to_nominative(surname):
    """Convert a Russian surname from genitive (or other oblique) case to nominative."""
    morph = _get_morph()
    parsed = morph.parse(surname)
    for p in parsed:
        if "Surn" in p.tag or "Fixd" in p.tag:
            nom = p.inflect({"nomn"})
            if nom and len(nom.word) <= len(surname):
                word = nom.word
                if surname[0].isupper():
                    word = word[0].upper() + word[1:]
                return word
    for p in parsed:
        nom = p.inflect({"nomn"})
        if nom and len(nom.word) <= len(surname):
            word = nom.word
            if surname[0].isupper():
                word = word[0].upper() + word[1:]
            return word
    return surname


def fuzzy_surname_match(surname, text):
    """Check if surname fuzzy-matches any word in text.

    Handles: case inflections, hyphenated surnames, ё↔е.
    """
    if not surname or len(surname) < 2:
        return False
    surname = surname.replace("ё", "е")
    text = text.replace("ё", "е")

    # Very short surnames (2 chars, e.g. "По") — exact word match only
    if len(surname) == 2:
        words = re.split(r'[\s.,;:()«»"\'\-\u2013\u2014]+', text)
        return surname in words

    # For hyphenated surnames, check each part independently
    if "-" in surname:
        parts = [p for p in surname.split("-") if len(p) >= 3]
        if parts and all(_single_surname_match(p, text) for p in parts):
            return True

    return _single_surname_match(surname, text)


def _single_surname_match(surname, text):
    """Check single surname token against text words."""
    words = re.split(r'[\s.,;:()«»"\'\-–—]+', text)
    for w in words:
        if len(w) < 3:
            continue
        shorter, longer = (surname, w) if len(surname) <= len(w) else (w, surname)
        if longer.startswith(shorter) and len(shorter) >= 4:
            return True
        if surname == w:
            return True
    return False


def score_content_option(txt, s_title, f_author, f_translator=""):
    """Score a dropdown option against search criteria.

    RULES (strict):
    1. Author MUST match if known. No author match -> reject.
    2. Title must have meaningful match.
    3. Translator MUST match if known. No translator match -> reject.
    """
    s = 0
    t = txt.lower().replace("ё", "е")
    st = s_title.lower().replace("ё", "е")

    # Normalize ellipsis variants before comparison (… ↔ ...)
    t = t.replace("\u2026", "...").replace("\u2025", "..")
    st = st.replace("\u2026", "...").replace("\u2025", "..")

    # Normalized versions (no punctuation) for fuzzy comparison
    t_norm = _normalize_for_compare(txt)
    st_norm = _normalize_for_compare(s_title)

    # Author matching — MANDATORY if known
    # Only check the author portion (before first « or ") to avoid false
    # matches where the author's name appears inside the title, e.g.
    # Руслан Киреев. «Некрасов. Мы с тобой бестолковые люди»
    if f_author:
        author_lower = f_author.lower().replace("ё", "е")
        # Extract author part: everything before the first title delimiter
        author_part = t
        for delim in ("\u00ab", "\u201c", "\u201e", '"'):
            idx = t.find(delim)
            if idx > 0:
                author_part = t[:idx]
                break
        if fuzzy_surname_match(author_lower, author_part):
            s += 1000
        else:
            s -= 2000

    # Translator matching — penalize but don't fully reject
    if f_translator:
        tr_parts = f_translator.split()
        tr_surname = tr_parts[-1].lower().replace("ё", "е") if tr_parts else ""
        if tr_surname and fuzzy_surname_match(tr_surname, t):
            s += 800
        elif tr_surname:
            s -= 500

    # Title matching — try exact guillemets, then substring, then normalized
    title_matched = False
    st_bare = st.strip('\u00ab\u00bb"\u201e\u201c\u201d')
    exact = f"\u00ab{st_bare}\u00bb"
    if exact in t:
        pos = t.find(exact)
        after = t[pos + len(exact) :].lstrip()
        if not after or after[0] in ",.;":
            s += 500
        else:
            s += 200
        title_matched = True
    elif st in t:
        if len(st) <= 8:
            s += 50
        else:
            s += 100
            title_matched = True

    # Fallback: normalized comparison (strips punctuation differences)
    if not title_matched and st_norm and len(st_norm) >= 3:
        if st_norm in t_norm:
            s += 300
            title_matched = True
        else:
            # Check if all significant words from search are present
            st_words = [w for w in st_norm.split() if len(w) >= 3]
            t_words_set = set(t_norm.split())
            if st_words and all(
                any(tw.startswith(sw[: min(len(sw), 5)]) for tw in t_words_set)
                for sw in st_words
            ):
                s += 150
                title_matched = True

    if len(st) >= 3 and not title_matched:
        s -= 500

    # Length penalty capped at 150
    s -= min(len(txt), 150)
    return s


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
    return items
