"""Названия стихотворений с первой строкой: сравнение, поиск, запись."""

import queue

import pytest

from livelib_compare.application import content_workflows
from livelib_compare.application.fill_report import FillReport
from livelib_compare.domain.poem_titles import classify_card, split_poem_title
from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

pytestmark = pytest.mark.offline

FULL = "Юдифь («Какой мудрейшею из мудрых пифий...»)"
AUTHOR = "Николай Гумилёв"


@pytest.mark.parametrize("title, expected", [
    (FULL, ("Юдифь", "Какой мудрейшею из мудрых пифий...")),
    ('Юдифь ("Какой мудрейшею из мудрых")', ("Юдифь", "Какой мудрейшею из мудрых")),
    ("К*** («Если встретишь меня, не узнаешь!..»)", ("К***", "Если встретишь меня, не узнаешь!..")),
    ("Игра (драматическая сцена)", None),
    ("Глава («Дубровский»)", None),
    ("«Какой мудрейшею из мудрых пифий...»", None),
    ("Юдифь", None),
])
def test_split(title, expected):
    assert split_poem_title(title) == expected


@pytest.mark.parametrize("card, kind", [
    ("Юдифь", "name"),
    (FULL, "full"),
    ("Юдифь («Какой мудрейшею...»)", "full"),
    ("Юдифь («Совсем другая строка...»)", "namesake"),
    ("«Какой мудрейшею из мудрых пифий...»", "line"),
    ("(«Какой мудрейшею из мудрых пифий...»)", "line"),
    ("Какой мудрейшею из мудрых", "line"),
    ("Какой", ""),
    ("Юдифь вторая («Какой мудрейшею из мудрых пифий...»)", ""),
    ("Юдифь и Олоферн", ""),
])
def test_classify(card, kind):
    assert classify_card(card, "Юдифь", "Какой мудрейшею из мудрых пифий...") == kind


def _opt(title, value, author=AUTHOR):
    return {"text": f"{author}. «{title}» , стихотворение", "value": value}


def _run(monkeypatch, answers, options=(), best=None):
    monkeypatch.setattr("time.sleep", lambda _s: None)
    asked = []

    def searchwork(query, _session, max_options=8, log_queue=None):
        asked.append(query)
        found = next((v for k, v in answers.items() if k in query), [])
        return found, len(found)

    result = content_workflows._poem_check(
        None, searchwork, FULL, list(options), best, "Гумилёв", AUTHOR, queue.Queue()
    )
    return result, asked


def test_first_line_card_becomes_best_when_nothing_else_found(monkeypatch):
    (best, poem), _ = _run(monkeypatch, {"мудрейшею": [_opt("Какой мудрейшею из мудрых пифий", "7")]})
    assert best["value"] == "7"
    assert poem["title"] == FULL and poem["complete"]
    assert [c["kind"] for c in poem["cards"]] == ["line"]


def test_duplicate_and_namesake_are_collected(monkeypatch):
    bare = {**_opt("Юдифь", "1"), "score": 1500}
    (best, poem), asked = _run(monkeypatch, {
        "мудрейшею": [_opt("Какой мудрейшею из мудрых пифий", "7")],
        "Юдифь": [_opt("Юдифь", "1"), _opt("Юдифь", "2"), _opt("Юдифь", "3", "Анна Ахматова")],
    }, [bare], bare)
    assert best is bare and len(asked) == 3  # строка с автором + без автора (1.1.2027) + название
    assert {c["value"]: c["kind"] for c in poem["cards"]} == {"1": "name", "7": "line", "2": "name"}


def test_failed_check_keeps_found_work(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _s: None)

    def broken(*_a, **_k):
        raise RuntimeError("404")

    bare = _opt("Юдифь", "1")
    assert content_workflows._poem_check(
        None, broken, FULL, [bare], bare, "Гумилёв", AUTHOR, queue.Queue()
    ) == (bare, None)


def _item(**over):
    return enrich_items_with_premod(
        [{"title": FULL, "search_title": "Юдифь", "author": AUTHOR, **over}],
        [{"best_match": {"value": "555", "text": "x"}, "searched": True,
          "rename": {"from": "Юдифь", "to": FULL},
          "check_cards": [{"title": "Какой мудрейшею", "value": "7", "kind": "line"}, {"title": "x", "value": "bad", "kind": "line"}]}],
    )[0]


def _report(item, work_id="555"):
    rep = FillReport("fill", [item])
    row = {"content_id": "1", "title": "Юдифь", "work_id": work_id, "pages": "", "author": AUTHOR}
    rep.set_existing([row])
    rep.match(0, row)
    rep.done(0, "kept", work_id=work_id)
    return rep, row


def test_rename_reaches_card_even_if_saved_before():
    rep, row = _report(_item())
    # 29.12.2026: rename в card_targets — dict {from, to}: нестихотворные
    # переименования (кавычки-ёлочки, альтернативное название) требуют
    # сверки «от какого названия предлагали» перед записью в карточку
    assert rep.card_targets([row], saved_before={"555"})[0]["rename"]["to"] == FULL
    # на сайте стоит другое произведение — его название не трогаем
    rep, row = _report(_item(), work_id="999")
    assert rep.card_targets([row])[0]["rename"] == ""


def test_new_work_is_not_renamed_but_cards_are_shown():
    item = _item(is_new_work=True)
    assert "_rename" not in item
    assert [c["value"] for c in item["_check_cards"]] == ["7"]


def test_report_counts_titles_and_lists_cards():
    rep, _row = _report(_item())
    rep.card_done(0, {
        "status": "saved", "original": "Русский", "form_status": "", "form": "",
        "changes": [], "title_status": "replaced", "title_old": "Юдифь",
    })
    payload = rep.build()
    assert payload["titles_changed"] == 1 and payload["check_cards"] == 1
    assert payload["rows"][0]["title_changed"] is True
    assert payload["rows"][0]["check_cards"][0]["url"].endswith("/work/7")


def test_only_incomplete_cards_are_shown_and_never_renamed():
    cards = [{"title": t, "value": v, "kind": k, "to": FULL} for t, v, k in (
        ("Какой мудрейшею", "7", "line"), ("Юдифь", "8", "name"), (FULL, "9", "full"),
    )]
    item = enrich_items_with_premod(
        [{"title": FULL, "search_title": "Юдифь", "author": AUTHOR}],
        [{"best_match": {"value": "555", "text": "x"}, "check_cards": cards}],
    )[0]
    # 29.12.2026 (Ф1): полные карточки-дубликаты тоже проходят фильтр —
    # решение о показе дублей принимает premod (от двух полных и более)
    assert [(c["value"], c["kind"]) for c in item["_check_cards"]] == [("7", "line"), ("8", "name"), ("9", "full")]
    assert all("to" not in c for c in item["_check_cards"])


def test_authorless_query_rescues_nested_guillemet_card(monkeypatch):
    """1.1.2027, замечание пользователя: карточка «Сонет («Как конквистадор
    в панцире железном...»)» (вложенные ёлочки) не находится поиском LiveLib
    с фамилией автора — «Гумилёв Как конквистадор» выдаёт только вторую
    карточку с прямыми кавычками, а запрос без фамилии выдаёт обе.
    Сверка первой строки повторяется без автора, дубль виден архивариусу.
    """
    monkeypatch.setattr("time.sleep", lambda _s: None)
    asked = []

    def searchwork(query, _session, max_options=8, log_queue=None):
        asked.append(query)
        straight = _opt('Сонет ("Как конквистадор в панцире железном...")', "1007505064")
        nested = _opt('Сонет («Как конквистадор в панцире железном...»)', "1002991794")
        if "Гумилёв" in query and "онквистадор" in query:
            return [straight], 1  # каприз LiveLib: с фамилией ёлочная теряется
        if "онквистадор" in query:
            return [nested, straight], 2
        return [straight], 1

    title = 'Сонет («Как конквистадор в панцире железном...»)'
    best, poem = content_workflows._poem_check(
        None, searchwork, title, [], None, "Гумилёв", AUTHOR, queue.Queue()
    )
    values = {c["value"] for c in poem["cards"]}
    assert "1002991794" in values, f"ёлочная карточка не найдена: {values}"
    assert "1007505064" in values
    # обе полные — premod покажет fulldupe «на вид»
    kinds = [c["kind"] for c in poem["cards"] if c["value"].startswith("100")]
    assert kinds.count("full") == 2
    # безавторский запрос действительно выполнялся
    assert any("Гумилёв" not in q and "онквистадор" in q for q in asked)
