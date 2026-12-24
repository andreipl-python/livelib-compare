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
    # 50 вместо 90 и не дотягивало до порога автовыбора среди ISBN-хитов
    text = _PUNCT_RE.sub(" ", (text or "").lower().replace("ё", "е").replace("і", "и").replace("ў", "у"))
    return _WS_RE.sub(" ", text).strip()


def _surnames(name):
    """Фамилии из «Имя Фамилия»/«Фамилия И.» — последнее полное слово."""
    words = [w for w in _norm(name).split() if len(w) > 1]
    return set(words[-1:]) if words else set()


def score_candidate(book_title, book_authors, cand):
    """Числовая оценка кандидата; <60 — недостаточно уверенно для автовыбора."""
    want_title = _norm(book_title)
    got_title = _norm(cand.get("title", ""))
    # «(сборник)» и прочие суффиксы LiveLib у точного названия не мешают
    score = 0
    if got_title == want_title:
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
    return score


def pick_book(book_title, book_authors, candidates, threshold=60):
    """Лучший кандидат при уверенном счёте, иначе (None, candidates)."""
    best, best_score = None, -1
    for cand in candidates:
        s = score_candidate(book_title, book_authors, cand)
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
