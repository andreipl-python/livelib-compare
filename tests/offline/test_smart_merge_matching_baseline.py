"""Characterization tests for current Smart Merge matching behavior.

These tests describe the behavior that exists today, including false-positive
risks and row-order quirks. They are a safety net for future extraction, not a
statement that every observed behavior is desirable.
"""

import queue
import threading
from unittest.mock import MagicMock

import pytest

import content_editor
from livelib_compare.application import content_workflows
from content_editor import (
    _is_prefix_match,
    _is_substr_match,
    _normalize_title_for_match,
    _word_overlap_match,
)

pytestmark = pytest.mark.offline


def _existing(title, content_id, is_section=False, work_id=""):
    return {
        "title": title,
        "content_id": content_id,
        "is_section": is_section,
        "work_id": work_id,
        "pages": "",
        "full_text": title,
    }


def _source(title, **overrides):
    item = {
        "original": title,
        "search_title": title,
        "is_separator": False,
        "is_text": False,
        "pages": "",
    }
    item.update(overrides)
    return item


class FakeEditor:
    """No-op editor double: browser calls are irrelevant to matching/reporting."""

    def __init__(self, rows):
        self.page = MagicMock()
        self._rows = list(rows)
        self.in_place_updates = []

    def read_existing_rows(self):
        return list(self._rows)

    def read_current_cids(self):
        return [row["content_id"] for row in self._rows]

    def close_popup(self):
        pass
    def ensure_add_popup(self):
        return True

    def _clear_search_results(self):
        pass

    def is_add_popup_open(self):
        return True

    def get_filter_author(self, author):
        return author

    def search_and_score(self, *args, **kwargs):
        return [], None, ""

    def find_by_work_id(self, work_id):
        return None

    def click_option_and_save(self, *args, **kwargs):
        return False

    def add_as_text(self, *args, **kwargs):
        return True

    def update_row_pages_in_place(self, content_id, pages):
        self.in_place_updates.append((str(content_id), pages))
        return True


@pytest.fixture
def run_smart_merge(monkeypatch):
    """Run the real _smart_merge_content without opening a browser.

    The fake editor absorbs all browser operations after the matching phase, so
    tests exercise the production matching loops and merge_report construction
    directly on in-memory data.
    """

    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *args, **kwargs: None
    )

    def run(works, existing_rows):
        result_holder = {}
        editor = FakeEditor(existing_rows)
        content_editor._smart_merge_content(
            editor,
            works,
            existing_rows,
            queue.Queue(),
            threading.Event(),
            result_holder,
        )
        result_holder["fake_editor"] = editor
        return result_holder

    return run


def _actions(result_holder):
    return [
        (row["action"], row["site_title"])
        for row in result_holder["merge_report"]["rows"]
    ]


# ── Normalization helpers ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "title",
    [
        "Посвящение («Вам, мой дар ценившим и любившим...»)",
        "Посвящение (\u201cВам, мой дар ценившим и любившим...\u201d)",
        "Посвящение («Вам, мой дар ценившим и любившим\u2026»)",
    ],
)
def test_normalize_quotes_and_ellipsis(title):
    assert (
        _normalize_title_for_match(title)
        == "посвящение вам мой дар ценившим и любившим"
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("----ИЗБРАННАЯ ЛИРИКА----", "избранная лирика"),
        ("———ИЗБРАННАЯ ЛИРИКА———", "избранная лирика"),
        ("1876—1877", "1876 1877"),
        ("1876 — 77", "1876 77"),
    ],
)
def test_normalize_separator_padding_and_year_ranges(raw, expected):
    assert _normalize_title_for_match(raw) == expected


@pytest.mark.parametrize(
    "variant",
    [
        "Посвящение («Вам, мой дар»)",
        "Посвящение (\u201cВам, мой дар\u201d)",
        "Посвящение (\u201eВам, мой дар\u201d)",
        'Посвящение ("Вам, мой дар")',
        "Посвящение ('Вам, мой дар')",
    ],
)
def test_normalize_unicode_quote_variants(variant):
    assert _normalize_title_for_match(variant) == "посвящение вам мой дар"


# ── Individual matching predicates ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("source", "existing", "expected"),
    [
        ("Песня", "Песня Ерёмушке", False),
        ("Предисловие", "Предисловие", True),
        (
            "Когда из мрака заблужденья",
            "Когда из мрака заблужденья горячим словом убежденья",
            True,
        ),
        ("Песня", "Очень длинная песня с большим количеством слов", False),
        ("До", "Дорога", False),
    ],
)
def test_substr_match_current_thresholds(source, existing, expected):
    assert (
        _is_substr_match(
            _normalize_title_for_match(source), _normalize_title_for_match(existing)
        )
        is expected
    )


@pytest.mark.parametrize(
    ("source", "existing", "expected"),
    [
        (
            "Посвящение",
            "Посвящение («Вам, мой дар ценившим и любившим...»)",
            True,
        ),
        ("Предисловие", "Предисловие автора к третьему изданию", True),
        ("Сон", "Сон Попова", False),
        ("Песня Ерёмушке", "Песня из Медвежьей охоты", False),
        ("Предисловие", "Предисловие", True),
    ],
)
def test_prefix_match_current_thresholds(source, existing, expected):
    assert (
        _is_prefix_match(
            _normalize_title_for_match(source), _normalize_title_for_match(existing)
        )
        is expected
    )


def test_prefix_match_observed_short_generic_title_false_positive():
    # Observed behavior: normalized "песня" is only 5 letters, but it is more
    # than 30% of "песня еремушке", so the ratio fallback accepts this prefix.
    assert (
        _is_prefix_match(
            _normalize_title_for_match("Песня"),
            _normalize_title_for_match("Песня Ерёмушке"),
        )
        is True
    )


@pytest.mark.parametrize(
    ("source", "existing", "expected"),
    [
        ("1876—1877", "1876 — 77", False),
        ("Кому на Руси жить хорошо", "Кому на Руси жить хорошо Часть первая", True),
        ("Посвящение", "Посвящение Пушкину", True),
        ("Песня", "Песня Ерёмушке", False),
        ("Я иду", "Я иду домой", False),
        ("!!!", "???", False),
    ],
)
def test_word_overlap_current_thresholds(source, existing, expected):
    assert (
        _word_overlap_match(
            _normalize_title_for_match(source), _normalize_title_for_match(existing)
        )
        is expected
    )


def test_word_overlap_observed_single_long_word_false_positive():
    # Observed behavior: one long shared word is sufficient even when the other
    # title has many unrelated words.
    assert (
        _word_overlap_match(
            _normalize_title_for_match("Посвящение"),
            _normalize_title_for_match("Очень большое торжественное посвящение"),
        )
        is True
    )


# ── Real Smart Merge matching loops through merge_report ─────────────────────


def test_smart_merge_exact_same_type_without_pages_is_keep(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге")],
        [_existing("В дороге", "101")],
    )
    assert _actions(result) == [("keep", "В дороге")]
    assert result["merge_report"]["kept"] == 1


def test_smart_merge_exact_same_type_with_pages_is_replace(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        [_existing("В дороге", "101")],
    )
    assert _actions(result) == [("replace", "В дороге")]
    assert result["merge_report"]["replaced"] == 1


def test_smart_merge_unmatched_source_adds_and_existing_becomes_extra(run_smart_merge):
    result = run_smart_merge(
        [_source("Новая строка")],
        [_existing("Старая строка", "101")],
    )
    assert _actions(result) == [("extra", "Старая строка"), ("add", "Новая строка")]
    assert result["merge_report"]["added"] == 1
    assert result["merge_report"]["extra"] == 1


def test_smart_merge_cross_type_text_matches_section_exact(run_smart_merge):
    result = run_smart_merge(
        [_source("Предисловие", is_text=True)],
        [_existing("Предисловие", "100", is_section=True)],
    )
    assert _actions(result) == [("keep", "Предисловие")]


def test_smart_merge_cross_type_separator_matches_plain_text_exact(run_smart_merge):
    result = run_smart_merge(
        [_source("Примечания", is_separator=True)],
        [_existing("Примечания", "106", is_section=False)],
    )
    assert _actions(result) == [("keep", "Примечания")]


def test_smart_merge_is_text_does_not_change_same_type_matching(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге", is_text=True)],
        [_existing("В дороге", "101", is_section=False, work_id="123")],
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_cross_type_exact_beats_same_type_fuzzy(run_smart_merge):
    # LLC-051 осознанное изменение: legacy pass-order quirk (same-type fuzzy
    # beating cross-type exact) устранён — matching глобально ранжируется по
    # confidence, exact match сильнее fuzzy независимо от порядка rows.
    result = run_smart_merge(
        [_source("Посвящение")],
        [
            _existing("Посвящение", "100", is_section=True),
            _existing("Посвящение Пушкину", "101", is_section=False),
        ],
    )
    assert _actions(result) == [
        ("keep", "Посвящение"),
        ("extra", "Посвящение Пушкину"),
    ]


def test_smart_merge_exact_row_beats_earlier_fuzzy_row(run_smart_merge):
    # LLC-051 осознанное изменение: legacy false-positive risk (first row
    # satisfying any predicate wins) устранён — exact match выбирается
    # независимо от позиции row. Побочный эффект: duplication quirk в report
    # для этого сценария больше не воспроизводится.
    result = run_smart_merge(
        [_source("Посвящение")],
        [
            _existing("Посвящение Пушкину", "100"),
            _existing("Посвящение", "101"),
        ],
    )
    assert _actions(result) == [
        ("extra", "Посвящение Пушкину"),
        ("keep", "Посвящение"),
    ]


def test_smart_merge_exact_first_row_wins_when_it_precedes_fuzzy(run_smart_merge):
    result = run_smart_merge(
        [_source("Посвящение")],
        [
            _existing("Посвящение", "100"),
            _existing("Посвящение Пушкину", "101"),
        ],
    )
    assert _actions(result) == [
        ("keep", "Посвящение"),
        ("extra", "Посвящение Пушкину"),
    ]


def test_smart_merge_duplicate_source_rows_consume_existing_row_once(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге"), _source("В дороге")],
        [_existing("В дороге", "101")],
    )
    assert _actions(result) == [("keep", "В дороге"), ("add", "В дороге")]


def test_smart_merge_duplicate_existing_rows_first_match_wins(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге")],
        [_existing("В дороге!", "100"), _existing("В дороге", "101")],
    )
    assert result["merge_report"]["rows"][0]["action"] == "keep"
    assert result["merge_report"]["rows"][0]["site_title"] == "В дороге!"
    assert result["merge_report"]["rows"][1]["action"] == "extra"


def test_smart_merge_unicode_quote_variants_match(run_smart_merge):
    result = run_smart_merge(
        [_source("Посвящение (\u201cВам, мой дар\u201d)")],
        [_existing("Посвящение («Вам, мой дар»)", "101")],
    )
    assert _actions(result) == [("keep", "Посвящение («Вам, мой дар»)")]


def test_smart_merge_substr_match_with_good_ratio(run_smart_merge):
    result = run_smart_merge(
        [_source("Когда из мрака заблужденья")],
        [
            _existing(
                "Когда из мрака заблужденья горячим словом убежденья", "101"
            )
        ],
    )
    assert _actions(result) == [
        ("keep", "Когда из мрака заблужденья горячим словом убежденья")
    ]


def test_smart_merge_observed_prefix_false_positive_generic_pesnya(run_smart_merge):
    # Observed behavior, not necessarily desirable: generic "Песня" can claim
    # a more specific existing row because of the prefix ratio fallback.
    result = run_smart_merge(
        [_source("Песня")],
        [_existing("Песня Ерёмушке", "104")],
    )
    assert _actions(result) == [("keep", "Песня Ерёмушке")]


def test_smart_merge_different_pesnya_titles_do_not_match(run_smart_merge):
    result = run_smart_merge(
        [_source("Песня («Отпусти меня, родная...»)")],
        [_existing("Песня (из «Медвежьей охоты»)", "105")],
    )
    assert _actions(result) == [
        ("extra", "Песня (из «Медвежьей охоты»)"),
        ("add", "Песня («Отпусти меня, родная...»)"),
    ]


def test_smart_merge_observed_single_long_word_overlap_false_positive(run_smart_merge):
    result = run_smart_merge(
        [_source("Посвящение")],
        [_existing("Очень большое торжественное посвящение", "101")],
    )
    assert _actions(result) == [("keep", "Очень большое торжественное посвящение")]


def test_smart_merge_empty_normalized_titles_never_match(run_smart_merge):
    result = run_smart_merge(
        [_source("----")],
        [_existing("...", "101")],
    )
    assert _actions(result) == [("extra", "..."), ("add", "----")]


def test_smart_merge_supports_legacy_string_items(run_smart_merge):
    result = run_smart_merge(
        ["В дороге"],
        [_existing("В дороге", "101")],
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_work_id_is_used_when_it_agrees(run_smart_merge):
    # LLC-051 осознанное изменение: work_id matching реализован (target
    # improvement backlog) — exact work_id считается strongest evidence (1.0)
    # даже при полностью различающихся заголовках.
    result = run_smart_merge(
        [_source("Совсем другой заголовок", work_id="123")],
        [_existing("В дороге", "101", work_id="123")],
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_title_matches_even_when_work_ids_differ(run_smart_merge):
    result = run_smart_merge(
        [_source("В дороге", work_id="999")],
        [_existing("В дороге", "101", work_id="123")],
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_whitespace_only_pages_normalizes_to_empty_and_keeps(run_smart_merge):
    # поведение изменено осознанно: whitespace-only pages нормализуется к пустым
    # и НЕ считается расхождением — replace по факту разницы, а не по наличию
    # любого непустого значения (старая семантика «truthy → replace» убрана).
    result = run_smart_merge(
        [_source("В дороге", pages=" ")],
        [_existing("В дороге", "101")],
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_interrupted_fill_resume_is_prefix(run_smart_merge):
    """Сценарий прерванного заполнения: existing = префикс source в том же
    порядке (текстовые строки с совпадающими страницами). Повторный запуск
    обязан быть идемпотентным: все совпавшие — keep, хвост — add, ни одного
    delete/replace."""
    existing = [
        _existing("Бумбараш зовет на сбор", "201", is_section=True),
        _existing("История глиняной дудочки", "202", is_section=True),
    ]
    existing[0]["pages"] = "4-6"
    existing[1]["pages"] = "9-10"
    result = run_smart_merge(
        [
            _source("Бумбараш зовет на сбор", is_text=True, pages="4-6"),
            _source("История глиняной дудочки", is_text=True, pages="9-10"),
            _source("Дети растут во сне", is_text=True, pages="10-11"),
        ],
        existing,
    )
    assert _actions(result) == [
        ("keep", "Бумбараш зовет на сбор"),
        ("keep", "История глиняной дудочки"),
        ("add", "Дети растут во сне"),
    ]


def test_smart_merge_pages_difference_causes_replace(run_smart_merge):
    existing = [_existing("В дороге", "101")]
    existing[0]["pages"] = "21-22"
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
    )
    assert _actions(result) == [("replace", "В дороге")]


def test_smart_merge_pages_replace_goes_in_place_not_delete(run_smart_merge):
    """REPLACE исполняется обновлением страниц на месте: ни одного перехода
    на /content/delete — строка не удаляется и не пересоздаётся."""
    existing = [_existing("В дороге", "101")]
    existing[0]["pages"] = "21-22"
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
    )
    editor = result["fake_editor"]
    assert ("101", "21-23") in editor.in_place_updates
    delete_urls = [
        c.args[0]
        for c in editor.page.goto.call_args_list
        if c.args and "/content/delete/" in str(c.args[0])
    ]
    assert delete_urls == []


def test_smart_merge_pages_equal_no_replace(run_smart_merge):
    existing = [_existing("В дороге", "101")]
    existing[0]["pages"] = "21-23"
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
    )
    assert _actions(result) == [("keep", "В дороге")]


def test_smart_merge_duplicate_titles_align_positionally(run_smart_merge):
    """Одинаковые названия не перескакивают на уже пройденные строки:
    positional alignment consume-ит их по порядку."""
    existing = [
        _existing("Вступление", "301", is_section=True),
        _existing("Вступление", "302", is_section=True),
    ]
    result = run_smart_merge(
        [
            _source("Вступление", is_text=True),
            _source("Вступление", is_text=True),
        ],
        existing,
    )
    assert _actions(result) == [
        ("keep", "Вступление"),
        ("keep", "Вступление"),
    ]


def test_smart_merge_real_nekrasov_scenario(run_smart_merge):
    existing = [
        _existing("Предисловие", "100", is_section=True),
        _existing("В дороге", "101"),
        _existing("«Когда из мрака заблужденья...»", "102"),
        _existing("Посвящение («Вам, мой дар ценившим и любившим...»)", "103"),
        _existing("Песня Ерёмушке", "104"),
        _existing("Песня (из «Медвежьей охоты»)", "105"),
        _existing("Примечания", "106", is_section=True),
        _existing("Железная дорога", "107"),
    ]
    source = [
        _source("Предисловие", is_text=True, pages="5-18"),
        _source("В дороге", pages="21-23"),
        _source("«Когда из мрака заблужденья...»", pages="23-24"),
        _source(
            "Посвящение («Вам, мой дар ценившим и любившим...»)", pages="25-26"
        ),
        _source("Песня Ерёмушке", pages="100-103"),
        _source("Песня («Отпусти меня, родная...»)", pages="151-152"),
        _source("Железная дорога", pages="85-90"),
        _source("Примечания", is_text=True, pages="201-202"),
    ]

    result = run_smart_merge(source, existing)

    assert _actions(result) == [
        ("replace", "Предисловие"),
        ("replace", "В дороге"),
        ("replace", "«Когда из мрака заблужденья...»"),
        ("replace", "Посвящение («Вам, мой дар ценившим и любившим...»)"),
        ("replace", "Песня Ерёмушке"),
        ("extra", "Песня (из «Медвежьей охоты»)"),
        ("add", "Песня («Отпусти меня, родная...»)"),
        ("replace", "Железная дорога"),
        ("replace", "Примечания"),
    ]
    assert result["merge_report"]["kept"] == 0
    assert result["merge_report"]["replaced"] == 7
    assert result["merge_report"]["added"] == 1
    assert result["merge_report"]["extra"] == 1


def test_merge_report_trailing_extra_row_appears_exactly_once(run_smart_merge):
    # LLC-088 целевое поведение: trailing extra row представлена в report rows
    # ровно один раз — счётчик merge_report.extra соответствует unique rows.
    result = run_smart_merge(
        [_source("В дороге")],
        [_existing("В дороге", "100"), _existing("Лишняя строка", "101")],
    )
    report = result["merge_report"]
    assert report["extra"] == 1
    assert _actions(result) == [
        ("keep", "В дороге"),
        ("extra", "Лишняя строка"),
    ]
    # инвариант DoD: extra count == количество unique extra rows в rows
    extra_rows = [r for r in report["rows"] if r["action"] == "extra"]
    assert len(extra_rows) == report["extra"]


def test_merge_report_interleaved_extra_row_positioned_after_preceding_match(run_smart_merge):
    # LLC-088: extra между двумя matched rows рендерится после предшествующей
    # matched row — пользователь видит исходную относительную позицию.
    result = run_smart_merge(
        [_source("Первая"), _source("Вторая")],
        [
            _existing("Первая", "100"),
            _existing("Лишняя", "101"),
            _existing("Вторая", "102"),
        ],
    )
    assert _actions(result) == [
        ("keep", "Первая"),
        ("extra", "Лишняя"),
        ("keep", "Вторая"),
    ]


def test_merge_report_extra_before_first_matched_row_prepended(run_smart_merge):
    # LLC-088: extra до первой matched row — в начале report, один раз.
    result = run_smart_merge(
        [_source("Вторая")],
        [
            _existing("Лишняя", "100"),
            _existing("Вторая", "101"),
        ],
    )
    rows = _actions(result)
    assert rows.count(("extra", "Лишняя")) == 1
    assert rows.index(("extra", "Лишняя")) < rows.index(("keep", "Вторая"))


def test_smart_merge_unmatched_existing_rows_are_preserved_not_deleted(run_smart_merge):
    result = run_smart_merge(
        [_source("Новая строка")],
        [_existing("Старая строка", "101"), _existing("Другая старая", "102")],
    )
    report = result["merge_report"]
    assert report["extra"] == 2
    assert {row["action"] for row in report["rows"]} == {"extra", "add"}
    assert "delete" not in {row["action"] for row in report["rows"]}
