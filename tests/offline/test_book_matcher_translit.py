# -*- coding: utf-8 -*-
"""Транслитерационная вариативность э/е в фамилиях иностранных авторов.

Инцидент 28.12.2026 (edition72645): fantlab пишет «Рей Бредбери», LiveLib —
«Рэй Брэдбери». Поиск находил «Фантастику Рея Бредбери» точно, но
is_plausible требовал общую фамилию, «бредбери» ≠ «брэдбери» — и все
кандидаты отбрасывались, книга «не находилась» при полном совпадении
названия. В заимствованных фамилиях э/е варьируется транслитерацией —
это не разные люди, сворачиваем как е/ё.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.domain.book_matcher import is_plausible, pick_book, score_candidate

pytestmark = pytest.mark.offline

CAND = {
    "url": "https://www.livelib.ru/book/1001152725-fantastika-reya-bredberi",
    "author": "Рэй Брэдбери",
    "title": "Фантастика Рея Бредбери",
}


def test_bradbury_transliteration_plausible():
    assert is_plausible("Фантастика Рея Бредбери", ["Рей Бредбери"], CAND)


def test_bradbury_transliteration_picked():
    best, score = pick_book("Фантастика Рея Бредбери", ["Рей Бредбери"], [CAND])
    assert best is CAND
    assert score >= 60


def test_different_surname_still_rejected():
    # свёртка э/е не должна склеивать действительно разные фамилии
    other = dict(CAND, author="Станислав Лем")
    assert not is_plausible("Фантастика Рея Бредбери", ["Рей Бредбери"], other)


# --- год издания в скоринге (28.12.2026) ---

def test_year_match_boosts():
    with_year = dict(CAND, year="1997")
    without = dict(CAND)
    s_with = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], with_year, "1997")
    s_without = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], without, "1997")
    assert s_with - s_without == 25


def test_year_mismatch_penalizes():
    wrong_year = dict(CAND, year="2006")
    s = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], wrong_year, "1997")
    base = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], dict(CAND), "1997")
    assert base - s == 40


def test_unknown_candidate_year_neutral():
    # год не добыт — ни бонуса, ни штрафа: «не удалось прочитать» ≠ «не совпал»
    s = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], dict(CAND), "1997")
    base = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], dict(CAND))
    assert s == base


def test_year_orders_exact_over_collection():
    # инцидент edition72645: комплект того же автора с чужим годом тонет
    # под точным одноимённым изданием нужного года
    exact = dict(CAND, year="1997", url="u-exact")
    collection = {
        "url": "u-collection",
        "author": "Рей Брэдбери",
        "title": "Американская фантастика. Комплект из 14 томов. Том 1",
        "year": "1992",
    }
    s_exact = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], exact, "1997")
    s_coll = score_candidate("Фантастика Рея Бредбери", ["Рей Бредбери"], collection, "1997")
    assert s_exact > s_coll
