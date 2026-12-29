"""Tests единого MergePlan формата и dry-run/preview service (LLC-039)."""

import pytest

from livelib_compare.application.preview import (
    available_policies,
    build_merge_preview,
)
from livelib_compare.domain.content import (
    ContentItem,
    ExistingContentRow,
    MergeActionType,
    MergePlan,
)
from livelib_compare.domain.policies import plan_smart_merge, plan_update

pytestmark = pytest.mark.offline


def row(cid, title, is_section=False, work_id="", position=0):
    return ExistingContentRow.from_dict(
        {"content_id": cid, "title": title, "is_section": is_section,
         "work_id": work_id, "position": position}
    )


def item(title, pages="", is_separator=False):
    return ContentItem(search_title=title, pages=pages, is_separator=is_separator)


def test_both_policies_share_one_plan_format():
    for plan in (plan_smart_merge([], []), plan_update([], [])):
        assert isinstance(plan, MergePlan)
        data = plan.to_dict()
        assert set(data) == {"policy", "actions", "summary", "destructive_counts"}
        assert set(data["destructive_counts"]) == {"delete", "replace", "convert", "uncertain"}


def test_destructive_counts_reflect_delete_replace_uncertain():
    items = [item("Шквал", pages="5-31")]
    rows = [
        row("c1", "Шквал", position=0),
        row("c2", "Постороннее", position=1),
    ]
    preview = build_merge_preview("update", items, rows)
    counts = preview["destructive_counts"]
    assert counts["delete"] == 1  # c2 ноль кандидатов
    # replace в update не планируется
    assert counts["replace"] == 0

    preview = build_merge_preview("smart_merge", items, rows[:1])
    assert preview["destructive_counts"]["replace"] == 1
    assert preview["destructive_counts"]["delete"] == 0


def test_preview_lines_are_human_readable_and_cover_actions():
    preview = build_merge_preview(
        "smart_merge", [item("Шквал"), item("Новое")], [row("c1", "Шквал")]
    )
    text = chr(10).join(preview["lines"])
    assert "Оставить" in text and "Шквал" in text
    assert "Добавить" in text and "Новое" in text
    # reorder marker не порождает шумной строки
    assert "Переупорядочить" not in text


def test_uncertain_actions_require_review_and_are_marked():
    preview = build_merge_preview(
        "smart_merge", [item("Шквал", pages="5-31")], [row("c1", "Шквал море")]
    )
    assert preview["requires_review"] is True
    assert any("[проверьте]" in line for line in preview["lines"])


def test_confident_plan_does_not_require_review():
    preview = build_merge_preview("smart_merge", [item("Шквал")], [row("c1", "Шквал")])
    assert preview["requires_review"] is False


def test_preview_plan_is_serializable_for_diagnostics():
    import json

    preview = build_merge_preview("update", [item("Шквал")], [row("c1", "Шквал")])
    # plan можно сохранить в diagnostics/report — strict JSON round-trip
    encoded = json.dumps(preview, ensure_ascii=False)
    decoded = json.loads(encoded)
    assert decoded["plan"]["policy"] == "update"


def test_unknown_policy_rejected_with_available_list():
    with pytest.raises(ValueError) as exc:
        build_merge_preview("unknown", [], [])
    assert "smart_merge" in str(exc.value)


def test_available_policies_match_planners():
    assert available_policies() == ["smart_merge", "update"]


def test_domain_plan_has_no_ui_strings():
    """Не смешиваем UI текст с domain model: русские labels живут только
    в application preview service, domain reasons — технические пояснения."""
    plan = plan_smart_merge([item("Шквал")], [row("c1", "Шквал")])
    for action in plan.actions:
        assert not action.reason.startswith(("Оставить", "Добавить", "Удалить"))


def test_convert_action_preview_no_keyerror():
    """Регрессия 21.12.2026: build_merge_preview падал с KeyError при первом
    CONVERT в плане — _ACTION_LABELS не содержал MergeActionType.CONVERT,
    предпросмотр показывал «Ошибка построения плана» вместо таблицы."""
    # в получателе текстовая строка «Цифры», в источнике — произведение с work_id
    src = item("Цифры")
    src.work_id = "12345"
    rows = [row("c1", "Цифры", position=0)]  # без work_id — текст
    preview = build_merge_preview("smart_merge", [src], rows)
    assert preview["destructive_counts"]["convert"] == 1
    text = chr(10).join(preview["lines"])
    assert "Заменить текст произведением" in text


def test_convert_action_preview_via_premod_value():
    """Тот же сценарий через _premod_value — enrichment пишет work_id туда."""
    src = item("Цифры")
    src.flags["_premod_value"] = "12345"
    rows = [row("c1", "Цифры", position=0)]
    preview = build_merge_preview("smart_merge", [src], rows)
    assert preview["destructive_counts"]["convert"] == 1


def test_author_check_skipped_when_site_spelling_matches():
    """Сверка автора не планируется при посимвольном совпадении отображаемого
    на сайте написания с ручным. е/ё различаем (решение 28.12.2026):
    е/ё-эквивалентность пропускала мусорные edition-строки — отображаемое
    «Николай Гумилев» при заданном «Николай Гумилёв» это верный признак
    мусора, и сверка нужна."""
    from livelib_compare.application.preview import build_fill_badge_rows

    def item_a(title, **kw):
        d = {"search_title": title, "title": title, "author": "Николай Гумилёв",
             "_author_touched": True}
        d.update(kw)
        return d

    rows = [
        {"content_id": "1", "title": "Игра (Драматическая сцена)", "work_id": "10",
         "pages": "28-32", "author": "Николай Гумилёв", "is_section": False, "position": 1},
        {"content_id": "2", "title": "Гондла", "work_id": "11",
         "pages": "100-160", "author": "Николай Гумилёв", "is_section": False, "position": 2},
        {"content_id": "3", "title": "Обед в Бежецке", "work_id": "12",
         "pages": "24-27", "author": "Н.С. Гумилев", "is_section": False, "position": 3},
    ]
    items = [
        item_a("Игра", _premod_value="10", pages="28-32"),
        item_a("Гондла", _premod_value="11", pages="100-160"),
        item_a("Обед в Бежецке", _premod_value="12", pages="24-27"),
    ]
    br = build_fill_badge_rows(plan_smart_merge(items, rows))
    checks = {r["source_title"]: r["author_check"] for r in br}
    assert checks["Игра"] == ""
    assert checks["Гондла"] == ""
    assert checks["Обед в Бежецке"] == "Николай Гумилёв"


def test_author_check_yo_difference_not_skipped():
    """Отображаемое «Николай Гумилев» (без ё) при заданном «Николай Гумилёв» —
    посимвольное расхождение, сверка планируется: это верный признак мусорной
    edition-строки, которую надо вычистить (кейс 28.12.2026)."""
    from livelib_compare.application.preview import build_fill_badge_rows

    rows = [{"content_id": "1", "title": "Игра", "work_id": "10", "pages": "",
             "author": "Николай Гумилев", "is_section": False, "position": 1}]
    items = [{"search_title": "Игра", "title": "Игра", "author": "Николай Гумилёв",
              "_author_touched": True, "_premod_value": "10"}]
    br = build_fill_badge_rows(plan_smart_merge(items, rows))
    assert br[0]["author_check"] == "Николай Гумилёв"


def test_author_check_absent_for_new_work():
    """У строки создания нового произведения бейджа сверки нет: автор
    записывается при создании как задано, сверять нечего (замечание
    архивариуса 28.12.2026)."""
    from livelib_compare.application.preview import build_fill_badge_rows

    items = [{"search_title": "Новое стихотворение", "title": "Новое стихотворение",
              "author": "Николай Гумилёв", "_author_touched": True, "is_new_work": True}]
    br = build_fill_badge_rows(plan_smart_merge(items, []))
    assert br[0]["author_check"] == ""


def test_author_check_absent_without_manual_flag():
    """Без ручной правки автора сверки нет никогда."""
    from livelib_compare.application.preview import build_fill_badge_rows

    rows = [{"content_id": "1", "title": "Игра", "work_id": "10", "pages": "",
             "author": "Н.С. Гумилев", "is_section": False, "position": 1}]
    items = [{"search_title": "Игра", "title": "Игра", "author": "Николай Гумилев",
              "_premod_value": "10"}]
    br = build_fill_badge_rows(plan_smart_merge(items, rows))
    assert br[0]["author_check"] == ""


def test_author_check_absent_for_text_rows():
    """У текстовых строк нет карточки произведения — сверка автора
    бессмысленна, даже если флаг ручной правки остался от размножения
    «вниз», сделанного до смены типа строки (кейс 27.12.2026: «К списку
    условных сокращений» и «Алфавитный указатель» показывали бейдж)."""
    from livelib_compare.application.preview import build_fill_badge_rows

    rows = [{"content_id": "1", "title": "Алфавитный указатель произведений",
             "work_id": "", "pages": "518", "author": "", "is_section": True, "position": 1}]
    items = [{"search_title": "Алфавитный указатель произведений",
              "title": "Алфавитный указатель произведений", "author": "Николай Гумилев",
              "_author_touched": True, "is_text": True, "pages": "518"}]
    br = build_fill_badge_rows(plan_smart_merge(items, rows))
    assert br[0]["author_check"] == ""
def test_author_check_absent_for_separator():
    """Разделитель остаётся текстом на сайте — карточки произведения нет,
    сверять нечего. is_separator — поле ContentItem, а не flags (инцидент
    29.12.2026: разделители «Беатриче»/«Капитаны» получали бейдж сверки
    автора после размножения написания «вниз»)."""
    from livelib_compare.application.preview import build_fill_badge_rows

    rows = [{"content_id": "1", "title": "Беатриче", "work_id": "", "pages": "",
             "author": "", "is_section": True, "position": 1}]
    items = [{"search_title": "Беатриче", "is_separator": True,
              "author": "Николай Гумилёв", "_author_touched": True}]
    br = build_fill_badge_rows(plan_smart_merge(items, rows))
    assert br[0]["author_check"] == ""



def _translator_check(text="", row_wid="10", **over):
    from livelib_compare.application.preview import build_fill_badge_rows

    rows = [{"content_id": "1", "title": "Улыбка", "work_id": row_wid, "pages": "",
             "author": "Рэй Брэдбери", "is_section": False, "position": 1}]
    item = {"search_title": "Улыбка", "title": "Улыбка", "translator": "Лев Жданов",
            "_translator_touched": True, "_premod_value": "10", "_premod_text": text, **over}
    return build_fill_badge_rows(plan_smart_merge([item], rows))[0]["translator_check"]


@pytest.mark.parametrize("text, site, status", [
    ("Рэй Брэдбери. «Улыбка», Л. Жданов , рассказ", "Л. Жданов", "update"),
    ("Рэй Брэдбери. «Улыбка», рассказ", "", "update"),
    ("Рэй Брэдбери. «Улыбка», Н. Галь , рассказ", "Н. Галь", "conflict"),
    ("Рэй Брэдбери. «Улыбка», Л. Жданов, Н. Галь , рассказ", "Л. Жданов, Н. Галь", "multi"),
    ("", "", "unknown"),
])
def test_translator_check_statuses(text, site, status):
    assert _translator_check(text) == {"want": "Лев Жданов", "site": site, "status": status}


def test_translator_check_absent_when_nothing_to_check():
    same = "Рэй Брэдбери. «Улыбка», Лев Жданов , рассказ"
    other = "Рэй Брэдбери. «Улыбка», Л. Жданов , рассказ"
    assert _translator_check(same) == {}
    # без ручной правки инициалы раскрываются, но полное имя не сокращается
    assert _translator_check(other, _translator_touched=False)["status"] == "update"
    assert _translator_check(same, translator="Л. Жданов", _translator_touched=False) == {}
    assert _translator_check("", _translator_touched=False) == {}
    assert _translator_check(other, is_new_work=True) == {}
    assert _translator_check(other, is_text=True) == {}


def test_translator_check_ignores_option_of_another_work():
    # на сайте привязано другое произведение: чей там переводчик, неизвестно
    text = "Рэй Брэдбери. «Улыбка», Л. Жданов , рассказ"
    assert _translator_check(text, row_wid="99")["status"] == "unknown"


@pytest.mark.parametrize("site, want, manual, expected", [
    ("Н. Галь", "Нора Галь", False, "update"),
    ("Нора Галь", "Н. Галь", False, "same"),
    ("Нора Галь", "Н. Галь", True, "update"),
    ("", "Нора Галь", False, "same"),
    ("", "Нора Галь", True, "update"),
    ("Л. Жданов", "Нора Галь", False, "conflict"),
    ("Н. Галь", "Лев Жданов, Нора Галь", True, "multi"),
    ("Н. Галь, Л. Жданов", "Нора Галь", False, "same"),
])
def test_translator_decision(site, want, manual, expected):
    from livelib_compare.domain.scoring import translator_decision

    assert translator_decision(site, want, manual) == expected
