# -*- coding: utf-8 -*-
"""Ф4 (29.12.2026): кэш проставленных языков произведений.

Произведение, чьи язык и язык оригинала программа уже записала раньше,
не требует браузерного захода в карточку при повторном появлении в других
книгах — если в этой книге заданы те же значения и нет других поводов
(форма, сверка автора/переводчика, переименование).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

from livelib_compare.application.fill_report import FillReport
from livelib_compare.infrastructure.work_lang_cache import WorkLangCache

pytestmark = pytest.mark.offline


@pytest.fixture
def cache(tmp_path, monkeypatch):
    instance = WorkLangCache(str(tmp_path / "c.json"))
    monkeypatch.setattr(
        "livelib_compare.infrastructure.work_lang_cache.get_work_lang_cache",
        lambda: instance,
    )
    # импорт внутри функции — подменяем и в точке использования
    import livelib_compare.infrastructure.work_lang_cache as mod
    monkeypatch.setattr(mod, "get_work_lang_cache", lambda: instance)
    return instance


def _report(item):
    rep = FillReport("fill", [item])
    row = {"content_id": "1", "title": item["title"], "work_id": "555",
           "pages": "", "author": item.get("author", "")}
    rep.set_existing([row])
    rep.match(0, row)
    rep.done(0, "kept", work_id="555")
    return rep, row


def _item(**over):
    base = {"title": "Ночная встреча", "search_title": "Ночная встреча",
            "author": "Рэй Брэдбери", "work_lang": "ru"}
    base.update(over)
    return base


def test_cache_hit_skips_card_entry(cache):
    # сигнатура запроса, как её пишет update_work_card (1.1.2027): у
    # непереводного произведения без явного оригинала эффективный оригинал —
    # язык произведения. Инцидент 30.12.2026: кэш писал эффективное значение,
    # сравнивал сырое — «ru» против пустого, промах навсегда
    cache.put("555", "ru", "ru")
    rep, row = _report(_item())
    assert rep.card_targets([row]) == []


def test_cache_miss_enters_card(cache):
    cache.put("555", "ru", "en")  # другой язык оригинала
    rep, row = _report(_item())
    assert len(rep.card_targets([row])) == 1


def test_no_cache_enters_card(cache):
    rep, row = _report(_item())
    assert len(rep.card_targets([row])) == 1


def test_manual_lang_choice_matching_cache_skips(cache):
    # ручной выбор, подтверждённый кэшем: значения уже записаны — заходить
    # незачем (1.1.2027, замечание архивариуса о вечных заходах)
    cache.put("555", "ru", "ru")
    rep, row = _report(_item(_lang_touched=True))
    assert rep.card_targets([row]) == []


def test_manual_lang_choice_mismatch_enters(cache):
    # ручной выбор, расходящийся с кэшем, — заход и перезапись
    cache.put("555", "ru", "ru")
    rep, row = _report(_item(_lang_touched=True, work_lang="en", orig_lang="en", translator="X"))
    assert len(rep.card_targets([row])) == 1


def test_other_reasons_still_enter(cache):
    cache.put("555", "ru", "ru")
    rep, row = _report(_item(_rename={"from": "Ночная встреча", "to": "Ночная встреча (рассказ)"}, _premod_value="555"))
    targets = rep.card_targets([row])
    assert len(targets) == 1


def test_created_never_skipped(cache):
    cache.put("555", "ru", "ru")
    rep = FillReport("fill", [_item()])
    rep.done(0, "created", work_id="555")
    # свежесозданная карточка — заход всегда
    assert len(rep.card_targets([])) >= 1


def test_cache_roundtrip(tmp_path):
    c = WorkLangCache(str(tmp_path / "x.json"))
    c.put("1", "ru", "en")
    assert WorkLangCache(str(tmp_path / "x.json")).get("1") == {"lang": "ru", "original": "en"}
    assert c.get("absent") is None
