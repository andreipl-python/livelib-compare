"""Offline tests явной инициализации runtime paths/environment (LLC-021)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def _run_isolated(script, extra_env=None):
    env = dict(os.environ)
    env.pop("PLAYWRIGHT_BROWSERS_PATH", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        env=env,
    )


def test_config_import_has_no_filesystem_or_env_side_effects(tmp_path):
    localapp = tmp_path / "localapp"
    localapp.mkdir()
    script = (
        "import sys, os, json; sys.path.insert(0, 'Base');"
        "import config;"
        "print(json.dumps({"
        "'saved_exists': os.path.exists(config.SAVED_DIR),"
        "'viz_exists': os.path.exists(config.VIZ_DIR),"
        "'pw_env': 'PLAYWRIGHT_BROWSERS_PATH' in os.environ,"
        "}))"
    )
    out = _run_isolated(script, {"LOCALAPPDATA": str(localapp)})
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert data == {"saved_exists": False, "viz_exists": False, "pw_env": False}


def test_init_runtime_paths_creates_dirs_and_sets_env(tmp_path):
    localapp = tmp_path / "localapp"
    localapp.mkdir()
    script = (
        "import sys, os, json; sys.path.insert(0, 'Base');"
        "import config;"
        "config.init_runtime_paths();"
        "config.init_runtime_paths();"  # идемпотентность
        "print(json.dumps({"
        "'saved_exists': os.path.isdir(config.SAVED_DIR),"
        "'viz_exists': os.path.isdir(config.VIZ_DIR),"
        "'pw_env': os.environ.get('PLAYWRIGHT_BROWSERS_PATH'),"
        "'expected': config.BROWSERS_PATH,"
        "}))"
    )
    out = _run_isolated(script, {"LOCALAPPDATA": str(localapp)})
    assert out.returncode == 0, out.stderr
    data = json.loads(out.stdout.strip().splitlines()[-1])
    assert data["saved_exists"] is True
    assert data["viz_exists"] is True
    assert data["pw_env"] == data["expected"]


def test_create_app_performs_explicit_runtime_initialization(monkeypatch):
    import config

    calls = []
    monkeypatch.setattr(config, "init_runtime_paths", lambda: calls.append("init"))

    import livelib_compare.factory as factory_module

    # factory обращается к `config.init_runtime_paths()` через module attribute,
    # поэтому monkeypatch config module перехватывает вызов напрямую.
    factory_module.create_app()

    assert calls == ["init"]


def test_browser_init_entrypoint_imports_runtime_init():
    import ast

    tree = ast.parse((ROOT / "Base" / "browser.py").read_text(encoding="utf-8"))
    names = {
        node.names[0].name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        and node.module == "config"
        and node.names
    }
    assert "init_runtime_paths" in names
