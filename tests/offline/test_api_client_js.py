# -*- coding: utf-8 -*-
"""Typed API client (LLC-066): node-based unit tests + endpoint coverage."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def test_api_client_node_unit_tests():
    """Запускает tests/js/test_api_client.js через node (mocked fetch)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, str(ROOT / "tests" / "js" / "test_api_client.js")],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ALL PASS" in result.stdout


def test_api_client_covers_all_json_endpoints():
    """Каждый JSON endpoint из api_contracts.json имеет typed method в client."""
    client_src = (ROOT / "Base" / "static" / "js" / "api-client.js").read_text(
        encoding="utf-8"
    )
    contracts = json.loads(
        (ROOT / "docs" / "api_contracts.json").read_text(encoding="utf-8")
    )
    missing = []
    for endpoint in contracts["endpoints"]:
        path = endpoint["path"]
        if endpoint.get("kind") == "html":
            continue  # навигационный endpoint — не часть API client
        # path params → конкатенированные фрагменты
        base = path.split("<")[0].rstrip("/")
        if base and base not in client_src:
            missing.append(path)
    assert not missing, f"endpoints без typed methods: {missing}"


def test_api_client_loaded_before_legacy_bundle():
    """Load order: api-client.js строго перед app.js — namespace доступен legacy."""
    html = (ROOT / "Base" / "templates" / "index.html").read_text(encoding="utf-8")
    client_pos = html.index("api-client.js")
    bundle_pos = html.index("js/app.js")
    assert client_pos < bundle_pos


def test_api_client_centralizes_fetch():
    """fetch используется только внутри централизованного request wrapper."""
    client_src = (ROOT / "Base" / "static" / "js" / "api-client.js").read_text(
        encoding="utf-8"
    )
    # единственный прямой вызов fetch — внутри request()
    fetch_count = client_src.count("await fetch(")
    assert fetch_count == 1, f"ожидается 1 централизованный fetch, найдено {fetch_count}"


def test_api_client_syntax_valid():
    """node --check подтверждает синтаксис."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node не установлен")
    result = subprocess.run(
        [node, "--check", str(ROOT / "Base" / "static" / "js" / "api-client.js")],
        capture_output=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
