# -*- coding: utf-8 -*-
"""Б8 (29.12.2026): скоринг при нескольких авторах и без авторской части карточки.

«Михаил Емцев, Еремей Парнов. Не оставляющий следа» (edition23158): точная
карточка work/1002011589 рендерится в поисковой выдаче вообще без автора
(«Не оставляющий следа» , рассказ) — strict-штраф −2000 уничтожал её
(итог −1500, best_match пуст). Плюс совпадение любого из нескольких
авторов произведения должно быть зачётным, а не только последнего.
"""
import pytest

from livelib_compare.domain.scoring import score_content_option_detailed

pytestmark = pytest.mark.offline


def _author_pts(result):
    return [pts for c, pts, _n in result["breakdown"] if c == "author"]


def test_authorless_card_not_strictly_penalized():
    # карточка вообще без авторской части: отсутствие сведений — не
    # свидетельство против, штрафа нет (но и бонуса нет)
    result = score_content_option_detailed(
        "«Не оставляющий следа» , рассказ",
        "Не оставляющий следа",
        "Парнов",
        strict_author=True,
        full_author="Михаил Емцев, Еремей Парнов",
    )
    assert _author_pts(result) == [0]
    # точное название даёт положительный итог — карточка не уходит в отказ
    assert result["score"] > 0


def test_any_of_multiple_authors_matches():
    # на карточке показан только один из двух авторов — зачётное совпадение,
    # балльно ниже полного, но выше «автор не совпал»
    result = score_content_option_detailed(
        "Еремей Парнов. «Не оставляющий следа» , повесть",
        "Не оставляющий следа",
        "Парнов",
        strict_author=True,
        full_author="Михаил Емцев, Еремей Парнов",
    )
    pts = _author_pts(result)
    assert pts and 0 < pts[0] < 1000, pts
    assert result["score"] > 1000  # авторский зачёт + точное название


def test_all_authors_match_full_bonus():
    result = score_content_option_detailed(
        "Михаил Емцев, Еремей Парнов. «Не оставляющий следа» , повесть",
        "Не оставляющий следа",
        "Парнов",
        strict_author=True,
        full_author="Михаил Емцев, Еремей Парнов",
    )
    assert _author_pts(result) == [1000]


def test_no_author_matches_still_rejected():
    result = score_content_option_detailed(
        "Иван Житков. «Не оставляющий следа» , повесть",
        "Не оставляющий следа",
        "Парнов",
        strict_author=True,
        full_author="Михаил Емцев, Еремей Парнов",
    )
    assert _author_pts(result) == [-2000]


def test_single_author_behavior_unchanged():
    # регрессия: один автор — бонус как раньше полный
    result = score_content_option_detailed(
        "Николай Некрасов. «Кому на Руси жить хорошо» , поэма",
        "Кому на Руси жить хорошо",
        "Некрасов",
        strict_author=True,
    )
    assert _author_pts(result) == [1000]
