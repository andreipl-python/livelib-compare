# -*- coding: utf-8 -*-
"""Reorder: строка сайта с началом в скобках матчится с голым названием пункта.

Инцидент 28.12.2026: свежесозданные «К*** («Если встретишь меня...»)» и
«Ночью («Скоро полночь...»)» не находились при перестановке — на сайте их
название дополнено началом в скобках, а пункт списка голый. Короткое название
не проходило ни по substr (доля < 40%), ни по prefix, ни по word overlap
(«ночью» — 5 букв < 6). Итог: обе строки остались в конце содержания за
алфавитным указателем. Теперь в карте названий регистрируется и вариант
без скобочного начала.
"""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.infrastructure.content_editor_live import (
    _normalize_title_for_match,
)

pytestmark = pytest.mark.offline


def _title_map_key(site_title):
    """Воспроизводит регистрацию ключа в current_title_map (fill и update)."""
    bare = re.sub(r"\s*\(«[^»]+»\)", "", site_title)
    return _normalize_title_for_match(bare if bare != site_title else site_title)


def test_nochyu_matches_bare_title():
    site = "Ночью («Скоро полночь, свеча догорела...»)"
    src = _normalize_title_for_match("Ночью")
    assert _title_map_key(site) == src


def test_kstars_matches_bare_title():
    site = "К*** («Если встретишь меня, не узнаешь!..»)"
    src = _normalize_title_for_match("К***")
    assert _title_map_key(site) == src


def test_title_without_incipit_unchanged():
    assert _title_map_key("Гондла") == _normalize_title_for_match("Гондла")
