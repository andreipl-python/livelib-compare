# -*- coding: utf-8 -*-
"""Регрессионный тест аудиторской находки (30.12.2026): ссылка-произведение
внутри скобочного пояснения — не произведение строки.

edition431: «Г. Мейринк. День (глава романа «Голем»), c. 131-136» — span
стоит на «Голем» внутри скобок, а произведение строки «День» ссылок не имеет.
До чинилки автором становилось «Г. Мейринк. День (глава романа», названием —
чужой «Голем».

Тест гоняет НАСТОЯЩИЙ extraction из extension/content.js в headless-браузере
— как и аудитор корпуса.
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


def test_paren_link_is_not_the_work():
    items = _extract(_page(
        'Г. Мейринк. День (глава романа '
        '<span class="fantlab work_20458" data-fantlab_type="work" data-fantlab_id="20458">'
        '<a href="/work20458">«Голем»</a></span>), c. 131-136<br/>'
    ))
    assert len(items) == 1
    it = items[0]
    assert it["kind"] == "work"
    assert it["author"] == "Г. Мейринк"
    assert it["title"] == "День"
    # чужой fantlab_id родительского романа не берём
    assert not it.get("fantlab_work_id")


def test_paren_link_multi_author():
    items = _extract(_page(
        'Генри Лайон Олди, Андрей Валентинов, Марина и Сергей Дяченко. '
        'Панская орхидея (из цикла '
        '<span class="fantlab work_1" data-fantlab_type="work" data-fantlab_id="1">'
        '<a href="/work1">«Пентакль»</a></span>), стр. 412-468<br/>'
    ))
    it = items[0]
    assert it["author"] == "Генри Лайон Олди, Андрей Валентинов, Марина и Сергей Дяченко"
    assert it["title"] == "Панская орхидея"
    assert it["pages"] == "412-468"


def test_normal_link_unaffected():
    # обычная строка: ссылка вне скобок — произведение, как раньше
    items = _extract(_page(
        'Р. Говард. <span class="fantlab work_2" data-fantlab_type="work" data-fantlab_id="2">'
        '<a href="/work2">Скользящая тень</a></span> (рассказ), стр. 5-20<br/>'
    ))
    it = items[0]
    assert it["author"] == "Р. Говард"
    assert it["title"] == "Скользящая тень"
    assert it["fantlab_work_id"] == "2"
    assert it["work_type"] == "рассказ"


def test_part_designator_not_in_author():
    # edition854: «Дж. Р. Р. Толкин. Книга I. <Товарищество Кольца>» —
    # обозначение части между автором и ссылкой не относится к имени
    items = _extract(_page(
        'Дж. Р. Р. Толкин. Книга I. '
        '<span class="fantlab work_1667" data-fantlab_type="work" data-fantlab_id="1667">'
        '<a href="/work1667">Товарищество Кольца</a></span> (роман), стр. 12-370<br/>'
    ))
    it = items[0]
    assert it["author"] == "Дж. Р. Р. Толкин"
    assert it["title"] == "Товарищество Кольца"
    assert it["pages"] == "12-370"


def test_translation_only_parens_type_in_brackets():
    # edition396: «(перевод Р. Грищенкова) [микрорассказ], стр. 26-27» —
    # скобки содержат только перевод, а тип в квадратных скобках следом.
    # До чинилки типом становилось «перевод р. грищенкова», настоящий тип
    # терялся (151 случай на 1457 изданиях первого прогона аудитора)
    items = _extract(_page(
        'Роджер Желязны. '
        '<span class="fantlab work_1502" data-fantlab_type="work" data-fantlab_id="1502">'
        '<a href="/work1502">Монстр и дева</a></span> '
        '(<font color=gray>перевод</font> '
        '<a class="agray" title="Ростислав Грищенков" href="/translator3216">Р. Грищенкова</a>)'
        ' [микрорассказ], стр. 26-27<br/>'
    ))
    it = items[0]
    assert it["work_type"] == "микрорассказ"
    assert it["title"] == "Монстр и дева"
    assert it["pages"] == "26-27"
