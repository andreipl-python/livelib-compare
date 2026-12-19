"""Offline-тесты автообновления: версии, state machine, API contract."""

import json

import pytest

pytestmark = pytest.mark.offline

import updater


def test_parse_version_plain():
    assert updater.parse_version("3.2.9") == (3, 2, 9)
    assert updater.parse_version("v3.2.10") == (3, 2, 10)


def test_parse_version_suffixes():
    assert updater.parse_version("3.2.9-beta") == (3, 2, 9)
    assert updater.parse_version("v4") == (4,)


def test_is_newer():
    assert updater.is_newer("3.2.10", "3.2.9")
    assert updater.is_newer("v3.3.0", "3.2.9")
    assert not updater.is_newer("3.2.9", "3.2.9")
    assert not updater.is_newer("3.2.8", "3.2.9")
    assert not updater.is_newer("3.2", "3.2.9")


def test_check_newer_release(monkeypatch):
    monkeypatch.setattr(
        updater,
        "_fetch_latest_release",
        lambda: ("99.0.0", "https://example.com/LiveLibCompare-99.0.0-setup.exe", "https://example.com/rel"),
    )
    state = updater.check_for_update()
    assert state["state"] == "available"
    assert state["latest"] == "99.0.0"
    assert state["available"] is True


def test_check_same_version(monkeypatch):
    monkeypatch.setattr(
        updater,
        "_fetch_latest_release",
        lambda: (updater.APP_VERSION, None, None),
    )
    state = updater.check_for_update()
    assert state["state"] == "none"
    assert state["available"] is False


def test_check_network_error(monkeypatch):
    def boom():
        raise OSError("offline")

    monkeypatch.setattr(updater, "_fetch_latest_release", boom)
    monkeypatch.setattr(updater, "_fetch_latest_release_fallback", boom)
    state = updater.check_for_update()
    assert state["state"] == "error"
    assert state["error"]


def test_download_requires_available_state(monkeypatch):
    monkeypatch.setattr(updater, "_fetch_latest_release", lambda: ("0.0.1", None, None))
    updater.check_for_update()
    assert updater.start_download() is False


def test_download_rejects_nonhttp(monkeypatch):
    monkeypatch.setattr(
        updater,
        "_fetch_latest_release",
        lambda: ("99.0.0", "file:///etc/passwd", None),
    )
    updater.check_for_update()
    assert updater.start_download() is False


def test_apply_requires_ready():
    updater._set(state="idle", installer=None)
    assert updater.launch_installer() is False


@pytest.fixture()
def client():
    from livelib_compare import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


def test_status_endpoint_contract(client):
    resp = client.get("/api/update/status")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["state"] in (
        "idle", "checking", "none", "available", "downloading", "ready", "applying", "error"
    )
    assert "current" in data
    assert "available" in data
    # путь к локальному файлу установщика наружу не отдаётся
    assert "installer" not in data


def test_apply_conflict_when_not_ready(client):
    updater._set(state="idle", installer=None)
    resp = client.post(
        "/api/update/apply",
        headers={"Host": "127.0.0.1:5000"},
    )
    assert resp.status_code == 409


def test_fallback_used_when_api_fails(monkeypatch):
    """api.github.com недоступен — срабатывает html-канал github.com."""
    def boom():
        raise OSError("api blocked")

    monkeypatch.setattr(updater, "_fetch_latest_release", boom)
    monkeypatch.setattr(
        updater,
        "_fetch_latest_release_fallback",
        lambda: ("99.0.0", updater.DOWNLOAD_TEMPLATE.format("99.0.0", "99.0.0"), "https://example.com"),
    )
    state = updater.check_for_update()
    assert state["state"] == "available"
    assert state["latest"] == "99.0.0"


def test_error_when_both_channels_fail(monkeypatch):
    def boom():
        raise OSError("offline")

    monkeypatch.setattr(updater, "_fetch_latest_release", boom)
    monkeypatch.setattr(updater, "_fetch_latest_release_fallback", boom)
    state = updater.check_for_update()
    assert state["state"] == "error"
    assert "нет связи" in state["error"]


def test_download_template_matches_release_naming():
    """Шаблон ссылки повторяет схему именования release.py/installer.iss."""
    url = updater.DOWNLOAD_TEMPLATE.format("3.2.10", "3.2.10")
    assert url.endswith("/download/v3.2.10/LiveLibCompare-3.2.10-setup.exe")


def test_ipv4_first_sorting(monkeypatch):
    """IPv4-адреса идут первыми, IPv6 сохраняются в конце как fallback."""
    import socket as _socket

    v4 = (_socket.AF_INET, 1, 2, "", ("1.2.3.4", 443))
    v6 = (_socket.AF_INET6, 1, 2, "", ("::1", 443, 0, 0))
    monkeypatch.setattr(updater, "_orig_getaddrinfo", lambda *a, **k: [v6, v4, v6])
    result = updater._ipv4_first_getaddrinfo("host", 443)
    assert result[0] == v4
    assert len(result) == 3

    updater.prefer_ipv4()
    assert _socket.getaddrinfo is updater._ipv4_first_getaddrinfo
    # повторный вызов не оборачивает дважды
    updater.prefer_ipv4()
    assert _socket.getaddrinfo is updater._ipv4_first_getaddrinfo
    # глобальный monkeypatch не должен протекать в другие тесты
    _socket.getaddrinfo = updater._orig_getaddrinfo
