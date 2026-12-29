# -*- coding: utf-8 -*-
"""Выбор правильного издания из выдачи /find/ по данным fantlab.

Выдача смешанная: точные совпадения, продолжения циклов, сборники с тем же
словом в названии. Автовыбор допустим только при уверенном совпадении
названия И фамилии автора — иначе возвращаем кандидатов Архивариусу,
не подставляя ссылку молча.
"""
import re

_PUNCT_RE = re.compile(r"[^\w\s]", re.U)
_WS_RE = re.compile(r"\s+")


def _norm(text):
    # ё↔е не различаем (24.12.2026): fantlab пишет «Гумилев», LiveLib
    # «Гумилёв» — тот же автор; без свёртки точное название тома набирало
    # 50 вместо 90 и не дотягивало до порога автовыбора среди ISBN-хитов.
    # э↔е тоже сворачиваем (28.12.2026, edition72645): в заимствованных
    # фамилиях транслитерация варьируется — fantlab «Рей Бредбери» против
    # LiveLib «Рэй Брэдбери», иначе «Фантастика Рея Бредбери» не находилась
    # при полном совпадении названия — is_plausible не видел общей фамилии
    text = _PUNCT_RE.sub(" ", (text or "").lower()
                         .replace("ё", "е").replace("э", "е")
                         .replace("і", "и").replace("ў", "у"))
    return _WS_RE.sub(" ", text).strip()


def _surnames(name):
    """Фамилии из «Имя Фамилия»/«Фамилия И.» — последнее полное слово."""
    words = [w for w in _norm(name).split() if len(w) > 1]
    return set(words[-1:]) if words else set()


_ORDINALS = {
    "первый": 1, "второй": 2, "третий": 3, "четвертый": 4, "пятый": 5,
    "шестой": 6, "седьмой": 7, "восьмой": 8, "девятый": 9, "десятый": 10,
    "одиннадцатый": 11, "двенадцатый": 12,
}
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7,
          "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}
_VOLUME_RE = re.compile(r"\bтом\s+(\d+|[a-zа-я]+)\b")


def _volume(title):
    """Номер тома из названия: «Том 8», «Том восьмой», «Том VIII» → 8.

    «в 10 томах» номером тома не считается (слово «томах»).
    """
    m = _VOLUME_RE.search(_norm(title))
    if not m:
        return None
    v = m.group(1)
    if v.isdigit():
        return int(v)
    return _ORDINALS.get(v) or _ROMAN.get(v)


def _author_prefixed(got_title, want_title, author):
    """Название карточки начинается с имени автора: «Николай Гумилев. Стихи».

    LiveLib иногда выносит автора в само название произведения — такая
    карточка является точным совпадением, а не частичным (инцидент
    29.12.2026, edition199176: «Николай Гумилев. Стихи» набирал 55 вместо
    90+ и не выигрывал у «Стихов о любви»). Признак: название оканчивается
    искомым, а весь префикс составлен из слов имени автора.
    """
    if not want_title or not got_title.endswith(" " + want_title):
        return False
    prefix = got_title[: -len(want_title)].strip()
    if not prefix:
        return False
    author_words = set(_norm(author).split())
    return bool(author_words) and all(w in author_words for w in prefix.split())


_TAIL_PAREN_RE = re.compile(r"\s*\([^()]*\)\s*$")


def _strip_tail_paren(title):
    """Служебный суффикс LiveLib в скобках не часть названия: «(сборник)»,
    «(миниатюрное издание)». Нормализация стирает сами скобки, и суффикс
    становится неотличим от слов названия — точное совпадение ломалось
    (29.12.2026: «Николай Гумилев. Стихи (сборник)» проигрывал «Стихам
    о любви», хотя это и есть искомое издание). Снимаем до нормализации;
    сами издания различаются годом и издательством, а не пометой.
    """
    out = (title or "").strip()
    for _ in range(2):
        stripped = _TAIL_PAREN_RE.sub("", out).strip()
        if not stripped or stripped == out:
            break
        out = stripped
    return out or (title or "").strip()


def _publisher_overlap(want, got):
    """Издательства пересекаются словами: fantlab «Лениздат» против LiveLib
    «Лениздат» или «Аврора» против «Аврора». Служебные слова («издательство»,
    город) не считаются. Совпадение — дополнительное подтверждение издания
    при отсутствии ISBN (29.12.2026, edition199176).
    """
    stop = {"издательство", "изд", "и", "в", "м", "л", "с", "спб", "москва", "ленинград"}
    want_w = {w for w in _norm(want).split() if len(w) > 2 and w not in stop}
    got_w = {w for w in _norm(got).split() if len(w) > 2 and w not in stop}
    return bool(want_w and got_w and want_w & got_w)


def score_candidate(book_title, book_authors, cand, want_year="", want_publisher=""):
    """Числовая оценка кандидата; <60 — недостаточно уверенно для автовыбора."""
    want_title = _norm(book_title)
    got_title = _norm(_strip_tail_paren(cand.get("title", "")))
    # «(сборник)» и прочие суффиксы LiveLib у точного названия не мешают
    score = 0
    if got_title == want_title or _author_prefixed(got_title, want_title, cand.get("author", "")):
        score += 50
    elif got_title.startswith(want_title + " ") or want_title.startswith(got_title + " "):
        score += 25
    elif want_title in got_title:
        score += 15
    want_surnames = set()
    for a in book_authors or []:
        want_surnames |= _surnames(a)
    got_surnames = _surnames(cand.get("author", ""))
    if want_surnames and got_surnames and want_surnames & got_surnames:
        score += 40
    elif not want_surnames:
        score += 10  # fantlab без автора — редкость, лёгкий нейтральный балл
    # номер тома (24.12.2026, собрание Гумилёва): fantlab пишет «Том
    # восьмой», LiveLib — «Том 8. Письма»; совпадение номера — сильный
    # сигнал, расхождение — точно другой том (одна ISBN-выдача комплекта
    # несёт карточки всех томов)
    want_vol, got_vol = _volume(book_title), _volume(cand.get("title", ""))
    if want_vol is not None and got_vol is not None:
        score += 30 if want_vol == got_vol else -100
    # год издания (28.12.2026, edition72645): у fantlab он есть почти всегда,
    # у кандидата — если дочиталась страница книги. Совпадение подтверждает
    # издание, расхождение — почти наверняка ДРУГОЕ издание того же
    # произведения (одноимённые сборники разных лет неотличимы по
    # названию+автору — инцидент 23.12.2026). Без года у кандидата — ноль:
    # не добыт ≠ не совпал
    got_year = (cand.get("year") or "").strip()
    if want_year and got_year:
        score += 25 if got_year == str(want_year).strip() else -40
    # издательство (29.12.2026, edition199176): при отсутствии ISBN — второй
    # различитель изданий после года. Только бонус: написания различаются,
    # и штраф за расхождение наказал бы правильное издание из-за формы записи
    if want_publisher and _publisher_overlap(want_publisher, cand.get("publisher", "")):
        score += 15
    return score


def pick_book(book_title, book_authors, candidates, threshold=60, want_year=""):
    """Лучший кандидат при уверенном счёте, иначе (None, candidates)."""
    best, best_score = None, -1
    for cand in candidates:
        s = score_candidate(book_title, book_authors, cand, want_year)
        if s > best_score:
            best, best_score = cand, s
    if best is not None and best_score >= threshold:
        return best, best_score
    return None, best_score


def is_plausible(book_title, book_authors, cand):
    """Кандидат из поиска по названию вообще имеет отношение к книге?

    Инцидент 24.12.2026 (edition263274): голый запрос «Сочинения. Том пятый»
    LiveLib дополнял популярными книгами — Дюма, Достоевский попадали в
    «похожие издания». При известном авторе обязательна общая фамилия;
    без автора — хоть какое-то совпадение названия.
    """
    want_surnames = set()
    for a in book_authors or []:
        want_surnames |= _surnames(a)
    if want_surnames:
        return bool(want_surnames & _surnames(cand.get("author", "")))
    return score_candidate(book_title, book_authors, cand) >= 15
