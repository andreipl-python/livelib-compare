"""Baseline tests for current normalization and scoring behavior.

These are characterization tests: they describe the behavior that exists today,
including known quirks, so later domain extraction does not change it silently.
"""

import pytest

from text_processing import (
    normalize_content_list,
    score_content_option,
    score_content_option_detailed,
)

pytestmark = pytest.mark.offline


def _single_item(text):
    items = normalize_content_list(text)
    assert len(items) == 1
    return items[0]


@pytest.mark.parametrize(
    ("raw", "expected_title", "expected_search"),
    [
        ("В дороге", "В дороге", "В дороге"),
        ("В дороге, стр. 21-23", "В дороге", "В дороге"),
        ("В дороге, стр. 21 – 23", "В дороге", "В дороге"),
        ("В дороге .... 23", "В дороге", "В дороге"),
        ("<В дороге>", "В дороге", "В дороге"),
        ("В дороге ***", "В дороге", "В дороге"),
    ],
)
def test_normalization_removes_pages_dot_leaders_and_decorations(
    raw, expected_title, expected_search
):
    item = _single_item(raw)
    assert item["original"] == raw
    assert item["title"] == expected_title
    assert item["search_title"] == expected_search
    assert item["score_title"] == expected_search
    assert item["search_alt"] == ""
    assert item["author"] == ""
    assert item["translator"] == ""
    assert item["is_separator"] is False


def test_normalization_simple_item_has_full_current_schema():
    assert _single_item("В дороге") == {
        "original": "В дороге",
        "author": "",
        "title": "В дороге",
        "search_title": "В дороге",
        "score_title": "В дороге",
        "search_alt": "",
        "translator": "",
        "pages": "",
        "warnings": [],
        "is_separator": False,
        # поля создания новых произведений (21.12.2026): у каждой строки с
        # рождения — переключение типа в UI не требует дообогащения данных
        "is_new_work": False,
        "work_form": "",
        "work_lang": "ru",
        # auto-флаг машинного языка (22.12.2026): «В дороге» без маркеров —
        # значение fallback, голос названия книги может перебить
        "work_lang_auto": True,
    }


@pytest.mark.parametrize(
    ("raw", "expected_author"),
    [
        ("Николай Некрасов. В дороге", "Николай Некрасов"),
        ("Н. А. Некрасов. В дороге", "Н. А. Некрасов"),
    ],
)
def test_normalization_extracts_full_and_initials_authors(raw, expected_author):
    item = _single_item(raw)
    assert item["author"] == expected_author
    assert item["title"] == "В дороге"
    assert item["search_title"] == "В дороге"


def test_normalization_strips_roman_prefix_only_from_search_fields():
    item = _single_item("IV. В дороге")
    assert item["title"] == "IV. В дороге"
    assert item["search_title"] == "В дороге"
    assert item["score_title"] == "В дороге"


def test_normalization_strips_arabic_numbering():
    # поведение изменено осознанно 24.12.2026: порядковый номер — артефакт
    # нумерации содержания, а не часть названия произведения. С ним поиск
    # искал «1. Гибели обреченных» и не находил ничего (инцидент
    # edition263279 — сквозная нумерация академического собрания)
    item = _single_item("1. В дороге")
    assert item["title"] == "В дороге"
    assert item["search_title"] == "В дороге"
    assert item["score_title"] == "В дороге"


def test_normalization_strips_academic_index_after_author():
    """«Н.С. Гумилев. 1. Гибели обреченных» — номер после автора не часть названия."""
    item = _single_item("Н.С. Гумилев. 1. Гибели обреченных (рассказ), стр. 6-17")
    assert item["author"] == "Н.С. Гумилев"
    assert item["search_title"] == "Гибели обреченных"
    assert item["pages"] == "6-17"


def test_normalization_strips_tome_prefix_and_indexed_author():
    """«Том III. Николай Гумилев. 113-а. ...» — префикс тома + номер с суффиксом."""
    item = _single_item(
        "Том III. Николай Гумилев. 113-а. «Ни наслаждаясь, ни скучая...» "
        "(стихотворение), стр. 539"
    )
    assert item["author"] == "Николай Гумилев"
    assert item["search_title"] == "Ни наслаждаясь, ни скучая..."
    assert item["pages"] == "539"


def test_normalization_broken_page_range_yields_no_pages_no_dash():
    """Оборванный диапазон «стр. 52-»: страниц нет, дефис не остаётся в названии."""
    item = _single_item("Н.С. Гумилев. 9. Принцесса Зара (рассказ), стр. 52-")
    assert item["author"] == "Н.С. Гумилев"
    assert item["search_title"] == "Принцесса Зара"
    assert item["pages"] == ""


def test_normalization_extracts_translator_and_removes_translation_segment():
    item = _single_item("Сонет. Перевод Л. Шапиро")
    assert item["translator"] == "Л. Шапиро"
    assert item["title"] == "Сонет"
    assert item["search_title"] == "Сонет"


@pytest.mark.parametrize(
    ("raw", "expected_search"),
    [
        ("В дороге (стихотворение)", "В дороге"),
        ("В дороге (стихотворения)", "В дороге"),
        ("В дороге (рассказ)", "В дороге"),
        ("В дороге (повесть)", "В дороге"),
    ],
)
def test_normalization_removes_genre_labels(raw, expected_search):
    # инцидент 23.12.2026: жанровая помета вырезается и из title тоже —
    # иначе она уезжает в каталог при создании произведения
    # («Маміна казка (рассказ)»); форма извлекается в work_form
    item = _single_item(raw)
    assert item["title"] == expected_search
    assert item["search_title"] == expected_search
    assert item["score_title"] == expected_search


def test_normalization_nonfiction_genre_does_not_inject_author_into_query():
    """Nonfiction-жанры НЕ подставляют автора в поисковый запрос: полное имя
    обнуляет AND-выдачу LiveLib при любом расхождении метаданных. Точность
    обеспечивает каскад поиска «фамилия+название → название» (20.12.2026)."""
    item = _single_item("Николай Некрасов. Обзор (статья)")
    assert item["author"] == "Николай Некрасов"
    # жанровая помета вырезается из title (инцидент 23.12.2026),
    # форма извлекается в work_form
    assert item["title"] == "Обзор"
    assert item["work_form"] == "18"
    assert item["search_title"] == "Обзор"
    assert item["score_title"] == "Обзор"


def test_normalization_quoted_title_is_unquoted_for_search():
    """Кавычки вокруг названия обнажаются для поиска: в каталоге они есть,
    но в запросе — визуальный шум; скоринг работает и без них."""
    raw = "«Когда из мрака заблужденья...»"
    item = _single_item(raw)
    assert item["title"] == raw
    assert item["search_title"] == "Когда из мрака заблужденья..."
    assert item["score_title"] == "Когда из мрака заблужденья..."
    assert item["search_alt"] == ""


def test_normalization_quoted_title_with_remainder_uses_quote_and_search_alt():
    item = _single_item("«Название» дополнительная часть")
    assert item["title"] == "«Название» дополнительная часть"
    assert item["search_title"] == "Название"
    assert item["score_title"] == "Название"
    assert item["search_alt"] == "«Название» дополнительная часть"


def test_normalization_incipit_parenthesis_uses_main_part_and_search_alt():
    raw = "Песня («Отпусти меня, родная...»)"
    item = _single_item(raw)
    assert item["title"] == raw
    assert item["search_title"] == "Песня"
    assert item["score_title"] == "Песня"
    assert item["search_alt"] == raw


def test_normalization_regular_parenthetical_subtitle_builds_search_alt():
    item = _single_item("Название (Подзаголовок)")
    assert item["search_title"] == "Название"
    assert item["score_title"] == "Название"
    assert item["search_alt"] == "Название Подзаголовок"


def test_normalization_spaced_year_line_is_skipped_and_prefix_is_removed():
    assert normalize_content_list("1 8 7 6") == []
    item = _single_item("1 8 7 6 В дороге")
    assert item["title"] == "В дороге"
    assert item["search_title"] == "В дороге"


def test_normalization_multiline_input_skips_blank_lines_and_preserves_order():
    items = normalize_content_list("\nВ дороге\n\nПредисловие\n")
    assert [item["search_title"] for item in items] == ["В дороге", "Предисловие"]


@pytest.mark.parametrize("raw", ["----ИЗБРАННАЯ ЛИРИКА----", "Примечания", "----"])
def test_normalization_currently_does_not_detect_separators(raw):
    item = _single_item(raw)
    assert item["is_separator"] is False
    assert item["search_title"] == raw


def test_scoring_exact_author_and_title_baseline():
    assert (
        score_content_option(
            "Николай Некрасов. «В дороге»", "В дороге", "Некрасов"
        )
        == 1500
    )


def test_scoring_exact_title_without_author_baseline():
    assert (
        score_content_option("Николай Некрасов. «В дороге»", "В дороге", "") == 500
    )


def test_scoring_wrong_author_is_strong_negative_baseline():
    assert (
        score_content_option(
            "Александр Пушкин. «В дороге»", "В дороге", "Некрасов"
        )
        == -1500
    )


def test_scoring_author_name_inside_title_does_not_count_as_author_match():
    assert (
        score_content_option(
            "Разные авторы. «Некрасов. Мы с тобой бестолковые люди»",
            "Мы с тобой бестолковые люди",
            "Некрасов",
        )
        == -1954
    )


def test_scoring_right_author_without_title_match_is_positive_but_below_author_threshold():
    assert (
        score_content_option(
            "Николай Некрасов. «Другое название»", "В дороге", "Некрасов"
        )
        == 465
    )


def test_scoring_unrelated_option_without_author_is_negative():
    assert score_content_option("Автор. «Совсем другое»", "В дороге", "") == -522


def test_scoring_translator_match_bonus_baseline():
    assert (
        score_content_option(
            "Джон Донн. «The Good-Morrow», перевод Л. Шапиро",
            "The Good-Morrow",
            "Донн",
            "Шапиро",
        )
        == 2300
    )


def test_scoring_translator_mismatch_is_penalty_not_strict_reject():
    assert (
        score_content_option(
            "Джон Донн. «The Good-Morrow», перевод И. Бунин",
            "The Good-Morrow",
            "Донн",
            "Шапиро",
        )
        == 1000
    )


def test_scoring_yo_and_e_are_equivalent():
    assert (
        score_content_option(
            "Николай Некрасов. «Песня Ерёмушке»",
            "Песня Еремушке",
            "Некрасов",
        )
        == 1500
    )


def test_scoring_hyphenated_surname_requires_all_parts():
    assert (
        score_content_option(
            "Анна Мария-Штерн. «Название»", "Название", "Мария-Штерн"
        )
        == 1500
    )
    assert (
        score_content_option("Анна Штерн. «Название»", "Название", "Мария-Штерн")
        == -1500
    )


def test_scoring_exact_match_outranks_short_substring_match():
    exact = score_content_option("Автор. «Сон»", "Сон", "")
    short_substring = score_content_option("Автор. «Сонет»", "Сон", "")
    assert exact == 500
    assert short_substring == -464
    assert exact > short_substring


def test_scoring_partial_containment_gets_no_normalized_fallback_bonus():
    # частичное вхождение короткого названия в более длинное чужое — слабое
    # свидетельство: +50 за подстроку не суммируется с +300 нормализованного
    # fallback'а, а итог уходит в минус за несовпадение названия
    # (инцидент «Счастье» в «Поймай меня, Счастье!» от 22.12.2026)
    assert score_content_option("Автор. «Сонет»", "Сон", "") == -464
    assert score_content_option("Автор. «Длинное стихотворение»", "Длинное", "") == -480


def test_scoring_exact_title_with_non_punctuation_suffix_gets_reduced_exact_bonus():
    assert (
        score_content_option("Автор. «В дороге» расширенная версия", "В дороге", "")
        == 164
    )


def test_scoring_normalized_punctuation_fallback_baseline():
    assert score_content_option("Автор. В дороге!", "В дороге", "") == 334


def test_scoring_noncontiguous_significant_words_fallback_baseline():
    assert score_content_option("Автор. «Война, а также мир»", "Война мир", "") == 123


def test_scoring_length_penalty_is_capped_at_150():
    # не-точное совпадение названия (подстрока): штраф за длину применяется,
    # но ограничен сверху 150 даже для строки длиной более 150 символов
    long_option = "Автор " + "x" * 160 + ". «В дороге домой»"
    assert len(long_option) > 150
    detail = score_content_option_detailed(long_option, "В дороге", "Автор")
    length_entries = [pts for comp, pts, _n in detail["breakdown"] if comp == "length"]
    assert length_entries == [-150]
    assert detail["score"] == 400


def test_scoring_exact_title_exempt_from_length_penalty():
    # точное совпадение названия не штрафуется за длину строки опции:
    # автор и жанр в строке выдачи системно удлиняют её, и штраф занижал
    # score заведомо правильных произведений
    long_option = "Автор " + "x" * 160 + ". «В дороге»"
    assert len(long_option) > 150
    detail = score_content_option_detailed(long_option, "В дороге", "Автор")
    assert not any(comp == "length" for comp, _p, _n in detail["breakdown"])
    assert detail["score"] == 1500

def test_normalization_author_caps_title_without_dot():
    # формат «Борис Горбатов ОБЫКНОВЕННАЯ АРКТИКА» — автор без точки
    # перед названием капсом должен извлекаться, а не уходить в поиск целиком
    item = _single_item("Борис Горбатов ОБЫКНОВЕННАЯ АРКТИКА")
    assert item["author"] == "Борис Горбатов"
    assert "Горбатов" not in item["search_title"]
    assert "ОБЫКНОВЕННАЯ АРКТИКА" in item["search_title"].upper() or "бькновенная" in item["search_title"]


def test_normalization_section_author_inheritance():
    # главы под заголовком «Автор. НАЗВАНИЕ» наследуют автора раздела
    # до следующего заголовка с автором
    text = """Олег Куваев. ТРОЙНОЙ ПОЛЯРНЫЙ СЮЖЕТ
I. Упрямый капитан Росс......................... 5
II. «Держать всё время к востоку».............. 36
Юрий Казаков. СЕВЕРНЫЙ ДНЕВНИК.....................105
Борис Горбатов ОБЫКНОВЕННАЯ АРКТИКА
Большая вода.................................183
Дружба...................................... 228
Поединок.................................... 371"""
    items = normalize_content_list(text)
    by_title = {it["search_title"]: it for it in items}
    assert by_title["Упрямый капитан Росс"]["author"] == "Олег Куваев"
    assert by_title["Держать всё время к востоку"]["author"] == "Олег Куваев"
    assert by_title["Большая вода"]["author"] == "Борис Горбатов"
    assert by_title["Дружба"]["author"] == "Борис Горбатов"
    assert by_title["Поединок"]["author"] == "Борис Горбатов"


def test_normalization_inheritance_switches_at_next_section():
    # автор не должен «протекать» через заголовок следующего раздела
    text = """Олег Куваев. ТРОЙНОЙ ПОЛЯРНЫЙ СЮЖЕТ
Упрямый капитан Росс.......... 5
Юрий Казаков. СЕВЕРНЫЙ ДНЕВНИК.....105
Северная часть.............. 110"""
    items = normalize_content_list(text)
    by_title = {it["search_title"]: it for it in items}
    assert by_title["Упрямый капитан Росс"]["author"] == "Олег Куваев"
    assert by_title["Северная часть"]["author"] == "Юрий Казаков"


def test_normalization_no_inheritance_without_section_header():
    # без заголовка раздела строки остаются безавторными — ложный автор
    # хуже отсутствия автора (strict-режим отсекает правильные совпадения)
    text = """Большая вода.......... 183
Дружба.......... 228"""
    items = normalize_content_list(text)
    assert all(not it["author"] for it in items)


def test_facade_reexports_domain_implementations():
    """text_processing — thin facade: те же function objects, что в domain."""
    import text_processing
    from livelib_compare.domain import normalization, scoring

    assert text_processing.normalize_content_list is normalization.normalize_content_list
    assert text_processing.score_content_option is scoring.score_content_option
    assert text_processing.surname_to_nominative is scoring.surname_to_nominative
    assert text_processing.fuzzy_surname_match is scoring.fuzzy_surname_match


def test_domain_modules_do_not_depend_on_flask_or_playwright():
    import ast
    from pathlib import Path

    domain_dir = (
        Path(__file__).resolve().parents[2] / "Base" / "livelib_compare" / "domain"
    )
    forbidden = {"flask", "playwright", "browser", "content_editor", "tasks"}
    for name in ("scoring.py", "normalization.py"):
        tree = ast.parse((domain_dir / name).read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        # pymorphy3 импортируется лениво внутри функции — это допустимо и
        # проверяется отдельно; здесь фиксируем только запрещённые зависимости.
        assert not (imported & forbidden), (name, imported & forbidden)


def test_explicit_init_morphology_controls_pymorphy_warmup():
    from livelib_compare.domain import scoring

    scoring._morph = None
    assert scoring._morph is None
    morph = scoring.init_morphology()
    assert scoring._morph is morph
    # повторный вызов возвращает тот же instance без повторной инициализации
    assert scoring.init_morphology() is morph

