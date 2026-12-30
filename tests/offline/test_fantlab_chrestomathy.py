# -*- coding: utf-8 -*-
"""Хрестоматийная вложенность (1.1.2027, корпусной разбор edition482625):

- авторские секции с годами жизни «Николай Гумилев 1886—1921» наследуются —
  годы это биографическая аннотация, не часть имени;
- цикл «Подвальные» внутри авторской секции НЕ перебивает поэта —
  унаследованный автор сильнее вложенного раздела.

Гоняется настоящий extraction из extension/content.js в headless-браузере
на сохранённой странице корпуса.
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

PAGE = r"C:\Users\Andrei\CascadeProjects\fantlab_corpus\pages\edition482625.html"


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


@pytest.fixture(scope="module")
def items():
    if not os.path.exists(PAGE):
        pytest.skip("корпусная страница недоступна")
    return _extract(io.open(PAGE, encoding="utf-8").read())


def test_author_sections_with_life_years_inherit(items):
    """«Николай Гумилев 1886—1921» — авторская секция несмотря на годы"""
    works = [it for it in items if it.get("kind") == "work"]
    gumilev = [it for it in works if (it.get("author") or "") == "Николай Гумилев"]
    assert gumilev, "стихи Гумилева не получили автора: " + json.dumps(
        [it.get("title") for it in works[:8]], ensure_ascii=False
    )
    # годы не залипают в имя
    assert all("1886" not in (it.get("author") or "") for it in works)


def test_cycle_inside_author_section_does_not_shadow(items):
    """цикл «Подвальные» внутри секции Аделаиды Герцык не становится автором"""
    works = [it for it in items if it.get("kind") == "work"]
    podvalnye = [
        it for it in works if (it.get("title") or "").startswith("«Нас заточили")
    ]
    assert podvalnye, "стих цикла «Подвальные» не найден в разборе"
    assert podvalnye[0].get("author") == "Аделаида Герцык", repr(
        podvalnye[0].get("author")
    )
    # и вообще никто не получил «автора» Подвальные
    assert not any((it.get("author") or "") == "Подвальные" for it in works)


def test_missing_author_massively_reduced(items):
    works = [it for it in items if it.get("kind") == "work"]
    missing = [it for it in works if not (it.get("author") or "").strip()]
    # было 594 из 735 — после исправления большинство получает автора
    assert len(missing) < len(works) // 2, (
        f"без автора {len(missing)} из {len(works)}"
    )
