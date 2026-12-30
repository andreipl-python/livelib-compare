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
    RE_TRANSLATOR_UNKNOWN,
)

from .scoring import surname_to_nominative, translator_full_name_to_nominative


# Латинские буквы, визуально совпадающие с кириллическими. Слово, в котором
# смешаны обе азбуки, — всегда опечатка раскладки (инцидент 23.12.2026:
# fantlab хранит «Баравiкова» с латинской i, LiveLib — с кириллической і;
# strict-фильтр автора отклонял единственный правильный вариант, а при
# создании произведения опечатанное имя породило бы НОВОГО автора-дубля).
_HOMOGLYPH_TABLE = str.maketrans({
    "a": "а", "c": "с", "e": "е", "i": "і", "o": "о", "p": "р", "x": "х", "y": "у",
    "A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "I": "І", "K": "К",
    "M": "М", "O": "О", "P": "Р", "T": "Т", "X": "Х",
})
_CYRILLIC_RE = re.compile(r"[А-Яа-яЁёІіЎў]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def fold_homoglyph_words(text):
    """Складировать латинские омоглифы в кириллицу внутри смешанных слов.

    Чисто латинские слова (лацінка «Kazimir», английские названия) не
    трогаем — там латиница легитимна. Складываются только омоглифы:
    латинская буква без кириллического двойника (f, d, q…) остаётся как есть.
    """
    if not text or not _LATIN_RE.search(text) or not _CYRILLIC_RE.search(text):
        return text

    def _fold_word(m):
        word = m.group(0)
        if _CYRILLIC_RE.search(word) and _LATIN_RE.search(word):
            return word.translate(_HOMOGLYPH_TABLE)
        return word

    return re.sub(r"[A-Za-zА-Яа-яЁёІіЎў]+", _fold_word, text)



def guess_work_lang(*texts):
    """Угадывание языка произведения по характерным буквам (21.12.2026).

    Белорусские ў/і стоят вне русского алфавита и однозначно маркируют
    белорусский текст; всё остальное по умолчанию считаем русским —
    архивариус поправит вручную в предпросмотре, если угадали неверно.
    Возвращает alias списка языков LiveLib: 'be'/'ru'.
    """
    joined = ' '.join(t for t in texts if t)
    return 'be' if re.search(r'[ўЎіІ]', joined) else 'ru'


# ── Секционные ключевые слова форм произведений (22.12.2026) ──
# Содержания сборников устроены разделами «АПОВЕСЦІ»/«АПАВЯДАННІ»/«Повести» —
# заголовок раздела прямо называет форму всех произведений под ним. Это
# самый сильный доступный сигнал для предзаполнения формы новых произведений:
# архивариусу не приходится выбирать форму у каждой строки вручную.
# value — genre_id списка форм LiveLib (синхронно с WORK_FORMS в ui.js).
# Словарь осознанно консервативен: только однозначные соответствия.
SECTION_FORM_KEYWORDS = {
    # повесть (genre_id 6)
    "повесть": "6", "повести": "6", "аповесці": "6", "аповесьці": "6",
    # рассказ (genre_id 8)
    "рассказ": "8", "рассказы": "8", "апавяданні": "8",
    # новелла (genre_id 2)
    "новелла": "2", "новеллы": "2", "навелы": "2",
    # стихотворение (genre_id 15)
    "стихи": "15", "стихотворения": "15", "вершы": "15",
    "паэзія": "15", "поэзия": "15",
    # поэма (genre_id 14)
    "поэма": "14", "поэмы": "14", "паэма": "14", "паэмы": "14",
    # сказка (genre_id 20)
    "сказка": "20", "сказки": "20", "казка": "20", "казкі": "20",
    # пьеса (genre_id 7)
    "пьеса": "7", "пьесы": "7", "п’еса": "7", "п’есы": "7", "драмы": "7",
    # очерк (genre_id 5)
    "очерк": "5", "очерки": "5", "нарыс": "5", "нарысы": "5",
    # эссе (genre_id 13)
    "эссе": "13", "эсэ": "13",
    # статья (genre_id 18)
    "статья": "18", "статьи": "18", "артыкул": "18", "артыкулы": "18",
    # роман (genre_id 9)
    "роман": "9", "романы": "9",
}

# Формы LiveLib: genre_id → подпись (синхронно с WORK_FORMS в ui.js). Этими же
# подписями сайт обозначает форму в выдаче поиска и в таблице содержания.
WORK_FORM_LABELS = {
    "1": "видения", "2": "новелла", "3": "ода", "4": "опус", "5": "очерк",
    "6": "повесть", "7": "пьеса", "8": "рассказ", "9": "роман", "10": "скетч",
    "11": "эпопея", "12": "эпос", "13": "эссе", "14": "поэма", "15": "стихотворение",
    "16": "графический роман", "17": "документальное произведение", "18": "статья",
    "19": "монография", "20": "сказка", "21": "микрорассказ", "22": "сонет",
    "23": "притча",
}

# ── Слово формы → genre_id списка форм LiveLib (23.12.2026) ──
# Используется для извлечения скобочных помет «(рассказ)» из названий:
# библиографические содержания и fantlab пишут форму в скобках сразу после
# названия. Помета относится к форме произведения, а не к названию — если
# оставить её в title, она уезжает в каталог LiveLib при создании
# произведения (инцидент 23.12.2026: «Маміна казка (рассказ)» в каталоге).
# Ключи — строчные; при разборе слово приводится к нижнему регистру.
FORM_WORD_TO_ID = {
    # рассказ (8)
    "рассказ": "8", "рассказы": "8", "апавяданне": "8", "апавяданні": "8",
    # повесть (6)
    "повесть": "6", "повести": "6", "аповесць": "6", "аповесці": "6",
    "аповесьці": "6",
    # новелла (2)
    "новелла": "2", "новеллы": "2", "навела": "2", "навелы": "2",
    # стихотворение (15)
    "стихотворение": "15", "стихотворения": "15", "стих": "15", "стихи": "15",
    "верш": "15", "вершы": "15",
    # поэма (14)
    "поэма": "14", "поэмы": "14", "паэма": "14", "паэмы": "14",
    # сказка (20)
    "сказка": "20", "сказки": "20", "казка": "20", "казкі": "20",
    # пьеса (7)
    "пьеса": "7", "пьесы": "7", "драма": "7", "драмы": "7",
    "п’еса": "7", "п’есы": "7", "п'еса": "7", "п'есы": "7",
    # очерк (5)
    "очерк": "5", "очерки": "5", "нарыс": "5", "нарысы": "5",
    # эссе (13)
    "эссе": "13", "эсэ": "13",
    # статья (18)
    "статья": "18", "статьи": "18", "артыкул": "18", "артыкулы": "18",
    # роман (9)
    "роман": "9", "романы": "9", "раман": "9", "раманы": "9",
    # ода (3), опус (4), видения (1)
    "ода": "3", "оды": "3",
    "опус": "4", "опусы": "4",
    "видения": "1",
    # скетч (10), эпопея (11), эпос (12), монография (19),
    # микрорассказ (21), сонет (22), притча (23)
    # «пародия» у fantlab — на LiveLib такой формы нет, ближайшая «скетч»
    # (решение архивариуса 23.12.2026)
    "скетч": "10", "скетчи": "10", "пародия": "10", "пародии": "10",
    "эпопея": "11", "эпопеи": "11",
    "эпос": "12",
    "монография": "19",
    "микрорассказ": "21", "микрорассказы": "21",
    "сонет": "22", "сонеты": "22",
    "притча": "23", "притчи": "23", "прытча": "23", "прытчы": "23",
}


_RE_BE_MARKER = re.compile(r"[ўЎіІ]")
# русские и/щ в белорусской орфографии отсутствуют вовсе (белорусская пишет
# і вместо и) — это такой же однозначный маркер русского, как ў/і для
# белорусского. Парная детекция нужна голосованию большинства (22.12.2026)
_RE_RU_MARKER = re.compile(r"[иИщЩ]")


def _lang_evidence(text):
    """'be'/'ru' при однозначном маркере, '' при отсутствии или конфликте."""
    be = bool(_RE_BE_MARKER.search(text))
    ru = bool(_RE_RU_MARKER.search(text))
    if be and not ru:
        return "be"
    if ru and not be:
        return "ru"
    return ""


def apply_content_defaults(items):
    """Пост-проход по разобранным пунктам: наследование формы от секций
    и голосование языка большинством (22.12.2026).

    Цель — минимум кликов архивариуса в премодерации: в типовом сборнике
    форма и язык предзаполнены правильно у всех строк «новое» сразу.

    Форма: строка-ключ («АПОВЕСЦІ», «Рассказы», «Вершы»…) задаёт контекст
    для следующих за ней произведений до следующего ключа. Строка-ключ
    распознаётся позиционно, независимо от того, как архивариус потом
    разметит её тип — даже если она останется произведением, контекст
    верен, потому что в реальных содержаниях это заголовок раздела.

    Язык: каждая строка с однозначными маркерами голосует (ў/і — за
    белорусский, и/щ — за русский). Строки без маркеров («Мост», «Кацюша»)
    наследуют язык большинства. Пропуски и ничья — глобальная настройка
    default_work_lang, затем 'ru'. Пользовательские явные правки не
    затрагиваются — пост-проход работает только на этапе разбора.
    """
    # ── форма: позиционное наследование от секционных ключей ──
    current_form = ""
    for item in items:
        probe = (item.get("original") or "").strip().lower()
        probe = probe.strip(".:…●—–-· \t")
        if probe in SECTION_FORM_KEYWORDS:
            current_form = SECTION_FORM_KEYWORDS[probe]
            # сама строка-ключ произведением не является — форму не хранит
            continue
        if not item.get("is_separator") and not item.get("work_form"):
            if current_form:
                item["work_form"] = current_form

    # ── язык: голосование маркерами, наследование большинства ──
    be_votes = 0
    ru_votes = 0
    evidence = []
    for item in items:
        if item.get("is_separator"):
            evidence.append("")
            continue
        text = " ".join(
            t for t in (item.get("author", ""), item.get("title", "")) if t
        )
        ev = _lang_evidence(text)
        evidence.append(ev)
        if ev == "be":
            be_votes += 1
        elif ev == "ru":
            ru_votes += 1

    if be_votes > ru_votes:
        majority = "be"
    elif ru_votes > be_votes:
        majority = "ru"
    else:
        majority = ""
    if not majority:
        # ничья или нет свидетельств вовсе — 'ru'; книжный уровень решается
        # в премодерации кнопками «всем» (решение пользователя 22.12.2026:
        # глобальная настройка на всю программу здесь бесполезна — язык
        # меняется от книги к книге)
        majority = "ru"

    for item, ev in zip(items, evidence):
        if item.get("is_separator"):
            continue
        item["work_lang"] = ev or majority
        # auto-флаг: язык унаследован/угадан машиной, а не доказан маркерами
        # самой строки и не задан архивариусом. Такие значения разрешается
        # перебивать более сильному книжному свидетельству на этапе
        # заполнения (голос названия книги, 22.12.2026); ручные правки
        # в премодерации снимают флаг в UI-обработчиках
        item["work_lang_auto"] = not ev
    return items


def apply_book_title_lang_vote(items, book_title):
    """Уточнение языка новых произведений голосом названия книги (22.12.2026).

    На этапе разбора списка книга неизвестна — голосование идёт только по
    строкам. Когда заполнение начинается, название книги уже есть, и это
    полноценное языковое свидетельство. Название входит в голосование одним
    рядовым голосом наряду со строками — само по себе большинство не
    перебивает, но перевешивает при паритете.

    Перезаписываются только auto-значения: строки с собственными маркерами
    и ручные правки архивариуса нерушимы.
    """
    title_ev = _lang_evidence(book_title or "")
    if not title_ev:
        return items
    be_votes = 0
    ru_votes = 0
    for item in items:
        if item.get("is_separator"):
            continue
        text = " ".join(
            t for t in (item.get("author", ""), item.get("title", "")) if t
        )
        ev = _lang_evidence(text)
        if ev == "be":
            be_votes += 1
        elif ev == "ru":
            ru_votes += 1
    if title_ev == "be":
        be_votes += 1
    else:
        ru_votes += 1
    if be_votes > ru_votes:
        majority = "be"
    elif ru_votes > be_votes:
        majority = "ru"
    else:
        return items
    for item in items:
        if item.get("is_separator") or not item.get("work_lang_auto"):
            continue
        item["work_lang"] = majority
    return items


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

        # оборванный диапазон «стр. 52-» (опечатка fantlab/OCR, edition263279):
        # страниц нет — число здесь НАЧАЛО диапазона, а не одиночная страница.
        # Вырезается целиком до обработки корректных диапазонов: иначе
        # RE_PAGE_REF съедал «стр. 52» и в названии оставался хвост «Зара-»
        cleaned = re.sub(r",?\s*(?:стр|[cс])\.\s*\d+\s*[-–—]\s*$", "", cleaned)

        # префикс тома академического собрания «Том III. Николай Гумилев. ...»
        # (вставка содержания edition263279): «Том» не даёт распознать автора,
        # и вся строка уезжает в название. Префикс — не часть ни автора,
        # ни названия (та же нормализация в fantlab_import для пути расширения)
        cleaned = re.sub(r"^Том\s+[IVXLC\d]+[.,]?\s+", "", cleaned, flags=re.IGNORECASE)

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
            second_word = (tr_match.group(2) or "").strip() if tr_match.lastindex and tr_match.lastindex >= 2 else ""
            has_initials = bool(re.match(r"^(?:[А-ЯЁA-Z]\.)", raw_name))
            if second_word and not has_initials:
                # полное имя в родительном падеже «Евгения Мозолькова» —
                # склоняются обе части, род фамилии от имени (22.12.2026)
                translator = translator_full_name_to_nominative(raw_name, second_word)
            else:
                # Extract surname: strip initials like "П." or "Л." even if
                # glued to surname without space (e.g. "Л.Шапиро")
                surname_raw = re.sub(r"^(?:[А-ЯЁA-Z]\.\s*)+", "", raw_name)
                if not surname_raw:
                    surname_raw = raw_name.split()[-1]
                translator = surname_to_nominative(surname_raw)
                # инициалы сохраняются (23.12.2026): «перевод А. Чесноковой» →
                # «А. Чеснокова», как в каталоге LiveLib; раньше оставалась
                # голая фамилия, и у созданных произведений терялся инициал
                initials = "".join(re.findall(r"[А-ЯЁA-Z]\.", raw_name[: len(raw_name) - len(surname_raw)]))
                if initials:
                    translator = f"{initials} {translator}"
            # Remove the whole ". Перевод ..." segment from cleaned text
            # so it doesn't leak into title / search_title
            start = tr_match.start()
            # Also strip preceding dot + optional space
            if start > 0 and cleaned[start - 1] == " ":
                start -= 1
            if start > 0 and cleaned[start - 1] == ".":
                start -= 1
            cleaned = cleaned[:start].strip()
        else:
            # «Перевод неизвестного» — персоналии нет, поле пустое, но хвост
            # в название утекать не должен (книга «Последняя осень», 22.12.2026)
            m_unk = RE_TRANSLATOR_UNKNOWN.search(cleaned)
            if m_unk:
                start = m_unk.start()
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
            # скобочное пояснение в авторской части: «В. Круковский
            # (кандидат технических наук). Бунт машин…» (29.12.2026,
            # edition23158) — пояснение ломало шаблоны, автор терялся,
            # а «В. Круковский» уезжал в название. Вырезаем пояснение
            # (точка после скобки остаётся на месте) и пробуем шаблоны
            # заново — только если это включило авторский шаблон
            c2 = re.sub(
                r"^((?:[А-ЯЁІЎA-Z]\.|[А-ЯЁІЎA-Z][^\s(.]+)(?:\s+(?:[А-ЯЁІЎA-Z]\.|[А-ЯЁІЎA-Z][^\s(.]+)){0,2})\s+\([^()]*\)(?=\.\s)",
                lambda m: m.group(1), cleaned,
            )
            if c2 != cleaned:
                for rx in (RE_AUTHOR_NAME_PATRONYMIC, RE_AUTHOR_FULLNAME, RE_AUTHOR_INITIALS):
                    m = rx.match(c2)
                    if m:
                        break
        if not m:
            # Автор без точки перед КАПС-названием: «Борис Горбатов ОБЫКНОВЕННАЯ
            # АРКТИКА» — в антологиях точку после фамилии часто не ставят.
            # КАПС-остаток — сильный сигнал, что первые 2-3 слова имя, а не часть
            # названия (обычные названия так не выглядят).
            m = RE_AUTHOR_CAPS_TITLE.match(cleaned)
        if m:
            author = m.group(1)
            title = m.group(2).strip()

        # порядковый номер произведения внутри сборника: «Н.С. Гумилев. 1.
        # Гибели обреченных» — после вырезания автора номер оставался первым
        # словом названия, и поиск искал «1. Гибели обреченных» вместо
        # «Гибели обреченных» (инцидент 24.12.2026, edition263279 — сквозная
        # нумерация академического собрания; тот же случай — нумерованные
        # списки содержания без авторов «1. Название»). Суффикс «-а» —
        # нумерация fantlab «113-а.». Настоящее название практически никогда
        # не начинается с «число.»+пробел; даже если начинается — поиск без
        # номера всё равно находит произведение
        title = re.sub(r"^\d{1,3}(?:[-–—][\dа-яa-zё]+)?\.\s+", "", title)
        # ── Phase 3.5: скобочная помета формы — не часть названия ──
        # «Маміна казка (рассказ)»: помета относится к форме произведения.
        # Инцидент 23.12.2026: если оставить её в title, она уезжает в поле
        # названия формы создания и дальше в каталог LiveLib. Извлекаем в
        # work_form (когда у слова есть id в списке форм) и вырезаем из
        # названия. Чужие скобки (подзаголовки, инципиты) не трогаем —
        # вырезаются только слова из списка жанровых помет.
        work_form_extracted = ""
        # помета с хвостом «(повесть, перевод А. Чесноковой)»: переводчик
        # вырезан на фазе 2 вместе со всем остатком строки, и от скобки
        # остаётся незакрытое «(повесть,». Шаблон ниже ждёт «(повесть)» и
        # такой обрубок не узнавал — он уезжал в название созданного
        # произведения (инцидент 23.12.2026, «Полесские были»: «Соль
        # (рассказ,», а форму «повесть» всем строкам дописывало секционное
        # наследование от «Повести», потому что явная помета не извлеклась)
        for g in _GENRE_TAGS:
            m_form = re.search(
                r"\s*\((" + re.escape(g) + r"\w*)\s*(?:,[^()]*)?(?:\)|$)",
                title, re.IGNORECASE,
            )
            if m_form and m_form.group(0).rstrip().endswith(")") is False:
                if not work_form_extracted:
                    work_form_extracted = FORM_WORD_TO_ID.get(m_form.group(1).lower(), "")
                title = title[: m_form.start()].strip()
        for g in _GENRE_TAGS:
            pattern = r"\s*\((" + re.escape(g) + r"\w*)\)"
            m_form = re.search(pattern, title, re.IGNORECASE)
            if m_form:
                if not work_form_extracted:
                    work_form_extracted = FORM_WORD_TO_ID.get(
                        m_form.group(1).lower(), ""
                    )
                title = re.sub(
                    r"\s*\(" + re.escape(g) + r"\w*\)", "", title,
                    flags=re.IGNORECASE,
                ).strip()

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

        # омоглифы раскладки — см. fold_homoglyph_words: складываем до
        # записи в item, чтобы опечатка не уехала ни в поиск, ни в создание
        author = fold_homoglyph_words(author)
        title = fold_homoglyph_words(title)
        search_clean = fold_homoglyph_words(search_clean)
        score_title = fold_homoglyph_words(score_title)
        search_alt = fold_homoglyph_words(search_alt)
        translator = fold_homoglyph_words(translator)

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
                "work_form": work_form_extracted,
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

    # тематический раздел — не автор (1.1.2027, скриншот пользователя):
    # «РАССКАЗЫ О ЖИВОТНЫХ», «МОРСКИЕ ИСТОРИИ», «ЧТО БЫВАЛО» у Житкова
    # наследовались как авторы. В caps-строке регистр не различает имя и
    # нарицательное, поэтому проверка негативная: персональное имя не
    # содержит предлогов/союзов отдельными словами и тематической лексики.
    # «и» в списке — заодно отсекает многоавторские разделы («Пентакль»),
    # где наследование по решению В1 запрещено в принципе
    _STOP_WORDS = {
        "о", "об", "обо", "и", "в", "во", "на", "с", "со", "по", "из", "от",
        "для", "про", "над", "под", "при", "без", "до", "что", "как", "или",
        "но", "а", "the", "of", "and", "in", "on", "de", "von",
    }
    _THEMATIC_RE = re.compile(
        r"рассказ|повест|стих|сказк|истори|проза|поэзи|песн|песен|басн|очерк|"
        r"глав[аы]|раздел|часть|книга|том\b|цикл|перевод|зарубежн|русск\w*\s+народ|"
        r"народн|советск|поэм|новелл|пьес|драм|комеди|трагеди|баллад|сонет|"
        r"мемуар|воспомин|письм|дневник|стать|рецензи|библиограф|хроник|"
        r"предислов|послеслов|приложени|иллюстраци|примечани|комментари",
        re.I,
    )

    def _is_probable_person(text):
        # годы жизни в заголовках хрестоматий — биографическая аннотация,
        # не часть имени: «Николай Гумилев 1886—1921» (1.1.2027, синхронно
        # с расширением fantlab)
        text = re.sub(
            r"\s*\(?\s*\d{4}\s*[-–—]\s*\d{0,4}\s*\)?(\s*гг?\.)?\s*$", "", text
        ).strip()
        words = re.findall(r"[\w«»()'.-]+", text, re.U)
        if not 1 <= len(words) <= 5:
            return False
        if any(w.strip("«»()'.-").lower() in _STOP_WORDS for w in words):
            return False
        if _THEMATIC_RE.search(text):
            return False
        if re.search(r"\d", text):
            return False
        return True

    section_author = ""
    for item in items:
        if item["is_separator"] and item["author"]:
            # caps-заголовок FineReader-формата — чистая авторская секция,
            # если похожа на персональное имя
            section_author = (
                item["author"] if _is_probable_person(item["author"]) else ""
            )
            continue
        is_section_header = (
            bool(item["author"])
            and _is_caps(item["title"])
            and _is_probable_person(item["author"])
        )
        if is_section_header:
            section_author = item["author"]
        elif not item["author"] and section_author:
            item["author"] = section_author
            item["author_inherited"] = True

    from .work_langs import original_lang_from_text

    for item in items:
        original_lang = original_lang_from_text(item.get("original"))
        if original_lang and not item["is_separator"]:
            item["orig_lang"] = original_lang
    return apply_content_defaults(items)
