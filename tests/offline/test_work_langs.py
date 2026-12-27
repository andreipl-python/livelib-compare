# -*- coding: utf-8 -*-
"""Язык оригинала переводов: пометы, fantlab, справочник (27.12.2026)."""

import json
import re
from pathlib import Path

import pytest

from livelib_compare.domain.fantlab_import import convert_items, fill_original_langs
from livelib_compare.domain.normalization import normalize_content_list
from livelib_compare.domain.work_langs import (
    WORK_LANG_LABELS,
    lang_code_by_name,
    original_lang_from_text,
)

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("text, code", [
    ("Мост (пер. с белорусского В. Тараса)", "be"),
    ("Мост. Перевод с бел. И. Иванова", "be"),
    ("Кот, пер. с фр. В. Левика", "fr"),
    ("Гамлет (перевод с английского)", "en"),
    ("Ода, пер. с лат.", "la"),
    ("Мост. Перевод И. Иванова", ""),
    ("Перевал с видом на море", ""),
    ("", ""),
])
def test_original_lang_from_note(text, code):
    assert original_lang_from_text(text) == code


def test_fantlab_names_map_to_livelib_codes():
    assert lang_code_by_name("польский") == "pl"
    assert lang_code_by_name("белорусский") == "be"
    assert WORK_LANG_LABELS[lang_code_by_name("нидерландский")].startswith("Нидерландский")
    assert lang_code_by_name("эльфийский") == lang_code_by_name(None) == ""


def _work(title, wid, author, translators=()):
    return {"kind": "work", "title": title, "author": author, "fantlab_work_id": wid,
            "translators": list(translators), "work_type": "", "pages": ""}


def test_translated_work_keeps_edition_language_and_gets_original():
    items = convert_items(
        [_work("Мост", "1", "Янка Брыль", ["А. Островский"])], edition_lang="русский")
    fill_original_langs(items, lambda ids: {"1": "be"})
    assert (items[0]["work_lang"], items[0]["orig_lang"]) == ("ru", "be")


def test_native_works_ask_fantlab_once_per_author():
    asked = []

    def lookup(ids):
        asked.append(list(ids))
        return {i: "ru" for i in ids}

    items = convert_items([_work(f"Стих {i}", str(i), "Николай Гумилёв") for i in range(1, 6)], "русский")
    fill_original_langs(items, lookup)
    assert asked == [["1"]]
    assert all("orig_lang" not in it for it in items)


def test_unlisted_translator_is_noticed_by_original_language():
    items = convert_items([_work("Кот", "1", "Шарль Бодлер"), _work("Маяки", "2", "Шарль Бодлер")], "русский")
    fill_original_langs(items, lambda ids: {i: "fr" for i in ids})
    assert [it["orig_lang"] for it in items] == ["fr", "fr"]


def test_pasted_note_sets_original_language():
    items = normalize_content_list("Янка Брыль. Мост (пер. с белорусского А. Островского)")
    assert items[0]["orig_lang"] == "be"


def test_language_list_matches_frontend():
    js = (ROOT / "Base/static/js/work-langs.js").read_text(encoding="utf-8")
    block = re.search(r"WORK_ORIGINAL_LANGS=(\[\[.*?\]\]);", js).group(1)
    assert dict(json.loads(block)) == WORK_LANG_LABELS
