# -*- coding: utf-8 -*-
"""Запросы поиска подтверждённой работы в окне добавления (29.12.2026).

Инцидент: источник «I («Музы, рыдать перестаньте...»)», а карточка LiveLib —
только первая строка. Заполнение искало в окне добавления по названию
источника, AND-матчинг карточку не вытаскивал, и подтверждённые
произведения уходили на сайт текстом.
"""

import sys
import os

import pytest

pytestmark = pytest.mark.offline

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.application.content_workflows import _wid_search_queries


def test_card_title_from_premod_goes_first():
    q = _wid_search_queries(
        "Николай Гумилёв", "I («Музы, рыдать перестаньте...»)",
        "Николай Гумилёв. ««Музы, рыдать перестаньте...»» , стихотворение")
    # первым — фамилия + название карточки, а не источника
    assert q[0].startswith("Гумилёв Музы")
    assert all("I («" not in x or x.index("I («") > 0 for x in q[:2])
    # название источника остаётся запасным
    assert any("I («" in x for x in q)


def test_truncated_last_word_dropped():
    # название с многоточием может обрывать последнее слово посередине —
    # AND-матчинг по нему не сработает
    q = _wid_search_queries(
        "Николай Гумилёв", "II",
        "Николай Гумилёв. «В моих садах цветы, в твоих — печаль...» , стихотворение")
    assert "печаль" not in q[0]
    assert q[0].startswith("Гумилёв В моих садах")


def test_full_card_title_kept_whole():
    q = _wid_search_queries(
        "Николай Гумилёв", "IV",
        "Николай Гумилёв. «Я не буду тебя проклинать» , стихотворение")
    assert q[0] == "Гумилёв Я не буду тебя проклинать"


def test_without_premod_text_fallback_to_source():
    q = _wid_search_queries("Николай Гумилёв", "Капитаны", "")
    assert q == ["Гумилёв Капитаны", "Капитаны"]


def test_no_author():
    q = _wid_search_queries("", "Капитаны", "")
    assert q == ["Капитаны"]
