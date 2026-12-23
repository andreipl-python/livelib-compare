# -*- coding: utf-8 -*-
"""Импорт содержания из расширения fantlab: конвертация, матчер, endpoint."""
import sys
import os

import pytest

pytestmark = pytest.mark.offline

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.fantlab_import import convert_items
from livelib_compare.domain.book_matcher import pick_book, score_candidate


def _work(**kw):
    base = {"kind": "work", "author": "", "title": "", "work_type": "",
            "translators": [], "pages": ""}
    base.update(kw)
    return base


class TestConvertItems:
    def test_work_with_type_and_pages(self):
        items = convert_items([_work(
            author="Дэн Симмонс", title="Гиперион", work_type="роман",
            translators=["Николай Науменко"], pages="7-450")])
        it = items[0]
        # тип не дописывается в название (инцидент 23.12.2026) —
        # идёт только в work_form числовым genre_id списка форм LiveLib
        assert it["title"] == "Гиперион"
        assert it["work_form"] == "9"
        assert it["search_title"] == "Гиперион"
        assert it["author"] == "Дэн Симмонс"
        assert it["translator"] == "Николай Науменко"
        assert it["pages"] == "7-450"
        assert not it["is_separator"] and not it.get("is_text")

    def test_section_becomes_separator(self):
        items = convert_items([{"kind": "section", "title": "Проба пера"}])
        assert items[0]["is_separator"] is True

    def test_service_line_becomes_text(self):
        items = convert_items([{"kind": "text", "title": "Примечания"}])
        assert items[0].get("is_text") is True
        assert items[0]["is_separator"] is False

    def test_translators_joined(self):
        items = convert_items([_work(title="X", translators=["А Б", "В Г"])])
        assert items[0]["translator"] == "А Б, В Г"


class TestBookMatcher:
    def _cand(self, author, title):
        return {"author": author, "title": title, "url": "u"}

    def test_exact_title_and_author(self):
        hit, score = pick_book("Гиперион", ["Дэн Симмонс"],
                               [self._cand("Дэн Симмонс", "Гиперион")])
        assert hit is not None and score >= 60

    def test_wrong_author_rejected(self):
        hit, _ = pick_book("Гиперион", ["Гарри Гаррисон"],
                           [self._cand("Дэн Симмонс", "Гиперион")])
        assert hit is None

    def test_continuation_not_picked_over_exact(self):
        cands = [self._cand("Дэн Симмонс", "Падение Гипериона"),
                 self._cand("Дэн Симмонс", "Гиперион")]
        hit, _ = pick_book("Гиперион", ["Дэн Симмонс"], cands)
        assert hit["title"] == "Гиперион"

    def test_sbornik_suffix_is_exact(self):
        hit, _ = pick_book("Гиперион", ["Дэн Симмонс"],
                           [self._cand("Дэн Симмонс", "Гиперион (сборник)")])
        # суффикс не даёт чистого exact, но префиксное совпадение + автор
        assert hit is not None

    def test_no_candidates(self):
        hit, _ = pick_book("Несуществующая", ["Автор"], [])
        assert hit is None
