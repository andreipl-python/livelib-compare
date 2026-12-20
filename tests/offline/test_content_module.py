# -*- coding: utf-8 -*-
"""Content input/normalization/preview module (LLC-071): structural regression."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS_DIR = ROOT / "Base" / "static" / "js"

CONTENT_FUNCTIONS = [
    "selectContentWidget", "setCopyUrl", "goToCopyContent",
    "normalizeContent", "renderContentPreview", "changeContentType",
    "editContentItem", "saveContentEdit", "editTranslator", "saveTranslatorEdit",
    "removeContentItem", "insertContentItem", "initContentDragDrop",
    "goToContentWithUrl", "contentBackToInput", "startCopyContent", "confirmContentFill",
]


def read(name):
    return (JS_DIR / name).read_text(encoding="utf-8")


def test_content_functions_moved_exactly_once():
    content = read("content.js")
    app = read("app.js")
    for fn in CONTENT_FUNCTIONS:
        assert re.search(rf"^function {fn}\(", content, re.M), f"{fn} не в content.js"
        assert not re.search(rf"^function {fn}\(", app, re.M), f"{fn} дублируется"


def test_content_state_owned_by_module():
    content = read("content.js")
    app = read("app.js")
    assert re.search(r"^let contentNormalizedItems", content, re.M)
    assert not re.search(r"^let contentNormalizedItems", app, re.M)
    assert re.search(r"^let activeContentWidget", content, re.M)


def test_content_uses_typed_api_client():
    content = read("content.js")
    assert "fetch(" not in content
    # fillContent ушёл в fill-merge.js — заполнение идёт через merge preview
    for method in ("normalizeContent", "copyContent"):
        assert f"LLC.api.{method}" in content


def test_fill_payload_contract_preserved():
    """Contract normalized items: fill payload структура не изменена (DoD).

    Fill ушёл в fill-merge.js: payload собирается там и всегда несёт
    merge_payload — заполнение непустого содержания идёт через preview.
    """
    content = read("content.js")
    assert "startFillMergePreview(url,contentNormalizedItems,null)" in content
    fill_merge = read("fill-merge.js")
    assert "items: ctx.items" in fill_merge
    assert "merge_payload" in fill_merge
    # copy payload ключи
    assert "source_url:src,target_url:tgt" in content


def test_index_mapping_warning_documented():
    """Риск задачи: связь индексов с premod result indices задокументирована."""
    content = read("content.js")
    # фраза может переноситься по строкам комментария — проверяем по словам
    compact = content.replace(chr(10), " ").replace("*", "")
    compact = " ".join(compact.split())
    assert "premod result indices" in compact


def test_content_module_load_order():
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    content_pos = html.index("content.js")
    bundle_pos = html.index("js/app.js")
    assert content_pos < bundle_pos


def test_content_syntax_valid():
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, "--check", str(JS_DIR / "content.js")], capture_output=True, timeout=15
    )
    assert result.returncode == 0, result.stderr
