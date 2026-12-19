"""Offline tests restore-from-snapshot backend (LLC-093)."""

import os

import pytest

pytestmark = pytest.mark.offline


ROWS = [
    {"content_id": "11", "title": "Повесть", "work_id": "100", "is_section": False, "pages": "5-31"},
    {"content_id": "12", "title": "———Раздел———", "work_id": "", "is_section": True},
    {"content_id": "13", "title": "Заметка", "work_id": "", "is_section": True},
]


def test_rows_to_items_preserves_types_and_pages():
    from livelib_compare.application.restore_items import rows_to_items

    items = rows_to_items(ROWS)
    assert len(items) == 3
    work = items[0]
    assert work["work_id"] == "100"
    assert work["pages"] == "5-31"
    assert not work["is_separator"] and not work["is_text"]
    sep = items[1]
    assert sep["is_separator"] is True
    # dashed title сохраняется для точного keep-matching;
    # повторного оборачивания при add нет — workflows проверяют startswith
    assert sep["search_title"].startswith("———")
    text_row = items[2]
    # nonwork row без work_id и без dashes — text item
    assert text_row["is_separator"] is True or text_row["is_text"] is True


def test_list_snapshots_filters_by_book(tmp_path):
    from livelib_compare.infrastructure.snapshot_store import ContentSnapshotStore

    store = ContentSnapshotStore(base_dir=str(tmp_path))
    store.save_snapshot("https://www.livelib.ru/book/111-a", ROWS, "update_content")
    store.save_snapshot("https://www.livelib.ru/book/222-b", ROWS, "fill_clear_existing")
    store.save_report("https://www.livelib.ru/book/111-a", {}, "update_content")

    all_entries = store.list_snapshots()
    assert len(all_entries) == 2  # reports не включаются
    filtered = store.list_snapshots("https://www.livelib.ru/book/111-a")
    assert len(filtered) == 1
    assert filtered[0]["row_count"] == 3
    assert filtered[0]["task_type"] == "update_content"


def test_is_path_inside_security(tmp_path):
    from livelib_compare.infrastructure.snapshot_store import ContentSnapshotStore

    store = ContentSnapshotStore(base_dir=str(tmp_path / "snaps"))
    path = store.save_snapshot("https://www.livelib.ru/book/111-a", ROWS, "update_content")
    assert store.is_path_inside(path) is True
    assert store.is_path_inside(str(tmp_path / "outside.json")) is False
    assert store.is_path_inside(str(tmp_path / "snaps" / ".." / "escape.json")) is False
    assert store.is_path_inside("") is False


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    # singleton reset — иначе первый вызов запомнит production каталог
    import livelib_compare.infrastructure.snapshot_store as store_mod

    monkeypatch.setattr(store_mod, "_default_store", None)
    from app import app as flask_app

    flask_app.config["TESTING"] = True
    with flask_app.test_client() as c:
        yield c


def test_snapshots_endpoint_empty(client):
    resp = client.post("/content_snapshots", json={"url": ""})
    assert resp.status_code == 200
    assert resp.get_json()["snapshots"] == []


def test_snapshot_items_roundtrip_and_security(client, tmp_path):
    from livelib_compare.infrastructure.snapshot_store import get_snapshot_store

    store = get_snapshot_store()
    path = store.save_snapshot("https://www.livelib.ru/book/111-a", ROWS, "update_content")

    resp = client.post("/snapshot_items", json={"path": path})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["row_count"] == 3
    assert len(data["items"]) == 3
    assert data["items"][0]["work_id"] == "100"

    # arbitrary path outside storage — 400
    outside = tmp_path / "secret.json"
    outside.write_text("{}", encoding="utf-8")
    resp = client.post("/snapshot_items", json={"path": str(outside)})
    assert resp.status_code == 400

    # missing file inside storage — 404
    missing = os.path.join(store.base_dir, "snapshot-111-x-20990101T000000000000.json")
    resp = client.post("/snapshot_items", json={"path": missing})
    assert resp.status_code in (400, 404)
