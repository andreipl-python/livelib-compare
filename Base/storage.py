"""
Storage: CRUD operations for saved results and visualizations.

Security (LLC-063):
- `save_id` валидируется по whitelist — path traversal невозможен;
- records имеют `schema_version`; при чтении применяются backward-compatible
  migrations — старые файлы без версии читаются как есть.
"""

import json
import os
import re
import time

from config import SAVED_DIR, VIZ_DIR

# Whitelist: timestamp-ids (цифры) и пользовательские slug-подобные id.
# Запрещает "..", path separators, пустые и спецсимволы — path traversal невозможен.
_VALID_SAVE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")

SAVED_SCHEMA_VERSION = 1
VIZ_SCHEMA_VERSION = 1

INVALID_SAVE_ID_ERROR = "Недопустимый идентификатор сохранения"


def is_valid_save_id(save_id):
    """True, если id безопасен для использования в filename."""
    return isinstance(save_id, str) and bool(_VALID_SAVE_ID.match(save_id))


def _apply_migrations(data, migrations, current_version):
    """Применяет цепочку migrations от версии записи до current.

    Файлы без `schema_version` трактуются как version 0. Форвард-толерантность:
    записи новее current_version читаются как есть. При разрыве цепочки
    читаем лучшее доступное представление — данные не теряются.
    """
    if not isinstance(data, dict):
        return data  # non-dict JSON: читаем как есть, валидация — не задача storage
    version = data.get("schema_version", 0)
    if not isinstance(version, int) or version < 0:
        version = 0
    while version < current_version:
        migrate = migrations.get(version)
        if migrate is None:
            break
        data = migrate(data)
        version += 1
    return data


def _migrate_saved_0_to_1(data):
    """0 → 1: штампует версию; поля legacy формата уже соответствуют v1."""
    data = dict(data)
    data.setdefault("mode", "editions")
    return data


def _migrate_viz_0_to_1(data):
    """0 → 1: штампует версию; поля legacy формата уже соответствуют v1."""
    return dict(data)


_SAVED_MIGRATIONS = {0: _migrate_saved_0_to_1}
_VIZ_MIGRATIONS = {0: _migrate_viz_0_to_1}


# ── Saved Results ──


def list_saved():
    """List all saved results (metadata only)."""
    items = []
    for fname in os.listdir(SAVED_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(SAVED_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            data = _apply_migrations(data, _SAVED_MIGRATIONS, SAVED_SCHEMA_VERSION)
            items.append({
                "id": data["id"],
                "name": data.get("name", ""),
                "url": data.get("url", ""),
                "mode": data.get("mode", "editions"),
                "edition_count": len(data.get("editions", [])),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
            })
        except Exception:
            continue
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return items


def save_result(body):
    """Save or update parsed results."""
    editions = body.get("editions", [])
    save_id = body.get("id") or str(int(time.time() * 1000))
    if not is_valid_save_id(save_id):
        return None, INVALID_SAVE_ID_ERROR
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    created_at = now
    old_data = {}
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                old_data = json.load(f)
            created_at = old_data.get("created_at", now)
        except Exception:
            pass

    if not editions and not old_data:
        return None, "Нет данных для сохранения"

    new_name = body.get("name", "").strip()
    record = {
        "id": save_id,
        "name": new_name or old_data.get("name", ""),
        "url": body.get("url", "") or old_data.get("url", ""),
        "mode": body.get("mode") or old_data.get("mode", "editions"),
        "editions": editions if editions else old_data.get("editions", []),
        "created_at": created_at,
        "updated_at": now,
        "schema_version": SAVED_SCHEMA_VERSION,
    }
    from livelib_compare.infrastructure.json_store import atomic_write_json

    atomic_write_json(fpath, record, indent=1)

    return {"id": save_id, "updated_at": now}, None


def load_saved(save_id):
    """Load full saved result; migrations применяются при чтении."""
    if not is_valid_save_id(save_id):
        return None
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return None
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return _apply_migrations(data, _SAVED_MIGRATIONS, SAVED_SCHEMA_VERSION)


def delete_saved(save_id):
    """Delete a saved result."""
    if not is_valid_save_id(save_id):
        return
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)


def rename_saved(save_id, new_name):
    """Rename a saved result."""
    if not is_valid_save_id(save_id):
        return False
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return False
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    from livelib_compare.infrastructure.json_store import atomic_write_json

    atomic_write_json(fpath, data, indent=1)
    return True


# ── Visualizations ──


def list_viz():
    """List all saved visualizations (metadata only)."""
    items = []
    for fname in os.listdir(VIZ_DIR):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(VIZ_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
            data = _apply_migrations(data, _VIZ_MIGRATIONS, VIZ_SCHEMA_VERSION)
            items.append({
                "id": data["id"],
                "name": data.get("name", ""),
                "author_name": data.get("author_name", ""),
                "source_url": data.get("source_url", ""),
                "book_count": len(data.get("books", [])),
                "created_at": data.get("created_at", ""),
                "updated_at": data.get("updated_at", ""),
            })
        except Exception:
            continue
    items.sort(key=lambda x: x.get("updated_at", ""), reverse=True)
    return items


def save_viz(body):
    """Save or update a visualization."""
    books = body.get("books", [])
    save_id = body.get("id") or str(int(time.time() * 1000))
    if not is_valid_save_id(save_id):
        return None, INVALID_SAVE_ID_ERROR
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    created_at = now
    old_data = {}
    if os.path.exists(fpath):
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                old_data = json.load(f)
            created_at = old_data.get("created_at", now)
        except Exception:
            pass

    if not books and not old_data:
        return None, "Нет данных для сохранения"

    new_name = body.get("name", "").strip()
    record = {
        "id": save_id,
        "name": new_name or old_data.get("name", ""),
        "author_name": body.get("author_name", "") or old_data.get("author_name", ""),
        "source_url": body.get("source_url", "") or old_data.get("source_url", ""),
        "books": books if books else old_data.get("books", []),
        "with_series": body.get("with_series", old_data.get("with_series", True)),
        "created_at": created_at,
        "updated_at": now,
        "schema_version": VIZ_SCHEMA_VERSION,
    }
    from livelib_compare.infrastructure.json_store import atomic_write_json

    atomic_write_json(fpath, record, indent=1)

    return {"id": save_id, "updated_at": now}, None


def load_viz(save_id):
    """Load full saved visualization; migrations применяются при чтении."""
    if not is_valid_save_id(save_id):
        return None
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return None
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    return _apply_migrations(data, _VIZ_MIGRATIONS, VIZ_SCHEMA_VERSION)


def delete_viz(save_id):
    """Delete a saved visualization."""
    if not is_valid_save_id(save_id):
        return
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)


def rename_viz(save_id, new_name):
    """Rename a saved visualization."""
    if not is_valid_save_id(save_id):
        return False
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return False
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    from livelib_compare.infrastructure.json_store import atomic_write_json

    atomic_write_json(fpath, data, indent=1)
    return True


# ── Индексы серий (эпик упорядочивания серий) ──

def save_series_index(record):
    """Сохраняет собранный индекс серии в SERIES_INDEX_DIR/<series_id>.json.

    Один файл на серию: повторный сбор перезаписывает снимок — история
    дельт строится поверх сохранённых снимков позже. Возвращает путь файла.
    """
    from config import SERIES_INDEX_DIR

    series_id = str(record.get("series_id") or "").strip()
    if not series_id.isdigit():
        raise ValueError("series_id обязателен и должен быть числовым")
    os.makedirs(SERIES_INDEX_DIR, exist_ok=True)
    fpath = os.path.join(SERIES_INDEX_DIR, f"{series_id}.json")
    payload = dict(record)
    payload["schema_version"] = 1
    from livelib_compare.infrastructure.json_store import atomic_write_json

    atomic_write_json(fpath, payload, indent=1)
    return fpath


def load_series_index(series_id):
    """Загружает сохранённый индекс серии или None, если его нет."""
    from config import SERIES_INDEX_DIR

    series_id = str(series_id or "").strip()
    if not series_id.isdigit():
        return None
    fpath = os.path.join(SERIES_INDEX_DIR, f"{series_id}.json")
    if not os.path.exists(fpath):
        return None
    try:
        with open(fpath, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def list_series_indexes():
    """Список сохранённых индексов серий: id, название, дата сбора, число карточек."""
    from config import SERIES_INDEX_DIR

    out = []
    if not os.path.isdir(SERIES_INDEX_DIR):
        return out
    for fname in sorted(os.listdir(SERIES_INDEX_DIR), reverse=True):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(SERIES_INDEX_DIR, fname)
        try:
            with open(fpath, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        meta = data.get("series") or {}
        out.append({
            "series_id": data.get("series_id") or fname[:-5],
            "title": meta.get("title", ""),
            "owner": meta.get("owner", ""),
            "collected_at": data.get("collected_at", ""),
            "cards_count": len(data.get("cards") or []),
            "declared_count": meta.get("declared_count"),
        })
    return out
