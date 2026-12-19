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


def test_launch_installer_uses_delayed_batch(monkeypatch, tmp_path):
    """Inno проверяет AppMutex при старте — установщик должен запускаться
    через batch с задержкой, а не напрямую (иначе гонка с живым приложением)."""
    installer = tmp_path / "LiveLibCompare-9.9.9-setup.exe"
    installer.write_bytes(b"exe")
    updater._set(state="ready", installer=str(installer))
    popen_calls = []
    written = {}

    import subprocess as sp

    real_open = open

    class FakePopen:
        def __init__(self, args, **kwargs):
            popen_calls.append((args, kwargs))

    def fake_open(path, mode="r", **kw):
        if str(path).endswith("llc_update_runner.bat") and "w" in mode:
            class Writer:
                def __init__(self):
                    self.parts = []

                def write(self, text):
                    self.parts.append(text)

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    written["content"] = "".join(self.parts)

            return Writer()
        return real_open(path, mode, **kw)

    monkeypatch.setattr(updater.subprocess, "Popen", FakePopen)
    monkeypatch.setattr("builtins.open", fake_open)

    assert updater.launch_installer() is True
    assert updater.get_state()["state"] == "applying"
    # запускается cmd с batch-файлом, не сам установщик
    assert popen_calls, "Popen не вызывался"
    args = popen_calls[0][0]
    assert args[0] == "cmd" and args[1] == "/c"
    # путь к batch БЕЗ ручных кавычек: subprocess сам экранирует аргументы,
    # а ручные кавычки дают удвоение ""path"" и cmd не исполняет batch (rc=1)
    assert str(args[2]).endswith("llc_update_runner.bat")
    assert not args[2].startswith('"')
    # batch содержит задержку через ping (timeout.exe мгновенно выходит без
    # консольного stdin — «Input redirection is not supported»),
    # путь к установщику и тихие флаги
    content = written.get("content", "")
    assert "ping.exe" in content
    assert "timeout.exe" not in content
    assert str(installer) in content
    assert "/VERYSILENT" in content
    assert "/LOG=" in content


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
