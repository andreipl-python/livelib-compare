"""
Storage: CRUD operations for saved results and visualizations.
"""

import json
import os
import time

from config import SAVED_DIR, VIZ_DIR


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
    }
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)

    return {"id": save_id, "updated_at": now}, None


def load_saved(save_id):
    """Load full saved result."""
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return None
    with open(fpath, "r", encoding="utf-8") as f:
        return json.load(f)


def delete_saved(save_id):
    """Delete a saved result."""
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)


def rename_saved(save_id, new_name):
    """Rename a saved result."""
    fpath = os.path.join(SAVED_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return False
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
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
        "created_at": created_at,
        "updated_at": now,
    }
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=1)

    return {"id": save_id, "updated_at": now}, None


def load_viz(save_id):
    """Load full saved visualization."""
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return None
    with open(fpath, "r", encoding="utf-8") as f:
        return json.load(f)


def delete_viz(save_id):
    """Delete a saved visualization."""
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if os.path.exists(fpath):
        os.remove(fpath)


def rename_viz(save_id, new_name):
    """Rename a saved visualization."""
    fpath = os.path.join(VIZ_DIR, f"{save_id}.json")
    if not os.path.exists(fpath):
        return False
    with open(fpath, "r", encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = new_name
    data["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(fpath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return True
