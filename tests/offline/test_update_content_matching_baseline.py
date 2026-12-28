"""Characterization tests for current Update matching/deletion semantics.

These tests execute the real ``run_update_content()`` with a fake editor and
in-memory rows. They describe existing behavior, including unsafe or surprising
semantics, so future extraction does not silently mix Update with Smart Merge.
"""

import queue
import re
import threading

import pytest

import content_editor
from livelib_compare.application import content_workflows

pytestmark = pytest.mark.offline


class FakeLocator:
    def __init__(self):
        self.first = self

    def wait_for(self, *args, **kwargs):
        return self

    def click(self, *args, **kwargs):
        return self

    def check(self, *args, **kwargs):
        return self

    def fill(self, *args, **kwargs):
        return self

    def count(self):
        return 1

    def nth(self, index):
        return self

    def text_content(self):
        return "Fake option"

    def is_visible(self, *args, **kwargs):
        return True

    def drag_to(self, *args, **kwargs):
        return self


class FakePage:
    def __init__(self, events):
        self.goto_urls = []
        self.events = events

    def locator(self, selector):
        return FakeLocator()

    def wait_for_timeout(self, *args, **kwargs):
        pass

    def goto(self, url, **kwargs):
        self.goto_urls.append(url)
        self.events.append(("goto", url))


class FakeUpdateEditor:
    """No-op editor double recording destructive and add operations."""

    def __init__(self, book_url, log_queue, cancel_event, rows):
        self.book_url = book_url
        self.log_queue = log_queue
        self.cancel_event = cancel_event
        self.events = []
        self.page = FakePage(self.events)
        self.rows = list(rows)
        self.text_adds = []
        self.work_id_lookups = []
        self.selected_options = []
        self.closed = False

    def start(self):
        return True

    def remove_content_check(self):
        return True

    def restore_content_check(self):
        return ""

    def open_edit_page(self):
        return True

    def close(self):
        self.closed = True

    def close_popup(self):
        pass
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def read_existing_rows(self):
        return list(self.rows)

    def read_current_cids(self):
        return [row["content_id"] for row in self.rows]

    def add_as_text(self, title, retries=1, pages="", author=""):
        self.text_adds.append({"title": title, "pages": pages, "author": author})
        self.events.append(("add_text", title))
        return True

    def get_filter_author(self, author):
        return author

    def find_by_work_id(self, work_id):
        self.work_id_lookups.append(work_id)
        return 0

    def select_option_by_index(self, index, pages=""):
        self.selected_options.append({"index": index, "pages": pages})
        return True, "Selected fake work"


@pytest.fixture
def run_update(monkeypatch):
    """Run real run_update_content without browser, LiveLib, or Telegram."""

    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *args, **kwargs: None
    )

    def run(items, existing_rows):
        created = []

        def factory(book_url, log_queue, cancel_event):
            editor = FakeUpdateEditor(
                book_url, log_queue, cancel_event, existing_rows
            )
            created.append(editor)
            return editor

        monkeypatch.setattr(content_workflows, "ContentEditor", factory)
        log_queue = queue.Queue()
        result_holder = {}
        content_editor.run_update_content(
            "https://www.livelib.ru/book/100",
            items,
            log_queue,
            result_holder,
            threading.Event(),
        )
        return created[0], result_holder, list(log_queue.queue)

    return run


def _existing(title, content_id, work_id="", is_section=None):
    if is_section is None:
        is_section = not work_id
    return {
        "title": title,
        "content_id": content_id,
        "work_id": work_id,
        "is_section": is_section,
        "position": 0,
    }


def _item(title, **overrides):
    item = {
        "original": title,
        "title": title,
        "search_title": title,
        "score_title": title,
        "is_separator": False,
        "is_text": False,
        "is_work": True,
        "work_id": "",
        "pages": "",
    }
    item.update(overrides)
    return item


def _deleted_cids(editor):
    return [
        url.rsplit("/", 1)[-1]
        for url in editor.page.goto_urls
        if "/content/delete/" in url
    ]


def _match_summary(logs):
    for line in logs:
        match = re.search(
            r"Без изменений: (\d+), добавить: (\d+), удалить: (\d+)", line
        )
        if match:
            return tuple(int(group) for group in match.groups())
    raise AssertionError(f"match summary not found in logs: {logs!r}")


# ── work_id matching ─────────────────────────────────────────────────────────


def test_update_result_holder_keys(run_update):
    """Путь к сохранённому отчёту (LLC-057) и итоговый отчёт для интерфейса."""
    _, result_holder, _ = run_update(
        [_item("В дороге", work_id="123")],
        [_existing("В дороге", "1", work_id="123")],
    )
    assert set(result_holder.keys()) == {"execution_report_path", "fill_report"}


def test_update_work_id_matches_even_when_titles_differ(run_update):
    editor, _, logs = run_update(
        [_item("Совсем другой заголовок", work_id="123")],
        [_existing("Старое название", "1", work_id="123")],
    )
    assert _match_summary(logs) == (1, 0, 0)
    assert _deleted_cids(editor) == []
    assert editor.text_adds == []


def test_update_same_work_id_is_consumed_once(run_update):
    editor, _, logs = run_update(
        [
            _item("Первый дубликат", work_id="123"),
            _item("Второй дубликат", work_id="123"),
        ],
        [_existing("Существующая строка", "1", work_id="123")],
    )
    assert _match_summary(logs) == (1, 1, 0)
    assert editor.work_id_lookups == ["123"]


def test_update_existing_duplicate_work_id_later_row_wins(run_update):
    editor, _, logs = run_update(
        [_item("Произведение", work_id="123")],
        [
            _existing("Дубликат 1", "100", work_id="123"),
            _existing("Дубликат 2", "101", work_id="123"),
        ],
    )
    assert _match_summary(logs) == (1, 0, 1)
    assert _deleted_cids(editor) == ["100"]


def test_update_premod_value_is_ignored_in_matching(run_update):
    # Observed behavior: matching uses only item["work_id"], never
    # item["_premod_value"]. The same value is used later only for re-adding.
    editor, _, logs = run_update(
        [_item("Произведение", _premod_value="123")],
        [_existing("Произведение", "1", work_id="123")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]
    assert editor.work_id_lookups == ["123"]


def test_update_premod_value_does_not_rescue_wrong_work_id(run_update):
    editor, _, logs = run_update(
        [_item("Произведение", work_id="999", _premod_value="123")],
        [_existing("Произведение", "1", work_id="123")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]
    assert editor.work_id_lookups == ["123"]


def test_update_is_work_flag_is_not_used_in_matching(run_update):
    _, _, logs = run_update(
        [_item("Произведение", work_id="123", is_work=False)],
        [_existing("Произведение", "1", work_id="123")],
    )
    assert _match_summary(logs) == (1, 0, 0)


def test_update_force_text_does_not_change_matching_classification(run_update):
    # Observed behavior: _force_text is an add-phase flag only. It does not
    # make the item "nonwork" during matching, so exact nonwork rows are not
    # considered as keep candidates.
    editor, _, logs = run_update(
        [_item("Примечания", _force_text=True)],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]
    assert editor.text_adds


def test_update_force_text_with_work_id_still_keeps_linked_row(run_update):
    # Direct function semantics: a truthy work_id wins before _force_text is
    # considered. Frontend often clears work_id after unsuccessful research,
    # but run_update_content itself does not enforce that invariant.
    editor, _, logs = run_update(
        [_item("Произведение", work_id="123", _force_text=True)],
        [_existing("Произведение", "1", work_id="123")],
    )
    assert _match_summary(logs) == (1, 0, 0)
    assert _deleted_cids(editor) == []
    assert editor.text_adds == []


@pytest.mark.parametrize("type_flag", ["is_text", "is_separator"])
def test_update_nonwork_type_with_work_id_bypasses_work_id_matching(
    run_update, type_flag
):
    editor, _, logs = run_update(
        [_item("Произведение", work_id="123", **{type_flag: True})],
        [_existing("Произведение", "1", work_id="123")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]
    assert editor.text_adds


# ── exact title matching for non-work rows ───────────────────────────────────


def test_update_nonwork_exact_title_matches(run_update):
    editor, _, logs = run_update(
        [_item("Примечания", is_text=True)],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (1, 0, 0)
    assert _deleted_cids(editor) == []


def test_update_nonwork_title_matching_is_case_insensitive_and_trims_space(run_update):
    _, _, logs = run_update(
        [_item("  примечания  ", is_text=True)],
        [_existing("ПРИМЕЧАНИЯ", "1")],
    )
    assert _match_summary(logs) == (1, 0, 0)


@pytest.mark.parametrize(
    ("source_title", "existing_title"),
    [
        ("----Примечания----", "Примечания"),
        ("Примечания", "----Примечания----"),
        ("--Примечания--", "  Примечания  "),
    ],
)
def test_update_nonwork_ascii_hyphen_padding_is_stripped(
    run_update, source_title, existing_title
):
    _, _, logs = run_update(
        [_item(source_title, is_separator=True)],
        [_existing(existing_title, "1")],
    )
    assert _match_summary(logs) == (1, 0, 0)


def test_update_nonwork_em_dash_padding_is_not_stripped(run_update):
    editor, _, logs = run_update(
        [_item("———Примечания———", is_separator=True)],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


@pytest.mark.parametrize(
    ("source_title", "existing_title"),
    [
        ("Песня Еремушке", "Песня Ерёмушке"),
        ("«Вам»", "Вам"),
        ("Посвящение.", "Посвящение"),
        ("В  дороге", "В дороге"),
    ],
)
def test_update_nonwork_title_matching_does_not_normalize_punctuation_yo_or_space(
    run_update, source_title, existing_title
):
    editor, _, logs = run_update(
        [_item(source_title, is_text=True)],
        [_existing(existing_title, "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


@pytest.mark.parametrize(
    ("source_title", "existing_title"),
    [
        ("Песня", "Песня Ерёмушке"),
        ("Посвящение", "Посвящение Пушкину"),
        ("Кому на Руси жить хорошо", "Кому на Руси жить хорошо Часть первая"),
    ],
)
def test_update_has_no_fuzzy_matching_for_nonwork_titles(
    run_update, source_title, existing_title
):
    editor, _, logs = run_update(
        [_item(source_title, is_text=True)],
        [_existing(existing_title, "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


def test_update_title_matching_uses_existing_is_section_flag(run_update):
    # Direct semantics: title_to_existing is built only when is_section=True;
    # absence of work_id alone is not sufficient in this artificial row.
    editor, _, logs = run_update(
        [_item("Примечания", is_text=True)],
        [_existing("Примечания", "1", work_id="", is_section=False)],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


def test_update_nonwork_title_does_not_cross_match_linked_work(run_update):
    editor, _, logs = run_update(
        [_item("В дороге", is_text=True)],
        [_existing("В дороге", "1", work_id="123")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


def test_update_work_title_does_not_cross_match_nonwork_row(run_update):
    editor, _, logs = run_update(
        [_item("Примечания")],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


def test_update_existing_duplicate_nonwork_title_later_row_wins(run_update):
    editor, _, logs = run_update(
        [_item("Примечания", is_text=True)],
        [
            _existing("Примечания", "100"),
            _existing("  примечания  ", "101"),
        ],
    )
    assert _match_summary(logs) == (1, 0, 1)
    assert _deleted_cids(editor) == ["100"]


def test_update_duplicate_desired_nonwork_titles_consume_row_once(run_update):
    editor, _, logs = run_update(
        [
            _item("Примечания", is_text=True),
            _item("Примечания", is_text=True),
        ],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (1, 1, 0)
    assert len(editor.text_adds) == 1


# ── deletion semantics ───────────────────────────────────────────────────────


def test_update_empty_items_deletes_all_existing_content(run_update):
    editor, _, logs = run_update(
        [],
        [
            _existing("Произведение", "1", work_id="123"),
            _existing("Текстовая строка", "2"),
            _existing("----Раздел----", "3"),
        ],
    )
    assert _match_summary(logs) == (0, 0, 3)
    assert _deleted_cids(editor) == ["1", "2", "3"]


def test_update_unmatched_existing_rows_are_deleted_regardless_of_type(run_update):
    editor, _, logs = run_update(
        [_item("Новая строка", is_text=True)],
        [
            _existing("Произведение", "1", work_id="123"),
            _existing("Текстовая строка", "2"),
        ],
    )
    assert _match_summary(logs) == (0, 1, 2)
    assert _deleted_cids(editor) == ["1", "2"]


def test_update_deletion_phase_precedes_additions(run_update):
    editor, _, _ = run_update(
        [_item("Новая строка", is_text=True)],
        [_existing("Старая строка", "1")],
    )
    assert editor.events[:2] == [
        ("goto", "https://www.livelib.ru/content/delete/1"),
        ("add_text", "Новая строка"),
    ]


def test_update_string_items_are_treated_as_works_and_never_title_match(run_update):
    editor, _, logs = run_update(
        ["В дороге"],
        [_existing("В дороге", "1")],
    )
    assert _match_summary(logs) == (0, 1, 1)
    assert _deleted_cids(editor) == ["1"]


# ── pages and add-phase consequences relevant to matching ───────────────────


def test_update_pages_do_not_affect_work_keep_decision(run_update):
    editor, _, logs = run_update(
        [_item("В дороге", work_id="123", pages="21-23")],
        [_existing("В дороге", "1", work_id="123")],
    )
    assert _match_summary(logs) == (1, 0, 0)
    assert _deleted_cids(editor) == []
    assert editor.text_adds == []
    assert editor.selected_options == []


def test_update_pages_do_not_affect_nonwork_keep_decision(run_update):
    editor, _, logs = run_update(
        [_item("Примечания", is_text=True, pages="201-202")],
        [_existing("Примечания", "1")],
    )
    assert _match_summary(logs) == (1, 0, 0)
    assert _deleted_cids(editor) == []
    assert editor.text_adds == []


def test_update_pages_are_passed_only_when_unmatched_text_is_added(run_update):
    editor, _, logs = run_update(
        [_item("Новый комментарий", is_text=True, pages="10-11", author="Автор")],
        [],
    )
    assert _match_summary(logs) == (0, 1, 0)
    # автору текстовой строки не бывает: размножение автора по списку —
    # про произведения, а редакционные строки подписи не несут (решение
    # 28.12.2026 после замечания архивариуса: «К иллюстрациям» получило
    # на сайте подпись «Николай Гумилёв»)
    assert editor.text_adds == [
        {"title": "Новый комментарий", "pages": "10-11", "author": ""}
    ]


def test_update_empty_search_title_counts_as_add_but_is_skipped(run_update):
    editor, _, logs = run_update(
        [_item("", is_text=True)],
        [],
    )
    assert _match_summary(logs) == (0, 1, 0)
    assert editor.text_adds == []
