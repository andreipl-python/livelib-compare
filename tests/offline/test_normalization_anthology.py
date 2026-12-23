# -*- coding: utf-8 -*-
"""Разбор оглавлений многоавторских сборников.

Регрессионный полигон — реальное оглавление детского сборника (формат
«Автор. Название (жанр), с. NN-NN»), на котором разбор массово ломался:
страницы оставались в поисковом запросе, отчество «П.» съедалось как
пометка переводчика, формат «Имя О. Фамилия» не распознавался.
"""

import pytest

from text_processing import normalize_content_list

pytestmark = pytest.mark.offline


def _single(text):
    items = normalize_content_list(text)
    assert len(items) == 1
    return items[0]


@pytest.mark.parametrize(
    ("raw", "author", "search", "pages"),
    [
        (
            "Лев Кассиль. Бумбараш зовет на сбор (приложение), с.4-6",
            "Лев Кассиль",
            "Бумбараш зовет на сбор",
            "4-6",
        ),
        (
            "Яков Аким. История глиняной дудочки (рассказ), с. 9-10",
            "Яков Аким",
            "История глиняной дудочки",
            "9-10",
        ),
        (
            "Сергей П. Алексеев. Шифра (микрорассказ), с. 13",
            "Сергей П. Алексеев",
            "Шифра",
            "13",
        ),
        (
            "Сергей П. Алексеев. Валерик и Петька (отрывок), с. 15-22",
            "Сергей П. Алексеев",
            "Валерик и Петька",
            "15-22",
        ),
        (
            "Сергей Ф. Антонов. Вредный жук (рассказ), с. 25-28",
            "Сергей Ф. Антонов",
            "Вредный жук",
            "25-28",
        ),
        (
            "Агния Барто. Телепатия (стихотворение), с. 46",
            "Агния Барто",
            "Телепатия",
            "46",
        ),
    ],
)
def test_anthology_lines_parse_clean(raw, author, search, pages):
    item = _single(raw)
    assert item["author"] == author
    assert item["search_title"] == search
    assert item["pages"] == pages
    assert item["translator"] == ""
    assert item["warnings"] == []


def test_patronymic_initial_is_not_a_translator_note():
    """«П.» в отчестве — не пометка перевода: регрессия потери данных,
    при которой от строки оставалось только имя «Сергей», а фамилия
    автора уезжала в поле переводчика."""
    item = _single("Сергей П. Алексеев. Шифра (рассказ), с. 13")
    assert item["translator"] == ""
    assert item["author"] == "Сергей П. Алексеев"
    assert item["search_title"] != "Сергей"


def test_real_translator_still_extracted():
    item = _single("Сонет. Перевод Л. Шапиро")
    assert item["translator"] == "Л. Шапиро"
    assert item["search_title"] == "Сонет"


def test_full_name_translator_male():
    """«Перевод Евгения Мозолькова» — полное имя в родительном падеже:
    обе части переводятся в именительный, фамилия не теряется
    (инцидент 22.12.2026 — захватывалось только имя «Евгения»)."""
    item = _single("Трое из зеленой будки. Перевод Евгения Мозолькова ....3")
    assert item["translator"] == "Евгений Мозольков"
    assert item["search_title"] == "Трое из зеленой будки"
    assert item["pages"] == "3"


def test_full_name_translator_female():
    item = _single("Трепет дубовой листвы. Перевод Катерины Добровольской ...132")
    assert item["translator"] == "Катерина Добровольская"
    assert item["search_title"] == "Трепет дубовой листвы"


def test_full_name_translator_ressed():
    item = _single("За грибами. Перевод Василия Бароновского....150")
    assert item["translator"] == "Василий Бароновский"


def test_unknown_translator_not_extracted():
    """«Перевод неизвестного» — нет персоналии, поле остаётся пустым."""
    item = _single("Солдаты вернулись. Перевод неизвестного......153")
    assert item["translator"] == ""
    assert item["search_title"] == "Солдаты вернулись"


def test_surname_only_translator_still_works():
    """Одиночная фамилия без имени — прежнее поведение не ломается."""
    item = _single("Сонет. Перевод Мозолькова")
    assert item["translator"] == "Мозольков"


def test_single_page_not_half_eaten():
    """«с. 46» извлекается целиком: раньше trailing-page regex съедал
    только «. 46», оставляя мусор «Телепатия, с» в поисковом запросе."""
    item = _single("Агния Барто. Телепатия (стихотворение), с. 46")
    assert item["search_title"] == "Телепатия"
    assert item["pages"] == "46"


def test_pages_range_with_spaces_normalized():
    item = _single("Яков Аким. В путь (рассказ), с. 21 – 23")
    assert item["pages"] == "21-23"


def test_legacy_str_format_also_captured():
    item = _single("В дороге, стр. 21-23")
    assert item["pages"] == "21-23"
    assert item["search_title"] == "В дороге"


def test_latin_c_from_ocr_accepted():
    """FineReader подменяет кириллическую «с» латинской «c»."""
    item = _single("Яков Аким. В путь (рассказ), c. 9-10")
    assert item["pages"] == "9-10"


def test_dot_leader_trailing_number_extracted_as_pages():
    """«В дороге .... 23» — цифра после точечных лидеров это страница
    в сборнике (FineReader-формат, 21.12.2026): извлекается в pages
    и вычищается из запроса. Ранее консервативно отбрасывалась —
    поведение изменено осознанно."""
    item = _single("В дороге .... 23")
    assert item["search_title"] == "В дороге"
    assert item["pages"] == "23"


def test_fantlab_form_tag_with_translator_tail_not_in_title():
    """Инцидент 23.12.2026 («Полесские были», fantlab edition312551):
    «(повесть, перевод А. Чесноковой)» — после вырезания переводчика от
    скобки оставалось незакрытое «(повесть,», и оно уезжало в название
    созданного произведения («Соль (рассказ,»). Инициал переводчика
    терялся, а явная помета «рассказ» проигрывала секционной «Повести»."""
    from text_processing import normalize_content_list

    items = normalize_content_list(
        "Повести\n"
        "Борис Саченко. Пока не рассвело (повесть, перевод А. Чесноковой), стр. 4-76\n"
        "Полесские были\n"
        "Борис Саченко. Соль (рассказ, перевод А. Чесноковой), стр. 296-316\n"
        "Борис Саченко. «Аглицкая» сталь (повесть, перевод А. Чесноковой), стр. 382-436"
    )
    by_title = {it["search_title"]: it for it in items}
    first = by_title["Пока не рассвело"]
    assert first["title"] == "Пока не рассвело"
    assert first["translator"] == "А. Чеснокова"
    assert first["pages"] == "4-76"
    salt = by_title["Соль"]
    assert salt["title"] == "Соль"
    # явная помета строки сильнее секционного наследования от «Повести»
    from livelib_compare.domain.normalization import FORM_WORD_TO_ID

    assert salt["work_form"] == FORM_WORD_TO_ID["рассказ"]
    assert by_title["Аглицкая"]["title"] == "«Аглицкая» сталь"
