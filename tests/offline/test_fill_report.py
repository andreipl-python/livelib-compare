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


# ── жанр произведений, у которых он на LiveLib не указан (27.12.2026) ──

def _with_form(name, wid, form="7"):
    best = {"value": wid, "text": f"Николай Гумилёв. «{name}»"}
    return enrich_items_with_premod([_item(name)], [{"best_match": best, "add_form": form}])[0]


def _form_editor(rows, outcome=("added", "пьеса")):
    editor = SiteEditor(rows)
    editor.form_calls = []

    def add_work_form(work_id, genre_id, dry_run=False):
        editor.form_calls.append((work_id, genre_id, dry_run))
        return outcome

    editor.add_work_form = add_work_form
    return editor


def test_missing_form_is_added_to_already_linked_work(fill):
    editor = _form_editor([_row("1", "Игра", "555"), _row("2", "Гондла", "556")])
    report = fill(editor, [_with_form("Игра", "555"), _item("Гондла", work_id="556")])
    assert editor.form_calls == [("555", "7", False)]
    game, gondla = report["rows"]
    assert (game["form"], game["form_status"], game["form_missing"]) == ("пьеса", "added", False)
    assert gondla["form_missing"]
    assert (report["forms_added"], report["forms_missing"]) == (1, 1)
    assert report["contents_url"] == "https://www.livelib.ru/book/1002971761/contents"


def test_form_failure_is_visible(fill):
    editor = _form_editor([_row("1", "Игра", "555")], ("failed", "нет прав"))
    row = fill(editor, [_with_form("Игра", "555")])["rows"][0]
    assert row["attention"] and "нет прав" in row["note"] and row["form_missing"]


def test_form_not_written_to_a_different_work(fill):
    """На сайте строка привязана к другому произведению — его жанр не трогаем."""
    editor = _form_editor([_row("1", "Игра", "999")])
    fill(editor, [_with_form("Игра", "555")])
    assert ("999", "7", False) not in editor.form_calls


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
