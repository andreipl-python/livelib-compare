"""Unit tests domain matching engine (LLC-036)."""

import pytest

from livelib_compare.domain.content import (
    ContentItem,
    ExistingContentRow,
    MatchKind,
)
from livelib_compare.domain.matching import (
    find_candidates,
    is_prefix_match,
    is_substr_match,
    normalize_title_for_match,
    word_overlap_match,
)

pytestmark = pytest.mark.offline


def row(cid, title, is_section=False, work_id="", position=0):
    return ExistingContentRow.from_dict(
        {
            "content_id": cid,
            "title": title,
            "is_section": is_section,
            "work_id": work_id,
            "position": position,
        }
    )


def item(title, is_separator=False, work_id=""):
    return ContentItem(search_title=title, is_separator=is_separator, work_id=work_id)


# ── atomic matcher parity с legacy helpers ──


@pytest.mark.parametrize(
    "a,b",
    [
        ("шквал", "шквал"),
        ("шквал", "шквал и другие рассказы"),
        ("песня", "песня о царе иване васильевиче"),
        ("тройка", "двойка"),
        ("", "шквал"),
        ("ab", "abc"),
        ("кому на руси жить хорошо", "кому на руси жить"),
    ],
)
def test_substr_match_parity_with_legacy(a, b):
    from content_editor import _is_substr_match

    assert is_substr_match(a, b) == _is_substr_match(a, b)


@pytest.mark.parametrize(
    "a,b",
    [
        ("шквал", "шквал и другие"),
        ("размышления у парадного", "размышления у парадного подъезда"),
        ("песня", "песня разные"),
        ("abcd", "abcdefgh"),
        ("", "abcdefgh"),
    ],
)
def test_prefix_match_parity_with_legacy(a, b):
    from content_editor import _is_prefix_match

    assert is_prefix_match(a, b) == _is_prefix_match(a, b)


@pytest.mark.parametrize(
    "a,b",
    [
        ("шквал море ветер", "шквал море"),
        ("одинокое", "одинокое слово"),
        ("тройка", "тройка лошадей"),
        ("механик салерно", "совсем другие слова"),
        ("ab cd ef", "ab cd ef gh"),
    ],
)
def test_word_overlap_parity_with_legacy(a, b):
    from content_editor import _word_overlap_match

    assert word_overlap_match(a, b) == _word_overlap_match(a, b)


@pytest.mark.parametrize(
    "title",
    [
        "«Шквал»",
        "---Раздел---",
        "Тройка!",
        "«Мария» и «Мэри»…",
        "  Много   пробелов  ",
    ],
)
def test_normalize_parity_with_legacy(title):
    from content_editor import _normalize_title_for_match

    assert normalize_title_for_match(title) == _normalize_title_for_match(title)


# ── engine behavior ──


def test_work_id_match_is_strongest_and_explainable():
    rows = [row("c1", "Совсем другое название", work_id="w1")]
    candidates = find_candidates(item("Шквал", work_id="w1"), rows)
    assert len(candidates) == 1
    c = candidates[0]
    assert c.kind is MatchKind.WORK_ID
    assert c.score == 1.0
    assert "w1" in c.reason


def test_exact_same_type_beats_fuzzy():
    rows = [
        row("c1", "Шквал море", position=0),
        row("c2", "Шквал", position=1),
    ]
    candidates = find_candidates(item("Шквал"), rows)
    assert candidates[0].row.content_id == "c2"
    assert candidates[0].kind is MatchKind.EXACT


def test_cross_type_exact_is_separate_kind():
    rows = [row("c1", "Стихотворения", is_section=True)]
    candidates = find_candidates(item("Стихотворения", is_separator=False), rows)
    assert len(candidates) == 1
    assert candidates[0].kind is MatchKind.CROSS_TYPE_EXACT
    assert candidates[0].same_type is False


def test_fuzzy_only_same_type_not_cross_type():
    # cross-type fuzzy не допускается — как в текущем same-type pass
    rows = [row("c1", "Шквал и другие рассказы", is_section=True)]
    candidates = find_candidates(item("Шквал", is_separator=False), rows)
    assert candidates == []


def test_engine_returns_all_candidates_not_greedy_first():
    """Ключевое отличие от legacy greedy first-match: engine возвращает всех
    кандидатов с confidence — выбор стратегии остаётся за policy (Q2)."""
    rows = [
        row("c1", "Шквал море", position=0),  # substr fuzzy (ratio 0.5)
        row("c2", "Шквал", position=1),  # exact
    ]
    candidates = find_candidates(item("Шквал"), rows)
    kinds = {c.row.content_id: c.kind for c in candidates}
    assert kinds == {"c1": MatchKind.SUBSTRING, "c2": MatchKind.EXACT}
    # exact выше по confidence независимо от row order
    assert candidates[0].row.content_id == "c2"


def test_used_content_ids_are_excluded():
    rows = [row("c1", "Шквал"), row("c2", "Шквал", position=1)]
    candidates = find_candidates(item("Шквал"), rows, used_content_ids={"c1"})
    assert [c.row.content_id for c in candidates] == ["c2"]


def test_negative_case_no_false_positive_generic():
    # observed defect cases НЕ воспроизводятся как решения engine —
    # engine лишь честно показывает, что совпало по атомарным правилам
    rows = [row("c1", "Песня про зайцев")]
    candidates = find_candidates(item("Песня"), rows)
    # prefix matcher срабатывает как атомарное правило, но с низкой confidence
    # и объяснением — policy решает, достаточно ли этого
    if candidates:
        assert candidates[0].score < 0.7
        assert candidates[0].reason


def test_duplicate_rows_each_reported():
    rows = [row("c1", "Шквал", position=0), row("c2", "Шквал", position=1)]
    candidates = find_candidates(item("Шквал"), rows)
    assert len(candidates) == 2
    # при равной confidence — стабильная сортировка по position
    assert [c.row.content_id for c in candidates] == ["c1", "c2"]


def test_empty_titles_never_match():
    rows = [row("c1", "")]
    assert find_candidates(item("Шквал"), rows) == []
    assert find_candidates(item(""), [row("c1", "Шквал")]) == []


def test_engine_does_not_decide_actions():
    """Engine contract: никаких keep/delete решений — только candidates."""
    from livelib_compare.domain import matching

    assert not hasattr(matching, "decide")
    source_code = open(matching.__file__, encoding="utf-8").read()
    assert "MergeActionType.DELETE" not in source_code
    assert "MergeActionType.KEEP" not in source_code


def test_every_candidate_has_reason():
    rows = [
        row("c1", "Шквал", position=0),
        row("c2", "Шквал и другие рассказы", position=1),
    ]
    for c in find_candidates(item("Шквал"), rows):
        assert c.reason, c.kind
        assert c.score > 0


def test_legacy_dict_inputs_accepted_at_boundary():
    rows = [{"content_id": "c1", "title": "Шквал", "is_section": False, "position": 0}]
    candidates = find_candidates({"search_title": "Шквал"}, rows)
    assert len(candidates) == 1
