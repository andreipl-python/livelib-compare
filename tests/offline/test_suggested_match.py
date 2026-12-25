# -*- coding: utf-8 -*-
"""Средний кандидат премодерации (24.12.2026, edition263719).

Автор совпал, название — частично: раньше такой вариант прятался в
«Отвергнутые варианты» наравне с явным мусором, и архивариус мог его
пропустить. Теперь подставляется сразу с пометкой suggested (жёлтый
бейдж «Средняя — проверьте»), но только при общем слове в названии —
иначе любое произведение того же автора стало бы «средним».
"""
import sys
from pathlib import Path
from queue import Queue

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.application.content_workflows import _search_item_cascade
from livelib_compare.domain.fantlab_import import convert_items

pytestmark = pytest.mark.offline


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    from livelib_compare.infrastructure import match_cache as mc

    class _Empty:
        def get(self, *a, **kw):
            return None

    monkeypatch.setattr(mc, "get_match_cache", lambda: _Empty())


def _run(options, title, alt=""):
    def fake_searchwork(query, session, log_queue=None):
        return [dict(o) for o in options], len(options)

    return _search_item_cascade(
        None, fake_searchwork, title, title, "Гумилев", "", alt, None, Queue(),
        strict_author=True, full_author="Н.С. Гумилев",
    )


def test_partial_title_same_author_is_suggested():
    opts = [{"value": "w1", "text": "Николай Гумилёв. «Зачем они ко мне собрались, думы...» , стихотворение"}]
    _all, best = _run(opts, "Думы", alt="Думы («Зачем они ко мне собрались, думы...»)")
    assert best is not None and best["value"] == "w1"
    assert best["suggested"] is True


def test_other_poem_same_author_not_suggested():
    opts = [{"value": "w2", "text": "Николай Гумилёв. «Каракалла» , стихотворение"}]
    _all, best = _run(opts, "Императору")
    assert best is None


def test_confident_match_not_marked_suggested():
    opts = [{"value": "w3", "text": "Николай Гумилёв. «Императору» , стихотворение"}]
    _all, best = _run(opts, "Императору")
    assert best["value"] == "w3"
    assert not best.get("suggested")


def test_extension_incipit_goes_to_alt_search():
    """«Императору («Призрак…»)» с fantlab: поиск по основному названию,
    как у вставленного текста; полное название — запасной запрос."""
    t = "Императору («Призрак какой-то неведомой силы...»)"
    it = convert_items([{"kind": "work", "author": "Н.С. Гумилев", "title": t, "line": t}])[0]
    assert it["search_title"] == "Императору"
    assert it["score_title"] == "Императору"
    assert it["search_alt"] == t
    assert it["title"] == t
