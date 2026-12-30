"""Scoring и fuzzy surname matching опций поиска произведений (domain).

Перенесено из legacy `text_processing.py` без изменения поведения (LLC-035).
pymorphy3 инициализируется лениво через `_get_morph`; `init_morphology()`
позволяет выполнить явный warm-up в контролируемой точке запуска.
"""

import re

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


def init_morphology():
    """Явный warm-up pymorphy3 в контролируемой точке запуска.

    Возвращает инициализированный analyzer. Ленивая инициализация через
    `_get_morph` остаётся fallback для legacy вызовов; production startup
    может вызвать `init_morphology()` заранее, чтобы избежать паузы на
    первом scoring внутри browser workflow.
    """
    return _get_morph()


def _normalize_for_compare(text):
    """Strip punctuation, collapse whitespace, lowercase, ё→е.

    Орфографическая свёртка цы→ци (29.12.2026, «панцыре»/«панцире» —
    сонет Гумилёва «Как конквистадор в панцыре железном...» на fantlab
    против «панцире» на LiveLib): дореформенное и вариантное написание —
    то же слово; контрастных пар цы/ци, различающих разные слова, в
    названиях практически нет.
    """
    t = text.lower().replace("ё", "е").replace("цы", "ци")
    t = _PUNCT_RE.sub(" ", t)
    return re.sub(r"\s+", " ", t).strip()


# начало стихотворения в скобках после названия: «Выбор («Созидающий башню
# сорвется...»)». Одноимённые стихотворения различаются ТОЛЬКО началом
# (24.12.2026, edition263719): неверное начало — другое произведение,
# а не вариант написания
# [^()]* — брак разметки LiveLib вроде («Пять коней...»") не должен
# прятать начало (29.12.2026, «Баллада» Гумилёва)
_INCIPIT_PAREN_RE = re.compile(r"\(«([^»]+)»[^()]*\)")
_INCIPIT_STRIP_RE = re.compile(r"\s*\(«[^»]+»[^()]*\)")


def extract_incipit(text):
    """Нормализованное начало из скобок («Призрак какой-то...») или ''."""
    m = _INCIPIT_PAREN_RE.search(text or "")
    if not m:
        return ""
    return _normalize_for_compare(m.group(1))


_FIRSTLINE_TITLE_RE = re.compile(r"««([^»]+?)»»")


def extract_firstline_incipit(text):
    """Первая строка стихотворения, когда она — само название.

    Стихотворение без собственного названия LiveLib именует первой строкой
    в кавычках с многоточием, и в выдаче это даёт вложенные кавычки:
    ««Я всю жизнь отдаю для великой борьбы...»». Скобочного начала у такого
    кандидата нет, но первая строка — тот же инципит, оформленный иначе
    (28.12.2026: «Борьба («Борьба одна...»)» привязывалась к чужому «Я всю
    жизнь отдаю для великой борьбы...» с высокой уверенностью).
    """
    m = _FIRSTLINE_TITLE_RE.search(text or "")
    if not m:
        return ""
    inner = m.group(1).strip()
    if not re.search(r"(\.\.\.|…)\s*$", inner):
        return ""
    return _normalize_for_compare(inner)


def _incipit_compatible(a, b):
    """Совместимость начал: одно может быть усечением другого — fantlab и
    LiveLib обрезают первую строку на разной длине. Совсем короткие начала
    сравниваются строго, иначе «Он...» совпадал бы с чем угодно."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    if len(short) < 6:
        return False
    return long.startswith(short)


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


def _gent_word_to_nominative(word, gender=None):
    """Одно слово из родительного падежа в именительный.

    Контекст «Перевод X» — почти всегда родительный падеж, поэтому разбор
    с 'gent' предпочтителен: «Евгения» — это мужское «Евгений» в родительном,
    а не женское имя в именительном (женское было бы «Евгении»). gender —
    согласование рода для фамилии-адъектива: «Бароновского» склоняется
    и как мужская, и как средняя форма, род берётся от имени.
    """
    morph = _get_morph()
    gent_parses = [p for p in morph.parse(word) if "gent" in p.tag]
    if gender:
        gendered = [p for p in gent_parses if gender in p.tag]
        if gendered:
            gent_parses = gendered
    for p in gent_parses:
        nom = p.inflect({"nomn"})
        if nom:
            out = nom.word
            if word[0].isupper():
                out = out[0].upper() + out[1:]
            gender = "masc" if "masc" in p.tag else "femn" if "femn" in p.tag else None
            return out, gender
    return surname_to_nominative(word), None


def translator_full_name_to_nominative(first, second):
    """Полное имя переводчика из родительного падежа в именительный.

    «Евгения Мозолькова» → «Евгений Мозольков»: обе части склоняются,
    род фамилии согласуется с родом имени (22.12.2026 — книга
    «Последняя осень», полные имена вместо библиографических инициалов).
    """
    first_nom, gender = _gent_word_to_nominative(first)
    second_nom, _ = _gent_word_to_nominative(second, gender=gender)
    return first_nom + " " + second_nom


def fuzzy_surname_match(surname, text):
    """Check if surname fuzzy-matches any word in text.

    Handles: case inflections, hyphenated surnames, ё↔е.
    """
    if not surname or len(surname) < 2:
        return False
    # омоглифы раскладки — защитное складирование на случай данных, не
    # прошедших normalization (инцидент 23.12.2026: «Баравiкова» с латинской
    # i против «Баравікова» на сайте — strict-фильтр отклонял верный вариант)
    from livelib_compare.domain.normalization import fold_homoglyph_words

    # э↔е вдобавок к ё↔е (28.12.2026, edition72645): транслитерация
    # заимствованных фамилий варьируется — fantlab «Бредбери», LiveLib
    # «Брэдбери»; без свёртки strict-автор отклонял точное произведение
    # (−2000), как и в book_matcher неделей раньше. Свёртка только в
    # фамильном матчинге — э в исконных фамилиях не встречается
    surname = fold_homoglyph_words(surname).replace("ё", "е").replace("э", "е")
    text = fold_homoglyph_words(text).replace("ё", "е").replace("э", "е")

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


def author_in_book_list(item_author, page_authors):
    """Сверка кандидата в авторы строки содержания со списком авторов книги.

    Неоднозначность разбора «Иван Навуменка. Хлопцы...» против названия
    «Два слова. Два слова» синтаксически неразрешима, но если первые слова
    совпадают с фамилией автора из карточки книги — это почти наверняка
    автор; если нет — подозрение на часть названия (21.12.2026).

    page_authors — список полных имён с карточки книги (может быть пустым —
    тогда сверка невозможна и ответ неинформативен). Сравнение по фамилиям
    через fuzzy-матчинг (склонения, ё↔е, дефисные фамилии).
    """
    if not item_author or not page_authors:
        return None
    parts = item_author.split()
    surname = parts[-1] if parts else ""
    if len(surname) < 2:
        return None
    for full_name in page_authors:
        if fuzzy_surname_match(surname, full_name):
            return True
    return False


def _fold_name(word):
    """Свертка имени для сравнения: ё↔е и белорусско-русская орфография —
    Іван/Иван один человек, у→ў не различаем (22.12.2026). э↔е тоже
    (28.12.2026): транслитерация имён варьируется — fantlab «Рей», LiveLib
    «Рэй» Брэдбери; иначе first_name_conflict отклонял того же человека
    как «другого» (−2000 точному произведению)."""
    return (
        word.lower()
        .replace("ё", "е")
        .replace("э", "е")
        .replace("і", "и")
        .replace("ў", "у")
        .replace("ь", "")
        .replace("'", "")
    )


def _first_real_name(tokens):
    """Первый неинициальный токен из списка слов — кандидат в имя.

    Инициал — токен с точками, где букв не больше двух («Н.», «Н.С.»):
    24.12.2026 «Н.С.» после strip точек давал «Н.С» (3 символа) и считался
    именем — «Н.С. Гумилев» «конфликтовал» с «Николай Гумилёв», и все
    верные кандидаты академического собрания уходили в −2000.
    """
    for tok in tokens:
        stripped = tok.strip(".,«»()")
        if len(stripped) < 2 or not stripped[0].isalpha():
            continue
        if "." in tok and len(stripped.replace(".", "")) <= 2:
            continue
        return stripped
    return ""


def same_person_spelling(a, b):
    """Одно и то же лицо в двух написаниях — для сверки переводчика (28.12.2026).

    «Л. Жданов» и «Лев Жданов» — один человек с разной полнотой записи,
    «Н. Галь» и «Лев Жданов» — разные люди, и поле переводчика переписывать
    НЕЛЬЗЯ (инцидент с «Земляничным окошком»: на LiveLib существуют оба
    варианта перевода как отдельные произведения). Фамилии — fuzzy как в
    скоринге, имена — по контракту first_name_conflict: явный конфликт
    полных имён означает разных людей, инициал или отсутствие имени не
    мешает.
    """
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return False
    sa, sb = a.split()[-1], b.split()[-1]
    if not (fuzzy_surname_match(sa, sb) or fuzzy_surname_match(sb, sa)):
        return False
    return first_name_conflict(a, b) is not True


def option_translator(text):
    """Переводчик из варианта поиска «Автор. «Название», Л. Жданов , рассказ».

    Пусто — в карточке не указан; None — строка другого вида, судить не по чему.
    """
    _, quote, tail = (text or "").rpartition("»")
    if not quote or (tail.strip() and not tail.lstrip().startswith(",")):
        return None
    # формы пишутся со строчной буквы, имена — с прописной
    return ", ".join(p for p in (" ".join(x.split()) for x in tail.split(",")) if p[:1].isupper())


def _has_full_first_name(name):
    return bool(_first_real_name(name.split()[:-1]))


def translator_decision(site, want, manual):
    """Что делать с полем «Переводчики»: same, update, conflict или multi.

    `manual` — написание задано архивариусом: оно сильнее любого другого.
    Написание из источника (fantlab) только раскрывает инициалы: «Н. Галь» →
    «Нора Галь», но не наоборот, и пустое поле не заполняет — карточка может
    описывать произведение без привязки к переводу (28.12.2026).
    """
    site, want = " ".join((site or "").split()), " ".join((want or "").split())
    if not want or site == want:
        return "same"
    if not site:
        return "update" if manual else "same"
    if any(c in site + want for c in ",;"):
        return "multi" if manual else "same"
    if not same_person_spelling(site, want):
        return "conflict"
    fuller = _has_full_first_name(want) and not _has_full_first_name(site)
    return "update" if manual or fuller else "same"


def first_name_conflict(expected_full, candidate_author_part):
    """Конфликт имён при совпавшей фамилии — признак ДРУГОГО человека.

    Инцидент 22.12.2026: «Счастье» Алексея Дударева совпало с произведением
    Дмитрия Дударева — фамилия совпала, скоринг дал +1000 и Высокую
    уверенность чужому автору. Возвращает True только когда обе стороны
    имеют полное имя и имена явно разные; инициалы и однословные записи
    неинформативны (None). Белорусская/русская орфография — не конфликт.
    """
    if not expected_full or not candidate_author_part:
        return None
    exp_tokens = expected_full.split()
    if len(exp_tokens) < 2:
        return None
    exp_first = _first_real_name(exp_tokens[:-1] if len(exp_tokens) > 1 else exp_tokens)
    cand_tokens = candidate_author_part.split()
    cand_first = _first_real_name(cand_tokens)
    # «А. Дударев»: после отбрасывания инициала первый настоящий токен — сама
    # фамилия (последнее слово записи), а не имя — данных об имени нет
    if cand_first and len(cand_tokens) > 1 and cand_tokens[-1].strip(".,«»()") == cand_first:
        cand_first = ""
    if exp_first and cand_first:
        ef, cf = _fold_name(exp_first), _fold_name(cand_first)
        if ef == cf:
            return False
        # префиксная совместимость: «Алесь»/«Александр» не считаем конфликтом —
        # усечённые формы в каталоге не редкость
        if ef.startswith(cf[:3]) or cf.startswith(ef[:3]):
            return False
        return True
    # одна из сторон записана инициалом: полного имени нет, но первая буква
    # всё равно информативна — «Н.С. Гумилев» и «Лев Гумилёв» разные люди
    # (Л ≠ Н). 24.12.2026: у академического собрания автор пунктов записан
    # инициалами, и Лев Гумилёв попадал в «сомнительные» у произведений
    # Николая Гумилёва
    def _initial_letter(tokens):
        for tok in tokens:
            core = tok.strip(".,«»()")
            if "." in tok and 1 <= len(core.replace(".", "")) <= 2 and core[:1].isalpha():
                return core[0]
        return ""

    exp_head = exp_tokens[:-1] if len(exp_tokens) > 1 else exp_tokens
    cand_head = cand_tokens[:-1] if len(cand_tokens) > 1 else cand_tokens
    el = _fold_name(exp_first[0]) if exp_first else ""
    if not el:
        init = _initial_letter(exp_head)
        el = _fold_name(init) if init else ""
    cl = _fold_name(cand_first[0]) if cand_first else ""
    if not cl:
        init = _initial_letter(cand_head)
        cl = _fold_name(init) if init else ""
    if el and cl:
        return el != cl
    return None


def _author_entities(author_text):
    """Разбор строки авторов item на отдельные сущности.

    «Михаил Емцев, Еремей Парнов» → две сущности; «Аркадий и Борис
    Стругацкие» — одна (соавторы-единая подпись, «и» не разделитель).
    """
    if not author_text:
        return []
    return [a.strip() for a in re.split(r"[,;]", author_text) if a.strip()]


def _entity_surname(entity):
    parts = entity.split()
    return parts[-1] if parts else ""


def _all_author_entities_match(entities, author_part):
    return all(
        fuzzy_surname_match(_entity_surname(e).lower().replace("ё", "е"), author_part)
        for e in entities
    )


def _author_matches(f_author, full_author, author_part):
    """Совпадение авторства: хотя бы один из авторов произведения виден.

    Одиночный автор — поведение прежнее (фамиля из filter). Несколько
    авторов (29.12.2026, «Михаил Емцев, Еремей Парнов» — edition23158):
    зачёт при совпадении ЛЮБОГО — карточки многоавторских произведений
    часто показывают не всех.
    """
    entities = _author_entities(full_author) if full_author else []
    if len(entities) > 1:
        return any(
            fuzzy_surname_match(_entity_surname(e).lower().replace("ё", "е"), author_part)
            for e in entities
        )
    return fuzzy_surname_match(f_author.lower().replace("ё", "е"), author_part)


def score_content_option_detailed(txt, s_title, f_author, f_translator="", strict_author=True, full_author="", search_alt=""):
    """Score a dropdown option with explainable breakdown (LLC-092).

    Возвращает {"score": int, "breakdown": [(component, points, note), ...]} —
    составляющие скоринга видны в логах и premod UI вместо opaque числа.

    strict_author=False (item без явного автора, фильтр — fallback на автора
    книги): несовпадение автора не штрафуется. Фильтр тогда работает только
    как бонус — strict-штраф имел смысл для одноавторных сборников, но
    отклонял корректные произведения других авторов при добавлении чужих
    работ (найдено live-валидацией: «Кому на Руси» Некрасова отклонялась
    в книге Житкова из-за −2000 за несовпадение с fallback-фильтром).
    """
    breakdown = []
    s = 0
    # защитное складирование омоглифов: опечатка раскладки может сидеть
    # и в данных сайта, не только в источнике (см. fuzzy_surname_match)
    from livelib_compare.domain.normalization import fold_homoglyph_words

    txt = fold_homoglyph_words(txt)
    s_title = fold_homoglyph_words(s_title)
    f_author = fold_homoglyph_words(f_author)
    full_author = fold_homoglyph_words(full_author)
    t = txt.lower().replace("ё", "е")
    st = s_title.lower().replace("ё", "е")

    # Normalize ellipsis variants before comparison (… ↔ ...)
    t = t.replace("\u2026", "...").replace("\u2025", "..")
    st = st.replace("\u2026", "...").replace("\u2025", "..")

    # кандидат с началом в скобках для сравнения названий приводится к голому
    # виду: «Выбор («...»)» — это «Выбор» плюс начало, а не другое длинное
    # название. Иначе закрывающая » не шла сразу после названия, точное
    # совпадение не срабатывало, и верный вариант с началом ПРОИГРЫВАЛ голому
    # (24.12.2026, edition263719). Решение о тождестве принимает сравнение
    # самих начал ниже
    cand_incipit = extract_incipit(txt) or extract_firstline_incipit(txt)
    if extract_incipit(txt):
        txt = _INCIPIT_STRIP_RE.sub("", txt, count=1)
        t = txt.lower().replace("ё", "е")
        t = t.replace("…", "...").replace("‥", "..")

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
        # карточка без авторской части: часть выдачи рендерится форматом
        # «Название» , форма — автора в тексте нет вообще (29.12.2026,
        # «Не оставляющий следа» work/1002011589). Отсутствие сведений — не
        # свидетельство против: ни бонуса, ни strict-штрафа, иначе точная
        # карточка уходила в −1500 при существующем произведении. Проверка:
        # выкидываем цитированные куски и жанровые слова — если букв не
        # осталось, авторской части в карточке нет
        _residual = re.sub(r"«[^»]*»|“[^”]*”|\"[^\"]*\"", " ", t)
        try:
            from config import _GENRE_TAGS as _GT
        except Exception:
            _GT = ()
        for _g in _GT:
            _residual = re.sub(r"(?<!\w)" + re.escape(_g) + r"\w*(?!\w)", " ", _residual, flags=re.IGNORECASE)
        _residual = re.sub(r"(?<!\w)перевод\w*(?!\w)", " ", _residual, flags=re.IGNORECASE)
        _authorless = not any(
            len(w) >= 3 and w.isalpha()
            for w in re.split(r"[\s.,;:()\-–—/]+", _residual)
        )
        if _authorless:
            breakdown.append(("author", 0, "карточка без авторской части — нейтрально"))
        elif _author_matches(f_author, full_author, author_part):
            # конфликт имён проверяется только для одиночного автора — в
            # многоавторской строке «имя» не определено (29.12.2026)
            single = len(_author_entities(full_author or f_author)) == 1
            conflict = first_name_conflict(full_author, author_part) if (full_author and single) else None
            if conflict:
                # фамилия совпала, но имя другое — это ДРУГОЙ человек
                # (Дмитрий Дударев ≠ Алексей Дударев, 22.12.2026): бонуса нет,
                # в strict-режиме — полноценное отклонение как при несовпадении
                if strict_author:
                    s -= 2000
                    breakdown.append(("author", -2000, f"конфликт имён при «{f_author}» — другой автор"))
                else:
                    breakdown.append(("author", 0, f"конфликт имён при «{f_author}» — без бонуса"))
            else:
                entities = _author_entities(full_author or f_author)
                if len(entities) > 1 and not _all_author_entities_match(entities, author_part):
                    # совпали не все авторы произведения: зачётное, но ниже
                    # полного совпадения (29.12.2026 — «Емцев, Парнов», на
                    # карточке один из двух)
                    s += 700
                    breakdown.append(("author", 700, f"совпали не все авторы из «{full_author or f_author}»"))
                else:
                    s += 1000
                    breakdown.append(("author", 1000, f"совпадение «{f_author}»"))
        elif strict_author:
            s -= 2000
            breakdown.append(("author", -2000, f"нет «{f_author}» в авторах"))
        else:
            breakdown.append(("author", 0, f"нет «{f_author}» — без штрафа (автор item неизвестен)"))

    # Translator matching — penalize but don't fully reject
    if f_translator:
        tr_parts = f_translator.split()
        tr_surname = tr_parts[-1].lower().replace("ё", "е") if tr_parts else ""
        if tr_surname and fuzzy_surname_match(tr_surname, t):
            s += 800
            breakdown.append(("translator", 800, "переводчик совпал"))
        elif tr_surname:
            s -= 500
            breakdown.append(("translator", -500, "переводчик не совпал"))

    # Title matching — try exact guillemets, then substring, then normalized
    title_matched = False
    st_bare = st.strip('\u00ab\u00bb"\u201e\u201c\u201d')
    exact = f"\u00ab{st_bare}\u00bb"
    if exact in t:
        pos = t.find(exact)
        after = t[pos + len(exact) :].lstrip()
        if not after or after[0] in ",.;":
            s += 500
            breakdown.append(("title", 500, "точное совпадение названия"))
        else:
            s += 200
            breakdown.append(("title", 200, "точное название с продолжением"))
        title_matched = True
    elif st in t:
        if len(st) <= 8:
            s += 50
            breakdown.append(("title", 50, "короткое название как подстрока"))
        else:
            s += 100
            breakdown.append(("title", 100, "название как подстрока"))
            title_matched = True

    # Fallback: normalized comparison (strips punctuation differences).
    # Частичное вхождение короткого названия в более длинное ЧУЖОЕ — слабое
    # свидетельство («Счастье» в «Поймай меня, Счастье!»), и нормализованный
    # fallback не должен начислять +300 поверх +50 за него же — double-dip
    # (инцидент 22.12.2026). А вот полное совпадение с вариацией пунктуации
    # («В дороге!» без кавычек) — легитимный случай fallback'а: там
    # нормализованные строки равны, а не вложены
    partial_containment = False
    if st in t:
        m_g = re.search(r"«([^»]+)»", txt)
        if m_g:
            g_norm = _normalize_for_compare(m_g.group(1))
            if st_norm in g_norm and len(st_norm) < len(g_norm):
                partial_containment = True
    if not title_matched and not partial_containment and st_norm and len(st_norm) >= 3:
        if st_norm in t_norm:
            s += 300
            breakdown.append(("title", 300, "нормализованное совпадение"))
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
                breakdown.append(("title", 150, "все значимые слова присутствуют"))
                title_matched = True

    if len(st) >= 3 and not title_matched:
        s -= 500
        breakdown.append(("title", -500, "название не совпало"))

    # начало в скобках: совпадение — сильнейший признак того же произведения,
    # расхождение — признак ДРУГОГО одноимённого произведения (24.12.2026:
    # «Выбор («Созидающий башню сорвется...»)» и «Выбор («И разворошенное
    # море...»)» — разные стихотворения Гумилёва, но скорились одинаково,
    # и в «сомнительные» попадал первый попавшийся в выдаче)
    exp_incipit = extract_incipit(search_alt) or extract_incipit(s_title)
    if exp_incipit and cand_incipit:
        if _incipit_compatible(exp_incipit, cand_incipit):
            s += 300
            breakdown.append(("incipit", 300, "начало совпало — то же произведение"))
            # начало идентифицирует стихотворение сильнее названия: стих без
            # собственного названия на сайте именуется первой строкой, и
            # название архивариуса в нём искать бессмысленно — штраф «не
            # совпало» противоречит уже подтверждённому тождеству
            for idx, (comp, pts, note) in enumerate(breakdown):
                if comp == "title" and pts == -500:
                    s -= pts
                    breakdown[idx] = (
                        "title", 0,
                        "штраф снят: произведение подтверждено началом",
                    )
                    break
        else:
            s -= 3000
            breakdown.append(("incipit", -3000, "другое начало — одноимённое, но другое произведение"))

    # Length penalty capped at 150. Точное совпадение названия не штрафуется:
    # опция уже валидирована самим совпадением, а штраф системно занижал
    # score правильных произведений с длинными строками выдачи (автор+жанр),
    # что в безавторном сценарии съедало отрыв от чужих работ
    exact_title = any(pts == 500 for comp, pts, _n in breakdown if comp == "title")
    length_penalty = 0 if exact_title else min(len(txt), 150)
    s -= length_penalty
    if length_penalty:
        breakdown.append(("length", -length_penalty, "штраф за длину строки опции"))

    return {"score": s, "breakdown": breakdown}


def score_content_option(txt, s_title, f_author, f_translator="", strict_author=True, full_author="", search_alt=""):
    """Score a dropdown option against search criteria.

    RULES (strict):
    1. Author MUST match if known. No author match -> reject.
    2. Title must have meaningful match.
    3. Translator MUST match if known. No translator match -> reject.

    Тонкая обёртка над `score_content_option_detailed` для callers,
    которым нужен только числовой score.
    """
    return score_content_option_detailed(
        txt, s_title, f_author, f_translator, strict_author=strict_author,
        full_author=full_author, search_alt=search_alt,
    )["score"]


# порог «среднего» кандидата: автор совпал (+1000), название не совпало
# (−500), минус штраф за длину (до −150) — то есть 350..999. Ниже —
# конфликт имён, несовпавший переводчик и прочие явные отказы
SUGGEST_MIN_SCORE = 300


def _significant_words(text):
    return [w for w in _normalize_for_compare(text).split() if len(w) >= 4]


def title_word_overlap(score_title, option_text, search_alt=""):
    """Есть ли у названия пункта общее значимое слово с вариантом выдачи.

    Сравнивается только название варианта (часть в «»), не автор и не
    жанр: иначе «Гумилёв» в тексте варианта совпадал бы с чем угодно.
    Слова от 4 букв, сравнение по началу (5 букв) — склонения не мешают.
    """
    m = re.search(r"«([^»]+)»", option_text or "")
    cand_words = _significant_words(m.group(1) if m else option_text)
    if not cand_words:
        return False
    for src in (score_title, search_alt):
        for w in _significant_words(src):
            p = w[:5]
            if any(cw.startswith(p) or w.startswith(cw[:5]) for cw in cand_words):
                return True
    return False


def is_suggestion(score, score_title, option_text, search_alt=""):
    """«Средний» кандидат (24.12.2026): автор совпал, название частично.

    Такой вариант подставляется сразу, но с жёлтым бейджем «Средняя —
    проверьте» — раньше он прятался в «Отвергнутые варианты», и архивариус
    мог его пропустить. Без общего слова в названии не предлагается:
    любое произведение того же автора иначе стало бы «средним».
    """
    return (
        SUGGEST_MIN_SCORE <= score < 1000
        and title_word_overlap(score_title, option_text, search_alt)
    )
