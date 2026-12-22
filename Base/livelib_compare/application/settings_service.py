"""Settings Service (LLC-059).

Единственная точка чтения/записи/валидации настроек приложения. Consumers
не работают с settings file напрямую — только через этот service.

Контракты:
- schema с types и defaults: отсутствующие/невалидные ключи дополняются
  defaults; unknown keys сохраняются (forward compatibility);
- corrupt/missing file — tolerant load полных defaults, без исключений;
- атомарная запись: tmp file + os.replace, partial write невозможен;
- никаких файловых операций при импорте модуля.
"""

import json
import os
import threading
from copy import deepcopy

# schema: key → (type, default). Validation: wrong type → default.
SCHEMA = {
    "livelib_login": (str, ""),
    "livelib_password": (str, ""),
    "telegram_chat_id": (str, ""),
    "telegram_bot_token": (str, ""),
    # тестовый режим создания произведений: форма на сайте заполняется,
    # но «Сохранить» не нажимается — проверка полей без создания записей,
    # которые архивариус не вправе удалить без одобрения Совета
    "new_work_test_mode": (bool, False),
    # язык произведений по умолчанию для новых произведений: используется,
    # когда в списке нет однозначных маркеров или ничья в голосовании;
    # '' — авто (голосование большинства, затем 'ru')
    "default_work_lang": (str, ""),
}

DEFAULT_PATH = os.path.join(
    os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
    "LiveLibCompare",
    "settings.json",
)


class SettingsService:
    """Чтение/запись/валидация настроек с defaults и schema."""

    def __init__(self, path=None, schema=None, path_provider=None, secret_keys=()):
        # path_provider вызывается при каждой операции — dynamic resolution
        # сохраняет monkeypatch seam config.SETTINGS_FILE для tests isolation
        self._path = path or DEFAULT_PATH
        self._path_provider = path_provider
        self._schema = schema or SCHEMA
        self._lock = threading.Lock()
        # secret_keys шифруются at rest (DPAPI) — plaintext не персистится (LLC-060)
        self._secret_keys = tuple(secret_keys)

    @property
    def path(self):
        if self._path_provider is not None:
            return self._path_provider()
        return self._path

    def defaults(self):
        return {key: deepcopy(default) for key, (typ, default) in self._schema.items()}

    def validate(self, data):
        """Приводит dict к schema: wrong types заменяются defaults.

        Unknown keys сохраняются as-is — forward compatibility со старыми
        или будущими версиями приложения.
        """
        clean = self.defaults()
        for key, value in (data or {}).items():
            if key in self._schema:
                typ, default = self._schema[key]
                clean[key] = value if isinstance(value, typ) else deepcopy(default)
            else:
                clean[key] = value
        return clean

    def load(self):
        """Tolerant load: missing/corrupt file → полные defaults.

        Secret keys transparently расшифровываются из at-rest representation;
        legacy plaintext без marker возвращается как есть (migration path —
        при следующем save будет зашифрован).
        """
        data = {}
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as fh:
                    parsed = json.load(fh)
                if isinstance(parsed, dict):
                    data = parsed
        except (OSError, ValueError):
            pass  # corrupt file → defaults, без crash приложения
        data = self._decrypt_secret_values(data)
        return self.validate(data)

    def _decrypt_secret_values(self, data):
        from livelib_compare.infrastructure.secret_storage import unprotect_text

        clean = dict(data)
        for key in self._secret_keys:
            value = clean.get(key)
            if isinstance(value, str) and value:
                clean[key] = unprotect_text(value)
        return clean

    def _encrypt_secret_values(self, data):
        from livelib_compare.infrastructure.secret_storage import protect_text

        clean = dict(data)
        for key in self._secret_keys:
            value = clean.get(key)
            if isinstance(value, str) and value:
                # защита от double-encryption roundtrip
                if not value.startswith(("dpapi:", "plain:")):
                    clean[key] = protect_text(value)
        return clean

    def save(self, settings):
        """Atomic write: tmp + replace; validated payload.

        Secret keys шифруются at rest — plaintext в файле не сохраняется.
        """
        clean = self.validate(settings)
        clean = self._encrypt_secret_values(clean)
        with self._lock:
            from livelib_compare.infrastructure.json_store import atomic_write_json

            atomic_write_json(self.path, clean, indent=2)
        return clean

    def update(self, **changes):
        """Load → apply changes → save. Возвращает итоговые settings."""
        current = self.load()
        current.update(changes)
        return self.save(current)

    def get(self, key, fallback=""):
        """Типизированный доступ к одному ключу с fallback."""
        return self.load().get(key, fallback)


_default_service = None
_default_lock = threading.Lock()


def get_settings_service():
    """Ленивый singleton production service.

    Schema production instance включает legacy embedded telegram bot token
    как default — единое поведение для всех consumers (routes и config
    delegates). Lazy import config предотвращает circular dependency.
    """
    global _default_service
    if _default_service is None:
        with _default_lock:
            if _default_service is None:
                schema = dict(SCHEMA)

                def _path_provider():
                    # lazy dynamic resolution: tests monkeypatch config.SETTINGS_FILE,
                    # provider обязан видеть актуальное значение при каждом вызове
                    try:
                        import config

                        return config.SETTINGS_FILE
                    except Exception:
                        return DEFAULT_PATH

                try:
                    from config import _DEFAULT_TELEGRAM_BOT_TOKEN

                    schema["telegram_bot_token"] = (str, _DEFAULT_TELEGRAM_BOT_TOKEN)
                except Exception:
                    pass
                _default_service = SettingsService(
                    schema=schema,
                    path_provider=_path_provider,
                    secret_keys=("livelib_password",),
                )
    return _default_service
