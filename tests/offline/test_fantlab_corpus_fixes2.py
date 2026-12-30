# -*- coding: utf-8 -*-
"""Регрессионные тесты финального корпусного аудита (31.12.2026):

А9  — журнальный заголовок между автором и ссылкой не залипает в автора:
      «Вячеслав Рыбаков. На излете перестроечных надежд. <Письмо живым людям>»;
А10 — двойная нумерация академических изданий «167. 1. <ссылка>» — не автор;
А11 — пустая ссылка fantlab «<a href="/workN"></a>» — не произведение
      с пустым названием, а текстовая строка.

Тест гоняет НАСТОЯЩИЙ extraction из extension/content.js в headless-браузере.
"""
import io
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "Base"))

pytestmark = pytest.mark.offline

pw = pytest.importorskip("playwright.sync_api")


def _extract(html):
    src = io.open(
        os.path.join(os.path.dirname(__file__), "..", "..", "extension", "content.js"),
        encoding="utf-8",
    ).read()
    m = re.search(r"\(\(\) => \{(.*?)(?:// --- кнопка ---)", src, re.S)
    body = m.group(1)
    body = re.sub(
        r"if \(window\.__llcInjected\) return;\s*window\.__llcInjected = true;", "", body
    )
    js = body + "\n;return JSON.stringify({meta: bookMeta(), items: extract()});"
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pwctx:
        browser = pwctx.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_content(html, wait_until="load")
        out = page.evaluate("(function(){" + js + "})()")
        browser.close()
    return json.loads(out)["items"]


def _page(li_html):
    return (
        '<html><body><div><span id="content"></span>'
        '<ol><li class="element-of-list">' + li_html + "</li></ol></div></body></html>"
    )


def _work_span(work_id, title):
    return (
        '<span class="fantlab work_%d" data-fantlab_type="work" data-fantlab_id="%d">'
        '<a href="/work%d">%s</a></span>' % (work_id, work_id, work_id, title)
    )


# ── А9: журнальный заголовок не залипает в автора ─────────────────

def test_journal_headline_not_in_author():
    items = _extract(_page(
        'Вячеслав Рыбаков. На излете перестроечных надежд. '
        + _work_span(7341, 'Письмо живым людям') + ' (статья), стр. 17-26<br/>'
    ))
    it = items[0]
    assert it["author"] == "Вячеслав Рыбаков"
    assert it["title"] == "Письмо живым людям"
    # заголовок публикации не теряется — уходит в отдельное поле
    assert it.get("pub_title") == "На излете перестроечных надежд"


def test_cycle_designation_not_in_author():
    items = _extract(_page(
        'А. Ф. Писемский. Из цикла «Русские лгуны». '
        + _work_span(1, 'Плут') + ' (рассказ), стр. 5<br/>'
    ))
    it = items[0]
    assert it["author"] == "А. Ф. Писемский"


def test_initials_author_not_broken_by_segmentation():
    # контроль: инициалы не разрывают автора на ложные сегменты
    items = _extract(_page(
        'Дж. Р. Р. Толкин. '
        + _work_span(2, 'Товарищество Кольца') + ' (роман), стр. 7-450<br/>'
    ))
    assert items[0]["author"] == "Дж. Р. Р. Толкин"


def test_compact_initials_author():
    items = _extract(_page(
        'В.С. Высоцкий. Из цикла песен для дискоспектакля. '
        + _work_span(3, 'Баллада') + ' (стихотворение), стр. 10<br/>'
    ))
    assert items[0]["author"] == "В.С. Высоцкий"


def test_plain_author_unchanged():
    items = _extract(_page(
        'Дэн Симмонс. ' + _work_span(4, 'Гиперион') + ' (роман), стр. 7-450<br/>'
    ))
    assert items[0]["author"] == "Дэн Симмонс"


# ── А10: двойная нумерация — не автор ──────────────────────────────

def test_double_numbering_not_author():
    items = _extract(_page(
        '167. 1. ' + _work_span(744427, 'Словно ветер страны счастливой…')
        + ' (стихотворение), стр. 224<br/>'
    ))
    it = items[0]
    assert it["author"] == ""
    assert it["title"] == "Словно ветер страны счастливой…"


def test_numbering_before_real_author_survives():
    items = _extract(_page(
        '167. Н. Гумилев. ' + _work_span(5, 'Жираф')
        + ' (стихотворение), стр. 224<br/>'
    ))
    assert items[0]["author"] == "Н. Гумилев"


# ── А12: одностраничное произведение «стр. 7» не теряет страницу ─────

def test_single_page_preserved():
    items = _extract(_page(
        'Фёдор Абрамов. ' + _work_span(325134, 'Кошка-самоубийца')
        + ' (микрорассказ), стр. 7<br/>'
    ))
    assert items[0]["pages"] == "7"


def test_page_range_still_works():
    items = _extract(_page(
        'Аркадий Гаврилов. ' + _work_span(1840446, 'Кошка со сковородкой')
        + ' (микрорассказ), стр. 140-141<br/>'
    ))
    assert items[0]["pages"] == "140-141"


# ── А11: пустая ссылка — текстовая строка ──────────────────────────

def test_empty_anchor_is_not_work():
    items = _extract(_page(
        'James G. Ballard. '
        '<span class="fantlab work_63475" data-fantlab_type="work" data-fantlab_id="63475">'
        '<a href="/work63475"></a></span> (рассказ), str. 95<br/>'
    ))
    it = items[0]
    assert it["kind"] == "text"
    # название-заглушка не пустое — строка видна в предпросмотре как текст
    assert it["title"]


# ── А13: строка, завёрнутая в <strong>, не невидимка ───────────────

def test_strong_wrapped_row_is_work():
    items = _extract(_page(
        '<strong>Рэй Брэдбери. '
        '<span class="fantlab work_6119" data-fantlab_type="work" data-fantlab_id="6119">'
        '<a href="/work6119">Калейдоскоп</a></span></strong>'
        ' (радиоспектакль), стр. 1<br/>'
    ))
    assert items[0]["kind"] == "work"
    assert items[0]["author"] == "Рэй Брэдбери"
    assert items[0]["title"] == "Калейдоскоп"


def _nested_page(author_header, children_html):
    return (
        '<html><body><div><span id="content"></span><ol>'
        '<li class="element-of-list">' + author_header + '<br/>'
        '<ol style="list-style-type: circle;">' + children_html + '</ol></li>'
        '</ol></div></body></html>'
    )


def _child_li(text_before, work_id, title, tail):
    return (
        '<li class="element-of-list">' + text_before
        + '<span class="fantlab work_%d" data-fantlab_type="work" data-fantlab_id="%d">'
        '<a href="/work%d">%s</a></span>' % (work_id, work_id, work_id, title)
        + tail + '<br/></li>'
    )


# ── В1: наследование авторов от одноавторского раздела ─────────────

def test_single_author_section_inherited():
    items = _extract(_nested_page(
        'Виктор Буренин. Из цикла «Военно-политические отголоски»',
        _child_li('', 1769615, 'Сонет', ' (стихотворение), стр. 49')
    ))
    works = [i for i in items if i["kind"] == "work"]
    assert works[0]["author"] == "Виктор Буренин"
    assert works[0].get("author_inherited") is True


def test_multi_author_section_not_inherited():
    items = _extract(_nested_page(
        'А. Валентинов, М. и С. Дяченко, Г. Л. Олди. Пойдём в подвал? (Из цикла «Пентакль»)',
        _child_li('', 100, 'Сосед', ' (рассказ), стр. 10')
    ))
    works = [i for i in items if i["kind"] == "work"]
    assert not works[0]["author"]


def test_structural_section_not_inherited():
    items = _extract(_nested_page(
        'Часть первая',
        _child_li('', 101, 'Рассказ', ' (рассказ), стр. 10')
    ))
    works = [i for i in items if i["kind"] == "work"]
    assert not works[0]["author"]


def test_explicit_author_not_overridden():
    items = _extract(_nested_page(
        'Виктор Буренин',
        _child_li('Иван Иванов. ', 102, 'Гость', ' (рассказ), стр. 10')
    ))
    works = [i for i in items if i["kind"] == "work"]
    assert works[0]["author"] == "Иван Иванов"


def test_linkless_poem_inherits_section_author():
    # безссылочное стихотворение внутри авторского раздела (ed12586)
    items = _extract(_nested_page(
        'ВЛАДИМИР СОЛОВЬЕВ',
        '<li class="element-of-list">Красногвардеец (стихотворение), стр. 63<br/></li>'
    ))
    # текстовая строка несёт унаследованного автора отдельным полем
    texts = [i for i in items if i["kind"] == "text"]
    assert texts and texts[0].get("inherited_author") == "ВЛАДИМИР СОЛОВЬЕВ"
