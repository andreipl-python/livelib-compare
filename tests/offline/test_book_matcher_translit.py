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
