# -*- coding: utf-8 -*-
"""Разбор FineReader-формата оглавлений многоавторских сборников.

Формат копипасты из FineReader (архивариус, 21.12.2026): авторская секция —
строка целиком в caps с именем-фамилией («АЛЯКСЕЙ ДУДАРАЎ»), произведения —
строки с точечными лидерами и номером страницы в конце
(«Святая птушка......... 5»). Белорусские имена содержат буквы І/Ў вне
диапазона А-Я — регрессионный интерес.
"""

import pytest

from text_processing import normalize_content_list

pytestmark = pytest.mark.offline

SAMPLE = """АЛЯКСЕЙ ДУДАРАЎ
Святая птушка......................................... 5
Перад страшным парогам............................... 14
Цацкі ............................................... 27
ЯНКА СІПАКОЎ
Клопат.............................................. 104
Сіротка ............................................ 126"""


def test_caps_author_line_becomes_separator():
    items = normalize_content_list(SAMPLE)
    seps = [it for it in items if it["is_separator"]]
    assert len(seps) == 2
    assert seps[0]["author"] == "Аляксей Дудараў"
    assert seps[1]["author"] == "Янка Сіпакоў"
    # текст разделителя живёт в search_title: отображение премодерации
    # и запись на сайт читают именно его; в поиск разделитель не идёт —
    # пайплайн отсеивает его по флагу is_separator раньше
    assert seps[0]["search_title"] == "АЛЯКСЕЙ ДУДАРАЎ"


def test_dot_leader_pages_extracted():
    items = normalize_content_list(SAMPLE)
    by_title = {it["title"]: it for it in items if not it["is_separator"]}
    assert by_title["Святая птушка"]["pages"] == "5"
    assert by_title["Перад страшным парогам"]["pages"] == "14"
    assert by_title["Цацкі"]["pages"] == "27"
    assert by_title["Клопат"]["pages"] == "104"
    # номер страницы не должен протечь в поисковый запрос
    assert "5" not in by_title["Святая птушка"]["search_title"]


def test_section_author_inherited_by_works():
    items = normalize_content_list(SAMPLE)
    works = [it for it in items if not it["is_separator"]]
    assert all(it.get("author_inherited") for it in works)
    assert works[0]["author"] == "Аляксей Дудараў"
    assert works[3]["author"] == "Янка Сіпакоў"  # Клопат — после второй секции


def test_belarusian_letters_supported():
    """І/Ў — белорусские буквы вне диапазона А-Я — не ломают разбор."""
    items = normalize_content_list("МІХАСЬ СТРАЛЬЦОЎ" + chr(10) + "Восеньскі ўспамін......... 223")
    assert items[0]["is_separator"] is True
    assert items[0]["author"] == "Міхась Стральцоў"
    assert items[1]["author"] == "Міхась Стральцоў"
    assert items[1]["pages"] == "223"


def test_caps_work_title_not_affected():
    """Классика «Автор КАПС-НАЗВАНИЕ» на одной строке — прежнее поведение."""
    items = normalize_content_list("Борис Горбатов ОБЫКНОВЕННАЯ АРКТИКА")
    assert len(items) == 1
    assert items[0]["is_separator"] is False
    assert items[0]["author"] == "Борис Горбатов"
    assert items[0]["title"] == "ОБЫКНОВЕННАЯ АРКТИКА"


def test_bibliographic_pages_format_still_wins():
    """Формат «с. 9-10» приоритетнее лидеров — не переопределяется."""
    item = normalize_content_list("Лев Толстой. Война и мир, с. 9-10")[0]
    assert item["pages"] == "9-10"

def test_caps_works_with_pages_are_not_sections():
    """Одноавторская книга с caps-названиями: строка со страницей —
    произведение, а не авторская секция. Инцидент 21.12.2026: «СІВАЯ
    ЛЕГЕНДА......... 178» становилась разделителем с фиктивным автором
    «Сивая Легенда» — дискриминант: у авторского заголовка нет ни
    точечных лидеров, ни страницы."""
    sample = (
        "ДЗІКАЕ ПАЛЯВАННЕ КАРАЛЯ СТАХА.................3" + chr(10)
        + "СІВАЯ ЛЕГЕНДА.............................. 178" + chr(10)
        + "ЛАДДЗЯ РОСПАЧЫ ............................ 241" + chr(10)
        + "ЛІСЦЕ КАШТАНАЎ............................. 380"
    )
    items = normalize_content_list(sample)
    assert all(not it["is_separator"] for it in items)
    by_title = {it["title"]: it for it in items}
    assert "СІВАЯ ЛЕГЕНДА" in by_title
    assert by_title["СІВАЯ ЛЕГЕНДА"]["pages"] == "178"
    assert by_title["ЛІСЦЕ КАШТАНАЎ"]["pages"] == "380"
    # никакого наследования — авторских секций в книге нет
    assert all(not it.get("author_inherited") for it in items)



def test_guess_work_lang():
    from livelib_compare.domain.normalization import guess_work_lang

    # белорусские ў/і однозначно маркируют язык; остальное — русский дефолт
    assert guess_work_lang("Васіль Быкаў", "Пакахай мяне") == "be"
    assert guess_work_lang("", "СІВАЯ ЛЕГЕНДА") == "be"
    assert guess_work_lang("Лев Толстой", "Война и мир") == "ru"
    assert guess_work_lang("Іван Навуменка") == "be"


def test_new_work_fields_present():
    items = normalize_content_list("Васіль Быкаў. Пакахай мяне, салдацік")
    it = items[0]
    # поля нового произведения присутствуют у каждой строки: переключение
    # типа в UI не должно требовать дополнительного обогащения данных
    assert it["is_new_work"] is False
    assert it["work_form"] == ""
    assert it["work_lang"] == "be"


def test_new_work_enrich_suppresses_premod():
    """Решение «создать новое» сильнее результатов поиска: ни найденный
    вариант, ни его отсутствие не превращают строку в существующее
    произведение или текст при заполнении."""
    import sys

    sys.path.insert(0, "Base")
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    items = [
        {
            "search_title": "Пакахай мяне",
            "is_new_work": True,
            "is_work": False,
            "work_id": "12345",
        }
    ]
    premod = [{"best_match": {"value": "999", "text": "чужое"}, "searched": True}]
    out = enrich_items_with_premod(items, premod)
    assert "_premod_value" not in out[0]
    assert "_force_text" not in out[0]
    # и без premod_results work_id не подхватывается для новых произведений
    out2 = enrich_items_with_premod(items, [])
    assert "_premod_value" not in out2[0]
    # обычные произведения не пострадали
    items3 = [dict(items[0], is_new_work=False, is_work=True)]
    out3 = enrich_items_with_premod(items3, [])
    assert out3[0].get("_premod_value") == "12345"
