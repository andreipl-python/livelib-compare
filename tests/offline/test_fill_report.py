# -*- coding: utf-8 -*-
"""Итоговый отчёт заполнения (27.12.2026): по факту, для любого прогона.

Прежний отчёт строился по плану слияния и только когда в книге уже что-то
было: сбой или запись текстом вместо привязки выглядели «добавленными»,
а после заполнения пустой книги отчёта не было вовсе.
"""

import queue
import threading
from unittest.mock import MagicMock

import pytest

from livelib_compare.application import content_workflows
from livelib_compare.application.fill_report import FillReport
from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

pytestmark = pytest.mark.offline

BOOK = "https://www.livelib.ru/book/1002971761-pisma"


def _item(name, **over):
    return {
        "original": name, "title": name, "search_title": name, "author": "Николай Гумилёв",
        "translator": "", "is_separator": False, "is_text": False, "pages": "", **over,
    }


def _row(cid, title, work_id="", pages="", author=""):
    return {
        "content_id": cid, "title": title, "work_id": work_id, "pages": pages,
        "author": author, "is_section": not work_id,
    }


class SiteEditor:
    """Двойник редактора с содержанием сайта: добавления и удаления видны
    при повторном чтении, как на настоящей странице."""

    def __init__(self, rows=(), search=None, open_ok=True):
        self.site = list(rows)
        self.search = search or {}
        self.open_ok = open_ok
        self.book_url, self.book_title = BOOK, "Том 8. Письма"
        self.page_authors = ["Николай Гумилёв"]
        self.next_cid = 900
        self.last_refusal = ""
        self.last_create_alert = ""
        self.refuse = {}
        self.page = MagicMock()
        self.page.goto.side_effect = self._goto

    def _goto(self, url, **_kw):
        if "/content/delete/" in url:
            cid = url.rsplit("/", 1)[1]
            self.site = [r for r in self.site if r["content_id"] != cid]

    def _add(self, title, work_id="", pages=""):
        self.next_cid += 1
        self.site.append(_row(str(self.next_cid), title, work_id, pages))
        return True

    def start(self):
        return True

    def open_edit_page(self):
        return self.open_ok

    def remove_content_check(self):
        return True

    def restore_content_check(self):
        return ""

    def close(self):
        pass

    close_popup = ensure_add_popup = _clear_search_results = close

    def _wait_page_ready(self, timeout=0):
        pass

    def read_existing_rows(self):
        return [dict(r) for r in self.site]

    def read_current_cids(self):
        return [r["content_id"] for r in self.site]

    def get_filter_author(self, author):
        return author

    def search_and_score(self, title, *_a, **_k):
        best = self.search.get(title)
        self._pending = title
        return ([best] if best else []), best, ""

    def find_by_work_id(self, _wid):
        return None

    def click_option_and_save(self, value, pages=""):
        return self._add(self._pending, value, pages)

    def add_as_text(self, title, pages="", author=""):
        return self._add(title, pages=pages)

    def create_new_work(self, title, _author, pages="", **_k):
        if title in self.refuse:
            self.last_refusal = self.refuse[title]
            return False
        return self._add(title, str(7000 + self.next_cid), pages)

    def update_work_card(self, work_id, **kwargs):
        self.cards = getattr(self, "cards", [])
        self.cards.append((work_id, kwargs))
        return {"status": "saved", "detail": "", "lang": "Русский", "original": "Русский",
                "form_status": "added" if kwargs["genre_id"] else "",
                "form": "пьеса" if kwargs["genre_id"] else ""}

    def update_row_pages_in_place(self, cid, pages):
        for r in self.site:
            if r["content_id"] == cid:
                r["pages"] = pages
        return True


@pytest.fixture
def fill(monkeypatch):
    monkeypatch.setattr(content_workflows, "send_telegram_notification", lambda *a, **k: None)
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)

    def run(editor, works, worker="run_content_filler", **kwargs):
        monkeypatch.setattr(content_workflows, "ContentEditor", lambda *a, **k: editor)
        holder, seen = {}, []

        class Log(queue.Queue):
            def put(self, msg, *a, **k):
                if msg == "__DONE__":
                    seen.append("fill_report" in holder)
                super().put(msg, *a, **k)

        getattr(content_workflows, worker)(
            BOOK, works, Log(), holder, threading.Event(), **kwargs
        )
        # интерфейс читает результаты сразу после маркера: отчёт уже на месте
        assert seen == [True]
        return holder["fill_report"]

    return run


def _results(report):
    return [(r["title"], r["result"]) for r in report["rows"]]


def test_empty_book_gets_report_with_links(fill):
    editor = SiteEditor(search={"Капитаны": {"value": "555", "text": "Гумилёв. «Капитаны»"}})
    report = fill(editor, [
        _item("Капитаны", pages="5-7"),
        _item("Христос", title="Христос («Он идет путем...»)", is_new_work=True),
        _item("Комментарии", is_text=True),
    ])
    assert report["was_empty"] and report["verified"] and report["status"] == "ok"
    assert [r["result"] for r in report["rows"]] == ["linked", "created", "text"]
    assert report["rows"][0]["url"] == "https://www.livelib.ru/work/555"
    # номер созданного произведения известен только из контрольного чтения
    assert report["rows"][1]["url"] == "https://www.livelib.ru/work/7901"
    assert report["rows"][2]["url"] == ""
    assert report["site_total"] == 3


def test_failure_and_text_fallback_are_not_reported_as_added(fill):
    editor = SiteEditor()
    editor.refuse["Дракон"] = "сайт не принял: нет автора"
    report = fill(editor, [_item("Дракон", is_new_work=True), _item("Неведомое")])
    assert _results(report) == [("Дракон", "failed"), ("Неведомое", "text_fallback")]
    assert "нет автора" in report["rows"][0]["note"]
    assert report["attention"] == 2 and report["status"] == "attention"


def test_merge_report_has_every_kind_of_change(fill):
    editor = SiteEditor([
        _row("1", "Капитаны", "555", "5-7"),
        _row("2", "Жираф", "556", "8-9"),
        _row("3", "Лишнее", "557"),
        _row("4", "Чужое"),
        _row("5", "Озеро Чад"),
    ])
    report = fill(editor, [
        _item("Капитаны", work_id="555", pages="5-7"),
        _item("Жираф", work_id="556", pages="10-11"),
        _item("Озеро Чад", is_new_work=True),
    ], merge_payload={"decisions": {"delete_cids": ["3"]}})
    got = dict(_results(report))
    assert got == {
        "Капитаны": "kept", "Жираф": "pages", "Лишнее": "deleted",
        "Чужое": "extra", "Озеро Чад": "created",
    }
    by_title = {r["title"]: r for r in report["rows"]}
    assert (by_title["Жираф"]["old_pages"], by_title["Жираф"]["pages"]) == ("8-9", "10-11")
    assert by_title["Озеро Чад"]["previous"] == "Озеро Чад"
    assert by_title["Озеро Чад"]["url"]
    assert not report["was_empty"]


def test_update_workflow_gets_report(fill):
    editor = SiteEditor([_row("1", "Капитаны", "555"), _row("2", "Лишнее", "557")])
    report = fill(
        editor, [_item("Капитаны", work_id="555"), _item("Заметки", is_text=True)],
        worker="run_update_content",
    )
    assert sorted(_results(report)) == [
        ("Заметки", "text"), ("Капитаны", "kept"), ("Лишнее", "deleted"),
    ]


def test_report_exists_when_nothing_was_done(fill):
    report = fill(SiteEditor(open_ok=False), [_item("Капитаны")])
    assert report["status"] == "not_started" and report["rows"] == []
    stale = fill(
        SiteEditor([_row("1", "Капитаны", "555")]), [_item("Капитаны")],
        merge_payload={"state_fingerprint": [{"content_id": "9", "title": "x", "work_id": ""}]},
    )
    assert stale["status"] == "stale" and stale["rows"] == []


def test_same_titles_get_their_own_links():
    rep = FillReport("fill", [_item("Сонет"), _item("Сонет")])
    rep.done(0, "created")
    rep.done(1, "created")
    report = rep.build([_row("12", "Сонет", "72"), _row("11", "Сонет", "71")])
    assert [r["work_id"] for r in report["rows"]] == ["71", "72"]


def test_missing_on_site_is_flagged_without_guessing_a_link():
    rep = FillReport("fill", [_item("Выбор")])
    rep.done(0, "created")
    row = rep.build([_row("11", "Выбор веры", "71")])["rows"][0]
    assert row["confirmed"] is False and row["attention"] and row["url"] == ""


def test_delete_that_left_the_row_is_reported():
    old = _row("3", "Лишнее", "557")
    rep = FillReport("update", [])
    rep.set_existing([old])
    rep.removed(old)
    assert rep.build([old])["rows"][0]["result"] == "delete_failed"


def test_cancelled_rows_are_listed():
    rep = FillReport("fill", [_item("А"), _item("Б")])
    rep.done(0, "text")
    report = rep.build([_row("1", "А")], cancelled=True)
    assert report["status"] == "cancelled"
    assert [r["result"] for r in report["rows"]] == ["text", "not_done"]


def test_unconfirmed_suggestion_reaches_report():
    best = {"value": "5", "text": "x", "suggested": True}
    item = enrich_items_with_premod([_item("А")], [{"best_match": best}])[0]
    rep = FillReport("fill", [item])
    rep.done(0, "linked", work_id="5")
    row = rep.build([_row("1", "А", "5")])["rows"][0]
    assert row["attention"] and "не подтверждено" in row["note"]
    accepted = enrich_items_with_premod([_item("А")], [{"best_match": {**best, "suggested": False}}])
    assert "_premod_unsure" not in accepted[0]


# ── карточки произведений: язык и форма (27.12.2026) ──

@pytest.fixture(autouse=True)
def card_store(tmp_path, monkeypatch):
    from livelib_compare.infrastructure import work_card_store

    store = work_card_store.WorkCardStore(str(tmp_path / "cards.json"))
    monkeypatch.setattr(work_card_store, "get_work_card_store", lambda: store)
    return store


def _with_form(name, wid, form="7"):
    best = {"value": wid, "text": f"Николай Гумилёв. «{name}»"}
    return enrich_items_with_premod([_item(name)], [{"best_match": best, "add_form": form}])[0]


def test_language_is_saved_for_linked_created_and_existing_works(fill):
    editor = SiteEditor(
        [_row("1", "Гондла", "556"), _row("2", "Заметки")],
        search={"Капитаны": {"value": "555", "text": "Гумилёв. «Капитаны»"}},
    )
    report = fill(editor, [
        _item("Гондла", work_id="556"), _item("Заметки", is_text=True),
        _item("Капитаны", work_lang="ru"),
        _item("Ночь", is_new_work=True, work_lang="be", translator="Иванов"),
    ])
    # у созданного номер берётся с сайта; текст карточки не имеет
    assert [c[0] for c in editor.cards] == ["556", "555", "7901"]
    created = editor.cards[2][1]
    assert created["lang"] == "be" and created["translated"] is True
    assert (report["cards_saved"], report["cards_total"]) == (3, 3)
    # успех строки не засоряет
    assert all("язык" not in r["note"] for r in report["rows"])


def test_existing_works_are_saved_once_per_book_but_linked_always(fill):
    rows = [_row("1", "Гондла", "556")]
    first = SiteEditor(rows)
    fill(first, [_item("Гондла", work_id="556")])
    assert [c[0] for c in first.cards] == ["556"]
    second = SiteEditor(rows, search={"Капитаны": {"value": "555", "text": "x"}})
    fill(second, [_item("Гондла", work_id="556"), _item("Капитаны")])
    assert [c[0] for c in second.cards] == ["555"]


def test_language_is_saved_in_update_and_copy(fill):
    editor = SiteEditor([_row("1", "Гондла", "556")])
    fill(editor, [_item("Гондла", work_id="556")], worker="run_update_content")
    assert [c[0] for c in editor.cards] == ["556"]


def test_card_failure_is_visible_and_repeated_failures_stop(fill):
    rows = [_row(str(i), f"Пьеса {i}", str(550 + i)) for i in range(1, 7)]
    editor = SiteEditor(rows)
    calls = []

    def fail(work_id, **_kw):
        calls.append(work_id)
        return {"status": "failed", "detail": "нет прав"}

    editor.update_work_card = fail
    report = fill(editor, [_item(r["title"], work_id=r["work_id"]) for r in rows])
    assert len(calls) == 3
    assert report["cards_saved"] == 0 and report["cards_total"] == 6
    assert all(r["attention"] for r in report["rows"])
    assert "нет прав" in report["rows"][0]["note"]


def test_translation_without_original_language_is_noted(fill):
    editor = SiteEditor([_row("1", "Кот", "556")])
    editor.update_work_card = lambda work_id, **kw: {
        "status": "saved", "detail": "", "lang": "Русский", "original": "",
        "form_status": "", "form": "",
    }
    report = fill(editor, [_item("Кот", work_id="556", translator="В. Левик")])
    row = report["rows"][0]
    assert report["originals_missing"] == 1
    assert "язык оригинала" in row["note"] and not row["attention"]


def test_test_mode_does_not_count_or_remember_cards(fill, monkeypatch, card_store):
    editor = SiteEditor([_row("1", "Гондла", "556")])
    seen = []
    editor.update_work_card = lambda work_id, **kw: seen.append(kw["dry_run"]) or {
        "status": "dry_run", "lang": "Русский", "original": "Русский",
    }
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: True)
    report = fill(editor, [_item("Гондла", work_id="556")])
    assert seen == [True] and report["cards_total"] == 0 and report["attention"] == 0
    assert card_store.saved_works(BOOK) == set()


def test_missing_form_is_added_with_language_in_one_visit(fill):
    editor = SiteEditor([_row("1", "Игра", "555"), _row("2", "Гондла", "556")])
    report = fill(editor, [_with_form("Игра", "555"), _item("Гондла", work_id="556")])
    assert [(c[0], c[1]["genre_id"]) for c in editor.cards] == [("555", "7"), ("556", "")]
    game, gondla = report["rows"]
    assert (game["form"], game["form_status"], game["form_missing"]) == ("пьеса", "added", False)
    assert gondla["form_missing"]
    assert (report["forms_added"], report["forms_missing"]) == (1, 1)
    assert report["contents_url"] == "https://www.livelib.ru/book/1002971761/contents"


def test_form_not_written_to_a_different_work(fill):
    """На сайте строка привязана к другому произведению — его форму не трогаем."""
    editor = SiteEditor([_row("1", "Игра", "999")])
    fill(editor, [_with_form("Игра", "555")])
    assert all(c[1]["genre_id"] == "" for c in editor.cards if c[0] == "999")


def test_form_is_not_carried_for_new_works_or_unknown_ids():
    best = {"value": "5", "text": "x"}
    new = enrich_items_with_premod(
        [_item("А", is_new_work=True)], [{"best_match": best, "add_form": "7"}])[0]
    bad = enrich_items_with_premod([_item("А")], [{"best_match": best, "add_form": "99"}])[0]
    assert "_add_form" not in new and "_add_form" not in bad


def test_form_is_read_from_contents_table():
    rep = FillReport("fill", [_item("Гондла")])
    rep.done(0, "linked", work_id="5")
    site = {**_row("1", "Гондла", "5"), "type_info": "стр. 100-160, пьеса"}
    row = rep.build([site])["rows"][0]
    assert row["form"] == "пьеса" and not row["form_missing"]


def test_form_labels_match_frontend():
    import re
    from pathlib import Path

    from livelib_compare.domain.normalization import WORK_FORM_LABELS

    js = (Path(__file__).resolve().parents[2] / "Base/static/js/ui.js").read_text(encoding="utf-8")
    block = js[js.index("const WORK_FORMS=["):]
    block = block[:block.index("];")]
    assert dict(re.findall(r"\['(\d+)','([^']+)'\]", block)) == WORK_FORM_LABELS


# ── язык оригинала у переводов (27.12.2026) ──


def test_original_language_choice_reaches_card(fill):
    editor = SiteEditor([_row("1", "Сустрэча", "556"), _row("2", "Кот", "557")])
    fill(editor, [
        _item("Сустрэча", work_id="556", translator="Иванов", work_lang="ru",
              orig_lang="be", _orig_touched=True),
        _item("Кот", work_id="557", translator="В. Левик", work_lang="ru", orig_lang="fr"),
    ])
    chosen, suggested = (c[1] for c in editor.cards)
    assert (chosen["lang"], chosen["original"], chosen["force_original"]) == ("ru", "be", True)
    assert (suggested["original"], suggested["force_original"]) == ("fr", False)


def test_card_without_original_is_retried_and_manual_choice_resaves(fill, card_store):
    rows = [_row("1", "Кот", "556")]
    editor = SiteEditor(rows)
    editor.update_work_card = lambda work_id, **kw: {"status": "saved", "lang": "Русский", "original": ""}
    fill(editor, [_item("Кот", work_id="556", translator="В. Левик")])
    assert card_store.saved_works(BOOK) == set()
    done = SiteEditor(rows)
    item = _item("Кот", work_id="556", translator="В. Левик", orig_lang="fr")
    fill(done, [item])
    assert len(done.cards) == 1 and card_store.saved_works(BOOK) == {"556"}
    again = SiteEditor(rows)
    fill(again, [item])
    assert not hasattr(again, "cards")
    fill(again, [{**item, "orig_lang": "en", "_orig_touched": True}])
    assert len(again.cards) == 1


def test_language_change_is_shown_in_report(fill):
    editor = SiteEditor([_row("1", "Кот", "556")])
    editor.update_work_card = lambda work_id, **kw: {
        "status": "saved", "lang": "Русский", "original": "Французский",
        "changes": ["язык оригинала изменён: Русский → Французский"],
    }
    row = fill(editor, [_item("Кот", work_id="556")])["rows"][0]
    assert "изменён" in row["note"] and not row["attention"]


# ── пропуск сверки автора при совпадении отображаемого написания ──


def _report_with_linked(author_flag, site_author):
    """FillReport со строкой, стоявшей в книге до прогона: ручное написание
    автора задано, на сайте отображается site_author. Это кейс сверки
    в merge-заполнении: результат kept, строка сопоставлена с сайтом."""
    item = _item("Игра", author=author_flag, _author_touched=True, _premod_value="555")
    rep = FillReport("fill", [item])
    site_row = _row("1", "Игра (Драматическая сцена)", "555", author=site_author)
    rep.set_existing([site_row])
    rep.match(0, site_row)
    rep.done(0, "kept", work_id="555")
    return rep


def test_card_targets_skips_author_check_when_spelling_matches():
    # на сайте «Николай Гумилёв» и архивариус написал «Николай Гумилёв» —
    # посимвольное совпадение, сверка не нужна: ни захода, ни force
    rep = _report_with_linked("Николай Гумилёв", "Николай Гумилёв")
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["force_author"] is False


def test_card_targets_yo_difference_triggers_author_check():
    # на сайте мусорное «Николай Гумилев» (без ё), архивариус поставил
    # «Николай Гумилёв» — е/ё различаем (решение 28.12.2026): это верный
    # признак edition-строки с не-каноническим написанием, сверка нужна
    rep = _report_with_linked("Николай Гумилёв", "Николай Гумилев")
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["force_author"] is True


def test_card_targets_keeps_author_check_when_spelling_differs():
    # на сайте «Н.С. Гумилев» — сверка нужна и будет выполнена
    rep = _report_with_linked("Николай Гумилёв", "Н.С. Гумилев")
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["force_author"] is True


def test_card_targets_created_always_checks_author():
    # созданное в этом прогоне произведение сверяется всегда: сервер создаёт
    # edition-переопределение с точным написанием ввода, и посимвольное
    # совпадение отображаемого — ложное, это и есть мусор для чистки
    rep = _report_with_linked("Николай Гумилёв", "Николай Гумилёв")
    rep._rows[0]["result"] = "created"
    rep._rows[0]["work_id"] = ""
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["force_author"] is True


def test_card_targets_keeps_author_check_when_site_author_unknown():
    # автор строки не прочитался — безопаснее сверить, чем пропустить
    rep = _report_with_linked("Николай Гумилёв", "")
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["force_author"] is True

def _report_with_translator(translator, touched=True):
    """FillReport со связанной строкой-переводом: архивариус задал написание
    переводчика вручную (или нет — touched=False)."""
    item = _item(
        "Окошко", translator=translator, _premod_value="555",
        **({"_translator_touched": True} if touched else {}),
    )
    rep = FillReport("fill", [item])
    site_row = _row("1", "Окошко", "555")
    rep.set_existing([site_row])
    rep.match(0, site_row)
    rep.done(0, "kept", work_id="555")
    return rep


def test_card_targets_translator_manual_sets_force():
    # ручное написание переводчика заказывает сверку в карточке (28.12.2026)
    rep = _report_with_translator("Лев Жданов")
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert len(targets) == 1
    assert targets[0]["translator_manual"] is True
    assert targets[0]["translator"] == "Лев Жданов"


def test_card_targets_translator_untouched_no_force():
    # переводчик из источника без ручной правки — не повод переписывать сайт:
    # единообразие наводится только по явному решению архивариуса
    rep = _report_with_translator("Лев Жданов", touched=False)
    targets = rep.card_targets([dict(r) for r in rep._existing])
    assert targets[0]["translator_manual"] is False
    assert targets[0]["check_translator"] is True


def test_card_targets_manual_translator_resaves_saved_card():
    # карточка уже сохранялась для этой книги, но ручной переводчик —
    # повод зайти снова: сверка случилась позже первого прогона
    rep = _report_with_translator("Лев Жданов")
    targets = rep.card_targets([dict(r) for r in rep._existing], saved_before={"555"})
    assert len(targets) == 1
    assert targets[0]["translator_manual"] is True


def test_card_done_translator_replaced_counted_and_flagged():
    rep = _report_with_translator("Лев Жданов")
    rep.card_done(0, {
        "status": "saved", "original": "Английский", "form_status": "",
        "form": "", "changes": [], "translator_status": "replaced",
        "translator_old": "Л. Жданов",
    })
    assert rep.translators_changed == 1
    assert rep._rows[0]["translator_changed"] is True
    payload = rep.build()
    assert payload["translators_changed"] == 1
    row = payload["rows"][0]
    assert row["translator_changed"] is True


def test_card_done_translator_conflict_is_attention():
    # на сайте другой человек — поле не трогаем, строка требует внимания:
    # это признак привязки не к тому варианту перевода
    rep = _report_with_translator("Лев Жданов")
    rep.card_done(0, {
        "status": "saved", "original": "", "form_status": "", "form": "",
        "changes": [], "translator_status": "conflict", "translator_old": "Н. Галь",
    })
    assert rep.translators_changed == 0
    payload = rep.build()
    row = payload["rows"][0]
    assert row["attention"] is True
    assert "Н. Галь" in row["note"]
    assert "не изменён" in row["note"]


def test_card_done_translator_multi_is_attention():
    rep = _report_with_translator("Лев Жданов")
    rep.card_done(0, {
        "status": "saved", "original": "", "form_status": "", "form": "",
        "changes": [], "translator_status": "multi",
        "translator_old": "Л. Жданов, Н. Галь",
    })
    payload = rep.build()
    assert payload["rows"][0]["attention"] is True
    assert "несколько" in payload["rows"][0]["note"]


def test_card_done_author_replaced_marks_row_flag():
    # флаг строки для пина «Автор изменён» в отчёте: раньше пин фильтровал
    # по чужому тегу form_added и не показывал ничего (28.12.2026)
    rep = _report_with_linked("Николай Гумилёв", "Н.С. Гумилев")
    rep.card_done(0, {
        "status": "saved", "original": "", "form_status": "", "form": "",
        "changes": [], "author_status": "replaced", "author_old": "Н.С. Гумилев",
    })
    payload = rep.build()
    assert payload["rows"][0]["author_changed"] is True
    assert payload["authors_changed"] == 1


def test_forbidden_cards_do_not_stop_the_rest(fill):
    # запрет правки модерацией — норма, а не сбой: остальные карточки идут дальше
    rows = [_row(str(i), f"Пьеса {i}", str(550 + i)) for i in range(1, 7)]
    editor = SiteEditor(rows)
    calls = []
    editor.update_work_card = lambda work_id, **kw: calls.append(work_id) or {
        "status": "failed", "detail": "запрещено", "forbidden": True,
    }
    fill(editor, [_item(r["title"], work_id=r["work_id"]) for r in rows])
    assert len(calls) == 6


def test_failed_card_keeps_author_change_and_does_not_count_translator():
    rep = _report_with_translator("Лев Жданов")
    rep.card_done(0, {
        "status": "failed", "detail": "запрещено", "form_status": "", "form": "",
        "original": "", "author_status": "replaced", "translator_status": "failed",
        "changes": ["автор изменён: Рей Бредбери → Рэй Брэдбери"],
    })
    note = rep.build()["rows"][0]["note"]
    assert rep.translators_changed == 0
    assert "язык, переводчик не сохранены: запрещено" in note
    assert "автор изменён: Рей Бредбери" in note


def test_people_outcome_wording():
    target = {"author": "Рэй Брэдбери", "translator": "Лев Жданов"}
    text = content_workflows._people_outcome
    assert text(target, {"author_status": "same", "translator_status": "same"}) == ""
    assert text(target, {"author_status": "cleaned"}) == "; убрана лишняя запись автора"
    assert text(target, {
        "author_status": "replaced", "author_old": "Рей Бредбери",
        "translator_status": "conflict", "translator_old": "Н. Галь",
    }) == ("; автор изменён: Рей Бредбери → Рэй Брэдбери"
           "; [!] переводчик не изменён: на сайте другой — Н. Галь")


def test_fuller_translator_from_source_revisits_saved_card():
    # fantlab сам дал «Нора Галь», в карточке «Н. Галь»: правки руками не было,
    # но карточку, сохранённую раньше, всё равно нужно открыть (28.12.2026)
    def targets(site):
        rep = FillReport("fill", [_item(
            "Окошко", translator="Нора Галь", _premod_value="555",
            _premod_text=f"Рэй Брэдбери. «Окошко», {site} , рассказ",
        )])
        row = _row("1", "Окошко", "555")
        rep.set_existing([row])
        rep.match(0, row)
        rep.done(0, "kept", work_id="555")
        return rep.card_targets([row], saved_before={"555"})

    assert len(targets("Н. Галь")) == 1
    assert targets("Нора Галь") == []


def test_content_check_is_removed_before_edit_and_restored(fill):
    editor = SiteEditor([_row("1", "Гондла", "556")])
    calls = []
    editor.remove_content_check = lambda: calls.append("off") or True
    editor.restore_content_check = lambda: calls.append("on") or "restored"
    report = fill(editor, [_item("Гондла", work_id="556")])
    assert calls == ["off", "on"] and report["content_check"] == "restored"


@pytest.mark.parametrize("worker", ["run_content_filler", "run_update_content"])
def test_content_is_untouched_when_check_cannot_be_removed(fill, worker):
    editor = SiteEditor([_row("1", "Гондла", "556")])
    editor.remove_content_check = lambda: False
    report = fill(editor, [_item("Новое", is_text=True)], worker=worker)
    assert [r["title"] for r in editor.site] == ["Гондла"]
    assert report["status"] == "not_started"
