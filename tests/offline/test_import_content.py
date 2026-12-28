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

    def test_section_text_goes_to_search_title(self):
        """Запись разделителя на сайт читает search_title — пустое значение
        писало голое «——————» (инцидент 23.12.2026, edition111455)."""
        items = convert_items([{"kind": "section", "title": "За лужком, за рэчкаю"}])
        assert items[0]["search_title"] == "За лужком, за рэчкаю"

    def test_single_page_from_line(self):
        """«стр. 138» — одна страница; расширение 1.1.2 понимало только
        диапазон, сервер добирает страницы из строки-оригинала."""
        items = convert_items([_work(
            title="Згубленная сэрца", work_type="пародия", pages="",
            line="Павел Місько. Згубленная сэрца (пародия), стр. 138")])
        assert items[0]["pages"] == "138"

    def test_parody_maps_to_sketch(self):
        from livelib_compare.domain.normalization import FORM_WORD_TO_ID

        items = convert_items([_work(title="Выбраныя выбрыкі", work_type="пародия")])
        assert items[0]["work_form"] == FORM_WORD_TO_ID["скетч"]

    def test_language_votes_and_edition_lang(self):
        """Белорусские названия → be (раньше всем стоял жёсткий ru);
        строка без маркеров получает язык издания, перевод — нет."""
        items = convert_items([
            _work(title="Дзівак-чалавек"),
            _work(title="Чыгунок"),
            _work(title="Мост"),
            _work(title="Соль", translators=["А.И. Чеснокова"]),
        ], edition_lang="белорусский")
        langs = [it["work_lang"] for it in items]
        assert langs[0] == "be" and langs[1] == "be" and langs[2] == "be"
        assert items[3]["work_lang"] == "be"  # большинство, не язык издания
        items = convert_items([_work(title="Мост")], edition_lang="русский")
        assert items[0]["work_lang"] == "ru"

    def test_linkless_work_line_becomes_work(self):
        """Инцидент 24.12.2026, edition154228: произведение без своей страницы
        на fantlab (название — простой текст) уходило в «Текст — без поиска»."""
        line = "Вадим Кожевников. Необыкновенный день (рассказ), стр. 86-92"
        out = convert_items([{"kind": "text", "title": line, "line": line}])
        it = out[0]
        assert not it.get("is_text")
        assert it["author"] == "Вадим Кожевников"
        assert it["search_title"] == "Необыкновенный день"
        assert it["pages"] == "86-92"
        assert it["work_form"] == "8"
        assert it["original"] == line

    def test_linkless_line_with_author_and_pages_is_work_without_form(self):
        """Помета формы не обязательна: автор и страницы — уже произведение
        (статья «О наших авторах» в edition154228), просто без жанра."""
        line = "И. Курамжина. О наших авторах, стр. 359-361"
        it = convert_items([{"kind": "text", "title": line, "line": line}])[0]
        assert not it.get("is_text")
        assert it["author"] == "И. Курамжина"
        assert it["search_title"] == "О наших авторах"
        assert it["pages"] == "359-361"
        assert it["work_form"] == ""

    def test_linkless_line_without_signs_stays_text(self):
        out = convert_items([{"kind": "text", "title": "Иллюстрации", "line": "Иллюстрации"}])
        assert out[0].get("is_text") is True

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


class TestAcademicEditionPattern:
    """edition263279 — академическое собрание сочинений: нумерация
    произведений после автора, префиксы «Том III», оборванные диапазоны."""

    def _work(self, author, title, line=""):
        return {"kind": "work", "author": author, "title": title,
                "work_type": "рассказ", "pages": "", "line": line or title}

    def test_index_number_stripped_from_author(self):
        it = convert_items([self._work("Н.С. Гумилев. 1", "Гибели обреченных")])[0]
        assert it["author"] == "Н.С. Гумилев"

    def test_tome_prefix_and_lettered_index_stripped(self):
        it = convert_items([self._work("Том III. Николай Гумилев. 113-а", "«Ни наслаждаясь...»")])[0]
        assert it["author"] == "Николай Гумилев"

    def test_plain_author_untouched(self):
        it = convert_items([self._work("Павел Місько", "Соль")])[0]
        assert it["author"] == "Павел Місько"

    def test_dangling_range_gives_no_pages(self):
        it = convert_items([self._work("А", "Принцесса Зара", "x (рассказ), стр. 52-")])[0]
        assert it["pages"] == ""

    def test_single_page_still_works(self):
        it = convert_items([self._work("А", "x", "x (стихотворение), стр. 539")])[0]
        assert it["pages"] == "539"


class TestParenTailSearchFields:
    """Хвост в скобках — не только инципит в кавычках (29.12.2026).

    Инцидент edition199176: «Портрет мужчины (Картина в Лувре работы
    неизвестного художника)» — скобки с альтернативным названием, а не с
    первой строкой. AND-матчинг LiveLib требует все слова запроса, поэтому
    полное название не находило даже точную карточку «Портрет мужчины» —
    ни одного варианта. Поиск должен идти по основному названию, а полное —
    запасным запросом.
    """

    def _convert(self, title):
        items = convert_items([{
            "kind": "work", "author": "Николай Гумилёв", "title": title,
            "work_type": "стихотворение", "translators": [], "pages": "",
        }])
        assert len(items) == 1
        return items[0]

    def test_alternative_title_in_parens_stripped_for_search(self):
        item = self._convert("Портрет мужчины (Картина в Лувре работы неизвестного художника)")
        assert item["search_title"] == "Портрет мужчины"
        assert item["score_title"] == "Портрет мужчины"
        # полное название — запасной первый запрос каскада
        assert "Картина в Лувре" in item["search_alt"]

    def test_quoted_incipit_still_uses_full_title_as_alt(self):
        item = self._convert("Императору («Призрак какой-то неведомой силы...»)")
        assert item["search_title"] == "Императору"
        assert item["search_alt"] == "Императору («Призрак какой-то неведомой силы...»)"

    def test_plain_title_without_parens_unchanged(self):
        item = self._convert("Основатели")
        assert item["search_title"] == "Основатели"
        assert item["search_alt"] == ""

    def test_short_paren_tail_ignored(self):
        # скобки из 1–2 букв — не название, а помета; не трогаем
        item = self._convert("Произведение (2)")
        assert item["search_title"] == "Произведение (2)"
