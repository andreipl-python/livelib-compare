# -*- coding: utf-8 -*-
"""Static assets extraction regression (LLC-065).

Фиксирует структуру: CSS/JS вынесены из index.html в static files,
template rendering и initialization order не изменены.
"""

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def client():
    from livelib_compare.factory import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_index_has_no_inline_css_or_js(client):
    html = client.get("/").get_data(as_text=True)
    assert "<style>" not in html
    # inline script body отсутствует; допустим только внешний script tag
    assert "let currentTaskId" not in html
    assert "css/app.css" in html
    assert "js/app.js" in html


def test_static_css_served(client):
    resp = client.get("/static/css/app.css")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert ":root" in body
    assert "toast-error" in body


def test_static_js_served(client):
    resp = client.get("/static/js/app.js")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    # первый statement legacy bundle — initialization order marker
    assert body.startswith("let currentTaskId")
    # финальный блок — DOMContentLoaded init в конце bundle
    assert "renderHistory();" in body


def test_script_tag_at_end_of_body(client):
    """Script загружается в конце body — прежний initialization order."""
    html = client.get("/").get_data(as_text=True)
    script_pos = html.index("<script src")
    body_close_pos = html.index("</body>")
    assert script_pos < body_close_pos
    # между scripts и концом body нет контента; порядок: api-client перед app.js
    between = html[script_pos:body_close_pos]
    scripts = between.count("<script")
    assert scripts >= 2  # api-client.js + app.js (+ feature modules по мере миграции)
    assert between.index("api-client.js") < between.index("js/app.js")
    # нет inline scripts — все внешние
    assert "<script>" not in between


def test_static_assets_no_cache(client):
    """Static assets не кэшируются — локальное приложение всегда отдаёт свежие."""
    resp = client.get("/static/js/app.js")
    cache_control = resp.headers.get("Cache-Control", "")
    assert "no-cache" in cache_control or "max-age=0" in cache_control


def test_jinja_version_still_rendered(client):
    """Template rendering не сломан: {{ version }} подставляется."""
    html = client.get("/").get_data(as_text=True)
    assert "{{ version }}" not in html
    assert "{{" not in html


def test_static_files_exist_in_package():
    from pathlib import Path

    base = Path(__file__).resolve().parents[2] / "Base" / "static"
    assert (base / "css" / "app.css").exists()
    assert (base / "js" / "app.js").exists()
