"""Tests централизованного selector registry (LLC-040)."""

import json
from pathlib import Path

import pytest

from livelib_compare.infrastructure.livelib_selectors import (
    REGISTRY,
    REGISTRY_VERSION,
    get,
    keys,
)

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "docs" / "selector_inventory.json"


def test_registry_covers_all_inventory_keys():
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    inventory_keys = sorted(e["key"] for e in inventory["entries"])
    assert keys() == inventory_keys
    # 61 = 59 + content_edit.work_translator_input/work_pages_input
    # (форма создания нового произведения, 21.12.2026)
    # +3: форма правки произведения (язык и форма, 27.12.2026)
    # +3: страница авторов произведения setauthors (замена автора, 27.12.2026)
    assert len(keys()) == 68


def test_registry_entries_match_inventory_variants_exactly():
    inventory = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    for entry in inventory["entries"]:
        registered = get(entry["key"])
        assert registered.description == entry["description"]
        assert registered.risk == entry["risk"]
        assert len(registered.variants) == len(entry["selectors"])
        for variant, documented in zip(registered.variants, entry["selectors"]):
            assert variant.kind == documented["kind"]
            assert list(variant.methods) == documented["methods"]
            assert variant.value == documented["value"]


def test_fallbacks_are_explicit_ordered_variants():
    """Fallback selectors — не скрытый хаос: только declared variants после
    primary, в фиксированном порядке."""
    multi = [
        "author_listing.standard_list_toggle",
        "book_content.section_content",
        "common.work_link",
        "content_edit.pages_input",
        "edition_metadata.publisher_link",
    ]
    for key in multi:
        entry = get(key)
        assert len(entry.fallbacks) >= 1, key
        assert entry.primary is entry.variants[0]
        assert entry.fallbacks == entry.variants[1:]


def test_entries_are_immutable():
    entry = get("auth.email_login_trigger")
    with pytest.raises(Exception):
        entry.risk = "low"
    with pytest.raises(Exception):
        entry.variants[0].value = "hack"


def test_keys_follow_logical_namespacing():
    for key in keys():
        assert "." in key, key
        namespace = key.split(".")[0]
        assert namespace in {
            "auth", "author_books", "author_listing", "author_pagination",
            "book_content", "book_listing", "book_page", "common", "content_edit",
            "content_search", "edition_list", "edition_metadata", "series_page",
            "series_history",
        }, key


def test_unknown_key_error_lists_nearby_keys():
    with pytest.raises(KeyError) as exc:
        get("content_edit.nonexistent")
    assert "content_edit.pages_input" in str(exc.value)


def test_every_entry_has_description_and_risk():
    for key in keys():
        entry = get(key)
        assert entry.description.strip(), key
        assert entry.risk in {"high", "medium", "low"}, key
        assert entry.variants, key
        for variant in entry.variants:
            assert variant.value.strip(), key
            assert variant.methods, key


def test_registry_version_positive_int():
    assert isinstance(REGISTRY_VERSION, int) and REGISTRY_VERSION >= 1


def test_registry_has_no_runtime_dependencies():
    import ast

    source = (
        ROOT / "Base" / "livelib_compare" / "infrastructure" / "livelib_selectors.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert imported <= {"dataclasses"}
