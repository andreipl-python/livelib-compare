"""
Tests for smart merge matching logic using real cases from user logs.
Nekrasov poetry book: https://www.livelib.ru/book/1007530060
"""

import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from content_editor import (
    _normalize_title_for_match,
    _is_substr_match,
    _is_prefix_match,
    _word_overlap_match,
)


def _match(src_norm, er_norm):
    """Simulate the matching logic from _smart_merge_content."""
    if src_norm == er_norm:
        return "exact"
    if _is_substr_match(src_norm, er_norm):
        return "substr"
    if _is_prefix_match(src_norm, er_norm):
        return "prefix"
    if _word_overlap_match(src_norm, er_norm):
        return "word_overlap"
    return None


def test_normalize():
    """Test normalization with various quote/punctuation styles."""
    # Standard Russian quotes
    assert (
        _normalize_title_for_match("Посвящение («Вам, мой дар ценившим и любившим...»)")
        == "посвящение вам мой дар ценившим и любившим"
    )
    # Unicode curly quotes
    assert (
        _normalize_title_for_match(
            "Посвящение (\u201cВам, мой дар ценившим и любившим...\u201d)"
        )
        == "посвящение вам мой дар ценившим и любившим"
    )
    # Ellipsis character
    assert (
        _normalize_title_for_match(
            "Посвящение («Вам, мой дар ценившим и любившим\u2026»)"
        )
        == "посвящение вам мой дар ценившим и любившим"
    )
    # Separator normalization
    assert _normalize_title_for_match("----ИЗБРАННАЯ ЛИРИКА----") == "избранная лирика"
    # Year ranges
    assert _normalize_title_for_match("1876\u20141877") == "1876 1877"
    assert _normalize_title_for_match("1876 \u2014 77") == "1876 77"
    print("  [OK] test_normalize")


def test_exact_match_real_cases():
    """Test exact matches from Nekrasov book."""
    cases = [
        ("В дороге", "В дороге", True),
        (
            "Посвящение («Вам, мой дар ценившим и любившим...»)",
            "Посвящение («Вам, мой дар ценившим и любившим...»)",
            True,
        ),
        ("Предисловие", "Предисловие", True),
        ("Песня Ерёмушке", "Песня Еремушке", True),  # ё → е
        ("Песня («Отпусти меня, родная...»)", "Песня (из «Медвежьей охоты»)", False),
    ]
    for src, er, expected in cases:
        src_n = _normalize_title_for_match(src)
        er_n = _normalize_title_for_match(er)
        result = src_n == er_n
        status = "OK" if result == expected else "FAIL"
        if status == "FAIL":
            print(
                f"  [FAIL] exact: '{src}' vs '{er}': got {result}, expected {expected}"
            )
            print(f"         norms: '{src_n}' vs '{er_n}'")
        assert result == expected, f"exact: '{src}' vs '{er}'"
    print("  [OK] test_exact_match_real_cases")


def test_substr_match():
    """Test substring matching with length ratio."""
    cases = [
        # Short "Песня" should NOT match long "Песня Ерёмушке"
        ("Песня", "Песня Ерёмушке", False),
        # "Предисловие" vs itself — it IS a valid substr match (ratio=1.0)
        ("Предисловие", "Предисловие", True),
        # Partial match with good ratio
        (
            "Когда из мрака заблужденья",
            "Когда из мрака заблужденья горячим словом убежденья",
            True,
        ),
    ]
    for src, er, expected in cases:
        src_n = _normalize_title_for_match(src)
        er_n = _normalize_title_for_match(er)
        result = _is_substr_match(src_n, er_n)
        status = "OK" if result == expected else "FAIL"
        if status == "FAIL":
            print(
                f"  [FAIL] substr: '{src}' vs '{er}': got {result}, expected {expected}"
            )
            print(
                f"         ratio: {len(min(src_n,er_n,key=len))}/{len(max(src_n,er_n,key=len))}"
            )
        assert result == expected, f"substr: '{src}' vs '{er}'"
    print("  [OK] test_substr_match")


def test_prefix_match():
    """Test prefix matching for partial titles."""
    cases = [
        # LiveLib has short title, source has full title with subtitle
        ("Посвящение", "Посвящение («Вам, мой дар ценившим и любившим...»)", True),
        # Long enough prefix (>= 8 chars normalized)
        ("Предисловие", "Предисловие автора к третьему изданию", True),
        # Too short prefix
        ("Сон", "Сон Попова", False),  # "сон" is < 5 chars
        # Different titles that share prefix
        (
            "Песня Ерёмушке",
            "Песня из Медвежьей охоты",
            False,
        ),  # "песня" prefix but different
    ]
    for src, er, expected in cases:
        src_n = _normalize_title_for_match(src)
        er_n = _normalize_title_for_match(er)
        result = _is_prefix_match(src_n, er_n)
        status = "OK" if result == expected else "FAIL"
        if status == "FAIL":
            print(
                f"  [FAIL] prefix: '{src}' vs '{er}': got {result}, expected {expected}"
            )
            print(f"         norms: '{src_n}' vs '{er_n}'")
        assert result == expected, f"prefix: '{src}' vs '{er}'"
    print("  [OK] test_prefix_match")


def test_word_overlap():
    """Test word overlap matching."""
    cases = [
        # Year range variations
        ("1876—1877", "1876 — 77", False),  # Only "1876" overlaps, too short
        # Multi-word overlap
        ("Кому на Руси жить хорошо", "Кому на Руси жить хорошо Часть первая", True),
        # Single long word
        ("Посвящение", "Посвящение Пушкину", True),  # "посвящение" >= 6 chars
        # Single short word — should NOT match
        ("Песня", "Песня Ерёмушке", False),  # "песня" is 5 chars < 6
    ]
    for src, er, expected in cases:
        src_n = _normalize_title_for_match(src)
        er_n = _normalize_title_for_match(er)
        result = _word_overlap_match(src_n, er_n)
        status = "OK" if result == expected else "FAIL"
        if status == "FAIL":
            print(
                f"  [FAIL] word_overlap: '{src}' vs '{er}': got {result}, expected {expected}"
            )
            words_a = set(w for w in src_n.split() if len(w) >= 2)
            words_b = set(w for w in er_n.split() if len(w) >= 2)
            print(
                f"         words_a={words_a}, words_b={words_b}, common={words_a & words_b}"
            )
        assert result == expected, f"word_overlap: '{src}' vs '{er}'"
    print("  [OK] test_word_overlap")


def test_combined_match_real_scenario():
    """Simulate the full matching for the Nekrasov book scenario.

    Source items (from user's paste) vs existing items on LiveLib.
    """
    # Existing items on LiveLib (simplified from user's data)
    existing = [
        {"title": "Предисловие", "is_section": True, "content_id": "100"},
        {"title": "В дороге", "is_section": False, "content_id": "101"},
        {
            "title": "«Когда из мрака заблужденья...»",
            "is_section": False,
            "content_id": "102",
        },
        {
            "title": "Посвящение («Вам, мой дар ценившим и любившим...»)",
            "is_section": False,
            "content_id": "103",
        },
        {"title": "Песня Ерёмушке", "is_section": False, "content_id": "104"},
        {
            "title": "Песня (из «Медвежьей охоты»)",
            "is_section": False,
            "content_id": "105",
        },
        {"title": "Примечания", "is_section": True, "content_id": "106"},
        {"title": "Железная дорога", "is_section": False, "content_id": "107"},
    ]

    # Source items (from user's paste)
    source = [
        {
            "search_title": "Предисловие",
            "is_separator": False,
            "is_text": True,
            "pages": "5-18",
        },
        {"search_title": "В дороге", "is_separator": False, "pages": "21-23"},
        {
            "search_title": "«Когда из мрака заблужденья...»",
            "is_separator": False,
            "pages": "23-24",
        },
        {
            "search_title": "Посвящение («Вам, мой дар ценившим и любившим...»)",
            "is_separator": False,
            "pages": "25-26",
        },
        {"search_title": "Песня Ерёмушке", "is_separator": False, "pages": "100-103"},
        {
            "search_title": "Песня («Отпусти меня, родная...»)",
            "is_separator": False,
            "pages": "151-152",
        },
        {"search_title": "Железная дорога", "is_separator": False, "pages": "85-90"},
        {
            "search_title": "Примечания",
            "is_separator": False,
            "is_text": True,
            "pages": "201-202",
        },
    ]

    used_cids = set()
    results = []

    for src_item in source:
        src_title = src_item["search_title"]
        src_is_sep = src_item.get("is_separator", False)
        src_norm = _normalize_title_for_match(src_title)
        matched = None
        match_type = None

        # Pass 1: same-type
        for er in existing:
            if er["content_id"] in used_cids:
                continue
            er_norm = _normalize_title_for_match(er["title"])
            if not er_norm or not src_norm:
                continue
            same_type = (src_is_sep and er["is_section"]) or (
                not src_is_sep and not er["is_section"]
            )
            if not same_type:
                continue
            m = _match(src_norm, er_norm)
            if m:
                matched = er
                match_type = f"P1:{m}"
                break

        # Pass 2: cross-type
        if not matched:
            for er in existing:
                if er["content_id"] in used_cids:
                    continue
                er_norm = _normalize_title_for_match(er["title"])
                if not er_norm or not src_norm:
                    continue
                m = _match(src_norm, er_norm)
                if m:
                    matched = er
                    match_type = f"P2:{m}"
                    break

        if matched:
            used_cids.add(matched["content_id"])
            results.append((src_title, matched["title"], match_type))
        else:
            results.append((src_title, None, "NO MATCH"))

    # Verify results
    errors = []

    # Предисловие (text) should match existing Предисловие (section) via cross-type
    r = results[0]
    if r[1] != "Предисловие":
        errors.append(
            f"Предисловие: expected match to 'Предисловие', got {r[1]} ({r[2]})"
        )

    # В дороге should match
    r = results[1]
    if r[1] != "В дороге":
        errors.append(f"В дороге: expected match, got {r[1]} ({r[2]})")

    # Когда из мрака should match
    r = results[2]
    if r[1] != "«Когда из мрака заблужденья...»":
        errors.append(f"Когда из мрака: expected match, got {r[1]} ({r[2]})")

    # Посвящение should match (this was the false deletion bug!)
    r = results[3]
    if r[1] != "Посвящение («Вам, мой дар ценившим и любившим...»)":
        errors.append(f"Посвящение: expected match to existing, got {r[1]} ({r[2]})")

    # Песня Ерёмушке should match
    r = results[4]
    if r[1] != "Песня Ерёмушке":
        errors.append(f"Песня Ерёмушке: expected match, got {r[1]} ({r[2]})")

    # Песня («Отпусти меня, родная...») should NOT match Песня (из «Медвежьей охоты»)
    r = results[5]
    if r[1] == "Песня (из «Медвежьей охоты»)":
        errors.append(
            f"Песня Отпусти: should NOT match 'Песня из Медвежьей охоты', but it did ({r[2]})"
        )

    # Железная дорога should match
    r = results[6]
    if r[1] != "Железная дорога":
        errors.append(f"Железная дорога: expected match, got {r[1]} ({r[2]})")

    # Примечания (text) should match existing Примечания (section) via cross-type
    r = results[7]
    if r[1] != "Примечания":
        errors.append(
            f"Примечания: expected match to 'Примечания', got {r[1]} ({r[2]})"
        )

    # Items that should be in to_delete: only "Песня (из «Медвежьей охоты»)" (105)
    to_delete = [er for er in existing if er["content_id"] not in used_cids]
    expected_delete_cids = {"105"}
    actual_delete_cids = {er["content_id"] for er in to_delete}
    if actual_delete_cids != expected_delete_cids:
        errors.append(
            f"to_delete: expected cids {expected_delete_cids}, got {actual_delete_cids} "
            f"({[er['title'] for er in to_delete]})"
        )

    if errors:
        for e in errors:
            print(f"  [FAIL] {e}")
        # Print all results for debugging
        print("\n  Full matching results:")
        for src_t, matched_t, mtype in results:
            print(f"    '{src_t[:40]}' -> '{matched_t}' ({mtype})")
        print(f"  to_delete: {[er['title'] for er in to_delete]}")
        assert False, f"{len(errors)} matching errors"
    else:
        print("  [OK] test_combined_match_real_scenario")
        for src_t, matched_t, mtype in results:
            print(f"    '{src_t[:40]}' -> '{(matched_t or 'ADD')[:40]}' ({mtype})")


def test_unicode_quote_variants():
    """Test that different unicode quote characters normalize the same way."""
    variants = [
        "Посвящение («Вам, мой дар»)",  # « »
        "Посвящение (\u201cВам, мой дар\u201d)",  # " "
        "Посвящение (\u201eВам, мой дар\u201d)",  # „ "
        'Посвящение ("Вам, мой дар")',  # straight "
        "Посвящение ('Вам, мой дар')",  # straight '
    ]
    norms = [_normalize_title_for_match(v) for v in variants]
    expected = "посвящение вам мой дар"
    for v, n in zip(variants, norms):
        assert (
            n == expected
        ), f"Unicode variant '{v}' normalized to '{n}', expected '{expected}'"
    print("  [OK] test_unicode_quote_variants")


if __name__ == "__main__":
    print("Running matching tests...\n")
    test_normalize()
    test_exact_match_real_cases()
    test_substr_match()
    test_prefix_match()
    test_word_overlap()
    test_unicode_quote_variants()
    test_combined_match_real_scenario()
    print("\nAll tests passed!")
