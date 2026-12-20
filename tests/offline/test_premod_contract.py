"""Contract tests согласованного premod_results contract (LLC-055)."""

import pytest

pytestmark = pytest.mark.offline


# ── schema validation ──


def test_fill_payload_accepts_premod_results():
    from livelib_compare.interfaces.api.schemas import parse_fill_content_payload

    payload = parse_fill_content_payload(
        {
            "url": "https://www.livelib.ru/book/100-title",
            "items": [{"search_title": "A"}],
            "premod_results": [{"searched": True, "best_match": {"value": "777"}}],
        }
    )
    assert len(payload.premod_results) == 1


def test_fill_length_mismatch_is_explicit_error():
    """DoD: несовместимые данные — понятная ошибка, не молчаливое отбрасывание."""
    from livelib_compare.interfaces.api.schemas import (
        ValidationError,
        parse_fill_content_payload,
    )

    with pytest.raises(ValidationError, match="не совпадает по длине"):
        parse_fill_content_payload(
            {
                "url": "https://www.livelib.ru/book/100-title",
                "items": [{"search_title": "A"}, {"search_title": "B"}],
                "premod_results": [{"searched": True}],  # длина не совпадает
            }
        )


def test_fill_without_premod_results_still_valid():
    """Legacy contract: fill без премодерации остаётся валидным."""
    from livelib_compare.interfaces.api.schemas import parse_fill_content_payload

    payload = parse_fill_content_payload(
        {
            "url": "https://www.livelib.ru/book/100-title",
            "items": [{"search_title": "A"}],
        }
    )
    assert payload.premod_results == []


# ── enrichment contract ──


def test_enrichment_carries_user_selected_work():
    """Выбранный пользователем вариант передаётся как _premod_value."""
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    items = [{"search_title": "Рассказ"}]
    premod = [{"searched": True, "best_match": {"value": "777", "text": "Рассказ — Автор"}}]
    result = enrich_items_with_premod(items, premod)
    assert result[0]["_premod_value"] == "777"
    assert result[0]["_premod_text"] == "Рассказ — Автор"


def test_enrichment_force_text_when_no_match():
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    items = [{"search_title": "Неизвестное"}]
    premod = [{"searched": True, "best_match": None}]
    result = enrich_items_with_premod(items, premod)
    assert result[0]["_force_text"] is True


def test_enrichment_does_not_mutate_input():
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    items = [{"search_title": "A"}]
    premod = [{"searched": True, "best_match": {"value": "1"}}]
    enrich_items_with_premod(items, premod)
    assert "_premod_value" not in items[0]  # исходник не мутирован


def test_enrichment_work_id_fallback_preserved():
    """Legacy fallback: work_id item используется при отсутствии premod выбора."""
    from livelib_compare.interfaces.api.schemas import enrich_items_with_premod

    items = [{"search_title": "A", "work_id": "999", "is_work": True}]
    result = enrich_items_with_premod(items, [])
    assert result[0]["_premod_value"] == "999"


@pytest.fixture()
def client():
    import sys
    from pathlib import Path as _P

    sys.path.insert(0, str(_P(__file__).resolve().parents[2] / "Base"))
    from livelib_compare import create_app

    app = create_app()
    app.config["TESTING"] = True
    return app.test_client()


# ── API integration: endpoint реально передаёт enrichment в worker ──


def test_fill_endpoint_enriches_items(client, monkeypatch):
    """End-to-end contract: пользовательский выбор доходит до worker."""
    captured = {}

    class FakeTasks:
        def launch_fill(self, url, items, merge_payload=None):
            captured["items"] = items
            return "task123"

    class FakeContainer:
        content_tasks = FakeTasks()

    import livelib_compare.interfaces.api.content_routes as routes

    monkeypatch.setattr(routes, "get_container", lambda: FakeContainer())

    resp = client.post(
        "/fill_content",
        json={
            "url": "https://www.livelib.ru/book/100-title",
            "items": [{"search_title": "Рассказ"}],
            "premod_results": [{"searched": True, "best_match": {"value": "777"}}],
        },
    )
    assert resp.status_code == 200
    assert captured["items"][0]["_premod_value"] == "777"


def test_fill_endpoint_rejects_mismatched_premod(client):
    resp = client.post(
        "/fill_content",
        json={
            "url": "https://www.livelib.ru/book/100-title",
            "items": [{"search_title": "A"}, {"search_title": "B"}],
            "premod_results": [{"searched": True}],
        },
    )
    data = resp.get_json()
    assert "error" in data
    assert "не совпадает по длине" in data["error"]
