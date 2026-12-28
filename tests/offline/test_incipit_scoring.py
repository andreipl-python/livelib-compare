# -*- coding: utf-8 -*-
"""Начало стихотворения в скобках и инициалы автора (24.12.2026, edition263719).

Два дефекта одного импорта:
1. Лев Гумилёв попадал в «сомнительные» у произведений Николая: фамилия
   совпала (+1000), а сверить имя не удавалось — у пунктов академического
   собрания автор записан инициалами «Н.С. Гумилев», и такая запись считалась
   неинформативной. Первая буква информативна: Л ≠ Н.
2. Одноимённые стихотворения с разным началом в скобках скорились одинаково
   («Выбор («Созидающий башню сорвется...»)» vs «Выбор («И разворошенное
   море...»)» — разные стихотворения), а вариант с началом проигрывал голому
   из-за несрабатывания точного совпадения. Теперь: совпавшее начало —
   решающий бонус, разное начало — отклонение, поиск идёт от полного
   названия к сужению.
"""
import sys
from pathlib import Path
from queue import Queue

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "Base"))

from livelib_compare.application.content_workflows import _search_item_cascade
from livelib_compare.domain.scoring import (
    extract_incipit,
    first_name_conflict,
    is_suggestion,
    score_content_option,
)

pytestmark = pytest.mark.offline

ALT = "Выбор («Созидающий башню сорвется...»)"
T_CORRECT = "Николай Гумилёв. «Выбор («Созидающий башню сорвется...»)», стихотворение"
T_WRONG = "Николай Гумилёв. «Выбор («И разворошенное море...»)», стихотворение"
T_BARE = "Николай Гумилёв. «Выбор», стихотворение"


def _score(txt):
    return score_content_option(
        txt, "Выбор", "Гумилёв", full_author="Н.С. Гумилев", search_alt=ALT
    )


# --- инициалы ---

def test_initial_vs_full_name_conflict():
    assert first_name_conflict("Н.С. Гумилев", "лев гумилев. ") is True


def test_initial_vs_matching_full_name_no_conflict():
    assert first_name_conflict("Н.С. Гумилев", "николай гумилев. ") is False


def test_full_name_vs_initial_conflict():
    assert first_name_conflict("Николай Гумилёв", "л. гумилев. ") is True


def test_initial_vs_initial_same_letter_no_conflict():
    assert first_name_conflict("Н.С. Гумилев", "н. гумилев. ") is False


def test_initial_vs_initial_different_letter_conflict():
    assert first_name_conflict("Н.С. Гумилев", "л.н. гумилев. ") is True


def test_lev_gumilev_not_suggested_for_nikolay():
    txt = "Лев Гумилёв. «Выбор веры»"
    sc = score_content_option(
        txt, "Выбор", "Гумилёв", full_author="Н.С. Гумилев", search_alt=ALT
    )
    assert sc < 300  # конфликт имён — ниже порога «среднего»


# --- инципит ---

def test_extract_incipit():
    assert extract_incipit(ALT) == "созидающий башню сорвется"
    assert extract_incipit("Выбор") == ""


def test_correct_incipit_beats_bare():
    assert _score(T_CORRECT) > _score(T_BARE)


def test_correct_incipit_is_high_confidence():
    assert _score(T_CORRECT) >= 1000


def test_wrong_incipit_rejected():
    assert _score(T_WRONG) < 0


def test_wrong_incipit_not_suggested():
    assert not is_suggestion(_score(T_WRONG), "Выбор", T_WRONG, ALT)


def test_bare_candidate_still_high_when_no_incipit_info():
    assert _score(T_BARE) >= 1000


def test_truncated_incipit_compatible():
    longer = "Николай Гумилёв. «Выбор («Созидающий башню сорвется наполовину...»)», стихотворение"
    assert _score(longer) >= 1000


# --- каскад: порядок запросов и выбор ---

@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    from livelib_compare.infrastructure import match_cache as mc

    class _Empty:
        def get(self, *a, **kw):
            return None

    monkeypatch.setattr(mc, "get_match_cache", lambda: _Empty())


def test_cascade_full_title_query_first():
    queries = []

    def fake_searchwork(query, session, log_queue=None):
        queries.append(query)
        return [], 0

    _search_item_cascade(
        None, fake_searchwork, "Выбор", "Выбор", "Гумилёв", "", ALT, None,
        Queue(), strict_author=True, full_author="Н.С. Гумилев",
    )
    assert queries, "каскад не выполнил ни одного запроса"
    first = queries[0]
    assert "созидающий" in first.lower(), (
        f"первым должен идти запрос по полному названию, а не суженному: {first!r}"
    )


def test_cascade_picks_correct_incipit_over_wrong():
    def fake_searchwork(query, session, log_queue=None):
        opts = [
            {"value": "w-wrong", "text": T_WRONG},
            {"value": "w-correct", "text": T_CORRECT},
        ]
        return [dict(o) for o in opts], len(opts)

    _all, best = _search_item_cascade(
        None, fake_searchwork, "Выбор", "Выбор", "Гумилёв", "", ALT, None,
        Queue(), strict_author=True, full_author="Н.С. Гумилев",
    )
    assert best is not None
    assert best["value"] == "w-correct"
    assert not best.get("suggested"), "верное начало — уверенное совпадение, не «среднее»"


def test_cascade_wrong_incipit_only_not_suggested():
    def fake_searchwork(query, session, log_queue=None):
        return [{"value": "w-wrong", "text": T_WRONG}], 1

    _all, best = _search_item_cascade(
        None, fake_searchwork, "Выбор", "Выбор", "Гумилёв", "", ALT, None,
        Queue(), strict_author=True, full_author="Н.С. Гумилев",
    )
    assert best is None or best["value"] != "w-wrong"


# --- название-по-первой-строке у кандидата (28.12.2026) ---
#
# Стихотворение без собственного названия на LiveLib именуется первой строкой
# в кавычках с многоточием: ««Я всю жизнь отдаю для великой борьбы...»».
# Скобочного начала у такого кандидата нет, и инципитная проверка молчала:
# «Борьба («Борьба одна...»)» привязывалась к чужому «Я всю жизнь отдаю...»
# с высокой уверенностью (author 1000 + слова 150), а «Ночью» — к «Перед
# ночью северной...». Первая строка в кавычках — тот же инципит, просто
# оформленный иначе: несовместимость — такое же отклонение -3000.

from livelib_compare.domain.scoring import extract_firstline_incipit

ALT_BORBA = "Борьба («Борьба одна: и там, где по холмам...»)"
T_BORBA_WRONG = "Николай Гумилёв. ««Я всю жизнь отдаю для великой борьбы...»» , стихотворение"
T_BORBA_RIGHT = "Николай Гумилёв. ««Борьба одна: и там, где по холмам...»» , стихотворение"
T_BORBA_NAMED = "Николай Гумилёв. «Борьба», стихотворение"


def _score_borba(txt):
    return score_content_option(
        txt, "Борьба", "Гумилёв", full_author="Николай Гумилев", search_alt=ALT_BORBA
    )


def test_extract_firstline_incipit():
    assert extract_firstline_incipit(T_BORBA_WRONG) == "я всю жизнь отдаю для великой борьбы"
    assert extract_firstline_incipit(T_BORBA_NAMED) == ""
    assert extract_firstline_incipit("Николай Гумилёв. «Выбор», стихотворение") == ""


def test_firstline_wrong_rejected():
    assert _score_borba(T_BORBA_WRONG) < 0


def test_firstline_right_accepted_high():
    assert _score_borba(T_BORBA_RIGHT) >= 1000


def test_firstline_named_bare_still_high():
    # у кандидата с настоящим названием первой строки не видно — нейтрально,
    # без штрафа: одноимённое может оказаться и тем, и другим
    assert _score_borba(T_BORBA_NAMED) >= 1000


def test_nochyu_firstline_wrong_rejected():
    alt = "Ночью («Скоро полночь, свеча догорела...»)"
    txt = "Николай Гумилёв. ««Перед ночью северной, короткой...»» , стихотворение"
    sc = score_content_option(
        txt, "Ночью", "Гумилёв", full_author="Николай Гумилев", search_alt=alt
    )
    assert sc < 0
