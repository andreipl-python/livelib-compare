"""Tests fill-merge preview decisions: convert, extras deletion, overrides,
stale-plan protection и таблица бейджей."""

import queue
import threading
from unittest.mock import MagicMock

import pytest

import content_editor
from livelib_compare.application import content_workflows
from livelib_compare.application.preview import build_fill_badge_rows
from livelib_compare.domain.policies import plan_smart_merge

pytestmark = pytest.mark.offline


def _existing(title, content_id, is_section=False, work_id="", pages=""):
    return {
        "title": title,
        "content_id": content_id,
        "is_section": is_section,
        "work_id": work_id,
        "pages": pages,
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
    """No-op editor double: browser calls поглощаются, вызовы записываются."""

    def __init__(self, rows):
        self.page = MagicMock()
        self._rows = list(rows)
        self.in_place_updates = []
        self.added_as_text = []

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
        self.added_as_text.append(args[0] if args else "")
        return True

    def create_new_work(self, title, author, **kwargs):
        self.created = getattr(self, "created", [])
        self.created.append({"title": title, "author": author, **kwargs})
        return True

    def update_row_pages_in_place(self, content_id, pages):
        self.in_place_updates.append((str(content_id), pages))
        return True


@pytest.fixture
def run_smart_merge(monkeypatch):
    monkeypatch.setattr(
        content_workflows, "send_telegram_notification", lambda *args, **kwargs: None
    )

    def run(works, existing_rows, merge_payload=None):
        result_holder = {}
        editor = FakeEditor(existing_rows)
        content_editor._smart_merge_content(
            editor,
            works,
            existing_rows,
            queue.Queue(),
            threading.Event(),
            result_holder,
            merge_payload=merge_payload,
        )
        result_holder["fake_editor"] = editor
        return result_holder

    return run


def _actions(result_holder):
    return [
        (row["action"], row["site_title"])
        for row in result_holder["merge_report"]["rows"]
    ]


def _delete_urls(editor):
    return [
        c.args[0]
        for c in editor.page.goto.call_args_list
        if c.args and "/content/delete/" in str(c.args[0])
    ]


def _fingerprint(rows):
    return [
        {"content_id": r["content_id"], "title": r["title"], "work_id": r.get("work_id", "")}
        for r in rows
    ]


# ── CONVERT ──


def test_convert_text_row_to_work(run_smart_merge):
    """Текстовая строка в получателе + произведение с work_id в источнике —
    конвертация: строка удаляется, item уходит в добавление."""
    existing = [_existing("В дороге", "101", is_section=True)]
    result = run_smart_merge(
        [_source("В дороге", work_id="12345", pages="21-23")],
        existing,
    )
    assert _actions(result) == [("convert", "В дороге")]
    deletes = _delete_urls(result["fake_editor"])
    assert any("/content/delete/101" in u for u in deletes)
    # item переиспользован в add pipeline (fallback текстом в fake harness)
    assert result["fake_editor"].added_as_text


def test_convert_skipped_by_user_decision(run_smart_merge):
    """Пользователь снял галочку конвертации — строка остаётся как есть."""
    existing = [_existing("В дороге", "101", is_section=True)]
    result = run_smart_merge(
        [_source("В дороге", work_id="12345")],
        existing,
        merge_payload={"decisions": {"skip_convert_cids": ["101"]}},
    )
    assert _actions(result) == [("keep", "В дороге")]
    assert _delete_urls(result["fake_editor"]) == []


def test_force_text_never_converts(run_smart_merge):
    existing = [_existing("В дороге", "101", is_section=True)]
    result = run_smart_merge(
        [_source("В дороге", work_id="12345", _force_text=True)],
        existing,
    )
    assert _actions(result) == [("keep", "В дороге")]


# ── extras deletion ──


def test_extras_preserved_by_default(run_smart_merge):
    existing = [
        _existing("В дороге", "101", is_section=True),
        _existing("Лишняя строка", "102", is_section=True),
    ]
    result = run_smart_merge(
        [_source("В дороге", is_text=True)],
        existing,
    )
    assert _delete_urls(result["fake_editor"]) == []


def test_extras_deleted_by_user_decision(run_smart_merge):
    existing = [
        _existing("В дороге", "101", is_section=True),
        _existing("Лишняя строка", "102", is_section=True),
    ]
    result = run_smart_merge(
        [_source("В дороге", is_text=True)],
        existing,
        merge_payload={"decisions": {"delete_cids": ["102"]}},
    )
    deletes = _delete_urls(result["fake_editor"])
    assert any("/content/delete/102" in u for u in deletes)
    assert not any("/content/delete/101" in u for u in deletes)


# ── pages override ──


def test_pages_update_skipped_by_user_decision(run_smart_merge):
    existing = [_existing("В дороге", "101", pages="21-22")]
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
        merge_payload={"decisions": {"skip_pages_cids": ["101"]}},
    )
    assert _actions(result) == [("keep", "В дороге")]
    assert result["fake_editor"].in_place_updates == []


# ── stale plan protection ──


def test_stale_fingerprint_stops_execution(run_smart_merge):
    existing = [_existing("В дороге", "101", pages="21-22")]
    stale_fp = [{"content_id": "999", "title": "Другое", "work_id": ""}]
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
        merge_payload={"state_fingerprint": stale_fp, "decisions": {}},
    )
    assert result.get("stale_plan") is True
    assert result["fake_editor"].in_place_updates == []
    assert _delete_urls(result["fake_editor"]) == []


def test_matching_fingerprint_allows_execution(run_smart_merge):
    existing = [_existing("В дороге", "101", pages="21-22")]
    result = run_smart_merge(
        [_source("В дороге", pages="21-23")],
        existing,
        merge_payload={"state_fingerprint": _fingerprint(existing), "decisions": {}},
    )
    assert result.get("stale_plan") is not True
    assert ("101", "21-23") in result["fake_editor"].in_place_updates


# ── badge rows builder ──


def test_badge_rows_cover_convert_pages_extra_and_mismatch():
    rows = [
        {"content_id": "c1", "work_id": "", "title": "Текстовая", "pages": "", "is_section": True, "position": 0},
        {"content_id": "c2", "work_id": "", "title": "Со страницами", "pages": "1-2", "is_section": True, "position": 1},
        {"content_id": "c3", "work_id": "777", "title": "Гиперссылка", "pages": "", "is_section": False, "position": 2},
        {"content_id": "c4", "work_id": "", "title": "Лишняя", "pages": "", "is_section": True, "position": 3},
    ]
    items = [
        {"search_title": "Текстовая", "work_id": "123", "is_separator": False},
        {"search_title": "Со страницами", "pages": "1-5", "is_separator": False, "is_text": True},
        {"search_title": "Гиперссылка", "is_separator": False, "is_text": True},
    ]
    plan = plan_smart_merge(items, rows)
    badges = {e["row_title"]: e["badge"] for e in build_fill_badge_rows(plan)}
    assert badges["Текстовая"] == "convert"
    assert badges["Со страницами"] == "pages"
    assert badges["Гиперссылка"] == "type_mismatch"
    assert badges["Лишняя"] == "extra"

    keys = {e["row_title"]: e["decision_key"] for e in build_fill_badge_rows(plan)}
    assert keys["Текстовая"] == "convert"
    assert keys["Со страницами"] == "pages"
    assert keys["Лишняя"] == "extra"
    assert keys["Гиперссылка"] is None


def test_badge_rows_extra_carries_no_source():
    rows = [{"content_id": "c9", "work_id": "", "title": "Лишняя", "pages": "", "is_section": True, "position": 0}]
    plan = plan_smart_merge([], rows)
    entries = build_fill_badge_rows(plan)
    assert len(entries) == 1
    assert entries[0]["kind"] == "extra"
    assert entries[0]["source_title"] == ""
    assert entries[0]["content_id"] == "c9"

# ── конвертация в новое произведение (тип «новое» у совпавшей строки) ──


def test_new_work_matched_row_real_mode_converts_create_first(run_smart_merge, monkeypatch):
    """Боевой режим: тип «новое» у совпавшей строки — конвертация: произведение
    создаётся (dry_run=False), прежняя строка удаляется. Create-first порядок:
    удаление только после успешного создания."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)
    existing = [_existing("Пакахай мяне, салдацік", "201")]
    result = run_smart_merge(
        [_source("Пакахай мяне, салдацік", is_new_work=True, author="Васіль Быкаў")],
        existing,
    )
    assert _actions(result) == [("convert", "Пакахай мяне, салдацік")]
    created = getattr(result["fake_editor"], "created", [])
    assert len(created) == 1
    assert created[0]["dry_run"] is False
    deletes = _delete_urls(result["fake_editor"])
    assert any("/content/delete/201" in u for u in deletes)


def test_new_work_convert_real_mode_no_delete_when_creation_fails(run_smart_merge, monkeypatch):
    """Создание не удалось — прежняя строка НЕ удаляется: create-first защита
    от потери содержимого."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)
    existing = [_existing("Пакахай мяне, салдацік", "201")]
    # создание падает (сайт отказал, нет автора и т.п.)
    monkeypatch.setattr(
        FakeEditor, "create_new_work", lambda self, *a, **k: False
    )
    result = run_smart_merge(
        [_source("Пакахай мяне, салдацік", is_new_work=True, author="Васіль Быкаў")],
        existing,
    )
    deletes = _delete_urls(result["fake_editor"])
    assert not any("/content/delete/201" in u for u in deletes)


def test_new_work_matched_row_test_mode_no_deletion(run_smart_merge, monkeypatch):
    """Тестовый режим: форма прогоняется (dry_run=True), но прежняя строка
    НЕ удаляется никогда — dry-run ничего не создал, удаление было бы
    чистой потерей строки."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: True)
    existing = [_existing("Пакахай мяне, салдацік", "201")]
    result = run_smart_merge(
        [_source("Пакахай мяне, салдацік", is_new_work=True, author="Васіль Быкаў")],
        existing,
    )
    created = getattr(result["fake_editor"], "created", [])
    assert len(created) == 1
    assert created[0]["dry_run"] is True
    deletes = _delete_urls(result["fake_editor"])
    assert not any("/content/delete/201" in u for u in deletes)


def test_new_work_convert_skipped_by_user_decision(run_smart_merge, monkeypatch):
    """Пользователь снял галочку «создать и заменить» в предпросмотре —
    конвертация отменяется, строка остаётся."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)
    existing = [_existing("Пакахай мяне, салдацік", "201")]
    result = run_smart_merge(
        [_source("Пакахай мяне, салдацік", is_new_work=True, author="Васіль Быкаў")],
        existing,
        merge_payload={"decisions": {"skip_convert_cids": ["201"]}},
    )
    assert _actions(result) == [("keep", "Пакахай мяне, салдацік")]
    assert not getattr(result["fake_editor"], "created", [])
    deletes = _delete_urls(result["fake_editor"])
    assert not any("/content/delete/201" in u for u in deletes)


# ── регрессия инцидента 22.12.2026: автор создания — полное имя, не фамилия ──


def test_new_work_fallback_author_is_full_page_author(run_smart_merge, monkeypatch):
    """Инцидент 22.12.2026: у строк без inline-автора fallback брал
    get_filter_author — а тот возвращает ФАМИЛИЮ для фильтра скоринга.
    В поле автора ушло «Навуменка», сервер не нашёл точного совпадения и
    создал мусорного автора с 14 произведениями. Fallback обязан подставлять
    ПОЛНОЕ имя единственного автора книги."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)
    monkeypatch.setattr(
        FakeEditor, "page_authors", ["Іван Навуменка"], raising=False
    )
    result = run_smart_merge(
        [_source("Снежань", is_new_work=True)],
        [],
    )
    created = getattr(result["fake_editor"], "created", [])
    assert len(created) == 1
    assert created[0]["author"] == "Іван Навуменка"


def test_new_work_no_author_multi_author_book_skipped(run_smart_merge, monkeypatch):
    """Многоавторский сборник + строка без inline-автора: автора создания
    знать нельзя — произведение НЕ создаётся (лучше пропуск, чем мусорный
    или анонимный автор в каталоге)."""
    monkeypatch.setattr(content_workflows, "_new_work_test_mode", lambda: False)
    monkeypatch.setattr(
        FakeEditor, "page_authors", ["Автор Перший", "Автор Другий"], raising=False
    )
    result = run_smart_merge(
        [_source("Снежань", is_new_work=True)],
        [],
    )
    created = getattr(result["fake_editor"], "created", [])
    assert not created


# ── узнавание строк по произведению, выбранному при проверке (27.12.2026) ──


def _outcomes(items, rows):
    plan = plan_smart_merge(items, rows)
    return [(e["source_title"], e["outcome"], e["row_title"]) for e in build_fill_badge_rows(plan)]


def test_chosen_work_recognizes_its_row_under_longer_title():
    """edition263274: «Игра» планировалась новой строкой, а «Игра
    (Драматическая сцена)» — то же произведение — считалась лишней."""
    rows = [_existing("Игра (Драматическая сцена)", "1", work_id="1002274655", pages="28-32")]
    assert _outcomes([_source("Игра", _premod_value="1002274655", pages="28-32")], rows) == [
        ("Игра", "keep", "Игра (Драматическая сцена)"),
    ]


def test_exact_work_is_not_taken_by_earlier_similar_title():
    rows = [_existing("Сонет", "1", work_id="20")]
    got = _outcomes([_source("Сонет"), _source("Сонет", _premod_value="20")], rows)
    assert got == [("Сонет", "add_search", ""), ("Сонет", "keep", "Сонет")]


def test_different_works_are_not_merged_by_title():
    rows = [_existing("Выбор веры", "1", work_id="30")]
    got = _outcomes([_source("Выбор", _premod_value="31", _premod_text="Выбор")], rows)
    assert got == [("Выбор", "add_link", ""), ("", "extra", "Выбор веры")]
    rows = [_existing("Выбор («И разворошенное море...»)", "1", work_id="30")]
    got = _outcomes([_source("Выбор", search_alt="Выбор («Созидающий башню...»)")], rows)
    assert got[0][1] == "add_search"


def test_same_title_linked_to_other_work_is_left_for_archivist():
    rows = [_existing("Дитя Аллаха (Арабская сказка)", "1", work_id="40")]
    got = _outcomes([_source("Дитя Аллаха", _premod_value="41")], rows)
    assert [g[1] for g in got] == ["other_work"]
    rows = [_existing("Сонет", "1", work_id="40")]
    assert _outcomes([_source("Сонет", _premod_value="41")], rows)[0][1] == "other_work"
    assert _outcomes([_source("Сонет", is_new_work=True)], rows)[0][1] == "already_exists"


def test_add_outcomes_tell_what_the_row_becomes():
    items = [
        _source("Раздел", is_separator=True), _source("Указатель", is_text=True),
        _source("Новое", is_new_work=True), _source("Найденное", _premod_value="5"),
    ]
    assert [o[1] for o in _outcomes(items, [])] == ["add_separator", "add_text", "add_new", "add_link"]


def test_preview_has_no_english_jargon():
    import re

    rows = [
        _existing("Капитаны", "1", work_id="1", pages="1-2"), _existing("Шквал море", "2"),
        _existing("Ссылка", "3", work_id="3"), _existing("Текст", "4"),
    ]
    items = [_source("Капитаны", pages="3-4", work_id="1"), _source("Шквал"),
             _source("Ссылка", is_text=True), _source("Текст", work_id="9"), _source("Иное")]
    for entry in build_fill_badge_rows(plan_smart_merge(items, rows)):
        assert not re.search(r"[a-z]{3,}", entry["reason"].replace("work/", "")), entry["reason"]


def test_cached_choice_is_marked_and_can_be_forgotten(tmp_path, monkeypatch):
    from livelib_compare.infrastructure import match_cache
    from livelib_compare.interfaces.api.content_routes import _cache_premod_confirmations
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    cache = match_cache.MatchCache(str(tmp_path / "c.json"))
    monkeypatch.setattr(match_cache, "get_match_cache", lambda: cache)
    opt = {"value": "7", "text": "Николай Гумилёв. «Игра (Драматическая сцена)»"}
    item = _source("Игра", author="Н.С. Гумилев")

    # непроверенный средний вариант в память не попадает
    _cache_premod_confirmations(enrich_items_with_premod([item], [{"best_match": {**opt, "suggested": True}}]))
    assert cache.get("Игра", "Гумилев") is None
    _cache_premod_confirmations(enrich_items_with_premod([item], [{"best_match": opt}]))
    assert cache.get("Игра", "Гумилев") == "7"

    _all, best = content_workflows._search_item_cascade(
        None, lambda *a, **k: ([dict(opt)], 1), "Игра", "Игра", "Гумилев", "", "", "",
        queue.Queue(), strict_author=True, full_author="Н.С. Гумилев",
    )
    assert best["cached"] is True

    _cache_premod_confirmations(enrich_items_with_premod([item], [{"rejected": True, "searched": True}]))
    assert cache.get("Игра", "Гумилев") is None
