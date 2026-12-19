"""Offline tests централизованного sanitizer для diagnostics и logging."""

import pytest

import logging_system
from diagnostics_sanitizer import (
    REDACTED,
    is_sensitive_key,
    sanitize_event_payload,
    sanitize_text,
    sanitize_value,
)

pytestmark = pytest.mark.offline


# ── Присвоения и serialized settings ──


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("https://example.test/?token=abc123&ok=1", "https://example.test/?token=<redacted>&ok=1"),
        ("password=abc123", "password=<redacted>"),
        ("pass=abc123", "pass=<redacted>"),
        ("passphrase=abc123", "passphrase=<redacted>"),
        ("api_key=abc123", "api_key=<redacted>"),
        ("access_token=abc123", "access_token=<redacted>"),
        ("session_id=abc123", "session_id=<redacted>"),
        ("PHPSESSID=abc123", "PHPSESSID=<redacted>"),
        ("session-id=abc123", "session-id=<redacted>"),
        ("livelib_login=user@example.test", "livelib_login=<redacted>"),
        ("livelibLogin=user@example.test", "livelibLogin=<redacted>"),
        ("chatId=123456789", "chatId=<redacted>"),
        ("telegram_chat_id=123456789", "telegram_chat_id=<redacted>"),
        ("login=user@example.test", "login=<redacted>"),
        ("email=user@example.test", "email=<redacted>"),
        ("password%3Dabc123", "password%3D<redacted>"),
        ('password="secret"', 'password="<redacted>"'),
        ("livelib_password = 'secret'", "livelib_password = '<redacted>'"),
    ],
)
def test_secret_assignments_are_redacted(source, expected):
    assert sanitize_text(source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("password: secret", "password: <redacted>"),
        ("token%3Aabc123", "token%3A<redacted>"),
        ("x-api-key: abcdef", "x-api-key: <redacted>"),
        ('{"password": "secret", "x": 1}', '{"password": "<redacted>", "x": 1}'),
        ("{'token': 'secret'}", "{'token': '<redacted>'}"),
        ("{'Authorization': 'Bearer abcdef'}", "{'Authorization': '<redacted>'}"),
        ("{'Cookie': 'abc=xyz'}", "{'Cookie': 'abc=<redacted>'}"),
        ('{"telegram_chat_id": 12345}', '{"telegram_chat_id": <redacted>}'),
    ],
)
def test_colon_and_serialized_secret_pairs_are_redacted(source, expected):
    assert sanitize_text(source) == expected


def test_null_and_boolean_sensitive_keys_in_text_are_not_invented_as_secrets():
    assert sanitize_text('{"password": null}') == '{"password": null}'
    assert sanitize_text('{"session_enabled": true}') == '{"session_enabled": true}'


def test_existing_redaction_markers_are_stable():
    assert sanitize_text("password=[redacted]") == "password=[redacted]"
    assert sanitize_text("token=<redacted>") == "token=<redacted>"
    assert sanitize_text("Authorization: Bearer [redacted]") == "Authorization: Bearer [redacted]"


# ── HTTP headers, cookies и credentials ──


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Authorization: Bearer abcdefgh", "Authorization: Bearer <redacted>"),
        ("authorization: bearer abc.def", "authorization: bearer <redacted>"),
        ("Authorization: Basic abcdefgh123456", "Authorization: Basic <redacted>"),
        ("Authorization: Token abcdefgh", "Authorization: Token <redacted>"),
        ("Proxy-Authorization: Basic abcdefgh123456", "Proxy-Authorization: Basic <redacted>"),
        ("authorization: abcdefgh123456", "authorization: <redacted>"),
    ],
)
def test_authorization_headers_are_redacted_but_scheme_is_preserved(source, expected):
    assert sanitize_text(source) == expected


def test_cookie_header_redacts_all_cookie_values_but_preserves_names():
    source = "Cookie: sessionid=abc123; csrftoken=def456; other=xyz789"

    assert sanitize_text(source) == "Cookie: sessionid=<redacted>; csrftoken=<redacted>; other=<redacted>"


def test_set_cookie_redacts_only_cookie_value_and_preserves_attributes():
    source = "Set-Cookie: sessionid=abc123; Path=/; HttpOnly; SameSite=Lax"

    assert sanitize_text(source) == "Set-Cookie: sessionid=<redacted>; Path=/; HttpOnly; SameSite=Lax"


def test_cookie_container_in_string_redacts_arbitrary_cookie_names():
    source = "headers={'cookies': {'abc':'xyz','sessionid':'def'}}"

    sanitized = sanitize_text(source)

    assert "xyz" not in sanitized
    assert "def" not in sanitized
    assert "'abc'" in sanitized
    assert "'sessionid'" in sanitized


def test_document_cookie_assignment_redacts_all_cookie_values_but_preserves_names():
    source = 'document.cookie = "abc=xyz; sessionid=def"'

    assert sanitize_text(source) == 'document.cookie = "abc=<redacted>; sessionid=<redacted>"'


def test_url_credentials_are_redacted():
    assert (
        sanitize_text("https://user:password@example.test/path")
        == "https://<redacted>:<redacted>@example.test/path"
    )


def test_telegram_bot_token_is_redacted_even_without_field_name():
    token = "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcde"

    assert sanitize_text(f"https://api.telegram.org/bot{token}/sendMessage") == (
        "https://api.telegram.org/bot<redacted>/sendMessage"
    )


def test_jwt_is_redacted():
    token = "eyJhbGciOiJIUzI1NiIs.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJVadQssw5c"

    assert sanitize_text(f"jwt={token}") == f"jwt={REDACTED}"


# ── Password input values в HTML/JS artifacts ──


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            '<input type="password" name="password" value="secret123">',
            '<input type="password" name="password" value="<redacted>">',
        ),
        (
            '<input value="secret123" type="password" name="password">',
            '<input value="<redacted>" type="password" name="password">',
        ),
        (
            "<input type='password' value='secret123'>",
            "<input type='password' value='<redacted>'>",
        ),
        (
            '<input type=password value=secret123>',
            '<input type=password value="<redacted>">',
        ),
        (
            '<input type="password" value="sec>ret">',
            '<input type="password" value="<redacted>">',
        ),
    ],
)
def test_password_input_values_are_redacted_in_html(source, expected):
    assert sanitize_text(source) == expected


def test_password_input_value_assignment_is_redacted_in_js_artifact():
    source = 'page.locator("input[name=password]").value = "secret123"'

    assert sanitize_text(source) == 'page.locator("input[name=password]").value = "<redacted>"'


# ── Structured context ──


def test_sensitive_structured_keys_are_redacted_recursively():
    payload = {
        "password": "secret",
        "nested": [{"bot_token": "abc123"}, {"session_id": "abc"}],
        "headers": {
            "Authorization": "Bearer abc",
            "sessionid": "cookie-secret",
            "x_api_key": "api-secret",
            "X-Request-Id": "req-1",
        },
    }

    sanitized = sanitize_value(payload)

    assert sanitized["password"] == REDACTED
    assert sanitized["nested"][0]["bot_token"] == REDACTED
    assert sanitized["nested"][1]["session_id"] == REDACTED
    assert sanitized["headers"]["Authorization"] == REDACTED
    assert sanitized["headers"]["sessionid"] == REDACTED
    assert sanitized["headers"]["x_api_key"] == REDACTED
    assert sanitized["headers"]["X-Request-Id"] == "req-1"


def test_current_sensitive_settings_keys_are_redacted():
    payload = {
        "livelib_login": "user@example.test",
        "livelib_password": "secret",
        "telegram_bot_token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZabcde",
        "telegram_chat_id": 123456789,
    }

    sanitized = sanitize_value(payload)

    assert sanitized == {
        "livelib_login": REDACTED,
        "livelib_password": REDACTED,
        "telegram_bot_token": REDACTED,
        "telegram_chat_id": REDACTED,
    }


def test_technical_boolean_none_and_empty_values_under_sensitive_keys_are_preserved():
    payload = {
        "session_reused": True,
        "authorization_required": False,
        "password": None,
        "token": "",
    }

    assert sanitize_value(payload) == payload


def test_technical_state_keys_are_not_redacted_only_because_word_is_similar():
    payload = {
        "session_state": "authenticated",
        "login_required": "yes",
        "email_template": "notification",
    }

    assert sanitize_value(payload) == payload


@pytest.mark.parametrize(
    "key",
    ["password", "bot_token", "api_secret", "cookie", "authorization", "credential", "session_id", "csrf_token"],
)
def test_sensitive_key_detection_covers_previous_contract_keys(key):
    assert is_sensitive_key(key)


def test_string_values_inside_structured_context_are_sanitized():
    payload = {
        "url": "https://example.test/?token=abc123",
        "header": "Authorization: Bearer abcdefgh",
        "html": '<input type="password" value="secret123">',
    }

    sanitized = sanitize_value(payload)

    assert sanitized == {
        "url": "https://example.test/?token=<redacted>",
        "header": "Authorization: Bearer <redacted>",
        "html": '<input type="password" value="<redacted>">',
    }


def test_sanitizer_does_not_mutate_original_payload():
    payload = {"context": {"password": "secret"}}
    original = {"context": {"password": "secret"}}

    sanitize_event_payload(payload)

    assert payload == original


def test_circular_structures_are_rejected():
    value = {}
    value["self"] = value

    with pytest.raises(ValueError, match="циклическую ссылку"):
        sanitize_value(value)


def test_tuple_type_is_preserved_for_logging_validation():
    assert sanitize_value(("token=abc",)) == ("token=<redacted>",)


# ── Сохранение технически важных diagnostics details ──


@pytest.mark.parametrize(
    "text",
    [
        "input[name=password]",
        "selector input[name='password'] missing",
        "password field is required",
        "authorization required by site",
        "#login-form .submit-button timeout",
        "session_state=authenticated",
        "bypass=enabled",
    ],
)
def test_technical_selector_and_error_details_are_preserved(text):
    assert sanitize_text(text) == text


def test_non_secret_identifiers_and_hashes_are_preserved():
    text = "task=1712345678901 request=6f1a9c selector=#result-work-holder"

    assert sanitize_text(text) == text


# ── Legacy file logging integration ──


class _FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, message):
        self.messages.append(message)

    def error(self, message):
        self.messages.append(message)

    def debug(self, message):
        self.messages.append(message)


def test_log_info_is_sanitized(monkeypatch):
    fake = _FakeLogger()
    monkeypatch.setattr(logging_system, "_logger", fake)

    logging_system.log_info("Authorization: Bearer abcdefgh")

    assert fake.messages == ["Authorization: Bearer <redacted>"]


def test_log_task_start_sanitizes_structured_params(monkeypatch):
    fake = _FakeLogger()
    monkeypatch.setattr(logging_system, "_logger", fake)

    logging_system.log_task_start("task-1", "parse", {"url": "https://example.test/?token=abc", "password": "secret"})

    assert len(fake.messages) == 1
    assert "abc" not in fake.messages[0]
    assert "secret" not in fake.messages[0]
    assert REDACTED in fake.messages[0]


def test_log_error_is_sanitized(monkeypatch):
    fake = _FakeLogger()
    monkeypatch.setattr(logging_system, "_logger", fake)

    logging_system.log_error("settings", "telegram_chat_id=123456789")

    assert fake.messages == ["[ERROR] settings: telegram_chat_id=<redacted>"]


def test_sanitizing_formatter_redacts_rendered_exception_text():
    formatter = logging_system._SanitizingFormatter("%(message)s")
    record = logging_system.logging.LogRecord(
        "test", logging_system.logging.ERROR, __file__, 1, "failure token=abc123", (), None
    )

    assert formatter.format(record) == f"failure token={REDACTED}"
