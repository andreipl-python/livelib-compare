"""Offline tests централизованной validation boundary и typed payload schemas."""

import pytest

from livelib_compare import create_app
from livelib_compare.interfaces.api.schemas import (
    ValidationError,
    parse_copy_content_payload,
    parse_fill_content_payload,
    parse_parse_books_payload,
    parse_research_items_payload,
    parse_update_content_payload,
)

pytestmark = pytest.mark.offline

BOOK = "https://www.livelib.ru/book/1008005947-test-book"
AUTHOR = "https://www.livelib.ru/author/12345/latest/paper-author"


class _FakeTaskLauncher:
    """Fake TaskLauncher: не запускает workers/threads, возвращает fixed id."""

    def launch(self, task_type, worker, args, pass_task_id=False):
        return "task-fake"


def _fake_container():
    from livelib_compare.application.composition import (
        Container,
        LegacyContentWorkers,
        LegacyParseWorkers,
    )
    from text_processing import normalize_content_list

    return Container(
        task_launcher=_FakeTaskLauncher(),
        normalizer=normalize_content_list,
        parse_workers=LegacyParseWorkers(),
        content_workers=LegacyContentWorkers(),
    )


@pytest.fixture()
def client():
    app = create_app(container=_fake_container())
    app.config["TESTING"] = True
    return app.test_client()


# ── Единый механизм ValidationError ──


def test_validation_error_response_payload_keeps_error_key_first():
    err = ValidationError("msg", status=200, extra={"results": {}})
    assert err.response_payload() == {"error": "msg", "results": {}}
    assert err.status == 200


def test_fill_content_invalid_url_returns_uniform_json_error(client):
    resp = client.post("/fill_content", json={"url": "bad", "items": [{"x": 1}]})
    assert resp.status_code == 400
    assert resp.is_json
    assert resp.get_json() == {
        "error": "Некорректный URL книги. Формат: https://www.livelib.ru/book/1234567890-название"
    }


def test_parse_invalid_url_message_preserved(client):
    resp = client.post("/parse", json={"url": "https://example.com"})
    assert resp.status_code == 400
    assert resp.get_json() == {"error": "Некорректный URL"}


def test_parse_author_invalid_url_message_preserved(client):
    resp = client.post("/parse_author", json={"url": BOOK})
    assert resp.status_code == 400
    assert resp.get_json() == {
        "error": "Некорректный URL автора. Формат: https://www.livelib.ru/author/12345/latest/paper-... или /top/paper-..."
    }


def test_parse_books_row_numbers_message_preserved(client):
    resp = client.post(
        "/parse_books", json={"urls": [BOOK, "bad1", "bad2"]}
    )
    assert resp.status_code == 400
    assert resp.get_json() == {
        "error": "Некорректные ссылки (строки 2, 3). Формат: https://www.livelib.ru/book/1234567890-название"
    }


def test_parse_books_min_max_validation(client):
    resp = client.post("/parse_books", json={"urls": [BOOK]})
    assert resp.get_json() == {"error": "Нужно минимум 2 корректные ссылки на книги"}
    resp = client.post(
        "/parse_books", json={"urls": [BOOK] * 21}
    )
    assert resp.get_json() == {"error": "Максимум 20 ссылок"}


def test_normalize_content_empty_text(client):
    resp = client.post("/normalize_content", json={"text": "   "})
    assert resp.status_code == 400
    assert resp.get_json() == {"error": "Текст пуст"}


def test_search_content_validation_messages(client):
    resp = client.post("/search_content", json={"url": "bad", "items": []})
    assert resp.get_json() == {"error": "Некорректный URL книги"}
    resp = client.post("/search_content", json={"url": BOOK, "items": []})
    assert resp.get_json() == {"error": "Список пуст"}


def test_load_active_content_invalid_url(client):
    resp = client.post("/load_active_content", json={"url": "bad"})
    assert resp.status_code == 400
    assert resp.get_json() == {"error": "Некорректный URL книги"}


def test_copy_content_label_validation_order(client):
    resp = client.post(
        "/copy_content", json={"source_url": "bad", "target_url": "bad"}
    )
    assert resp.get_json() == {
        "error": "Некорректный URL книги-источника. Формат: https://www.livelib.ru/book/1234567890-название"
    }
    resp = client.post(
        "/copy_content", json={"source_url": BOOK, "target_url": "bad"}
    )
    assert resp.get_json() == {
        "error": "Некорректный URL книги-получателя. Формат: https://www.livelib.ru/book/1234567890-название"
    }


def test_research_items_error_contract_is_http200_with_results_key(client):
    resp = client.post("/research_items", json={"book_url": "", "items": []})
    assert resp.status_code == 200
    assert resp.get_json() == {"error": "book_url и items обязательны", "results": {}}


def test_research_items_valid_payload_creates_task(client):
    # регрессия: endpoint использовал несуществующий container.launch_content
    # вместо container.content_tasks и падал с 500 на валидном запросе
    resp = client.post(
        "/research_items",
        json={"book_url": BOOK, "items": [{"title": "Упрямый капитан Росс"}]},
    )
    assert resp.status_code == 200
    assert "task_id" in resp.get_json()


def test_update_content_preview_valid_payload_creates_task(client):
    # та же регрессия launch_content во втором endpoint
    resp = client.post(
        "/update_content_preview",
        json={"url": BOOK, "items": [{"title": "Дружба"}]},
    )
    assert resp.status_code == 200
    assert "task_id" in resp.get_json()


# ── Typed payloads передаются внутрь ──


def test_fill_content_valid_payload_creates_task(client):
    resp = client.post(
        "/fill_content",
        json={"url": BOOK + "?x=1", "items": [{"title": "t"}]},
    )
    assert resp.status_code == 200
    assert "task_id" in resp.get_json()


def test_update_content_allows_empty_items_list(client):
    resp = client.post("/update_content", json={"url": BOOK, "items": []})
    assert resp.status_code == 200
    assert "task_id" in resp.get_json()


def test_fill_payload_returns_stripped_original_url_with_query():
    payload = parse_fill_content_payload(
        {"url": "  " + BOOK + "?utm=1#frag  ", "items": [{"a": 1}]}
    )
    # Исходный contract: worker получает stripped url с query/fragment,
    # а regex применяется к очищенной версии.
    assert payload.url == BOOK + "?utm=1#frag"


def test_parse_books_payload_returns_cleaned_urls_without_noise():
    payload = parse_parse_books_payload({"urls": [BOOK + "?utm=1", BOOK]})
    assert payload.urls == [BOOK, BOOK]


def test_update_payload_defaults_premod_results():
    payload = parse_update_content_payload({"url": BOOK, "items": []})
    assert payload.premod_results == []


def test_copy_payload_types():
    payload = parse_copy_content_payload({"source_url": BOOK, "target_url": BOOK})
    assert payload.source_url == BOOK
    assert payload.target_url == BOOK


def test_schemas_module_has_no_runtime_side_effects():
    import subprocess
    import sys

    out = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.path.insert(0, 'Base'); "
            "import livelib_compare.interfaces.api.schemas as s; "
            "print('ok')",
        ],
        capture_output=True,
        text=True,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parents[2]),
    )
    assert out.returncode == 0, out.stderr
    assert "ok" in out.stdout


def test_parse_author_with_series_defaults_true_and_accepts_false(client):
    """Флаг with_series опционален: по умолчанию серии собираются."""
    from livelib_compare.interfaces.api.schemas import parse_parse_author_payload

    payload = parse_parse_author_payload(
        {"url": "https://www.livelib.ru/author/12345/latest/paper-x"}
    )
    assert payload.with_series is True
    payload_off = parse_parse_author_payload(
        {"url": "https://www.livelib.ru/author/12345/latest/paper-x", "with_series": False}
    )
    assert payload_off.with_series is False


def test_open_external_validates_scheme_and_calls_webbrowser(client, monkeypatch):
    """http/https открываются системным браузером; прочее отклоняется."""
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url))

    resp = client.post("/api/open-external", json={"url": "https://www.livelib.ru/book/1"})
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True}
    assert opened == ["https://www.livelib.ru/book/1"]

    for bad in ("javascript:alert(1)", "file:///etc/passwd", "", None):
        resp = client.post("/api/open-external", json={"url": bad})
        assert resp.status_code == 400, bad
    assert opened == ["https://www.livelib.ru/book/1"]
