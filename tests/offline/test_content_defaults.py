# -*- coding: utf-8 -*-
"""Предзаполнение формы и языка новых произведений (22.12.2026):
наследование формы от секционных ключей и голосование языка большинством —
минимум кликов архивариуса в премодерации."""

import pytest

from livelib_compare.domain.normalization import (
    apply_content_defaults,
    normalize_content_list,
)

pytestmark = pytest.mark.offline


def _item(title, original=None, sep=False, author=""):
    return {
        "original": original if original is not None else title,
        "title": title,
        "author": author,
        "is_separator": sep,
        "work_form": "",
        "work_lang": "ru",
    }


# ── форма от секционных ключей ──

def test_form_inherited_from_belarusian_section():
    items = [
        _item("АПОВЕСЦІ"),
        _item("Снежань"),
        _item("Мост"),
        _item("АПАВЯДАННІ"),
        _item("Кацюша"),
    ]
    apply_content_defaults(items)
    # строка-ключ формы не хранит, повесть у двух первых, рассказ после смены секции
    assert items[0]["work_form"] == ""
    assert items[1]["work_form"] == "6"
    assert items[2]["work_form"] == "6"
    assert items[3]["work_form"] == ""
    assert items[4]["work_form"] == "8"


def test_form_inherited_from_russian_section_with_colon():
    items = [
        _item("Рассказы:"),
        _item("Мост"),
    ]
    apply_content_defaults(items)
    assert items[1]["work_form"] == "8"


def test_form_empty_without_section_keywords():
    items = [_item("Снежань"), _item("Мост")]
    apply_content_defaults(items)
    assert items[0]["work_form"] == ""
    assert items[1]["work_form"] == ""


def test_form_poetry_and_tales():
    items = [
        _item("Вершы"),
        _item("Зычны крык душы"),
        _item("Казкі"),
        _item("Пра ворага"),
    ]
    apply_content_defaults(items)
    assert items[1]["work_form"] == "15"
    assert items[3]["work_form"] == "20"


# ── язык: голосование большинством ──

def test_lang_undecided_inherits_belarusian_majority():
    items = [
        _item("Вайна каля Цітавай копанкі"),   # і — be маркер
        _item("Развітанне ў Кавальцах"),       # ў, і — be маркер
        _item("Мост"),                          # без маркеров
        _item("Кацюша"),                        # без маркеров
    ]
    apply_content_defaults(items)
    assert items[0]["work_lang"] == "be"
    assert items[1]["work_lang"] == "be"
    # «Мост» и «Кацюша» — ни и, ни ў/і: наследуют большинство
    assert items[2]["work_lang"] == "be"
    assert items[3]["work_lang"] == "be"


def test_lang_russian_evidence_wins_over_be_majority():
    """Строка с русскими маркерами не наследует be большинства — собственное
    свидетельство сильнее (переводные вкрапления в белорусском сборнике)."""
    items = [
        _item("Вайна каля Цітавай копанкі"),
        _item("Развітанне ў Кавальцах"),
        _item("Жизнь и судьба"),  # и — ru маркер
    ]
    apply_content_defaults(items)
    assert items[2]["work_lang"] == "ru"


def test_lang_no_evidence_falls_to_ru_without_setting():
    items = [_item("Мост"), _item("Кацюша")]
    apply_content_defaults(items)
    assert items[0]["work_lang"] == "ru"


def test_lang_global_setting_used_when_no_evidence(monkeypatch):
    """Настройка архивариуса — запасной дефолт, когда голосование немое."""
    import config

    monkeypatch.setattr(
        config, "load_settings", lambda: {"default_work_lang": "be"}
    )
    items = [_item("Мост"), _item("Кацюша")]
    apply_content_defaults(items)
    assert items[0]["work_lang"] == "be"


def test_lang_majority_beats_global_setting(monkeypatch):
    """Свидетельства списка сильнее глобальной настройки: русская книга
    остаётся русской, даже если дефолт — белорусский."""
    import config

    monkeypatch.setattr(
        config, "load_settings", lambda: {"default_work_lang": "be"}
    )
    items = [
        _item("Жизнь и судьба"),
        _item("Война и мир"),
        _item("Мост"),
    ]
    apply_content_defaults(items)
    assert items[2]["work_lang"] == "ru"


# ── сквозной разбор реального содержания ──

def test_end_to_end_incident_book_content():
    """Содержание Тома 1 Навуменки: секции задают формы, язык — белорусский
    у всех, включая строки без маркеров."""
    raw = (
        "АПОВЕСЦІ\n"
        "Снежань..............27\n"
        "Мой сябар Пятрусь....55\n"
        "АПАВЯДАННІ\n"
        "Вераніка.............190\n"
        "Мост.................200\n"
    )
    items = normalize_content_list(raw)
    by_title = {i["title"]: i for i in items if not i.get("is_separator")}
    assert by_title["Снежань"]["work_form"] == "6"
    assert by_title["Мой сябар Пятрусь"]["work_form"] == "6"
    assert by_title["Вераніка"]["work_form"] == "8"
    assert by_title["Вераніка"]["work_lang"] == "be"
    # «Мост» — без единого маркера, но наследует большинство сборника
    assert by_title["Мост"]["work_lang"] == "be"
