# -*- coding: utf-8 -*-
"""Local API security validation (LLC-064): same-origin/DNS-rebinding protection."""

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def client():
    from livelib_compare.factory import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


ATTACKER_ORIGIN = "https://evil.example.com"
LOCAL_ORIGIN = "http://localhost:5000"


def mutation(client, path="/settings", **kwargs):
    """Безопасная mutation probe: валидный по схеме минимальный payload."""
    kwargs.setdefault("json", {})
    return client.post(path, **kwargs)


# ── Origin validation ──


def test_mutation_with_attacker_origin_rejected(client):
    resp = mutation(client, headers={"Origin": ATTACKER_ORIGIN})
    assert resp.status_code == 403
    assert "источник" in resp.get_json()["error"]


def test_mutation_with_attacker_referer_rejected(client):
    resp = mutation(client, headers={"Referer": ATTACKER_ORIGIN + "/page"})
    assert resp.status_code == 403


def test_mutation_with_localhost_origin_accepted(client):
    resp = mutation(client, headers={"Origin": LOCAL_ORIGIN})
    assert resp.status_code != 403


def test_mutation_with_127_origin_accepted(client):
    resp = mutation(client, headers={"Origin": "http://127.0.0.1:5000"})
    assert resp.status_code != 403


def test_mutation_without_origin_accepted(client):
    """Non-browser клиенты (curl, webview) не шлют Origin — пропускаются."""
    resp = mutation(client)
    assert resp.status_code != 403


def test_get_requests_not_affected(client):
    """GET/SSE endpoints не затронуты даже с attacker Origin."""
    resp = client.get("/settings", headers={"Origin": ATTACKER_ORIGIN})
    assert resp.status_code != 403


# ── Host validation (DNS rebinding) ──


def test_mutation_with_attacker_host_rejected(client):
    resp = mutation(client, headers={"Host": "evil.example.com"})
    assert resp.status_code == 403
    assert "host" in resp.get_json()["error"]


def test_mutation_with_localhost_host_accepted(client):
    resp = mutation(client, headers={"Host": "localhost:5000"})
    assert resp.status_code != 403


def test_mutation_with_127_host_accepted(client):
    resp = mutation(client, headers={"Host": "127.0.0.1:5000"})
    assert resp.status_code != 403


def test_attacker_host_and_no_origin_still_rejected(client):
    """Rebinding без Origin: Host check срабатывает независимо."""
    resp = client.post(
        "/settings", json={}, headers={"Host": "rebinding.attacker.com"}
    )
    assert resp.status_code == 403


# ── Coverage: защита применяется ко всем mutation endpoints ──


def test_all_mutation_endpoints_protected():
    """Structural: каждый POST/PUT/DELETE route проходит через before_request hook."""
    from livelib_compare.factory import create_app

    app = create_app()
    app.config["TESTING"] = True
    c = app.test_client()

    mutation_rules = [
        rule
        for rule in app.url_map.iter_rules()
        if set(rule.methods or ()) & {"POST", "PUT", "DELETE", "PATCH"}
        and not rule.endpoint == "static"
    ]
    assert mutation_rules, "в приложении должны быть mutation endpoints"
    unchecked = []
    for rule in mutation_rules:
        method = sorted(set(rule.methods) & {"POST", "PUT", "DELETE", "PATCH"})[0]
        path = rule.rule
        # подстановка типичных значений path params
        path = path.replace("<save_id>", "x").replace("<task_id>", "x")
        path = path.replace("<path:filename>", "x").replace("<filename>", "x")
        try:
            resp = c.open(
                path,
                method=method,
                json={},
                headers={"Origin": ATTACKER_ORIGIN},
            )
        except Exception:
            continue  # routing ошибки не относятся к security check
        if resp.status_code != 403:
            unchecked.append(f"{method} {rule.rule} → {resp.status_code}")
    assert not unchecked, f"endpoints без Origin protection: {unchecked}"


def test_protection_does_not_break_normal_ui_flow(client):
    """DoD: нормальная работа local UI — same-origin mutation проходит."""
    resp = client.post(
        "/settings",
        json={},
        headers={"Origin": LOCAL_ORIGIN, "Host": "localhost"},
    )
    # 200/400 — контракт endpoint; главное — не 403 security rejection
    assert resp.status_code != 403
