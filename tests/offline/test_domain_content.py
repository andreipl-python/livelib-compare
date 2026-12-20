"""Unit tests domain models содержания (LLC-034)."""

import pytest

from livelib_compare.domain.content import (
    ContentItem,
    ContentRowType,
    ExistingContentRow,
    MatchCandidate,
    MatchKind,
    MergeAction,
    MergeActionType,
    PlatformTypeValue,
    WorkSearchOption,
)

pytestmark = pytest.mark.offline


def test_row_type_legacy_boolean_contract():
    assert ContentRowType.SECTION.is_section is True
    assert ContentRowType.LINKED_WORK.is_section is False
    assert ContentRowType.from_is_section(True) is ContentRowType.SECTION
    assert ContentRowType.from_is_section(False) is ContentRowType.LINKED_WORK


def test_platform_type_values_match_confirmed_spec():
    # подтверждённые константы платформы из docs/EXISTING_CONTENT_ROW_SPEC.md
    assert PlatformTypeValue.EXISTING_WORK.value == 0
    assert PlatformTypeValue.SECTION.value == 1
    assert PlatformTypeValue.NEW_WORK.value == 2
    assert PlatformTypeValue.KEEP_CURRENT.value == 3


def test_existing_row_roundtrip_preserves_legacy_keys():
    legacy = {
        "content_id": "4173902",
        "work_id": "1010805545",
        "title": "Шквал",
        "is_section": False,
        "position": 0,
    }
    row = ExistingContentRow.from_dict(legacy)
    assert row.row_type is ContentRowType.LINKED_WORK
    out = row.to_dict()
    for key, value in legacy.items():
        assert out[key] == value
    # additive extras не ломают legacy consumers
    assert out["row_type"] == "linked_work"
    assert out["pages"] == ""


def test_existing_row_separator_from_real_dump_shape():
    # форма реального separator из dump_rows_analysis.json: нет work link, пустая td2
    row = ExistingContentRow.from_dict(
        {"content_id": "3640045", "title": "Стихотворения", "is_section": True, "position": 0}
    )
    assert row.row_type is ContentRowType.SECTION
    assert row.is_section is True
    assert row.work_id == ""


def test_existing_row_tolerant_to_missing_extras_and_types():
    row = ExistingContentRow.from_dict({"content_id": 123, "title": None or ""})
    assert row.content_id == "123"
    assert row.position == 0
    assert row.pages == ""


def test_content_item_from_legacy_dict_preserves_dynamic_flags():
    legacy = {
        "search_title": "Шквал",
        "is_separator": False,
        "pages": "5-31",
        "work_id": "1010805545",
        "_premod_value": "x",
        "is_work": True,
        "_force_text": False,
    }
    item = ContentItem.from_legacy(legacy)
    assert item.search_title == "Шквал"
    assert item.pages == "5-31"
    assert item.flags == {"_premod_value": "x", "is_work": True, "_force_text": False}
    out = item.to_dict()
    # round-trip: dynamic flags не теряются на границах
    for key, value in legacy.items():
        assert out[key] == value


def test_content_item_from_legacy_string():
    item = ContentItem.from_legacy("  Шквал  ")
    assert item.search_title == "Шквал"
    assert item.is_separator is False
    assert item.pages == ""


def test_work_search_option_zero_is_not_work():
    assert WorkSearchOption(value="0").is_work is False
    assert WorkSearchOption(value="1010805545").is_work is True
    assert WorkSearchOption(value="").is_work is False


def test_work_search_option_legacy_title_alias():
    opt = WorkSearchOption.from_dict({"value": "1", "title": "Шквал"})
    assert opt.label == "Шквал"


def test_match_candidate_and_merge_action_serialization():
    row = ExistingContentRow.from_dict(
        {"content_id": "c1", "title": "t", "is_section": False}
    )
    candidate = MatchCandidate(row=row, kind=MatchKind.EXACT, score=1.0)
    assert candidate.to_dict() == {
        "content_id": "c1",
        "kind": "exact",
        "same_type": True,
        "score": 1.0,
        "reason": "",
    }
    item = ContentItem.from_legacy({"search_title": "t", "pages": "5-31"})
    action = MergeAction(
        action=MergeActionType.REPLACE, item=item, row=row, target_position=2
    )
    out = action.to_dict()
    assert out["action"] == "replace"
    assert out["content_id"] == "c1"
    assert out["item"]["pages"] == "5-31"
    assert out["target_position"] == 2


def test_merge_action_types_cover_policy_matrix_decisions():
    names = {a.name for a in MergeActionType}
    assert {"KEEP", "REPLACE", "UPDATE_IN_PLACE", "CONVERT", "ADD", "DELETE", "REORDER"} == names


def test_domain_module_has_no_flask_or_playwright_dependencies():
    import ast
    from pathlib import Path

    source = (
        Path(__file__).resolve().parents[2]
        / "Base"
        / "livelib_compare"
        / "domain"
        / "content.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module.split(".")[0])
    assert not (imports & {"flask", "playwright", "browser", "content_editor"})
    assert imports <= {"dataclasses", "enum"}
