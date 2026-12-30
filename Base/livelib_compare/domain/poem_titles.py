"""Названия стихотворений с первой строкой (28.12.2026).

Источник пишет «Юдифь («Какой мудрейшею из мудрых пифий...»)», а карточка
LiveLib бывает записана одним названием, одной первой строкой или полностью.
Здесь — только сравнение названий: запросы к сайту и решения архивариуса
живут снаружи.
"""

import re

from .scoring import _normalize_for_compare, first_name_conflict, fuzzy_surname_match

_FULL_RE = re.compile(r"^(.+?)\s*\(\s*[«\"“„]\s*(.+?)\s*[»\"”“]\s*\)[\s.,;]*$")
_ELLIPSIS_RE = re.compile(r"(\.\.|…)\s*[!?]?\s*$")

# виды карточек относительно «Название («Первая строка...»)»
FULL, NAME, LINE, NAMESAKE = "full", "name", "line", "namesake"
# неполные карточки, которые показываются архивариусу для отдельной работы
CARD_KINDS = {LINE: "только первая строка", NAME: "только название"}


def split_poem_title(title):
    """(название, первая строка) или None, если строка устроена иначе."""
    m = _FULL_RE.match((title or "").strip())
    if not m:
        return None
    name, line = m.group(1).strip(" ,;"), m.group(2)
    # «Глава («Дубровский»)» — не стихотворение: первая строка обрывается
    # многоточием либо состоит хотя бы из трёх слов
    if not name or not (_ELLIPSIS_RE.search(line) or len(line.split()) >= 3):
        return None
    return name, line


def full_poem_title(name, line):
    """Единый вид; слова и знаки внутри первой строки — как в источнике."""
    return f"{name} («{line}»)"


def _same_line(a, b):
    """Первая строка бывает обрезана на разной длине, но по целым словам."""
    short, long = sorted((a.split(), b.split()), key=len)
    return bool(short) and long[:len(short)] == short and (
        len(short) >= 2 or len(short) == len(long)
    )


def classify_card(card_title, name, line):
    """full | name | line | namesake; пусто — другое произведение."""
    card, name, line = (_normalize_for_compare(x) for x in (card_title, name, line))
    if not card or not line:
        return ""
    if name and card == name:
        return NAME
    m = _FULL_RE.match(card_title.strip())
    if m and _normalize_for_compare(m.group(1)) == name:
        return FULL if _same_line(_normalize_for_compare(m.group(2)), line) else NAMESAKE
    if name and card.startswith(name + " ") and _same_line(card[len(name) + 1:], line):
        return FULL
    if _same_line(card, line):
        return LINE
    return ""


def option_card_title(text):
    """Название из варианта поиска «Автор. «Название», переводчик , форма»."""
    start, end = (text or "").find("«"), (text or "").rfind("»")
    return text[start + 1:end].strip() if 0 <= start < end else ""


def same_author(option_text, surname, full_author):
    """Вариант того же автора; без известного автора судить нельзя."""
    author = (option_text or "").partition("«")[0].strip(" .").lower()
    if not surname or not fuzzy_surname_match(surname.lower(), author):
        return False
    return first_name_conflict(full_author, author) is not True


def poem_cards(options, name, line, surname, full_author):
    """Карточки этого стихотворения и его тёзок среди вариантов поиска."""
    cards = {}
    for option in options:
        title = option_card_title(option["text"])
        kind = classify_card(title, name, line)
        if kind and same_author(option["text"], surname, full_author):
            cards.setdefault(str(option["value"]), {
                "value": str(option["value"]), "title": title, "kind": kind,
            })
    return list(cards.values())


def first_line_query(line, words=4):
    """Начало первой строки: сайт ищет по всем словам сразу, а карточка
    может быть обрезана короче источника."""
    return " ".join(re.sub(r"[^\w\s-]", " ", line).split()[:words])


def rename_write_allowed(before_title, rename):
    """Можно ли переписать название карточки целью переименования.

    Решение о переименовании принималось по выдаче поиска — перед записью
    сверяем, что в карточке всё ещё стоит то название, от которого
    предлагали. Первым делом — нормализованное совпадение с «from»: оно
    обслуживает и кавычки-ёлочки, и альтернативное название, и дополнение
    неполной карточки. Стихотворная ветка — запасной путь на случай, когда
    название в карточке расходится с поисковой выдачей по оформлению:
    допускаем, только если текущее — неполная карточка того же стиха.

    Порядок важен (2.1.2027, замечание пользователя): фикс кавычек полной
    стихотворной карточки «Заклинание(\"Юный маг...\")» даёт цель, которая
    сама разбирается как стихотворное название, и стихотворная ветка,
    стоявшая первой, отказывала — полная карточка не NAME/LINE — с обманчивым
    «на сайте уже другое», хотя на сайте стояло ровно «from».

    rename — dict {from, to} или голая строка-цель (старый путь).
    """
    rename_to = rename["to"] if isinstance(rename, dict) else rename
    rename_from = rename.get("from", "") if isinstance(rename, dict) else ""
    if not rename_to or before_title == rename_to:
        return False
    if rename_from and (
        _normalize_for_compare(before_title) == _normalize_for_compare(rename_from)
    ):
        return True
    parts = split_poem_title(rename_to)
    if parts:
        return classify_card(before_title, *parts) in (NAME, LINE)
    return False
