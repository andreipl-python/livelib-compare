# -*- coding: utf-8 -*-
"""Неполная выдача узкого запроса (29.12.2026, «Ночная встреча» Брэдбери).

Индекс LiveLib капризен к написанию автора: «Брэдбери Ночная встреча»
возвращал две карточки из трёх — точной с Л. Ждановым среди них не было,
а префиксная «Август 2002. Ночная встреча» набирала уверенные с виду 1836
(вхождение названия + переводчик). Каскад останавливался на первом
правдоподобном score, и точная карточка не попадала даже в отклонённые.

Фикс: опции всех запросов объединяются, а каскад продолжается, пока
победитель не является точным совпадением названия (с подтверждённым
переводчиком, если он задан).
"""
import sys
from pathlib import Path
from queue import Queue

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.application.content_workflows import _search_item_cascade

pytestmark = pytest.mark.offline

AUGUST = {"value": "1002040091", "text": "Рэй Брэдбери. «Август 2002. Ночная встреча», Л. Жданов , рассказ"}
PETROVA = {"value": "1006257793", "text": "Рэй Брэдбери. «Ночная встреча», Елена Петрова , рассказ"}
ZHDANOV = {"value": "1000910065", "text": "Рэй Брэдбери. «Ночная встреча», Лев Жданов , рассказ"}
NOISE = {"value": "1013815759", "text": "Виктор Норин. «Ночная встреча»"}


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    from livelib_compare.infrastructure import match_cache as mc

    class _Empty:
        def get(self, *a, **kw):
            return None

    monkeypatch.setattr(mc, "get_match_cache", lambda: _Empty())


def _run(by_query, title="Ночная встреча", translator="Л. Жданов"):
    queries = []

    def fake_searchwork(query, session, log_queue=None):
        queries.append(query)
        for q, opts in by_query:
            if q == query:
                return [dict(o) for o in opts], len(opts)
        return [], 0

    res = _search_item_cascade(
        None, fake_searchwork, title, title, "Брэдбери", translator, "", None,
        Queue(), strict_author=True, full_author="Рэй Брэдбери",
    )
    return res, queries


def test_exact_card_from_fallback_wins_over_prefix_title():
    """Узкий запрос: только «Август 2002» и Петрова; широкий: точная Жданов.
    Каскад обязан дойти до широкого и выбрать точную карточку."""
    by_query = [
        ("Брэдбери Ночная встреча", [AUGUST, PETROVA]),
        ("Ночная встреча", [ZHDANOV, AUGUST, PETROVA, NOISE]),
    ]
    (scored, best), queries = _run(by_query)
    assert len(queries) >= 2, "каскад обязан продолжить поиск запасными запросами"
    assert best is not None and best["value"] == "1000910065"
    # точная карточка доступна и в списке опций — архивариус видит её
    assert any(o["value"] == "1000910065" for o in scored)


def test_exact_first_query_stops_cascade():
    """Точное совпадение с переводчиком в первом же запросе — лишних нет."""
    by_query = [
        ("Брэдбери Ночная встреча", [ZHDANOV, AUGUST]),
        ("Ночная встреча", [ZHDANOV]),
    ]
    (scored, best), queries = _run(by_query)
    assert best["value"] == "1000910065"
    assert len(queries) == 1


def test_no_exact_anywhere_returns_best_available():
    """Точной карточки нет в принципе — возвращается лучший из объединённого
    пула (префиксная), а не ничего."""
    by_query = [
        ("Брэдбери Ночная встреча", [AUGUST, PETROVA]),
        ("Ночная встреча", [AUGUST, PETROVA, NOISE]),
    ]
    (scored, best), queries = _run(by_query)
    assert best is not None and best["value"] == "1002040091"


def test_translator_unconfirmed_continues_search():
    """Точное название с ЧУЖИМ переводчиком — недостаточная уверенность:
    карточка с нужным переводом может быть в следующем запросе."""
    by_query = [
        ("Брэдбери Ночная встреча", [PETROVA]),
        ("Ночная встреча", [ZHDANOV, PETROVA]),
    ]
    (scored, best), queries = _run(by_query)
    assert len(queries) >= 2
    assert best is not None and best["value"] == "1000910065"


def test_malformed_quotes_do_not_hide_exact_poem():
    """Брак разметки LiveLib («Баллада («Пять коней...»")» — лишняя кавычка
    внутри скобок) не должен прятать ни начало, ни точное название:
    карточка — то же произведение, а не «название не совпало» (Б5)."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))
    from livelib_compare.domain.scoring import (
        extract_incipit,
        score_content_option_detailed,
    )

    malformed = 'Николай Гумилёв. «Баллада («Пять коней подарил мне мой друг Люцифер...»")» , стихотворение'
    alt = "Баллада («Пять коней подарил мне мой друг Люцифер...»)"
    assert extract_incipit(malformed) == "пять коней подарил мне мой друг люцифер"
    det = score_content_option_detailed(
        malformed, "Баллада", "Гумилев", "",
        full_author="Николай Гумилев", search_alt=alt,
    )
    comp = {c: pts for c, pts, _n in det["breakdown"]}
    assert comp.get("title") == 500
    assert comp.get("incipit") == 300
