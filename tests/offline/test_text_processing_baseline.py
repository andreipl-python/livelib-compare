"""Baseline tests for current normalization and scoring behavior.

These are characterization tests: they describe the behavior that exists today,
including known quirks, so later domain extraction does not change it silently.
"""

import pytest

from text_processing import normalize_content_list, score_content_option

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
        "is_separator": False,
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


def test_normalization_currently_preserves_arabic_numbering():
    item = _single_item("1. В дороге")
    assert item["title"] == "1. В дороге"
    assert item["search_title"] == "1. В дороге"
    assert item["score_title"] == "1. В дороге"


def test_normalization_extracts_translator_and_removes_translation_segment():
    item = _single_item("Сонет. Перевод Л. Шапиро")
    assert item["translator"] == "Шапиро"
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
    item = _single_item(raw)
    assert item["title"] == raw
    assert item["search_title"] == expected_search
    assert item["score_title"] == expected_search


def test_normalization_nonfiction_genre_adds_author_to_search_title_only():
    item = _single_item("Николай Некрасов. Обзор (статья)")
    assert item["author"] == "Николай Некрасов"
    assert item["title"] == "Обзор (статья)"
    assert item["search_title"] == "Николай Некрасов. Обзор"
    assert item["score_title"] == "Обзор"


def test_normalization_quoted_title_without_remainder_is_preserved():
    raw = "«Когда из мрака заблужденья...»"
    item = _single_item(raw)
    assert item["title"] == raw
    assert item["search_title"] == raw
    assert item["score_title"] == raw
    assert item["search_alt"] == ""


def test_normalization_quoted_title_with_remainder_uses_quote_and_search_alt():
    item = _single_item("«Название» дополнительная часть")
    assert item["title"] == "«Название» дополнительная часть"
    assert item["search_title"] == "«Название»"
    assert item["score_title"] == "«Название»"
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
        == 1472
    )


def test_scoring_exact_title_without_author_baseline():
    assert (
        score_content_option("Николай Некрасов. «В дороге»", "В дороге", "") == 472
    )


def test_scoring_wrong_author_is_strong_negative_baseline():
    assert (
        score_content_option(
            "Александр Пушкин. «В дороге»", "В дороге", "Некрасов"
        )
        == -1528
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
        == 2253
    )


def test_scoring_translator_mismatch_is_penalty_not_strict_reject():
    assert (
        score_content_option(
            "Джон Донн. «The Good-Morrow», перевод И. Бунин",
            "The Good-Morrow",
            "Донн",
            "Шапиро",
        )
        == 954
    )


def test_scoring_yo_and_e_are_equivalent():
    assert (
        score_content_option(
            "Николай Некрасов. «Песня Ерёмушке»",
            "Песня Еремушке",
            "Некрасов",
        )
        == 1466
    )


def test_scoring_hyphenated_surname_requires_all_parts():
    assert (
        score_content_option(
            "Анна Мария-Штерн. «Название»", "Название", "Мария-Штерн"
        )
        == 1472
    )
    assert (
        score_content_option("Анна Штерн. «Название»", "Название", "Мария-Штерн")
        == -1522
    )


def test_scoring_exact_match_outranks_short_substring_match():
    exact = score_content_option("Автор. «Сон»", "Сон", "")
    short_substring = score_content_option("Автор. «Сонет»", "Сон", "")
    assert exact == 488
    assert short_substring == 336
    assert exact > short_substring


def test_scoring_current_short_substring_also_gets_normalized_fallback_bonus():
    assert score_content_option("Автор. «Сонет»", "Сон", "") == 336
    assert score_content_option("Автор. «Длинное стихотворение»", "Длинное", "") == 320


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
    long_option = "Автор " + "x" * 160 + ". «В дороге»"
    assert len(long_option) > 150
    assert score_content_option(long_option, "В дороге", "Автор") == 1350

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

