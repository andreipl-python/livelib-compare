"""Regression tests password masking contract и credentials storage (LLC-060)."""

import json

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def client():
    from livelib_compare import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def _save(login="user@test.com", password="real-secret-pw"):
    import config

    config.save_settings({"livelib_login": login, "livelib_password": password})


# ── GET contract: raw password никогда не покидает backend ──


def test_get_settings_never_returns_raw_password(client):
    _save(password="real-secret-pw")
    data = client.get("/settings").get_json()
    assert "livelib_password" not in data  # ключ удалён полностью
    body = json.dumps(data)
    assert "real-secret-pw" not in body


def test_get_settings_mask_is_fixed_sentinel(client):
    """Sentinel фиксированной длины — не раскрывает длину пароля."""
    _save(password="x")  # короткий пароль
    data = client.get("/settings").get_json()
    assert data["livelib_password_masked"] == "********"
    assert data["livelib_password_set"] is True


def test_get_settings_no_password_empty_mask(client):
    import config

    config.save_settings({"livelib_password": ""})
    data = client.get("/settings").get_json()
    assert data["livelib_password_masked"] == ""
    assert data["livelib_password_set"] is False


# ── POST contract: маска никогда не становится credential ──


def test_post_mask_does_not_overwrite_real_password(client):
    """Ключевой bug fix: roundtrip маски через UI не портит пароль."""
    _save(password="real-secret-pw")
    # симулируем UI roundtrip: GET → пользователь ничего не менял → POST маски
    data = client.get("/settings").get_json()
    resp = client.post(
        "/settings",
        json={"livelib_password": data["livelib_password_masked"]},
    )
    assert resp.status_code == 200
    import config

    assert config.load_settings()["livelib_password"] == "real-secret-pw"


def test_post_legacy_len_matching_mask_also_safe(client):
    """Legacy переходный период: любая all-asterisks строка — маска."""
    _save(password="real-secret-pw")
    client.post("/settings", json={"livelib_password": "***"})
    import config

    assert config.load_settings()["livelib_password"] == "real-secret-pw"


def test_post_new_password_overwrites(client):
    _save(password="old")
    client.post("/settings", json={"livelib_password": "brand-new"})
    import config

    assert config.load_settings()["livelib_password"] == "brand-new"


def test_post_empty_password_keeps_existing(client):
    """Legacy semantics: пустое значение не изменяет сохранённый пароль."""
    _save(password="to-keep")
    client.post("/settings", json={"livelib_password": ""})
    import config

    assert config.load_settings()["livelib_password"] == "to-keep"


# ── Encryption at rest (DPAPI) ──


def test_password_not_plaintext_at_rest():
    import config

    config.save_settings({"livelib_password": "at-rest-secret"})
    raw = open(config.SETTINGS_FILE, encoding="utf-8").read()
    assert "at-rest-secret" not in raw  # plaintext не персистится


def test_at_rest_blob_roundtrip():
    import config

    config.save_settings({"livelib_password": "roundtrip-pw"})
    assert config.load_settings()["livelib_password"] == "roundtrip-pw"


def test_legacy_plaintext_migration():
    """Legacy plaintext файл читается корректно и шифруется при следующем save."""
    import config

    with open(config.SETTINGS_FILE, "w", encoding="utf-8") as fh:
        json.dump({"livelib_password": "legacy-plain"}, fh)
    # load возвращает расшифрованное (legacy passthrough)
    assert config.load_settings()["livelib_password"] == "legacy-plain"
    # следующий save шифрует at rest
    config.save_settings(config.load_settings())
    raw = open(config.SETTINGS_FILE, encoding="utf-8").read()
    assert "legacy-plain" not in raw


def test_credentials_still_functional_for_workers():
    """get_credentials (browser login flow) получает реальный пароль."""
    import config

    config.save_settings({"livelib_login": "login-x", "livelib_password": "pw-x"})
    assert config.get_credentials() == ("login-x", "pw-x")
