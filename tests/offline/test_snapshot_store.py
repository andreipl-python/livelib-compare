"""Offline tests snapshot/execution report storage (LLC-057)."""

import json
import os

import pytest

pytestmark = pytest.mark.offline


@pytest.fixture()
def store(tmp_path):
    from livelib_compare.infrastructure.snapshot_store import ContentSnapshotStore

    return ContentSnapshotStore(base_dir=str(tmp_path / "snapshots"))


ROWS = [
    {"content_id": "11", "title": "Повесть", "work_id": "100", "is_section": False},
    {"content_id": "12", "title": "----Раздел----", "work_id": "", "is_section": True},
]


def test_snapshot_roundtrip(store):
    path = store.save_snapshot(
        "https://www.livelib.ru/book/123-title", ROWS, "update_content"
    )
    assert os.path.exists(path)
    data = store.load(path)
    assert data["kind"] == "content_snapshot"
    assert data["schema_version"] == 1
    assert data["rows"] == ROWS
    assert data["book_url"].endswith("123-title")
    # rollback disclaimer явно присутствует — snapshot не гарантированный rollback
    assert "rollback" in data["rollback_notice"].lower() or "rollback" in json.dumps(data).lower()


def test_report_roundtrip(store):
    report = {
        "workflow": "update_content",
        "cancelled": True,
        "phases": {
            "delete": {"planned": 2, "executed": [{"content_id": "11", "title": "X"}], "failed": []},
            "add": {"planned": 1, "executed": [], "failed": []},
        },
    }
    path = store.save_report("https://www.livelib.ru/book/123-x", report, "update_content")
    data = store.load(path)
    assert data["kind"] == "execution_report"
    assert data["atomic"] is False  # LiveLib не атомарен — явно
    assert data["report"]["cancelled"] is True
    # partial report: cancellation не скрывает выполненное — delete executed сохранён
    assert len(data["report"]["phases"]["delete"]["executed"]) == 1


def test_snapshot_no_secrets(store):
    """DoD: snapshot не содержит секретов — centralized sanitizer применяется."""
    dirty_rows = [
        {
            "content_id": "11",
            "title": "Повесть",
            "password": "supersecret123",
            "cookie": "sessionid=abc123",
        }
    ]
    path = store.save_snapshot("https://www.livelib.ru/book/1-x", dirty_rows, "update_content")
    raw = open(path, encoding="utf-8").read()
    assert "supersecret123" not in raw
    assert "abc123" not in raw


def test_report_sanitized(store):
    dirty = {"error": "auth failed token=secret-token-value", "phases": {}}
    path = store.save_report("https://www.livelib.ru/book/1-x", dirty, "update_content")
    raw = open(path, encoding="utf-8").read()
    assert "secret-token-value" not in raw


def test_retention_pruning(store, tmp_path):
    """Retention: хранятся последние MAX_STORED_FILES файлов."""
    from livelib_compare.infrastructure.snapshot_store import MAX_STORED_FILES

    for i in range(MAX_STORED_FILES + 5):
        store.save_snapshot("https://www.livelib.ru/book/1-x", ROWS, "update_content")
    files = store.list_files()
    assert len(files) == MAX_STORED_FILES


def test_list_newest_first(store):
    import time

    store.save_snapshot("https://www.livelib.ru/book/1-x", ROWS, "update_content")
    time.sleep(0.01)
    store.save_snapshot("https://www.livelib.ru/book/1-x", ROWS, "fill_clear_existing")
    files = store.list_files()
    assert len(files) == 2
    # newest first по фактическому времени создания, не по имени файла
    assert "fill_clear_existing" in os.path.basename(files[0])
    assert "update_content" in os.path.basename(files[1])


def test_retention_preserves_reports_mixed_kinds(store):
    """Regression: lexicographic ordering имён (`snapshot-` > `report-`) вытеснял

    execution reports из retention независимо от времени создания — после
    накопления MAX_STORED_FILES snapshots каждый report удалялся сразу после
    записи, и аудит destructive операций не сохранялся в production.
    """
    import time

    from livelib_compare.infrastructure.snapshot_store import MAX_STORED_FILES

    for _ in range(MAX_STORED_FILES):
        store.save_snapshot("https://www.livelib.ru/book/1-x", ROWS, "update_content")
    time.sleep(0.01)
    report_path = store.save_report(
        "https://www.livelib.ru/book/1-x", {"phases": {}}, "update_content"
    )
    assert os.path.exists(report_path), (
        "execution report удалён pruning'ом сразу после записи — "
        "аудит destructive операций теряется"
    )
    files = store.list_files()
    assert len(files) == MAX_STORED_FILES
    assert report_path in files
    # report — newest, значит первый в списке
    assert files[0] == report_path


def test_load_invalid_json_returns_none(store, tmp_path):
    bad = tmp_path / "snapshots" / "broken.json"
    (tmp_path / "snapshots").mkdir(exist_ok=True)
    bad.write_text("{not json", encoding="utf-8")
    assert store.load(str(bad)) is None


def test_no_import_side_effects(tmp_path):
    """Store не создаёт каталог при создании объекта — только при save."""
    from livelib_compare.infrastructure.snapshot_store import ContentSnapshotStore

    target = str(tmp_path / "not_yet_created")
    ContentSnapshotStore(base_dir=target)
    assert not os.path.exists(target)


def test_filename_contains_book_id(store):
    path = store.save_snapshot("https://www.livelib.ru/book/4242-x", ROWS, "update_content")
    assert "4242" in os.path.basename(path)


# ── Structural integration: workers содержат snapshot/report hooks ──


def test_update_worker_has_snapshot_and_report_hooks():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "Base" / "livelib_compare" / "application" / "content_workflows.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    fn = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_update_content"
    )
    segment = ast.get_source_segment(source, fn)
    assert "save_snapshot" in segment
    assert "save_report" in segment
    # report пишется в finally — cancellation/error не скрывают выполненное
    assert "finally:" in segment


def test_fill_clear_path_has_snapshot_hook():
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "Base" / "livelib_compare" / "application" / "content_workflows.py").read_text(
        encoding="utf-8"
    )
    tree = ast.parse(source)
    fn = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_content_filler"
    )
    segment = ast.get_source_segment(source, fn)
    assert "save_snapshot" in segment
    assert "fill_clear_existing" in segment
