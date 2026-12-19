"""Централизованная санитизация диагностических сообщений и артефактов.

Модуль не знает о файловом хранилище и не выполняет побочных действий при
импорте. Его задача — удалять секретные значения, сохраняя технически важные
selectors, названия полей, типы ошибок и структуру диагностических данных.
"""

import re


REDACTED = "<redacted>"

# Точные ключи текущих settings, которые нельзя сохранять даже частично.
_SENSITIVE_EXACT_KEYS = {
    "livelib_login",
    "livelib_password",
    "telegram_bot_token",
    "telegram_chat_id",
    "chat_id",
    "chatid",
}

_SECRET_KEY_PARTS = (
    "password",
    "passwd",
    "passphrase",
    "pwd",
    "token",
    "secret",
    "cookie",
    "authorization",
    "credential",
    "csrf",
    "api_key",
    "apikey",
)

# Эти слова обозначают credential только в точных или явно составных именах.
# Например session_id является секретом, а session_reused/session_state могут
# быть технически важным состоянием browser automation.
_SENSITIVE_IDENTITY_KEYS = {
    "session",
    "session_id",
    "sessionid",
    "session_key",
    "sessionkey",
    "sessid",
    "phpsessid",
    "session_cookie",
    "session_token",
    "login",
    "username",
    "user_name",
    "email",
    "pass",
}

# Полные key patterns построены так, чтобы session_state/login_required не
# считались credential, а session_id/livelib_login — считались. Для quoted
# containers Authorization и Cookie включаются дополнительно; в plaintext colon
# form они обрабатываются header-aware rules ниже.
def _full_secret_key_pattern(secret_parts):
    return (
        r"(?:[a-z0-9_-]*(?:" + secret_parts + r")[a-z0-9_-]*"
        r"|[a-z0-9_-]*session(?:[_-]?(?:id|key|token|cookie))?"
        r"|[a-z0-9_-]*sess(?:[_-]?id)"
        r"|[a-z0-9_-]*(?:login|username|email)"
        r"|[a-z0-9_-]*chat[_-]?id"
        r"|pass)"
    )


_BASE_SECRET_PARTS = r"password|passwd|passphrase|pwd|token|secret|api[-_]?key|csrf|credential"
_SECRET_PLAINTEXT_KEY_PATTERN = _full_secret_key_pattern(_BASE_SECRET_PARTS)
_SECRET_CONTAINER_KEY_PATTERN = _full_secret_key_pattern(
    _BASE_SECRET_PARTS + r"|authorization|cookie"
)

# key=value и percent-encoded key%3Dvalue в URL, form data, query strings и
# текстовых error blobs. Маркер redaction начинается с '<' и потому не будет
# повторно совпадать с этим pattern.
_SECRET_QUOTED_ASSIGNMENT_RE = re.compile(
    r"(?is)(?P<key>\b"
    + _SECRET_CONTAINER_KEY_PATTERN
    + r")(?P<sep>\s*(?:=|%3d)\s*)(?P<quote>['\"])(?P<value>[^'\"]*)(?P=quote)"
)
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)(?P<key>\b"
    + _SECRET_CONTAINER_KEY_PATTERN
    + r")(?P<sep>\s*(?:=|%3d)\s*)(?P<value>[^\s&;,<'\"}\]\[]+)"
)

# JSON/Python-dict представления вида "password": "secret" или
# 'token': 'secret'. Значение с кавычкой внутри может быть обрезано regex,
# но оставшаяся часть всё равно обычно попадает под другие правила.
_SECRET_QUOTED_PAIR_RE = re.compile(
    r"(?is)(?P<prefix>(?P<keyquote>['\"])"
    + _SECRET_CONTAINER_KEY_PATTERN
    + r"(?P=keyquote)\s*:\s*)(?P<valuequote>['\"])(?P<value>[^'\"]*)(?P=valuequote)"
)
# Числовые значения важны для telegram_chat_id и numeric tokens. Boolean/null
# намеренно не redact: они не являются credential и могут быть technical state.
_SECRET_QUOTED_KEY_NUMBER_RE = re.compile(
    r"(?is)(?P<prefix>(?P<keyquote>['\"])"
    + _SECRET_CONTAINER_KEY_PATTERN
    + r"(?P=keyquote)\s*:\s*)(?P<value>-?\d+(?:\.\d+)?)"
)

# YAML/plaintext пары вида password: secret без кавычек. Authorization и
# Cookie обрабатываются отдельными header-aware правилами ниже.
_SECRET_COLON_RE = re.compile(
    r"(?i)(?P<key>\b"
    + _SECRET_PLAINTEXT_KEY_PATTERN
    + r")(?P<sep>\s*(?::|%3a)\s*)(?P<value>[^\s,;\]}<'\"\[]+)"
)

# Authorization: Bearer/Basic <token>; scheme сохраняется, потому что она
# важна для диагностики, а секретным является только credential.
_AUTHORIZATION_SCHEME_RE = re.compile(
    r"(?im)(?P<prefix>\bauthorization\s*:\s*)(?P<scheme>bearer\s+|basic\s+|token\s+)(?P<value>[^\s;,}\]\[]+)"
)
_AUTHORIZATION_VALUE_RE = re.compile(
    r"(?im)(?P<prefix>\bauthorization\s*:\s*)(?P<value>[a-z0-9._~+/=-]{12,})"
)

# Cookie header является секретным контейнером целиком: имена cookie можно
# сохранить, но все значения в Cookie и первое значение в Set-Cookie redact.
_COOKIE_HEADER_RE = re.compile(
    r"(?im)(?P<prefix>\b(?P<kind>set-cookie|cookie)\s*:\s*)(?P<value>[^\r\n]+)"
)
_COOKIE_ASSIGNMENT_RE = re.compile(
    r"(?P<sep>=\s*)(?P<value>[^\s,;\]})'\"\[]+)"
)

# Строковое представление cookie container вида {'cookies': {'a': 'b'}}.
# Имена произвольных cookie могут не содержать session/token, поэтому внутри
# такого container redact все quoted values, сохраняя имена cookie.
_COOKIE_CONTAINER_RE = re.compile(
    r"(?is)(?P<prefix>['\"]?cookies?['\"]?\s*:\s*\{)(?P<content>[^{}]*)\}"
)
_COOKIE_CONTAINER_VALUE_RE = re.compile(
    r"(?s)(?P<prefix>(?P<keyquote>['\"])[^'\"]+(?P=keyquote)\s*:\s*)"
    r"(?P<valuequote>['\"])[^'\"]*(?P=valuequote)"
)

# Значение document.cookie является cookie container даже для произвольных
# cookie names, которые не содержат session/token в имени.
_DOCUMENT_COOKIE_RE = re.compile(
    r"(?is)(?P<prefix>\bdocument\.cookie\s*=\s*)(?P<quote>['\"])(?P<value>[^'\"]*)(?P=quote)"
)

# Credentials в URL вида https://user:password@example.test.
_URL_CREDENTIALS_RE = re.compile(
    r"(?i)\b(?P<scheme>[a-z][a-z0-9+.-]{1,20}://)(?P<credentials>[^/\s:@]+:[^/\s@]+)@"
)

# Telegram bot token имеет уникальный формат и может встречаться без имени
# поля в traceback/HTTP URL, поэтому распознаётся отдельно.
_TELEGRAM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])(?P<bot>bot)?\d{5,12}:[A-Za-z0-9_-]{20,}\b")

# JWT почти всегда является credential. Префикс eyJ характерен для JSON header
# в base64url и позволяет не redact произвольные длинные технические строки.
_JWT_RE = re.compile(
    r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b"
)

_INPUT_TAG_RE = re.compile(r"(?is)<input\b(?:[^>'\"]|\"[^\"]*\"|'[^']*')*>")
_PASSWORD_TYPE_RE = re.compile(
    r"(?is)\btype\s*=\s*(?:['\"]password['\"]|password)(?=\s|/?>)"
)
_QUOTED_INPUT_VALUE_RE = re.compile(
    r"(?is)(?P<prefix>\bvalue\s*=\s*)(?P<quote>['\"])(?P<value>.*?)(?P=quote)"
)
_UNQUOTED_INPUT_VALUE_RE = re.compile(
    r"(?is)(?P<prefix>\bvalue\s*=\s*)(?P<value>[^\s>]+)"
)

# Присвоение значения password input в JS/Playwright error context:
# page.locator("input[name=password]").value = "secret".
_PASSWORD_JS_VALUE_RE = re.compile(
    r"(?is)(?P<prefix>[^\n<>]{0,120}password[^\n<>]{0,40}\.value\s*=\s*)"
    r"(?P<quote>['\"])(?P<value>[^'\"]*)(?P=quote)"
)


def is_sensitive_key(key):
    """Возвращает True, если имя ключа относится к секретным settings/credentials."""
    if not isinstance(key, str):
        return False
    lowered = key.strip().lower()
    normalized = lowered.replace("-", "_")
    if normalized in _SENSITIVE_EXACT_KEYS or normalized in _SENSITIVE_IDENTITY_KEYS:
        return True
    if normalized.endswith(("login", "username", "email")):
        return True
    return any(part in normalized for part in _SECRET_KEY_PARTS)


def should_redact_key_value(key, value):
    """Определяет, нужно ли redact значение по имени structured key.

    Boolean/None часто являются техническими flags вроде session_reused и не
    содержат credential, поэтому сохраняются. Все строки, числа и вложенные
    контейнеры под секретоподобным ключом считаются потенциально опасными.
    """
    if not is_sensitive_key(key):
        return False
    if value is None or isinstance(value, bool) or value == "":
        return False
    return True


def _replace_cookie_assignments(text):
    def replace(match):
        return match.group("sep") + REDACTED

    return _COOKIE_ASSIGNMENT_RE.sub(replace, text)


def _redact_quoted_value_by_key(key, value):
    """Сохраняет имена cookie, если quoted value является списком assignments."""
    if "cookie" in key.lower() and "=" in value:
        return _replace_cookie_assignments(value)
    return REDACTED


def _sanitize_cookie_container(match):
    def replace_value(value_match):
        return (
            value_match.group("prefix")
            + value_match.group("valuequote")
            + REDACTED
            + value_match.group("valuequote")
        )

    content = _COOKIE_CONTAINER_VALUE_RE.sub(replace_value, match.group("content"))
    return match.group("prefix") + content + "}"


def _sanitize_cookie_header(match):
    kind = match.group("kind").lower()
    value = match.group("value")
    parts = value.split(";")
    if kind == "set-cookie":
        # В Set-Cookie секретно только первое cookie value; Path/Expires/SameSite
        # являются техническими атрибутами и сохраняются.
        if parts:
            parts[0] = _replace_cookie_assignments(parts[0])
    else:
        parts = [_replace_cookie_assignments(part) for part in parts]
    return match.group("prefix") + ";".join(parts)


def _sanitize_password_input_tag(match):
    tag = match.group(0)
    if not _PASSWORD_TYPE_RE.search(tag):
        return tag

    def replace_quoted(value_match):
        return (
            value_match.group("prefix")
            + value_match.group("quote")
            + REDACTED
            + value_match.group("quote")
        )

    sanitized, count = _QUOTED_INPUT_VALUE_RE.subn(replace_quoted, tag, count=1)
    if count:
        return sanitized
    return _UNQUOTED_INPUT_VALUE_RE.sub(
        lambda value_match: value_match.group("prefix") + '"' + REDACTED + '"',
        tag,
        count=1,
    )


def sanitize_text(text):
    """Удаляет секретные значения из строки, сохраняя технический контекст."""
    if not isinstance(text, str) or not text:
        return text

    sanitized = _INPUT_TAG_RE.sub(_sanitize_password_input_tag, text)
    sanitized = _PASSWORD_JS_VALUE_RE.sub(
        lambda match: match.group("prefix") + match.group("quote") + REDACTED + match.group("quote"),
        sanitized,
    )
    sanitized = _URL_CREDENTIALS_RE.sub(
        lambda match: match.group("scheme") + REDACTED + ":" + REDACTED + "@",
        sanitized,
    )
    sanitized = _DOCUMENT_COOKIE_RE.sub(
        lambda match: (
            match.group("prefix")
            + match.group("quote")
            + _replace_cookie_assignments(match.group("value"))
            + match.group("quote")
        ),
        sanitized,
    )
    sanitized = _COOKIE_HEADER_RE.sub(_sanitize_cookie_header, sanitized)
    sanitized = _COOKIE_CONTAINER_RE.sub(_sanitize_cookie_container, sanitized)
    sanitized = _AUTHORIZATION_SCHEME_RE.sub(
        lambda match: match.group("prefix") + match.group("scheme") + REDACTED,
        sanitized,
    )
    sanitized = _AUTHORIZATION_VALUE_RE.sub(
        lambda match: match.group("prefix") + REDACTED,
        sanitized,
    )
    sanitized = _SECRET_QUOTED_PAIR_RE.sub(
        lambda match: match.group("prefix") + match.group("valuequote") + _redact_quoted_value_by_key(match.group("prefix"), match.group("value")) + match.group("valuequote"),
        sanitized,
    )
    sanitized = _SECRET_QUOTED_KEY_NUMBER_RE.sub(
        lambda match: match.group("prefix") + REDACTED,
        sanitized,
    )
    sanitized = _SECRET_QUOTED_ASSIGNMENT_RE.sub(
        lambda match: match.group("key") + match.group("sep") + match.group("quote") + _redact_quoted_value_by_key(match.group("key"), match.group("value")) + match.group("quote"),
        sanitized,
    )
    sanitized = _SECRET_ASSIGNMENT_RE.sub(
        lambda match: match.group("key") + match.group("sep") + REDACTED,
        sanitized,
    )
    sanitized = _SECRET_COLON_RE.sub(
        lambda match: match.group("key") + match.group("sep") + REDACTED,
        sanitized,
    )
    sanitized = _TELEGRAM_TOKEN_RE.sub(
        lambda match: (match.group("bot") or "") + REDACTED,
        sanitized,
    )
    sanitized = _JWT_RE.sub(REDACTED, sanitized)
    return sanitized


def sanitize_value(value, active_containers=None):
    """Рекурсивно очищает JSON-like значение, не изменяя его тип контейнера.

    Секретоподобные structured keys сохраняются, но их значения заменяются на
    REDACTED. Это позволяет видеть наличие поля/настройки без раскрытия секрета.
    Циклические ссылки обнаруживаются и приводят к ValueError.
    """
    if active_containers is None:
        active_containers = set()

    if isinstance(value, str):
        return sanitize_text(value)

    if isinstance(value, dict):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError("значение содержит циклическую ссылку")
        active_containers.add(container_id)
        try:
            sanitized = {}
            for key, child in value.items():
                sanitized_key = sanitize_text(key) if isinstance(key, str) else key
                if should_redact_key_value(sanitized_key, child):
                    sanitized_child = REDACTED
                else:
                    sanitized_child = sanitize_value(child, active_containers)
                sanitized[sanitized_key] = sanitized_child
            return sanitized
        finally:
            active_containers.remove(container_id)

    if isinstance(value, list):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError("значение содержит циклическую ссылку")
        active_containers.add(container_id)
        try:
            return [sanitize_value(child, active_containers) for child in value]
        finally:
            active_containers.remove(container_id)

    if isinstance(value, tuple):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError("значение содержит циклическую ссылку")
        active_containers.add(container_id)
        try:
            return tuple(sanitize_value(child, active_containers) for child in value)
        finally:
            active_containers.remove(container_id)

    return value


def sanitize_event_payload(payload):
    """Возвращает sanitized копию diagnostics payload без изменения оригинала."""
    sanitized = sanitize_value(payload)
    if not isinstance(sanitized, dict):
        raise ValueError("диагностическое событие должно быть JSON object")
    return sanitized
