# -*- coding: utf-8 -*-
"""Политика скобок в именах авторов — решение В3 (31.12.2026):
должности/годы отрезаются, вариант имени «(Шарль)» отрезается, отчество
«(Ларионович)» сохраняется, атрибуция «(X, литературная обработка)»
выносится в соавторы через запятую."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.fantlab_import import _clean_author

pytestmark = pytest.mark.offline


def test_position_and_years_stripped():
    assert _clean_author(
        "Владимир Крючков, председатель КГБ СССР (1988—1991 гг.)"
    ) == "Владимир Крючков"


def test_language_variant_stripped():
    assert _clean_author("Карл (Шарль) Орлеанский") == "Карл Орлеанский"


def test_patronymic_paren_kept():
    assert _clean_author(
        "Михаил (Ларионович) Михайлов"
    ) == "Михаил (Ларионович) Михайлов"


def test_coauthor_attribution_extracted():
    assert _clean_author(
        "Бетси Спайгельман Файн (Джордж Алек Эффинджер, литературная обработка)"
    ) == "Бетси Спайгельман Файн, Джордж Алек Эффинджер"


def test_attribution_note_stripped():
    assert _clean_author(
        "Патрик Ло Брутто (Приписывалось Артуру Стэнли Джефферсону)"
    ) == "Патрик Ло Брутто"


def test_particle_names_untouched():
    assert _clean_author("Лин Картер и Л. Спрэг де Камп") == "Лин Картер и Л. Спрэг де Камп"
    assert _clean_author("аль-Мутанабби") == "аль-Мутанабби"


def test_multi_author_list_untouched():
    a = "Генри Лайон Олди, Андрей Валентинов, Марина и Сергей Дяченко"
    assert _clean_author(a) == a


def test_plain_author_untouched():
    assert _clean_author("Дэн Симмонс") == "Дэн Симмонс"
