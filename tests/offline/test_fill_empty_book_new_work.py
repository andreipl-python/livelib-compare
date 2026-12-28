# -*- coding: utf-8 -*-
"""Регрессия инцидента 23.12.2026 («Жаранкі над полем», 65 пунктов):

пустая книга-получатель не проходит smart-merge (сравнивать не с чем),
заполнение идёт простым циклом run_content_filler. В нём не было ветки
is_new_work — автомаркированные премодерацией строки (is_work=false)
уходили в add_as_text первой же проверкой `not is_work`, и 42 произведения
записались текстом вместо создания. Тест фиксирует: для пустой книги
строка «новое произведение» идёт в create_new_work, а не в текст.
"""

import queue
import threading
from unittest.mock import MagicMock

import pytest

from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


def _item(title, **overrides):
    item = {
        "original": title,
        "title": title,
        "search_title": title,
        "author": "Янка Брыль",
        "translator": "",
        "is_separator": False,
        "is_text": False,
        "pages": "43-46",
    }
    item.update(overrides)
    return item


class FakeEditor:
    """Editor double для пустой книги: existing rows нет, вызовы пишутся."""

    def __init__(self, authors=None):
        self.page = MagicMock()
        self.page_authors = authors or ["Васіль Вітка"]
        self.created = []
        self.added_as_text = []

    def start(self):
        return True

    def remove_content_check(self):
        return True

    def restore_content_check(self):
        return ""

    def open_edit_page(self):
        return True

    def read_existing_rows(self):
        return []

    def close(self):
        pass

    def close_popup(self):
        pass

    def ensure_add_popup(self):
        return True

    def is_add_popup_open(self):
        return True

    def _clear_search_results(self):
        pass

    def get_filter_author(self, author):
        return author

    def search_and_score(self, *args, **kwargs):
        return [], None, ""

    def find_by_work_id(self, work_id):
        return None

    def click_option_and_save(self, *args, **kwargs):
        return False

    def add_as_text(self, *args, **kwargs):
        self.added_as_text.append(args[0] if args else "")
        return True

    def create_new_work(self, title, author, **kwargs):
        self.created.append({"title": title, "author": author, **kwargs})
        return True


@pytest.fixture
def run_plain_fill(monkeypatch):
    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *a, **k: None
    )
    # тестовый режим создания выключен — иначе dry-run ветка
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)

    def run(works, authors=None):
        editor = FakeEditor(authors)
        monkeypatch.setattr(
            content_workflows, "ContentEditor", lambda *a, **k: editor
        )
        result_holder = {}
        content_workflows.run_content_filler(
            "https://www.livelib.ru/book/1018831726-zharanki-nad-polem",
            works,
            queue.Queue(),
            result_holder,
            threading.Event(),
        )
        return editor

    return run


def test_new_work_created_not_texted_on_empty_book(run_plain_fill):
    """Инцидент: is_new_work + is_work=false уходило текстом. Теперь — создание."""
    editor = run_plain_fill([_item("Дзядок", is_new_work=True, is_work=False)])
    assert len(editor.created) == 1
    assert editor.created[0]["title"] == "Дзядок"
    assert editor.created[0]["author"] == "Янка Брыль"
    assert editor.added_as_text == []


def test_plain_text_row_still_text_on_empty_book(run_plain_fill):
    """Без флага нового произведения поведение прежнее: ненайденное — текстом."""
    editor = run_plain_fill([_item("Дзядок")])
    assert editor.created == []
    assert editor.added_as_text == ["Дзядок"]


def test_new_work_without_author_skipped(run_plain_fill):
    """Произведение без автора невозможно — пропуск, а не создание/текст."""
    item = _item("Дзядок", is_new_work=True, is_work=False, author="")
    # у книги несколько авторов — наследование единственного не срабатывает
    editor = run_plain_fill([item], authors=["Васіль Вітка", "Янка Брыль"])
    assert editor.created == []
