# -*- coding: utf-8 -*-
"""Пост-верификация автора созданного произведения: один раз на автора
в рамках книги (решение 22.12.2026 против ~0.5-1 с сети на каждое)."""

import queue
import threading
from unittest.mock import MagicMock

import pytest

from livelib_compare.infrastructure.content_editor_live import ContentEditor

pytestmark = pytest.mark.offline

AUTHOR = "Іван Навуменка"
AID = "306754"


def _editor(work_html=""):
    ed = ContentEditor("https://www.livelib.ru/book/1-x", queue.Queue(), threading.Event())
    ed.page_authors = [AUTHOR]
    ed.page_author_ids = {AUTHOR: AID}
    ed.page = MagicMock()
    ed.page.evaluate = MagicMock(return_value={"status": 200, "text": work_html})
    ed.read_existing_rows = MagicMock(
        return_value=[{"work_id": "555", "title": "Снежань", "is_section": False}]
    )
    return ed


def _logs(ed):
    out = []
    while not ed.log_queue.empty():
        out.append(ed.log_queue.get_nowait())
    return out


def test_first_creation_verified_success_marks_author():
    ed = _editor(work_html=f'<a href="/author/{AID}-ivan-naumenko">x</a>')
    ed._verify_created_author("Снежань", AUTHOR)
    assert AID in ed._verified_author_ids
    assert any("✓" in m for m in _logs(ed))


def test_second_creation_same_author_skipped():
    ed = _editor(work_html=f"/author/{AID}-ivan-naumenko")
    ed._verify_created_author("Снежань", AUTHOR)
    ed.log_queue = queue.Queue()
    ed.page.evaluate.reset_mock()
    ed.read_existing_rows.reset_mock()
    ed._verify_created_author("Снежань", AUTHOR)
    # ни fetch, ни скана таблицы — механизм уже доказан для этого автора
    ed.page.evaluate.assert_not_called()
    ed.read_existing_rows.assert_not_called()
    assert not _logs(ed)


def test_critical_does_not_mark_author_next_creation_verified_again():
    """Мусорная привязка: флаг НЕ ставится — следующее создание снова
    проверяется, пока механизм не заработает."""
    ed = _editor(work_html="<html>no author link at all</html>")
    ed._verify_created_author("Снежань", AUTHOR)
    assert AID not in ed._verified_author_ids
    assert any("КРИТИЧНО" in m for m in _logs(ed))
    ed.page.evaluate.reset_mock()
    ed._verify_created_author("Снежань", AUTHOR)
    ed.page.evaluate.assert_called_once()


def test_unknown_author_no_reference_no_verification():
    """Автор не из шапки книги — эталонного id нет, проверка невозможна."""
    ed = _editor()
    ed._verify_created_author("Снежань", "Чужой Автор")
    ed.page.evaluate.assert_not_called()
