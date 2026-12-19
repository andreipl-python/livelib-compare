"""Unit tests shared atomic JSON writer (LLC-062)."""

import json
from pathlib import Path
import os
import threading

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def target(tmp_path):
    return str(tmp_path / "data.json")


def write(path, payload):
    from livelib_compare.infrastructure.json_store import atomic_write_json

    return atomic_write_json(path, payload)


def test_roundtrip(target):
    write(target, {"key": "value", "n": 42})
    with open(target, encoding="utf-8") as fh:
        assert json.load(fh) == {"key": "value", "n": 42}


def test_creates_parent_directory(tmp_path):
    path = str(tmp_path / "sub" / "dir" / "data.json")
    write(path, {"a": 1})
    assert os.path.exists(path)


def test_serialization_error_preserves_existing_file(target):
    """Interrupted/failed write: target остаётся прежним валидным JSON."""
    write(target, {"original": True})
    with pytest.raises(TypeError):
        write(target, {"bad": object()})
    with open(target, encoding="utf-8") as fh:
        assert json.load(fh) == {"original": True}  # не truncated


def test_no_tmp_residue_after_write(target):
    write(target, {"x": 1})
    directory = os.path.dirname(target)
    residue = [f for f in os.listdir(directory) if ".tmp" in f]
    assert not residue


def test_no_tmp_residue_after_failure(target):
    with pytest.raises(TypeError):
        write(target, {"bad": object()})
    directory = os.path.dirname(target)
    residue = [f for f in os.listdir(directory) if ".tmp" in f]
    assert not residue


def test_unicode_preserved(target):
    write(target, {"title": "Некрасов — в дороге"})
    with open(target, encoding="utf-8") as fh:
        assert json.load(fh)["title"] == "Некрасов — в дороге"


def test_concurrent_single_user_writes(target):
    """Concurrent writes разных потоков: итоговый файл всегда валидный JSON."""
    errors = []

    def writer(n):
        try:
            for i in range(20):
                write(target, {"writer": n, "iteration": i})
        except Exception as err:  # noqa: BLE001 — фиксируем для assert
            errors.append(err)

    threads = [threading.Thread(target=writer, args=(n,)) for n in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    with open(target, encoding="utf-8") as fh:
        data = json.load(fh)  # валидный JSON в любом итоговом состоянии
    assert "writer" in data


def test_overwrite_replaces_completely(target):
    write(target, {"old_key": "x", "extra": 1})
    write(target, {"new_key": "y"})
    with open(target, encoding="utf-8") as fh:
        data = json.load(fh)
    assert data == {"new_key": "y"}


# ── structural: все JSON writes используют shared writer (DoD) ──


def test_all_json_writes_use_shared_writer():
    import ast

    writers = [
        ("Base/storage.py", "storage"),
        ("Base/livelib_compare/application/settings_service.py", "settings"),
        ("Base/livelib_compare/infrastructure/snapshot_store.py", "snapshots"),
    ]
    root = Path(__file__).resolve().parents[2]
    for relative, label in writers:
        src = (root / relative).read_text(encoding="utf-8")
        tree = ast.parse(src)
        # json.dump внутри модуля допустим только для read-only/tests?
        # write path обязан идти через atomic_write_json
        assert "atomic_write_json" in src, label
        # прямых open(..., "w") для JSON write не должно остаться
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "open" and len(node.args) >= 2:
                    mode = node.args[1]
                    if isinstance(mode, ast.Constant) and mode.value == "w":
                        pytest.fail(f"{label}: direct open(...,'w') остался в {relative}")
