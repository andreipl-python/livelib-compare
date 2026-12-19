# -*- coding: utf-8 -*-
"""Event bindings (LLC-075): inline handlers устранены, делегирование покрывает все ссылки."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
JS = ROOT / "Base" / "static" / "js"


def _all_js():
    return "".join(f.read_text(encoding="utf-8") for f in sorted(JS.glob("*.js")))


def test_template_has_no_inline_handlers():
    """index.html не содержит onclick/onchange/oninput/onsubmit атрибутов."""
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    found = re.findall(r'\son(?:click|change|input|submit|keydown|keyup)="', template)
    assert not found, f"inline handlers: {found}"


def test_modules_have_no_inline_onclick_attributes():
    """Динамическая разметка модулей не генерирует inline onclick атрибуты."""
    offenders = []
    for f in sorted(JS.glob("*.js")):
        if f.name == "bindings.js":
            continue
        src = f.read_text(encoding="utf-8")
        for m in re.finditer(r'onclick="', src):
            offenders.append(f"{f.name}:{src[:m.start()].count(chr(10))+1}")
    assert not offenders, f"inline onclick в разметке: {offenders}"


def test_bindings_loaded_before_feature_modules():
    """bindings.js загружается раньше всех feature-модулей (register providers)."""
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    pos = template.index("js/bindings.js")
    for module in ("compare.js", "viz.js", "content.js", "premod.js",
                   "edit-content.js", "saved.js", "favorites.js", "app.js"):
        assert pos < template.index(f"js/{module}"), f"bindings после {module}"
    # api-client первым — bindings использует LLC namespace
    assert template.index("js/api-client.js") < pos


def test_all_data_actions_registered():
    """Каждый data-action в template и динамической разметке имеет регистрацию."""
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    js = _all_js()
    actions = set(re.findall(r'data-action="([a-z0-9-]+)"', template))
    actions |= set(re.findall(r'data-action=\?"([a-z0-9-]+)\?"', js))
    actions |= set(re.findall(r"data-action='([a-z0-9-]+)'", js))
    # динамические template literal вставки data-action="..." в js
    actions |= set(re.findall(r'data-action="([a-z0-9-]+)"', js))
    actions.discard("")
    registered = set(re.findall(r"LLC\.bindings\.register\('([a-z0-9-]+)'", js))
    registered |= set(re.findall(r"^R\('([a-z0-9-]+)'", js, re.M))
    missing = actions - registered
    assert not missing, f"actions без регистрации: {sorted(missing)}"


def test_all_change_input_actions_registered():
    """data-action-change/input в template имеют регистрацию."""
    template = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    js = _all_js()
    registered = set(re.findall(r"^R\('([a-z0-9-]+)'", js, re.M))
    for attr in ("data-action-change", "data-action-input"):
        actions = set(re.findall(attr + r'="([a-z0-9-]+)"', template))
        missing = actions - registered
        assert not missing, f"{attr} без регистрации: {sorted(missing)}"


def test_bindings_syntax_and_structure():
    """bindings.js валиден и предоставляет delegation для click/change/input."""
    module = JS / "bindings.js"
    node = shutil.which("node")
    if node:
        result = subprocess.run(
            [node, "--check", str(module)], capture_output=True, text=True, timeout=15
        )
        assert result.returncode == 0, result.stderr
    src = module.read_text(encoding="utf-8")
    assert "addEventListener('click'" in src
    assert "addEventListener('change'" in src
    assert "addEventListener('input'" in src


def test_noop_action_registered_for_stopprop_replacement():
    """data-action='noop' заменяет чистый stopPropagation в динамической разметке."""
    src = (JS / "bindings.js").read_text(encoding="utf-8")
    assert re.search(r"R\('noop'", src)
    # чистого stopPropagation-onclick в динамической разметке не осталось
    for f in sorted(JS.glob("*.js")):
        assert 'onclick="event.stopPropagation()"' not in f.read_text(encoding="utf-8"), f.name
