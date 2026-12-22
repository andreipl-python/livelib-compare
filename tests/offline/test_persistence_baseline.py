"""Baseline tests for current local persistence formats and failure modes.

These are characterization tests: they document existing behavior for saved
comparisons, visualizations, settings and logs, including unsafe or undesirable
failure modes. They use temporary directories and never touch production-like
%LOCALAPPDATA% files.
"""

import json
import os
import re
import tempfile

import pytest

import app as app_module
import livelib_compare.interfaces.api.logs_routes as api_routes
import config
import logging_system
import storage

pytestmark = pytest.mark.offline

flask_app = app_module.app
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


@pytest.fixture
def saved_dir(tmp_path, monkeypatch):
    directory = tmp_path / "saved"
    directory.mkdir()
    monkeypatch.setattr(storage, "SAVED_DIR", str(directory))
    return directory


@pytest.fixture
def viz_dir(tmp_path, monkeypatch):
    directory = tmp_path / "viz"
    directory.mkdir()
    monkeypatch.setattr(storage, "VIZ_DIR", str(directory))
    return directory


@pytest.fixture
def settings_file(tmp_path, monkeypatch):
    path = tmp_path / "settings" / "settings.json"
    monkeypatch.setattr(config, "SETTINGS_FILE", str(path))
    return path


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "livelib_compare.log"
    monkeypatch.setattr(logging_system, "LOG_FILE", str(path))
    monkeypatch.setattr(logging_system, "BACKUP_COUNT", 2)
    return path


@pytest.fixture
def client():
    return flask_app.test_client()


def _write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _is_default_telegram_token(value):
    return value == config._DEFAULT_TELEGRAM_BOT_TOKEN


def _valid_saved_record(**overrides):
    record = {
        "id": "saved-1",
        "name": "Сравнение",
        "url": "https://www.livelib.ru/book/1-example",
        "mode": "editions",
        "editions": [{"title": "Edition", "contents": ["A"]}],
        "created_at": "2000-01-01 00:00:00",
        "updated_at": "2000-01-01 00:00:00",
    }
    record.update(overrides)
    return record


def _valid_viz_record(**overrides):
    record = {
        "id": "viz-1",
        "name": "Визуализация",
        "author_name": "Автор",
        "source_url": "https://www.livelib.ru/author/1-example",
        "books": [{"title": "Book"}],
        "created_at": "2000-01-01 00:00:00",
        "updated_at": "2000-01-01 00:00:00",
    }
    record.update(overrides)
    return record


# ── Saved comparison listing ──


def test_list_saved_missing_directory_raises_file_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "SAVED_DIR", str(tmp_path / "missing"))

    with pytest.raises(FileNotFoundError):
        storage.list_saved()


def test_list_saved_extracts_metadata_defaults_sorts_and_skips_invalid_files(saved_dir):
    _write_json(
        saved_dir / "newest-file-name-does-not-matter.json",
        _valid_saved_record(
            id="newest",
            updated_at="2024-01-02 03:04:05",
            created_at="2024-01-01 00:00:00",
        ),
    )
    _write_json(
        saved_dir / "older.json",
        {
            "id": "older",
            "editions": "abc",
            "updated_at": "2020-01-01 00:00:00",
        },
    )
    _write_json(saved_dir / "minimal.json", {"id": "minimal"})
    _write_json(saved_dir / "missing-id.json", {"name": "skipped"})
    _write_json(saved_dir / "array.json", [])
    (saved_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    (saved_dir / "not-json.txt").write_text("{\"id\": \"ignored\"}", encoding="utf-8")

    assert storage.list_saved() == [
        {
            "id": "newest",
            "name": "Сравнение",
            "url": "https://www.livelib.ru/book/1-example",
            "mode": "editions",
            "edition_count": 1,
            "created_at": "2024-01-01 00:00:00",
            "updated_at": "2024-01-02 03:04:05",
        },
        {
            "id": "older",
            "name": "",
            "url": "",
            "mode": "editions",
            "edition_count": 3,
            "created_at": "",
            "updated_at": "2020-01-01 00:00:00",
        },
        {
            "id": "minimal",
            "name": "",
            "url": "",
            "mode": "editions",
            "edition_count": 0,
            "created_at": "",
            "updated_at": "",
        },
    ]


# ── Saved comparison save/update semantics ──


def test_save_result_creates_canonical_record_with_generated_id(saved_dir):
    result, error = storage.save_result(
        {
            "name": "  Новое сравнение  ",
            "url": "https://www.livelib.ru/book/1-example",
            "mode": "books",
            "editions": [{"title": "Edition"}],
        }
    )

    assert error is None
    assert result["id"].isdigit()
    assert TIMESTAMP_RE.match(result["updated_at"])
    path = saved_dir / f"{result['id']}.json"
    record = _read_json(path)
    assert record == {
        "id": result["id"],
        "name": "Новое сравнение",
        "url": "https://www.livelib.ru/book/1-example",
        "mode": "books",
        "editions": [{"title": "Edition"}],
        "created_at": result["updated_at"],
        "updated_at": result["updated_at"],
        "schema_version": 1,
    }


def test_save_result_update_preserves_old_fields_and_drops_unknown_keys(saved_dir):
    old = _valid_saved_record(
        id="keep",
        name="Старое имя",
        url="old-url",
        mode="books",
        editions=[{"title": "Old"}],
        created_at="2000-01-01 00:00:00",
        updated_at="2000-01-02 00:00:00",
        unknown="dropped-by-save-result",
    )
    _write_json(saved_dir / "keep.json", old)

    result, error = storage.save_result(
        {"id": "keep", "name": "  ", "url": "", "mode": "", "editions": []}
    )

    assert error is None
    assert result["id"] == "keep"
    record = _read_json(saved_dir / "keep.json")
    assert record["name"] == "Старое имя"
    assert record["url"] == "old-url"
    assert record["mode"] == "books"
    assert record["editions"] == [{"title": "Old"}]
    assert record["created_at"] == "2000-01-01 00:00:00"
    assert TIMESTAMP_RE.match(record["updated_at"])
    assert record["updated_at"] != "2000-01-02 00:00:00"
    assert "unknown" not in record


def test_save_result_cannot_clear_existing_name_url_mode_or_editions(saved_dir):
    _write_json(saved_dir / "keep.json", _valid_saved_record(id="keep", editions=[{"x": 1}]))

    result, error = storage.save_result(
        {"id": "keep", "name": "", "url": "", "mode": "", "editions": []}
    )

    assert error is None
    record = _read_json(saved_dir / "keep.json")
    assert record["name"] == "Сравнение"
    assert record["url"] == "https://www.livelib.ru/book/1-example"
    assert record["mode"] == "editions"
    assert record["editions"] == [{"x": 1}]


def test_save_result_new_empty_payload_returns_error_and_creates_no_file(saved_dir):
    result, error = storage.save_result({"id": "empty", "name": "Name", "editions": []})

    assert result is None
    assert error == "Нет данных для сохранения"
    assert not (saved_dir / "empty.json").exists()


def test_save_result_corrupt_existing_file_is_not_reused_but_can_be_overwritten(saved_dir):
    path = saved_dir / "corrupt.json"
    original = "{corrupt"
    path.write_text(original, encoding="utf-8")

    empty_result, empty_error = storage.save_result({"id": "corrupt", "editions": []})
    assert empty_result is None
    assert empty_error == "Нет данных для сохранения"
    assert path.read_text(encoding="utf-8") == original

    result, error = storage.save_result(
        {"id": "corrupt", "name": "Recovered", "editions": [{"title": "New"}]}
    )
    assert error is None
    record = _read_json(path)
    assert record["name"] == "Recovered"
    assert record["editions"] == [{"title": "New"}]
    assert TIMESTAMP_RE.match(record["created_at"])


def test_save_result_accepts_non_list_editions_without_validation(saved_dir):
    result, error = storage.save_result(
        {"id": "wrong-type", "editions": {"not": "a list"}}
    )

    assert error is None
    assert _read_json(saved_dir / "wrong-type.json")["editions"] == {"not": "a list"}


def test_save_result_serialization_error_preserves_existing_valid_file(saved_dir):
    # Исправленный контракт LLC-062: interrupted write не создаёт truncated JSON,
    # прежний файл остаётся валидным (старое поведение: partial corrupt file).
    path = saved_dir / "partial.json"
    path.write_text('{"id":"partial","editions":[1]}', encoding="utf-8")

    with pytest.raises(TypeError, match="not JSON serializable"):
        storage.save_result({"id": "partial", "editions": [object()]})

    partial = path.read_text(encoding="utf-8")
    assert json.loads(partial) == {"id": "partial", "editions": [1]}


def test_save_result_missing_directory_is_created_automatically(tmp_path, monkeypatch):
    # Исправленный контракт LLC-062: shared writer создаёт родительский каталог,
    # FileNotFoundError больше не возникает (старое поведение: FileNotFoundError).
    monkeypatch.setattr(storage, "SAVED_DIR", str(tmp_path / "missing"))

    result, error = storage.save_result({"id": "x", "editions": [{"title": "T"}]})

    assert error is None
    assert (tmp_path / "missing" / "x.json").exists()


def test_save_result_relative_id_is_rejected(saved_dir):
    # Исправленный контракт LLC-063: path traversal id отклоняется,
    # запись вне saved-каталога невозможна (старое поведение: escape).
    result, error = storage.save_result(
        {"id": "../escaped_saved", "name": "Traversal", "editions": [{"title": "T"}]}
    )

    assert result is None
    assert error
    assert not (saved_dir.parent / "escaped_saved.json").exists()
    assert not (saved_dir / "escaped_saved.json").exists()


# ── Saved comparison load/rename/delete ──


def test_load_saved_missing_returns_none_and_valid_file_is_returned_unchanged(saved_dir):
    assert storage.load_saved("missing") is None
    record = _valid_saved_record(id="exact", extra_field="preserved")
    _write_json(saved_dir / "exact.json", record)

    assert storage.load_saved("exact") == record


def test_load_saved_does_not_validate_json_type_or_schema(saved_dir):
    _write_json(saved_dir / "array.json", ["not", "a", "record"])

    assert storage.load_saved("array") == ["not", "a", "record"]


def test_load_saved_corrupt_json_raises_json_decode_error(saved_dir):
    (saved_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        storage.load_saved("corrupt")


def test_rename_saved_missing_returns_false_and_valid_rename_preserves_unknown_keys(saved_dir):
    assert storage.rename_saved("missing", "New") is False
    record = _valid_saved_record(id="rename", unknown="preserved")
    _write_json(saved_dir / "rename.json", record)

    assert storage.rename_saved("rename", "Новое имя") is True
    updated = _read_json(saved_dir / "rename.json")
    assert updated["name"] == "Новое имя"
    assert updated["unknown"] == "preserved"
    assert updated["created_at"] == record["created_at"]
    assert TIMESTAMP_RE.match(updated["updated_at"])
    assert updated["updated_at"] != record["updated_at"]


def test_rename_saved_corrupt_json_raises_json_decode_error(saved_dir):
    (saved_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        storage.rename_saved("corrupt", "New")


def test_delete_saved_removes_existing_file_and_ignores_missing_file(saved_dir):
    _write_json(saved_dir / "delete.json", _valid_saved_record(id="delete"))

    storage.delete_saved("delete")
    assert not (saved_dir / "delete.json").exists()
    storage.delete_saved("delete")


# ── Visualization persistence ──


def test_list_viz_missing_directory_raises_file_not_found(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "VIZ_DIR", str(tmp_path / "missing"))

    with pytest.raises(FileNotFoundError):
        storage.list_viz()


def test_list_viz_extracts_metadata_defaults_sorts_and_skips_invalid_files(viz_dir):
    _write_json(
        viz_dir / "newest.json",
        _valid_viz_record(
            id="newest",
            updated_at="2024-01-02 03:04:05",
            created_at="2024-01-01 00:00:00",
        ),
    )
    _write_json(
        viz_dir / "older.json",
        {"id": "older", "books": "abcd", "updated_at": "2020-01-01 00:00:00"},
    )
    _write_json(viz_dir / "minimal.json", {"id": "minimal"})
    _write_json(viz_dir / "missing-id.json", {"name": "skipped"})
    (viz_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    (viz_dir / "not-json.txt").write_text("{\"id\": \"ignored\"}", encoding="utf-8")

    assert storage.list_viz() == [
        {
            "id": "newest",
            "name": "Визуализация",
            "author_name": "Автор",
            "source_url": "https://www.livelib.ru/author/1-example",
            "book_count": 1,
            "created_at": "2024-01-01 00:00:00",
            "updated_at": "2024-01-02 03:04:05",
        },
        {
            "id": "older",
            "name": "",
            "author_name": "",
            "source_url": "",
            "book_count": 4,
            "created_at": "",
            "updated_at": "2020-01-01 00:00:00",
        },
        {
            "id": "minimal",
            "name": "",
            "author_name": "",
            "source_url": "",
            "book_count": 0,
            "created_at": "",
            "updated_at": "",
        },
    ]


def test_save_viz_creates_canonical_record(viz_dir):
    result, error = storage.save_viz(
        {
            "id": "viz-new",
            "name": "  Визуализация  ",
            "author_name": "Автор",
            "source_url": "source-url",
            "books": [{"title": "Book"}],
        }
    )

    assert error is None
    assert result["id"] == "viz-new"
    record = _read_json(viz_dir / "viz-new.json")
    assert record == {
        "id": "viz-new",
        "name": "Визуализация",
        "author_name": "Автор",
        "source_url": "source-url",
        "books": [{"title": "Book"}],
        "with_series": True,
        "created_at": result["updated_at"],
        "updated_at": result["updated_at"],
        "schema_version": 1,
    }


def test_save_viz_update_preserves_old_fields_books_and_drops_unknown_keys(viz_dir):
    old = _valid_viz_record(
        id="keep",
        name="Старое",
        author_name="Старый автор",
        source_url="old-source",
        books=[{"title": "Old"}],
        created_at="2000-01-01 00:00:00",
        updated_at="2000-01-02 00:00:00",
        unknown="dropped",
    )
    _write_json(viz_dir / "keep.json", old)

    result, error = storage.save_viz(
        {"id": "keep", "name": " ", "author_name": "", "source_url": "", "books": []}
    )

    assert error is None
    record = _read_json(viz_dir / "keep.json")
    assert record["name"] == "Старое"
    assert record["author_name"] == "Старый автор"
    assert record["source_url"] == "old-source"
    assert record["books"] == [{"title": "Old"}]
    assert record["created_at"] == "2000-01-01 00:00:00"
    assert "unknown" not in record


def test_save_viz_new_empty_payload_returns_error_and_creates_no_file(viz_dir):
    result, error = storage.save_viz({"id": "empty", "name": "Name", "books": []})

    assert result is None
    assert error == "Нет данных для сохранения"
    assert not (viz_dir / "empty.json").exists()


def test_save_viz_corrupt_existing_file_is_not_reused_but_can_be_overwritten(viz_dir):
    path = viz_dir / "corrupt.json"
    path.write_text("{corrupt", encoding="utf-8")

    empty_result, empty_error = storage.save_viz({"id": "corrupt", "books": []})
    assert empty_result is None
    assert empty_error == "Нет данных для сохранения"

    result, error = storage.save_viz(
        {"id": "corrupt", "name": "Recovered", "books": [{"title": "New"}]}
    )
    assert error is None
    record = _read_json(path)
    assert record["name"] == "Recovered"
    assert record["books"] == [{"title": "New"}]


def test_save_viz_serialization_error_preserves_existing_valid_file(viz_dir):
    # Исправленный контракт LLC-062: interrupted write не создаёт truncated JSON,
    # прежний файл остаётся валидным (старое поведение: partial corrupt file).
    path = viz_dir / "partial.json"
    path.write_text('{"id":"partial","books":[1]}', encoding="utf-8")

    with pytest.raises(TypeError, match="not JSON serializable"):
        storage.save_viz({"id": "partial", "books": [object()]})

    assert json.loads(path.read_text(encoding="utf-8")) == {"id": "partial", "books": [1]}


def test_save_viz_relative_id_is_rejected(viz_dir):
    # Исправленный контракт LLC-063: path traversal id отклоняется,
    # запись вне viz-каталога невозможна (старое поведение: escape).
    result, error = storage.save_viz(
        {"id": "../escaped_viz", "name": "Traversal", "books": [{"title": "T"}]}
    )

    assert result is None
    assert error
    assert not (viz_dir.parent / "escaped_viz.json").exists()
    assert not (viz_dir / "escaped_viz.json").exists()


def test_load_viz_missing_corrupt_and_unvalidated_schema_behavior(viz_dir):
    assert storage.load_viz("missing") is None
    record = _valid_viz_record(id="exact", extra="preserved")
    _write_json(viz_dir / "exact.json", record)
    assert storage.load_viz("exact") == record

    _write_json(viz_dir / "array.json", {"not": "canonical"})
    assert storage.load_viz("array") == {"not": "canonical"}

    (viz_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        storage.load_viz("corrupt")


def test_rename_viz_missing_valid_and_corrupt_behavior(viz_dir):
    assert storage.rename_viz("missing", "New") is False
    record = _valid_viz_record(id="rename", unknown="preserved")
    _write_json(viz_dir / "rename.json", record)

    assert storage.rename_viz("rename", "Новое имя") is True
    updated = _read_json(viz_dir / "rename.json")
    assert updated["name"] == "Новое имя"
    assert updated["unknown"] == "preserved"

    (viz_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        storage.rename_viz("corrupt", "New")


def test_delete_viz_removes_existing_file_and_ignores_missing_file(viz_dir):
    _write_json(viz_dir / "delete.json", _valid_viz_record(id="delete"))

    storage.delete_viz("delete")
    assert not (viz_dir / "delete.json").exists()
    storage.delete_viz("delete")


# ── Settings persistence ──


def test_load_settings_missing_file_returns_defaults(settings_file):
    settings = config.load_settings()

    assert settings["livelib_login"] == ""
    assert settings["livelib_password"] == ""
    assert settings["telegram_chat_id"] == ""
    assert _is_default_telegram_token(settings["telegram_bot_token"])
    assert set(settings) == {
        "livelib_login",
        "livelib_password",
        "telegram_chat_id",
        "telegram_bot_token",
        # тестовый режим создания произведений — форма заполняется без
        # сохранения, по умолчанию выключен (21.12.2026)
        "new_work_test_mode",
        # язык произведений по умолчанию при немом голосовании (22.12.2026)
        "default_work_lang",
    }
    assert settings["new_work_test_mode"] is False
    assert settings["default_work_lang"] == ""


def test_load_settings_corrupt_json_silently_returns_defaults(settings_file):
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text("{corrupt", encoding="utf-8")

    settings = config.load_settings()

    assert settings["livelib_login"] == ""
    assert _is_default_telegram_token(settings["telegram_bot_token"])


def test_load_settings_merges_partial_keys_preserves_unknown_and_does_not_strip(settings_file):
    settings_file.parent.mkdir(parents=True)
    _write_json(
        settings_file,
        {"livelib_login": "  user  ", "unknown": 123, "livelib_password": "pw"},
    )

    settings = config.load_settings()

    assert settings["livelib_login"] == "  user  "
    assert settings["livelib_password"] == "pw"
    assert settings["unknown"] == 123
    assert settings["telegram_chat_id"] == ""


def test_load_settings_non_dict_json_falls_back_to_defaults(settings_file):
    """LLC-059: strict schema — non-dict JSON (включая list-of-pairs, которое
    legacy dict.update случайно принимал) трактуется как empty → defaults."""
    settings_file.parent.mkdir(parents=True)
    _write_json(settings_file, [["livelib_login", "pair-login"]])
    assert config.load_settings()["livelib_login"] == ""

    _write_json(settings_file, ["not-a-pair"])
    assert config.load_settings()["livelib_login"] == ""


def test_save_settings_creates_parent_directory_and_writes_complete_input(settings_file):
    data = {
        "livelib_login": "user",
        "livelib_password": "secret",
        "telegram_chat_id": "chat",
        "unknown": "preserved",
    }

    config.save_settings(data)

    assert settings_file.exists()
    written = _read_json(settings_file)
    # LLC-059: schema validation дополняет файл schema keys; input keys сохранены
    for key, value in data.items():
        if key == "livelib_password":
            continue  # LLC-060: секреты хранятся encrypted, проверяется roundtrip
        assert written[key] == value
    # LLC-060: password encrypted at rest, plaintext не персистится
    assert written["livelib_password"] != "secret"
    assert config.load_settings()["livelib_password"] == "secret"
    assert "telegram_bot_token" in written  # schema default дополнен
    loaded = config.load_settings()
    assert loaded["unknown"] == "preserved"
    assert _is_default_telegram_token(loaded["telegram_bot_token"])


def test_save_settings_empty_dict_writes_schema_defaults(settings_file):
    """LLC-059: save проходит schema validation — файл всегда содержит
    полный набор schema keys, даже при пустом input."""
    config.save_settings({})

    written = _read_json(settings_file)
    assert written["livelib_login"] == ""
    assert "telegram_bot_token" in written
    loaded = config.load_settings()
    assert loaded["livelib_login"] == ""
    assert _is_default_telegram_token(loaded["telegram_bot_token"])


def test_save_settings_serialization_error_preserves_original_file(settings_file):
    """LLC-059: atomic write — serialization error происходит в tmp file,
    оригинальный settings не повреждается (улучшение legacy partial-write)."""
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text('{"livelib_password":"old"}', encoding="utf-8")

    with pytest.raises(TypeError, match="not JSON serializable"):
        config.save_settings({"livelib_login": "user", "bad": object()})

    # original file цел — atomic tmp+replace не допускает partial write
    surviving = json.loads(settings_file.read_text(encoding="utf-8"))
    assert surviving["livelib_password"] == "old"
    assert config.load_settings()["livelib_password"] == "old"


def test_get_credentials_returns_saved_login_and_password(settings_file):
    settings_file.parent.mkdir(parents=True)
    _write_json(settings_file, {"livelib_login": "user", "livelib_password": "secret"})

    assert config.get_credentials() == ("user", "secret")


# ── Settings HTTP contract ──


def test_get_settings_never_returns_raw_password(client, settings_file):
    """LLC-060: raw password не покидает backend — только sentinel mask и flag."""
    settings_file.parent.mkdir(parents=True)
    _write_json(settings_file, {"livelib_password": "secret"})

    response = client.get("/settings")

    assert response.status_code == 200
    data = response.get_json()
    assert "livelib_password" not in data
    assert data["livelib_password_masked"] == "********"
    assert data["livelib_password_set"] is True
    assert _is_default_telegram_token(data["telegram_bot_token"])


def test_post_settings_strips_login_and_chat_ignores_token_and_writes_defaults(client, settings_file):
    response = client.post(
        "/settings",
        json={
            "livelib_login": "  user  ",
            "livelib_password": "secret",
            "telegram_chat_id": "  chat  ",
            "telegram_bot_token": "ignored-token",
        },
    )

    assert response.status_code == 200
    assert response.get_json() == {"ok": True}
    saved = _read_json(settings_file)
    assert saved["livelib_login"] == "user"
    # LLC-060: encrypted at rest — plaintext в файле нет, roundtrip корректен
    assert saved["livelib_password"] != "secret"
    assert config.load_settings()["livelib_password"] == "secret"
    assert saved["telegram_chat_id"] == "chat"
    assert _is_default_telegram_token(saved["telegram_bot_token"])


def test_post_settings_empty_password_does_not_clear_existing_password(client, settings_file):
    settings_file.parent.mkdir(parents=True)
    _write_json(settings_file, {"livelib_password": "secret"})

    response = client.post("/settings", json={"livelib_password": ""})

    assert response.status_code == 200
    # legacy semantics: пустое не изменяет пароль (roundtrip после encryption)
    assert config.load_settings()["livelib_password"] == "secret"


def test_post_settings_mask_never_saved_as_real_password(client, settings_file):
    """LLC-060 bug fix: roundtrip маски через UI не портит сохранённый пароль."""
    settings_file.parent.mkdir(parents=True)
    _write_json(settings_file, {"livelib_password": "secret"})

    response = client.post("/settings", json={"livelib_password": "******"})

    assert response.status_code == 200
    assert config.load_settings()["livelib_password"] == "secret"


def test_post_settings_with_corrupt_existing_file_rewrites_defaults(client, settings_file):
    settings_file.parent.mkdir(parents=True)
    settings_file.write_text("{corrupt", encoding="utf-8")

    response = client.post("/settings", json={"livelib_login": "user"})

    assert response.status_code == 200
    saved = _read_json(settings_file)
    assert saved["livelib_login"] == "user"
    assert saved["livelib_password"] == ""
    assert _is_default_telegram_token(saved["telegram_bot_token"])


# ── Saved/viz HTTP failure contract ──


def test_saved_http_contract_empty_save_missing_records_and_corrupt_load(client, saved_dir):
    empty_response = client.post("/save", json={"id": "empty", "editions": []})
    assert empty_response.status_code == 400
    assert empty_response.get_json() == {"error": "Нет данных для сохранения"}

    assert client.get("/saved/missing").status_code == 404
    assert client.delete("/saved/missing").status_code == 200
    assert client.delete("/saved/missing").get_json() == {"ok": True}
    assert client.post("/saved/missing/rename", json={"name": "Name"}).status_code == 404
    assert client.post("/saved/missing/rename", json={"name": " "}).status_code == 400

    (saved_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    corrupt_response = client.get("/saved/corrupt")
    assert corrupt_response.status_code == 500
    assert not corrupt_response.is_json
    assert client.get("/saved").get_json() == []


def test_viz_http_contract_empty_save_missing_records_and_corrupt_load(client, viz_dir):
    empty_response = client.post("/viz/save", json={"id": "empty", "books": []})
    assert empty_response.status_code == 400
    assert empty_response.get_json() == {"error": "Нет данных для сохранения"}

    assert client.get("/viz/missing").status_code == 404
    assert client.delete("/viz/missing").status_code == 200
    assert client.delete("/viz/missing").get_json() == {"ok": True}
    assert client.post("/viz/missing/rename", json={"name": "Name"}).status_code == 404
    assert client.post("/viz/missing/rename", json={"name": " "}).status_code == 400

    (viz_dir / "corrupt.json").write_text("{corrupt", encoding="utf-8")
    corrupt_response = client.get("/viz/corrupt")
    assert corrupt_response.status_code == 500
    assert not corrupt_response.is_json
    assert client.get("/viz/list").get_json() == []


# ── Log persistence ──


def test_logging_constants_describe_current_rotation_contract():
    assert logging_system.MAX_LOG_SIZE == 5 * 1024 * 1024
    assert logging_system.BACKUP_COUNT == 2
    assert logging_system.LOG_FILE.endswith("livelib_compare.log")


def test_log_file_helpers_missing_files_return_empty_contract(log_file):
    assert logging_system.get_all_log_files() == []
    assert logging_system.get_log_size_info() == 0
    assert logging_system.export_logs_combined() == ""


def test_log_file_helpers_include_current_and_two_backups_in_order(log_file):
    log_file.parent.mkdir(parents=True)
    log_file.write_text("current", encoding="utf-8")
    for index, text in enumerate(["backup-1", "backup-2", "ignored"], 1):
        log_file.with_name(f"{log_file.name}.{index}").write_text(text, encoding="utf-8")

    files = logging_system.get_all_log_files()

    assert [os.path.basename(path) for path in files] == [
        "livelib_compare.log",
        "livelib_compare.log.1",
        "livelib_compare.log.2",
    ]
    assert logging_system.get_log_size_info() == len("current") + len("backup-1") + len("backup-2")
    assert logging_system.export_logs_combined() == "current\nbackup-1\nbackup-2"


def test_export_logs_skips_undecodable_files_and_still_exports_valid_files(log_file):
    log_file.parent.mkdir(parents=True)
    log_file.write_text("current", encoding="utf-8")
    log_file.with_name(f"{log_file.name}.1").write_bytes(b"\xff\xfe")
    log_file.with_name(f"{log_file.name}.2").write_text("backup-2", encoding="utf-8")

    assert logging_system.export_logs_combined() == "current\nbackup-2"


def test_logging_functions_emit_current_message_shapes(monkeypatch):
    class FakeLogger:
        def __init__(self):
            self.messages = []

        def info(self, message):
            self.messages.append(("info", message))

        def error(self, message):
            self.messages.append(("error", message))

        def debug(self, message):
            self.messages.append(("debug", message))

    fake = FakeLogger()
    monkeypatch.setattr(logging_system, "_logger", fake)

    logging_system.log_task_start("task-1", "parse", {"url": "u"})
    logging_system.log_task_message("task-1", "message")
    logging_system.log_task_end("task-1", "parse")
    logging_system.log_error("context", "error")
    logging_system.log_info("info")
    logging_system.log_debug("debug")

    assert fake.messages == [
        ("info", "[TASK task-1] START parse | {'url': 'u'}"),
        ("info", "[TASK task-1] message"),
        ("info", "[TASK task-1] END parse"),
        ("error", "[ERROR] context: error"),
        ("info", "info"),
        ("debug", "debug"),
    ]


def test_logs_info_and_empty_download_http_contract(client, log_file):
    info_response = client.get("/logs/info")
    assert info_response.status_code == 200
    assert info_response.get_json() == {"path": str(log_file), "size_bytes": 0}

    download_response = client.get("/logs/download")
    assert download_response.status_code == 404
    assert download_response.get_json() == {"error": "Логи пусты"}


def test_logs_info_reports_size_of_current_and_backup_files(client, log_file):
    log_file.parent.mkdir(parents=True)
    log_file.write_text("12345", encoding="utf-8")
    log_file.with_name(f"{log_file.name}.1").write_text("123", encoding="utf-8")

    response = client.get("/logs/info")

    assert response.status_code == 200
    assert response.get_json() == {"path": str(log_file), "size_bytes": 8}


def test_logs_download_is_in_memory_and_leaves_no_temp_files(client, log_file, monkeypatch):
    """LLC-089: export не создаёт persistent temp files, повторные downloads не накапливаются."""
    import tempfile as _tf

    log_file.parent.mkdir(parents=True)
    log_file.write_text("log-content", encoding="utf-8")

    created_files = []
    real_named_temporary_file = _tf.NamedTemporaryFile

    def tracking_named_temporary_file(*args, **kwargs):
        handle = real_named_temporary_file(*args, **kwargs)
        created_files.append(handle.name)
        return handle

    monkeypatch.setattr(_tf, "NamedTemporaryFile", tracking_named_temporary_file)

    response = client.get("/logs/download")

    assert response.status_code == 200
    assert "log-content" in response.get_data(as_text=True)
    assert "attachment" in response.headers.get("Content-Disposition", "")
    assert created_files == [], "export не должен создавать temp files вообще"

    # повторные downloads — контент стабилен, накопления нет
    for _ in range(3):
        repeat = client.get("/logs/download")
        assert repeat.status_code == 200
        assert "log-content" in repeat.get_data(as_text=True)
    assert created_files == []


def test_logs_download_empty_logs_returns_404(client, log_file):
    response = client.get("/logs/download")
    assert response.status_code == 404


def test_save_viz_with_series_roundtrip_and_update_preserves(viz_dir):
    """with_series сохраняется из body; при обновлении без ключа берётся старое значение."""
    result, error = storage.save_viz(
        {
            "id": "viz-ns",
            "name": "Без серий",
            "author_name": "Автор",
            "source_url": "u",
            "books": [{"title": "B"}],
            "with_series": False,
        }
    )
    assert error is None
    assert _read_json(viz_dir / "viz-ns.json")["with_series"] is False

    # обновление без ключа with_series — значение не теряется
    result, error = storage.save_viz(
        {"id": "viz-ns", "name": "Без серий 2", "author_name": "", "source_url": "", "books": []}
    )
    assert error is None
    record = _read_json(viz_dir / "viz-ns.json")
    assert record["with_series"] is False
    assert record["name"] == "Без серий 2"
