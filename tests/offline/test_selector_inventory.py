"""Проверки полноты и актуальности статического inventory DOM-зависимостей."""

import json
from pathlib import Path

import pytest

from helpers.selector_scanner import (
    TARGET_FILES,
    fingerprints,
    inventory_fingerprints,
    scan_targets,
)

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
INVENTORY_PATH = ROOT / "docs" / "selector_inventory.json"


def load_inventory():
    return json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))


def scan_rows():
    return scan_targets(ROOT)


def test_inventory_is_valid_and_covers_expected_files():
    inventory = load_inventory()

    assert inventory["schema_version"] == 1
    assert inventory["scope"]["files"] == list(TARGET_FILES)
    assert inventory["entries"]
    assert inventory["known_issues"]

    keys = [entry["key"] for entry in inventory["entries"]]
    assert len(keys) == len(set(keys))
    assert all(key and "." in key for key in keys)


def test_static_scan_matches_inventory_exactly():
    inventory = load_inventory()
    scanned = fingerprints(scan_rows())
    inventoried = inventory_fingerprints(inventory)

    missing = scanned - inventoried
    stale = inventoried - scanned

    assert not missing, "в inventory отсутствуют: " + repr(sorted(missing))
    assert not stale, "в inventory остались удалённые selectors: " + repr(sorted(stale))


def test_inventory_has_no_empty_entries_or_uses():
    inventory = load_inventory()

    for entry in inventory["entries"]:
        assert entry["description"], entry["key"]
        assert entry["risk"] in {"low", "medium", "high"}, entry["key"]
        assert entry["selectors"], entry["key"]
        assert entry["uses"], entry["key"]
        for use in entry["uses"]:
            assert use["file"] in TARGET_FILES
            assert use["function"]
            assert use["lines"]
            assert all(isinstance(line, int) and line > 0 for line in use["lines"])


def test_inventory_documents_major_dependency_groups():
    inventory = load_inventory()
    entries = {entry["key"]: entry for entry in inventory["entries"]}

    expected_keys = {
        "auth.login_state_control",
        "auth.password_input",
        "author_listing.standard_list_toggle",
        "author_pagination.last_page_link",
        "book_content.section_content",
        "content_edit.add_item_button",
        "content_edit.row_delete_candidates",
        "content_edit.rows_js",
        "content_search.query_input",
        "content_search.result_options",
        "common.author_link",
        "common.work_link",
    }
    assert expected_keys <= set(entries)

    content_section_kinds = {
        selector["kind"] for selector in entries["book_content.section_content"]["selectors"]
    }
    assert {"direct", "embedded_js", "bs4"} <= content_section_kinds


def test_known_duplicates_and_discrepancies_are_recorded():
    inventory = load_inventory()
    entries = {entry["key"]: entry for entry in inventory["entries"]}
    known_issues = "\n".join(inventory["known_issues"])

    add_button_uses = sum(len(use["lines"]) for use in entries["content_edit.add_item_button"]["uses"])
    # LLC-058: uses регенерированы строго по AST scan после разделения монолита;
    # точное текущее количество 19 (прежний порог 20 включал stale записи
    # legacy research implementation, переписанной в LLC-048)
    assert add_button_uses >= 19

    result_option_uses = sum(
        len(use["lines"]) for use in entries["content_search.result_options"]["uses"]
    )
    assert result_option_uses >= 10

    pages_values = {
        selector["value"] for selector in entries["content_edit.pages_input"]["selectors"]
    }
    assert len(pages_values) == 2
    assert r"content\[pages\]" in "\n".join(pages_values)
    assert "content[pages]" in "\n".join(pages_values)

    assert "XPath-селекторы в активном коде не обнаружены" in known_issues
    assert "не заменяет проверки реального сайта только для чтения" in known_issues
    assert "русской локализации" in known_issues
    assert "потенциально опасны удалением" in known_issues


def test_browser_adapter_has_no_livelib_dom_selectors():
    rows = [row for row in scan_rows() if row["file"].endswith("Base/browser.py")]

    assert rows == []


def test_inventory_is_static_map_not_live_validation():
    text = INVENTORY_PATH.read_text(encoding="utf-8")

    assert "не подтверждает актуальность" in text
    assert "реального сайта только для чтения" in text
