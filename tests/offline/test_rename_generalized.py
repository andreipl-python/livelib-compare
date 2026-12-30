# -*- coding: utf-8 -*-
"""Ф2/Ф3 (29.12.2026): переименования карточек за пределами стихотворной формы.

Ф2 — прямые кавычки "" в названии карточки → предложение заменить на ёлочки.
Ф3 — альтернативное название в скобках у источника → предложение дополнить
карточку. Backend раньше пропускал только стихотворную форму rename.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.domain.poem_titles import rename_write_allowed
from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

pytestmark = pytest.mark.offline


# ── допуск записи в карточку ─────────────────────────────────────

def test_poem_rename_still_allowed():
    assert rename_write_allowed(
        "Сон", {"from": "Сон", "to": "Сон («Застонал я от сна дурного...»)"}
    )


def test_quotes_rename_allowed_from_expected_title():
    assert rename_write_allowed(
        'Повесть о "настоящем" человеке',
        {"from": 'Повесть о "настоящем" человеке', "to": "Повесть о «настоящем» человеке"},
    )


def test_quotes_rename_rejected_when_title_changed():
    # в карточке уже не то название, от которого предлагали — не трогаем
    assert not rename_write_allowed(
        "Повесть о «настоящем» человеке. Другое",
        {"from": 'Повесть о "настоящем" человеке', "to": "Повесть о «настоящем» человеке"},
    )


def test_alt_title_rename_allowed():
    assert rename_write_allowed(
        "Портрет мужчины",
        {"from": "Портрет мужчины", "to": "Портрет мужчины (Картина в Лувре)"},
    )


def test_alt_title_rename_normalized():
    # регистр и знаки не в счёт
    assert rename_write_allowed(
        "портрет мужчины!",
        {"from": "Портрет мужчины", "to": "Портрет мужчины (Картина в Лувре)"},
    )


def test_quotes_fix_on_poem_shaped_title_allowed():
    # 2.1.2027, замечание пользователя: полная карточка стихотворения с
    # прямыми кавычками — «Заклинание("Юный маг...")» Гумилёва. Цель фикса
    # кавычек сама разбирается как стихотворное название, и стихотворная
    # ветка допуска перехватывала решение: полная карточка — не NAME/LINE,
    # запись отказывалась с обманчивым «на сайте уже другое». Допуск по «from».
    assert rename_write_allowed(
        'Заклинание("Юный маг в пурпуровом хитоне...")',
        {"from": 'Заклинание("Юный маг в пурпуровом хитоне...")',
         "to": "Заклинание(«Юный маг в пурпуровом хитоне...»)"},
    )


def test_poem_completion_rejected_for_full_namesake():
    # защита тёзок не ослабла: полная карточка ДРУГОГО стихотворения
    # с тем же названием не перезаписывается
    assert not rename_write_allowed(
        "Сон («Иная строка другого стихотворения...»)",
        {"from": "Сон", "to": "Сон («Застонал я от сна дурного...»)"},
    )


# ── пропуск rename через schemas enrich ──────────────────────────

def _enrich(rename):
    items = [{"title": "x", "author": "a"}]
    premod = [{"best_match": {"value": "100", "text": "t"}, "rename": rename}]
    out = enrich_items_with_premod(items, premod)
    return out[0].get("_rename")


def test_schemas_passes_quotes_rename():
    r = _enrich({"from": 'Повесть о "настоящем" человеке', "to": "Повесть о «настоящем» человеке"})
    assert r and r["to"] == "Повесть о «настоящем» человеке"


def test_schemas_passes_alt_title_rename():
    r = _enrich({"from": "Портрет мужчины", "to": "Портрет мужчины (Картина в Лувре)"})
    assert r and r["to"].endswith("(Картина в Лувре)")


def test_schemas_drops_empty_rename():
    assert _enrich({"from": "", "to": ""}) is None
    assert _enrich({"from": "x", "to": "x"}) is None


def test_schemas_check_cards_accept_fulldupe():
    items = [{"title": "x"}]
    premod = [{
        "best_match": {"value": "100", "text": "t"},
        "check_cards": [
            {"title": "Сонет («...»)", "value": "1002011589", "kind": "fulldupe"},
            {"title": "bad", "value": "x", "kind": "unknown"},
        ],
    }]
    out = enrich_items_with_premod(items, premod)
    kinds = [c["kind"] for c in out[0].get("_check_cards", [])]
    assert kinds == ["fulldupe"]
