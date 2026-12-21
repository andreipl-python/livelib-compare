"""Normalization пользовательского текста содержания в structured items (domain).

Перенесено из legacy `text_processing.py` без изменения поведения (LLC-035).
Regex constants остаются в `config` — они являются чистыми данными, а не
infrastructure side effects.
"""

import re

from config import (
    _GENRE_TAGS,
    RE_ANGLE_BRACKETS,
    RE_ASTERISKS,
    RE_AUTHOR_CAPS_TITLE,
    RE_AUTHOR_FULLNAME,
    RE_AUTHOR_INITIALS,
    RE_AUTHOR_NAME_PATRONYMIC,
    RE_DOT_LEADERS,
    RE_INCIPIT_PAREN,
    RE_PAGE_REF,
    RE_PAGES_TAIL,
    RE_QUOTED_START,
    RE_ROMAN_PREFIX,
    RE_SPACED_YEAR_LINE,
    RE_SPACED_YEAR_PREFIX,
    RE_TRAILING_PAGE,
    RE_TRANSLATOR,
)

from .scoring import surname_to_nominative



def guess_work_lang(*texts):
    """Угадывание языка произведения по характерным буквам (21.12.2026).

    Белорусские ў/і стоят вне русского алфавита и однозначно маркируют
    белорусский текст; всё остальное по умолчанию считаем русским —
    архивариус поправит вручную в предпросмотре, если угадали неверно.
    Возвращает alias списка языков LiveLib: 'be'/'ru'.
    """
    joined = ' '.join(t for t in texts if t)
    return 'be' if re.search(r'[ўЎіІ]', joined) else 'ru'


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
        # Страница из точечных лидеров FineReader «Название......... 5» —
        # цифра после лидеров это страница в сборнике; извлекается ДО того,
        # как RE_DOT_LEADERS срезает весь хвост вместе с ней.
        leader_pages = ""
        m_leader = re.search(r"(?:\.{3,}|…)[\s.…·]*?(\d{1,4})\s*$", cleaned)
        if m_leader:
            leader_pages = m_leader.group(1)
        cleaned = RE_DOT_LEADERS.sub("", cleaned)

        # Страницы из библиографической записи «с. 9-10» в конце строки —
        # данные содержания сборника, а не мусор: извлекаются в поле pages
        # и возвращаются при заполнении на LiveLib. Латинская «c.» — для
        # OCR-текстов (FineReader часто подменяет кириллическую «с»).
        pages = ""
        m_pages = RE_PAGES_TAIL.search(cleaned)
        if m_pages:
            pages = re.sub(r"\s*[-–—]\s*", "-", m_pages.group(1))
            pages = re.sub(r"\s*,\s*", ", ", pages)
            cleaned = cleaned[: m_pages.start()].strip().rstrip(",;.")
        if not pages and leader_pages:
            pages = leader_pages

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

        # ── Строка-заголовок автора целиком в caps ──
        # FineReader-формат содержаний многоавторских сборников: авторская
        # секция начинается строкой «АЛЯКСЕЙ ДУДАРАЎ», а произведения идут
        # следующими безавторными строками. Такая строка — не произведение:
        # становится разделителем секции и задаёт автора для наследования.
        # Слова обязаны начинаться с буквы — «----ИЗБРАННАЯ ЛИРИКА----»
        # и прочее мусорное обрамление сюда не попадает. Осознанная граница
        # эвристики: caps-секцию не-автора («ИЗБРАННАЯ ЛИРИКА») отличить от
        # имени нельзя — она станет авторским разделителем, поправимо
        # вручную в премодерации.
        words = cleaned.split()
        alpha = [c for c in cleaned if c.isalpha()]
        # страница/лидеры — дискриминант: у авторского заголовка их нет,
        # он голая строка; caps-произведение со страницей («СІВАЯ
        # ЛЕГЕНДА......... 178») — работа, а не секция (инцидент 21.12.2026:
        # одноавторская книга со caps-названиями рассыпалась на ложные
        # разделители с фиктивными авторами «Сивая Легенда»)
        has_leader_or_page = bool(
            leader_pages or re.search(r"(?:\.{3,}|…)", original)
        )
        if (
            not has_leader_or_page
            and 2 <= len(words) <= 3
            and len(alpha) >= 4
            and all(c.isupper() for c in alpha)
            and all(re.match(r"^[^\W\d_][\w'\-]*$", w, re.UNICODE) for w in words)
            and not any(ch.isdigit() for ch in cleaned)
        ):
            normalized_name = " ".join(w.capitalize() for w in words)
            items.append(
                {
                    "original": original,
                    "author": normalized_name,
                    "title": original,
                    # текст разделителя живёт в search_title: отображение
                    # премодерации и запись на сайт читают именно его —
                    # пустое значение писало на сайт пустые «—— ——»
                    "search_title": original,
                    "score_title": "",
                    "search_alt": "",
                    "translator": "",
                    "pages": "",
                    "warnings": [],
                    "is_separator": True,
                    "is_new_work": False,
                    "work_form": "",
                    "work_lang": guess_work_lang(normalized_name, original),
                }
            )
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

        m = RE_AUTHOR_NAME_PATRONYMIC.match(cleaned)
        if not m:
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

        for g in _GENRE_TAGS:
            pattern = r"\s*\(" + re.escape(g) + r"\w*\)"
            if re.search(pattern, search, re.IGNORECASE):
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

        def _strip_outer_quotes(text):
            pairs = {"«": "»", "\u201c": "\u201d", "\u201e": "\u201c", '"': '"'}
            if len(text) >= 2 and text[0] in pairs and text[-1] == pairs[text[0]]:
                return text[1:-1].strip()
            return text

        search = _strip_outer_quotes(search)
        # Strip trailing punctuation that may confuse LiveLib search
        score_title = search
        search_clean = re.sub(r"[!?…]+$", "", search).strip()


        # Сигналы качества разбора для подсветки строк в премодерации:
        # человек не обязан глазами проверять каждую строку — машина знает,
        # где сомневалась, и обязана сказать.
        warnings = []
        alpha_len = len([c for c in search_clean if c.isalpha()])
        if 0 < alpha_len < 4:
            warnings.append(
                "подозрительно короткий поисковый запрос — вероятно, разбор сломан"
            )
        if not author and re.match(
            r"^[А-ЯЁІЎ][а-яёіў]+\s+[А-ЯЁІЎ][а-яёіў]+\.", original
        ):
            warnings.append(
                "строка начинается похожим на автора образцом, но автор не распознан"
            )

        items.append(
            {
                "original": original,
                "author": author,
                "title": title,
                "search_title": search_clean,
                "score_title": score_title,
                "search_alt": search_alt,
                "translator": translator,
                "pages": pages,
                "warnings": warnings,
                "is_separator": False,
                "is_new_work": False,
                "work_form": "",
                "work_lang": guess_work_lang(author, title),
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
        if item["is_separator"] and item["author"]:
            # caps-заголовок FineReader-формата — чистая авторская секция
            section_author = item["author"]
            continue
        is_section_header = bool(item["author"]) and _is_caps(item["title"])
        if is_section_header:
            section_author = item["author"]
        elif not item["author"] and section_author:
            item["author"] = section_author
            item["author_inherited"] = True

    return items
