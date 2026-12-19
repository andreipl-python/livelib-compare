"""Unit tests Settings Service (LLC-059): defaults/corrupt/missing/update."""

import json
import os

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def service(tmp_path):
    from livelib_compare.application.settings_service import SettingsService

    return SettingsService(path=str(tmp_path / "settings.json"))


def test_missing_file_returns_full_defaults(service):
    s = service.load()
    assert s["livelib_login"] == ""
    assert s["livelib_password"] == ""
    assert s["telegram_chat_id"] == ""
    assert "telegram_bot_token" in s


def test_corrupt_file_tolerant_defaults(service):
    with open(service.path, "w", encoding="utf-8") as fh:
        fh.write("{not valid json")
    s = service.load()
    assert s["livelib_login"] == ""  # defaults, без исключения


def test_non_dict_file_treated_as_empty(service):
    with open(service.path, "w", encoding="utf-8") as fh:
        json.dump([1, 2, 3], fh)
    s = service.load()
    assert s["livelib_login"] == ""


def test_roundtrip(service):
    service.save({"livelib_login": "user@test.com", "livelib_password": "pw"})
    s = service.load()
    assert s["livelib_login"] == "user@test.com"
    assert s["livelib_password"] == "pw"


def test_wrong_type_replaced_by_default(service):
    service.save({"livelib_login": "ok"})
    # порчу файл вручную wrong type
    data = json.load(open(service.path, encoding="utf-8"))
    data["livelib_login"] = 12345
    with open(service.path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    s = service.load()
    assert s["livelib_login"] == ""  # wrong type → default


def test_unknown_keys_preserved(service):
    """Forward compatibility: unknown keys не теряются."""
    service.save({"livelib_login": "u", "future_key": "future_value"})
    s = service.load()
    assert s["future_key"] == "future_value"


def test_update_semantics(service):
    service.save({"livelib_login": "first"})
    service.update(livelib_login="second", telegram_chat_id="42")
    s = service.load()
    assert s["livelib_login"] == "second"
    assert s["telegram_chat_id"] == "42"


def test_atomic_write_no_tmp_residue(service):
    service.save({"livelib_login": "u"})
    assert os.path.exists(service.path)
    assert not os.path.exists(service.path + ".tmp")


def test_no_file_operations_at_construction(tmp_path):
    from livelib_compare.application.settings_service import SettingsService

    target = str(tmp_path / "subdir" / "settings.json")
    SettingsService(path=target)
    assert not os.path.exists(target)


def test_partial_file_merged_with_defaults(service):
    """Файл с частью ключей: остальные — defaults."""
    with open(service.path, "w", encoding="utf-8") as fh:
        json.dump({"livelib_login": "partial"}, fh)
    s = service.load()
    assert s["livelib_login"] == "partial"
    assert s["livelib_password"] == ""


def test_get_single_key(service):
    service.save({"telegram_chat_id": "99"})
    assert service.get("telegram_chat_id") == "99"
    assert service.get("nonexistent", "fb") == "fb"


# ── consumers не читают settings file напрямую (DoD structural) ──


def test_routes_do_not_access_settings_file_directly():
    import ast
    from pathlib import Path

    src = (
        Path(__file__).resolve().parents[2]
        / "Base"
        / "livelib_compare"
        / "interfaces"
        / "api"
        / "settings_routes.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(src)
    # прямой файловый доступ в routes запрещён — только service
    assert "open(" not in src
    assert "SETTINGS_FILE" not in src
    names = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    assert "get_settings_service" in names
    assert "save_settings" not in names  # legacy write delegate не используется
