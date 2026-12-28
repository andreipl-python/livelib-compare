"""Offline tests explainable scoring и strict/lenient author modes (LLC-092)."""

import pytest

from livelib_compare.domain.scoring import score_content_option_detailed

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

def test_surname_collision_first_name_conflict_strict():
    """Инцидент 22.12.2026: «Счастье» Алексея Дударева совпало с «Поймай меня,
    Счастье!» Дмитрия Дударева — фамилия совпала, +1000, Высокая уверенность
    у ЧУЖОГО автора. Когда известно полное имя автора книги, конфликт имён
    при совпавшей фамилии — это другой человек, а не совпадение."""
    txt = "Дмитрий Александрович Дударев. «Поймай меня, Счастье!» , повесть"
    r = score_content_option_detailed(txt, "Счастье", "Дударев", strict_author=True, full_author="Алексей Дударев")
    assert r["score"] < 0, f"конфликт имён обязан отклонить: {r['score']} {r['breakdown']}"
    author_notes = [n for c, _p, n in r["breakdown"] if c == "author"]
    assert any("имя" in n or "конфликт" in n for n in author_notes), author_notes


def test_surname_collision_no_bonus_lenient():
    txt = "Дмитрий Александрович Дударев. «Поймай меня, Счастье!» , повесть"
    r = score_content_option_detailed(txt, "Счастье", "Дударев", strict_author=False, full_author="Алексей Дударев")
    author_pts = sum(p for c, p, _n in r["breakdown"] if c == "author")
    assert author_pts <= 0, f"бонуса за чужого автора быть не должно: {r['breakdown']}"


def test_same_first_name_still_matches():
    txt = "Алексей Дударев. «Счастье» , рассказ"
    r = score_content_option_detailed(txt, "Счастье", "Дударев", strict_author=True, full_author="Алексей Дударев")
    author_pts = sum(p for c, p, _n in r["breakdown"] if c == "author")
    assert author_pts == 1000


def test_initial_in_candidate_not_a_conflict():
    """«А. Дударев» не доказывает и не опровергает — бонус сохраняется."""
    txt = "А. Дударев. «Счастье»"
    r = score_content_option_detailed(txt, "Счастье", "Дударев", strict_author=True, full_author="Алексей Дударев")
    author_pts = sum(p for c, p, _n in r["breakdown"] if c == "author")
    assert author_pts == 1000


def test_belarusian_spelling_not_a_conflict():
    """Іван/Иван — одно имя в двух орфографиях, не конфликт."""
    txt = "Іван Навуменка. «Снежань»"
    r = score_content_option_detailed(txt, "Снежань", "Навуменка", strict_author=True, full_author="Иван Навуменка")
    author_pts = sum(p for c, p, _n in r["breakdown"] if c == "author")
    assert author_pts == 1000


def test_short_title_no_double_dip():
    """Короткое название-подстрока: +50 за подстроку и +300 за нормализованное
    совпадение за одно и то же слабое свидетельство — double-dip (22.12.2026)."""
    txt = "Дмитрий Дударев. «Поймай меня, Счастье!» , повесть"
    r = score_content_option_detailed(txt, "Счастье", "")
    title_pts = sum(p for c, p, _n in r["breakdown"] if c == "title")
    assert title_pts <= 100, f"короткая подстрока не может давать {title_pts}"


def test_exact_short_title_still_strong():
    txt = "Алексей Дударев. «Счастье» , рассказ"
    r = score_content_option_detailed(txt, "Счастье", "")
    title_pts = sum(p for c, p, _n in r["breakdown"] if c == "title")
    assert title_pts >= 500



def test_latin_homoglyph_in_surname_not_rejected():
    """Инцидент 23.12.2026: fantlab хранит «Баравiкова» с латинской i (U+0069),
    LiveLib — с кириллической і. Strict-фильтр отклонял единственный
    правильный вариант, премодерация предлагала создать дубль."""
    txt = "Раіса Баравікова. «Казімір — сын Ягайлы + Насця з 8 «Б» = каханне» , повесть"
    r = score_content_option_detailed(
        txt, "Казімір — сын Ягайлы + Насця з 8 «Б» = каханне",
        "Баравiкова", strict_author=True, full_author="Раiса Баравiкова",
    )
    assert r["score"] >= 1000, r["breakdown"]


def test_pure_latin_words_not_folded():
    """Лацінка и английские названия — легитимная латиница, не опечатка."""
    from livelib_compare.domain.normalization import fold_homoglyph_words
    assert fold_homoglyph_words("Kazimir") == "Kazimir"
    assert fold_homoglyph_words("Harry Potter") == "Harry Potter"
    # а смешанное слово — всегда опечатка раскладки
    assert fold_homoglyph_words("Баравiкова") == "Баравікова"


def test_fantlab_convert_folds_homoglyphs():
    """convert_items чистит автора с латинской i до записи в item — опечатка
    не должна уезжать ни в поиск, ни в создание произведения (новый автор-дубль)."""
    from livelib_compare.domain.fantlab_import import convert_items
    items = convert_items([{
        "kind": "work", "author": "Раiса Баравiкова",
        "title": "Казімір — сын Ягайлы", "work_type": "повесть", "line": "x",
    }])
    assert items[0]["author"] == "Раіса Баравікова"


def test_initials_not_treated_as_first_name():
    """Регрессия 24.12.2026: «Н.С. Гумилев» против «Николай Гумилёв».

    _first_real_name после strip точек давал «Н.С» (3 символа) — инициал
    считался полным именем и «конфликтовал» с «Николай»: весь правильный
    академический сборник уходил в −2000, премодерация предлагала создавать
    все произведения новыми при том, что совпадения лежали в отвергнутых.
    """
    from livelib_compare.domain.scoring import first_name_conflict, score_content_option_detailed

    # инициал информативен первой буквой (24.12.2026, вторая итерация):
    # совпавшая буква — явное отсутствие конфликта (False), а не «нет данных»
    assert first_name_conflict("Н.С. Гумилев", "николай гумилев. ") is False
    assert first_name_conflict("Н. Гумилев", "николай гумилев. ") is False
    # разная первая буква — конфликт даже без полного имени:
    # «Н.С. Гумилев» и «Лев Гумилёв» — разные люди
    assert first_name_conflict("Н.С. Гумилев", "лев гумилев. ") is True
    # полное имя по-прежнему сравнивается: разные люди — конфликт
    assert first_name_conflict("Алексей Дударев", "дмитрий дударев. ") is True
    # совпадающее имя — не конфликт
    assert first_name_conflict("Николай Гумилев", "николай гумилев. ") is False

    result = score_content_option_detailed(
        "Николай Гумилёв. «Гибели обреченных», рассказ",
        "Гибели обреченных",
        "Гумилев",
        full_author="Н.С. Гумилев",
    )
    author_parts = [pts for c, pts, _n in result["breakdown"] if c == "author"]
    assert author_parts == [1000], "инициалы не должны давать конфликт имён"
    assert result["score"] >= 1000

def test_same_person_spelling_transliteration_e_e():
    # э/е в имени — один человек: fantlab «Рей», LiveLib «Рэй» (28.12.2026).
    # До свёртки first_name_conflict считал их разными и точное произведение
    # уходило в −2000 «нет совпадения по автору»
    from livelib_compare.domain.scoring import score_content_option_detailed

    r = score_content_option_detailed(
        'Рэй Брэдбери. «Будет ласковый дождь», Л. Жданов , рассказ',
        "Будет ласковый дождь", "Бредбери", "Лев Жданов",
        full_author="Рей Бредбери", search_alt="",
    )
    assert r["score"] >= 1000, r["breakdown"]
    parts = {n: v for n, v, _ in r["breakdown"] if v}
    assert parts.get("author") == 1000


def test_same_person_spelling_different_first_name_still_conflict():
    # свёртка э/е не склеивает разных людей: Дмитрий Брэдбери — не Рэй
    from livelib_compare.domain.scoring import score_content_option_detailed

    r = score_content_option_detailed(
        'Рэй Брэдбери. «Будет ласковый дождь», Л. Жданов , рассказ',
        "Будет ласковый дождь", "Брэдбери", "",
        full_author="Дмитрий Брэдбери", search_alt="",
    )
    assert r["score"] < 0


def test_same_person_spelling_pairs():
    from livelib_compare.domain.scoring import same_person_spelling

    assert same_person_spelling("Л. Жданов", "Лев Жданов") is True
    assert same_person_spelling("Лев Жданов", "Л. Жданов") is True
    assert same_person_spelling("Л. Жданов", "Лев Жданова") is True
    assert same_person_spelling("Н. Галь", "Лев Жданов") is False
    assert same_person_spelling("Нора Галь", "Лев Жданов") is False
    assert same_person_spelling("Л. Жданов", "Натан Жданов") is False
    assert same_person_spelling("", "Лев Жданов") is False

