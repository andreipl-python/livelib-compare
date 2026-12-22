# -*- coding: utf-8 -*-
"""Match cache — память решений Архивариуса, а не автоматики (22.12.2026).

Инцидент: ошибочное совпадение «Счастье» с «Поймай меня, Счастье!» Дмитрия
Дударева (вместо Алексея) при старом скоринге набрало 1286 и АВТОМАТИЧЕСКИ
записалось в match_cache. Кэш-хит применялся без валидации и возвращал
отвергнутое исправленным скорингом совпадение обратно.

Решение: автозаписи удалены, кэш пишется только подтверждением на экране
премодерации (source=«confirmed»); записи без пометки происхождения —
инертное наследие эпохи автокэширования.
"""
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline
from queue import Queue

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.application.content_workflows import _search_item_cascade

DMITRY = "Дмитрий Александрович Дударев. «Поймай меня, Счастье!» , повесть"


def _cascade(full_author="Алексей Дударев"):
    def fake_searchwork(query, session, log_queue=None):
        return [dict(value="w1", text=DMITRY)], 1

    return _search_item_cascade(
        None, fake_searchwork, "Счастье", "Счастье",
        "Дударев", "", "", None, Queue(),
        strict_author=False, full_author=full_author,
    )


def _fresh_cache(monkeypatch, tmp_path):
    from livelib_compare.infrastructure import match_cache as mc
    monkeypatch.setattr(mc, "_default_cache", mc.MatchCache(tmp_path / "mc.json"))
    return mc.get_match_cache()


def test_legacy_entry_without_source_is_inert(monkeypatch, tmp_path):
    """Наследие автокэширования: записи без source не воскрешают варианты."""
    cache = _fresh_cache(monkeypatch, tmp_path)
    cache.put("Счастье", "Дударев", "w1", source="auto")

    options, best = _cascade()
    assert best is None, "legacy-запись воскресила отвергнутый вариант"
    # сам вариант остаётся в options — Архивариус видит его среди отвергнутых
    assert options and options[0]["value"] == "w1"


def test_confirmed_entry_applies_despite_negative_score(monkeypatch, tmp_path):
    """Решение Архивариуса — безусловное: он часто выбирает слабые варианты.

    Даже когда скоринг отвергает вариант (здесь −514 из-за конфликта имён),
    подтверждённый вручную выбор применяется — в этом сам смысл памяти."""
    cache = _fresh_cache(monkeypatch, tmp_path)
    cache.put("Счастье", "Дударев", "w1", source="confirmed")

    options, best = _cascade()
    assert best is not None and best["value"] == "w1"
    assert best["score"] < 0, "контроль: вариант действительно отвергается скорингом"


def test_put_default_source_is_confirmed(tmp_path):
    """Записи через путь подтверждения помечаются confirmed по умолчанию."""
    from livelib_compare.infrastructure.match_cache import MatchCache
    cache = MatchCache(tmp_path / "mc.json")
    cache.put("Счастье", "Дударев", "w1")
    assert cache.get("Счастье", "Дударев") == "w1"
