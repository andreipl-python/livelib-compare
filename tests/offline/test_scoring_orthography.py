# -*- coding: utf-8 -*-
"""Б4 (29.12.2026): орфографические варианты написания в скоринге.

Сонет Гумилёва «Как конквистадор в панцыре железном...» — на fantlab
«панцыре», на LiveLib «панцире». Без свёртки цы/ци начала расходились,
и точная карточка получала −3000 «другое произведение».
"""
import pytest

from livelib_compare.domain.scoring import score_content_option_detailed

pytestmark = pytest.mark.offline

CARD = "Николай Гумилёв. «Сонет («Как конквистадор в панцире железном...»)» , стихотворение"


def test_tsy_tsi_incipit_variants_match():
    result = score_content_option_detailed(
        CARD, "Сонет", "Гумилёв", strict_author=True,
        full_author="Николай Гумилёв",
        search_alt="Сонет («Как конквистадор в панцыре железном...»)",
    )
    incipit = [pts for c, pts, _n in result["breakdown"] if c == "incipit"]
    assert incipit == [300]
    assert result["score"] >= 1500


def test_fold_is_symmetric():
    # и в обратную сторону: на сайте «панцыре», в источнике «панцире»
    card = CARD.replace("панцире", "панцыре")
    result = score_content_option_detailed(
        card, "Сонет", "Гумилёв", strict_author=True,
        full_author="Николай Гумилёв",
        search_alt="Сонет («Как конквистадор в панцире железном...»)",
    )
    incipit = [pts for c, pts, _n in result["breakdown"] if c == "incipit"]
    assert incipit == [300]


def test_different_words_still_differ():
    # свёртка не склеивает разные начала
    result = score_content_option_detailed(
        CARD, "Сонет", "Гумилёв", strict_author=True,
        full_author="Николай Гумилёв",
        search_alt="Сонет («Совсем другая строка стихотворения...»)",
    )
    incipit = [pts for c, pts, _n in result["breakdown"] if c == "incipit"]
    assert incipit == [-3000]
