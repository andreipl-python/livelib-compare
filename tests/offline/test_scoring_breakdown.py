"""Offline tests explainable scoring и strict/lenient author modes (LLC-092)."""

import pytest

pytestmark = pytest.mark.offline


def test_breakdown_components_sum_to_score():
    from livelib_compare.domain.scoring import score_content_option_detailed

    result = score_content_option_detailed(
        'Николай Некрасов. «Кому на Руси жить хорошо» , поэма',
        "Кому на Руси жить хорошо",
        "Некрасов",
    )
    assert result["score"] == sum(pts for _c, pts, _n in result["breakdown"])
    components = [c for c, _p, _n in result["breakdown"]]
    assert "author" in components and "title" in components
    # каждая составляющая имеет человекочитаемое объяснение
    assert all(note for _c, _p, note in result["breakdown"])


def test_strict_mode_penalizes_author_mismatch():
    from livelib_compare.domain.scoring import score_content_option_detailed

    result = score_content_option_detailed(
        'Николай Некрасов. «Кому на Руси жить хорошо» , поэма',
        "Кому на Руси жить хорошо",
        "Житков",  # filter author не совпадает с Некрасовым
        strict_author=True,
    )
    author_parts = [pts for c, pts, _n in result["breakdown"] if c == "author"]
    assert author_parts == [-2000]


def test_lenient_mode_no_author_penalty():
    """LLC-092: item без явного автора — fallback-фильтр работает только как бонус.

    Regression live-валидации: «Кому на Руси» Некрасова отклонялась в книге
    Житкова, потому что fallback-фильтр (автор книги) штрафовал корректное
    совпадение чужого произведения на −2000.
    """
    from livelib_compare.domain.scoring import score_content_option_detailed

    strict = score_content_option_detailed(
        'Николай Некрасов. «Кому на Руси жить хорошо» , поэма',
        "Кому на Руси жить хорошо",
        "Житков",
        strict_author=True,
    )
    lenient = score_content_option_detailed(
        'Николай Некрасов. «Кому на Руси жить хорошо» , поэма',
        "Кому на Руси жить хорошо",
        "Житков",
        strict_author=False,
    )
    assert lenient["score"] == strict["score"] + 2000
    assert lenient["score"] > 0, "точное совпадение названия обязано выживать в lenient"
    author_parts = [pts for c, pts, _n in lenient["breakdown"] if c == "author"]
    assert author_parts == [0]


def test_lenient_mode_keeps_author_bonus():
    """Совпадение автора в lenient всё ещё даёт +1000 — дизамбигуация сохранена."""
    from livelib_compare.domain.scoring import score_content_option_detailed

    result = score_content_option_detailed(
        'Николай Некрасов. «Кому на Руси жить хорошо» , поэма',
        "Кому на Руси жить хорошо",
        "Некрасов",
        strict_author=False,
    )
    author_parts = [pts for c, pts, _n in result["breakdown"] if c == "author"]
    assert author_parts == [1000]


def test_numeric_wrapper_matches_detailed_score():
    from livelib_compare.domain.scoring import (
        score_content_option,
        score_content_option_detailed,
    )

    args = ('Михаил Булгаков. «Египетская мумия» , рассказ', "Муму", "Тургенев")
    assert score_content_option(*args) == score_content_option_detailed(*args)["score"]
