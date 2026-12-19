# -*- coding: utf-8 -*-
"""Path traversal и schema versioning/migrations для saved/viz storage (LLC-063)."""

import json

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def storage_dirs(tmp_path, monkeypatch):
    import storage

    saved = tmp_path / "saved"
    viz = tmp_path / "viz"
    saved.mkdir()
    viz.mkdir()
    monkeypatch.setattr(storage, "SAVED_DIR", str(saved))
    monkeypatch.setattr(storage, "VIZ_DIR", str(viz))
    return storage, saved, viz


# ── Path traversal: malicious IDs отклоняются (DoD) ──

TRAVERSAL_IDS = [
    "../escape",
    "..\\escape",
    "a/b",
    "a\\b",
    "..",
    ".",
    "",
    "x" * 200,  # overlong
    "id with space",
    "id;semicolon",
    "id\x00null",
]


SAVE_TRAVERSAL_IDS = [x for x in TRAVERSAL_IDS if x != ""]  # "" → generated id (legacy)


@pytest.mark.parametrize("bad_id", SAVE_TRAVERSAL_IDS)
def test_save_result_rejects_malicious_ids(storage_dirs, bad_id):
    storage, saved, _ = storage_dirs
    result, error = storage.save_result(
        {"id": bad_id, "editions": [{"title": "T"}]}
    )
    assert result is None
    assert error
    # ничего не записано ни внутри, ни снаружи каталога
    assert list(saved.iterdir()) == []


@pytest.mark.parametrize("bad_id", SAVE_TRAVERSAL_IDS)
def test_save_viz_rejects_malicious_ids(storage_dirs, bad_id):
    storage, _, viz = storage_dirs
    result, error = storage.save_viz({"id": bad_id, "books": [{"title": "T"}]})
    assert result is None
    assert error
    assert list(viz.iterdir()) == []


@pytest.mark.parametrize("bad_id", TRAVERSAL_IDS)
def test_load_saved_rejects_malicious_ids(storage_dirs, bad_id):
    storage, saved, _ = storage_dirs
    # даже если файл существует внутри каталога под странным именем
    (saved / "x.json").write_text("{}", encoding="utf-8")
    assert storage.load_saved(bad_id) is None


@pytest.mark.parametrize("bad_id", TRAVERSAL_IDS)
def test_load_viz_rejects_malicious_ids(storage_dirs, bad_id):
    storage, _, viz = storage_dirs
    assert storage.load_viz(bad_id) is None


def test_delete_saved_does_not_escape_directory(storage_dirs):
    storage, saved, _ = storage_dirs
    outside = saved.parent / "outside.json"
    outside.write_text("{}", encoding="utf-8")

    storage.delete_saved("../outside")

    assert outside.exists()  # файл вне каталога не тронут


def test_delete_viz_does_not_escape_directory(storage_dirs):
    storage, _, viz = storage_dirs
    outside = viz.parent / "outside_viz.json"
    outside.write_text("{}", encoding="utf-8")

    storage.delete_viz("../outside_viz")

    assert outside.exists()


def test_rename_saved_rejects_malicious_ids(storage_dirs):
    storage, saved, _ = storage_dirs
    assert storage.rename_saved("../x", "new name") is False


def test_rename_viz_rejects_malicious_ids(storage_dirs):
    storage, _, viz = storage_dirs
    assert storage.rename_viz("..\\x", "new name") is False


def test_valid_ids_accepted(storage_dirs):
    """Legitimate ids: timestamps, slug-подобные — продолжают работать."""
    storage, saved, viz = storage_dirs
    for good in ["1771793941954", "abc", "A-b_c-2", "0"]:
        assert storage.is_valid_save_id(good), good
    result, error = storage.save_result(
        {"id": "1771793941954", "editions": [{"title": "T"}]}
    )
    assert error is None
    assert result["id"] == "1771793941954"


# ── Schema versioning: writes штампуют версию ──


def test_save_result_writes_schema_version(storage_dirs):
    storage, saved, _ = storage_dirs
    storage.save_result({"id": "v1", "editions": [{"title": "T"}]})
    data = json.loads((saved / "v1.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == storage.SAVED_SCHEMA_VERSION


def test_save_viz_writes_schema_version(storage_dirs):
    storage, _, viz = storage_dirs
    storage.save_viz({"id": "v1", "books": [{"title": "T"}]})
    data = json.loads((viz / "v1.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == storage.VIZ_SCHEMA_VERSION


# ── Migrations: старые файлы читаются (DoD), данные не теряются ──


def test_legacy_file_without_version_reads_with_all_fields(storage_dirs):
    """Файл legacy формата (без schema_version) читается полностью."""
    storage, saved, _ = storage_dirs
    legacy = {
        "id": "legacy1",
        "name": "Старое сохранение",
        "url": "https://www.livelib.ru/book/x",
        "editions": [{"title": "Книга", "extra_nested": {"a": 1}}],
        "created_at": "2024-01-01 00:00:00",
        "updated_at": "2024-01-01 00:00:00",
        "unknown_future_field": {"preserved": True},
    }
    (saved / "legacy1.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
    )

    data = storage.load_saved("legacy1")

    assert data["name"] == "Старое сохранение"
    assert data["editions"] == legacy["editions"]
    assert data["unknown_future_field"] == {"preserved": True}
    assert data["mode"] == "editions"  # default миграции 0→1


def test_legacy_viz_file_without_version_reads_fully(storage_dirs):
    storage, _, viz = storage_dirs
    legacy = {
        "id": "legacyv",
        "name": "Визуализация",
        "books": [{"title": "B", "data": [1, 2, 3]}],
        "created_at": "2024-01-01 00:00:00",
        "updated_at": "2024-01-01 00:00:00",
    }
    (viz / "legacyv.json").write_text(
        json.dumps(legacy, ensure_ascii=False), encoding="utf-8"
    )

    data = storage.load_viz("legacyv")

    assert data["books"] == legacy["books"]
    assert data["name"] == "Визуализация"


def test_migration_chain_applied_in_order(storage_dirs):
    """Цепочка миграций применяется последовательно; промежуточные данные сохраняются."""
    import storage as storage_module

    storage, saved, _ = storage_dirs

    def mig0(d):
        d = dict(d)
        d["mig0_applied"] = True
        return d

    def mig1(d):
        d = dict(d)
        d["mig1_applied"] = True
        return d

    original = dict(storage_module._SAVED_MIGRATIONS)
    try:
        storage_module._SAVED_MIGRATIONS.update({0: mig0, 1: mig1})
        storage_module.SAVED_SCHEMA_VERSION = 2
        (saved / "chain.json").write_text(
            json.dumps({"id": "chain", "editions": []}), encoding="utf-8"
        )

        data = storage_module.load_saved("chain")

        assert data["mig0_applied"] is True
        assert data["mig1_applied"] is True
    finally:
        storage_module._SAVED_MIGRATIONS.clear()
        storage_module._SAVED_MIGRATIONS.update(original)
        storage_module.SAVED_SCHEMA_VERSION = 1


def test_newer_version_file_reads_forward_tolerant(storage_dirs):
    """Файл от более новой версии приложения читается как есть — без потерь."""
    storage, saved, _ = storage_dirs
    future = {"id": "future", "schema_version": 99, "new_field": "kept", "editions": []}
    (saved / "future.json").write_text(json.dumps(future), encoding="utf-8")

    data = storage.load_saved("future")

    assert data["new_field"] == "kept"


def test_list_saved_includes_legacy_files(storage_dirs):
    storage, saved, _ = storage_dirs
    (saved / "old.json").write_text(
        json.dumps({"id": "old", "name": "Legacy", "editions": [{"t": 1}]}),
        encoding="utf-8",
    )

    items = storage.list_saved()

    assert len(items) == 1
    assert items[0]["id"] == "old"
    assert items[0]["edition_count"] == 1
    assert items[0]["mode"] == "editions"
