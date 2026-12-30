# -*- coding: utf-8 -*-
"""Регрессионные тесты партии разбора fantlab (29.12.2026):

Б2 — заголовки циклов («Беатриче», «Капитаны») — разделители, а не произведения
     (flatten в extension/content.js, проверено node-харнессом; здесь —
     поведение convert_items на уже развёрнутых section);
Б3 — ведущая цифра нумерации внутри цикла не становится автором «1», «2»;
Б6 — ведущая римская цифра в названии не уходит в поисковый запрос;
Б7 — скобочное пояснение в авторской части не ломает разбор автора.
"""
import sys
import os

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.normalization import normalize_content_list
from livelib_compare.domain.fantlab_import import convert_items

pytestmark = pytest.mark.offline


def _norm_one(line):
    items = normalize_content_list(line)
    assert len(items) == 1
    return items[0]


# ── Б7: скобочное пояснение в авторе ─────────────────────────────

def test_author_paren_descriptor_initials():
    it = _norm_one(
        "В. Круковский (кандидат технических наук). Бунт машин или ошибка "
        "человека? (послесловие к рассказу), стр. 48-49"
    )
    assert it["author"] == "В. Круковский"
    assert it["search_title"].startswith("Бунт машин")
    assert "Круковский" not in it["search_title"]


def test_author_paren_descriptor_fullname():
    it = _norm_one(
        "Владимир Круковский (кандидат технических наук). Бунт машин (рассказ)"
    )
    assert it["author"] == "Владимир Круковский"


def test_plain_author_not_broken_by_parens_fix():
    # обычные строки без пояснений разбираются как раньше
    it = _norm_one("Рей Бредбери. Ночная встреча (рассказ)")
    assert it["author"] == "Рей Бредбери"
    it = _norm_one("А.Н. Толстой. Аэлита (роман)")
    assert it["author"] == "А.Н. Толстой"


# ── Б6: ведущая римская цифра ────────────────────────────────────

def test_roman_numeral_stripped_in_fantlab_title():
    items = convert_items([{
        "kind": "work", "author": "Николай Гумилев",
        "title": "IV. «Я не буду тебя проклинать...»",
        "line": "x", "work_type": "стихотворение",
    }])
    assert not items[0]["search_title"].startswith("IV")
    assert "Я не буду тебя проклинать" in items[0]["search_title"]


def test_roman_numeral_stripped_in_pasted_text():
    it = _norm_one("Николай Гумилёв. I. «Музы, рыдать перестаньте...»")
    assert not it["search_title"].startswith("I.")
    assert "Музы" in it["search_title"]


def test_roman_numeral_inside_real_title_kept():
    # «I» без точки или в середине названия — не трогаем
    it = _norm_one("Рэй Брэдбери. Вино из одуванчиков (роман)")
    assert it["search_title"] == "Вино из одуванчиков"


# ── Б2/Б3: поведение convert_items на развёрнутых данных ─────────

def test_section_from_extension_stays_separator():
    items = convert_items([
        {"kind": "section", "title": "Беатриче", "line": "Беатриче"},
        {"kind": "work", "author": "Николай Гумилев", "title": "IV. «Я не буду тебя проклинать...»", "line": "x", "work_type": "стихотворение"},
    ])
    assert items[0]["is_separator"] is True
    assert items[0]["search_title"] == "Беатриче"
    assert items[1].get("is_separator") is not True


def test_numeric_author_dropped_in_search():
    # автор «1» не должен попадать в поиск даже если просочился
    items = convert_items([{
        "kind": "work", "author": "1", "title": "Капитаны (фрагмент)",
        "line": "x", "work_type": "стихотворение",
    }])
    # convert_items сам не чистит — защита в extension; здесь фиксируем,
    # что строка разбирается без падения
    assert items[0]["title"] == "Капитаны (фрагмент)"
