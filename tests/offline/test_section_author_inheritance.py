# -*- coding: utf-8 -*-
"""Тематические разделы — не авторы (1.1.2027, скриншот пользователя):
«РАССКАЗЫ О ЖИВОТНЫХ» у Житкова наследовался как автор произведений.
Персональные caps-секции («ВЛАДИМИР СОЛОВЬЕВ») наследуются по-прежнему."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.normalization import normalize_content_list

pytestmark = pytest.mark.offline


def _by_title(items, title_start):
    return next(it for it in items if (it.get("search_title") or "").startswith(title_start))


def test_thematic_section_not_inherited():
    items = normalize_content_list(
        "РАССКАЗЫ О ЖИВОТНЫХ\n"
        "Галка...................................7\n"
        "Вечер...................................9"
    )
    assert not _by_title(items, "Галка")["author"]
    assert not _by_title(items, "Вечер")["author"]


def test_adjective_plural_section_not_inherited():
    items = normalize_content_list(
        "МОРСКИЕ ИСТОРИИ\n"
        "На воде..............................102"
    )
    assert not _by_title(items, "На воде")["author"]


def test_what_section_not_inherited():
    items = normalize_content_list(
        "ЧТО БЫВАЛО\n"
        "Храбрость............................221"
    )
    assert not _by_title(items, "Храбрость")["author"]


def test_caps_person_section_still_inherited():
    items = normalize_content_list(
        "ВЛАДИМИР СОЛОВЬЕВ\n"
        "Туман...............................25"
    )
    it = _by_title(items, "Туман")
    assert it["author"] == "Владимир Соловьев"
    assert it.get("author_inherited")


def test_inheritance_switches_at_next_author():
    items = normalize_content_list(
        "ВЛАДИМИР СОЛОВЬЕВ\n"
        "Туман...............................25\n"
        "ИВАН БУНИН\n"
        "Сосна...............................30"
    )
    assert _by_title(items, "Туман")["author"] == "Владимир Соловьев"
    assert _by_title(items, "Сосна")["author"] == "Иван Бунин"


def test_thematic_section_resets_inheritance():
    items = normalize_content_list(
        "ВЛАДИМИР СОЛОВЬЕВ\n"
        "Туман...............................25\n"
        "РАССКАЗЫ О ЖИВОТНЫХ\n"
        "Галка................................7"
    )
    assert not _by_title(items, "Галка")["author"]
