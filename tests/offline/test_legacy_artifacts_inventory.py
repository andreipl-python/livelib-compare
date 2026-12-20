# -*- coding: utf-8 -*-
"""Regression coverage для инвентаризации legacy artifacts (LLC-086).

Финальное состояние после уборки (19.12.2026): archive/ удалён пользователем,
legacy код восстановим из git history (файлы были закоммичены до архивации).

Гарантии:
- legacy файлы не в активном дереве;
- archive/ не возвращается;
- plaintext credentials отсутствуют во всём дереве проекта;
- fixtures доступны в tests/fixtures/dumps/;
- инвентарь задокументирован с указанием recovery path.
"""

import pytest

from pathlib import Path

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parent.parent.parent

LEGACY_NAMES = (
    "app_old.py", "main.py", "test_connection.py",
    "dump_duplicate.py", "dump_livelib.py", "results.json",
    "project.zip", "content_edit_page_dump.html", "page_book.html",
)


def test_legacy_files_absent_from_active_tree():
    for name in LEGACY_NAMES:
        assert not (ROOT / "Base" / name).exists(), f"legacy artifact остался в Base/: {name}"
    assert not (ROOT / "Base" / "_dump").exists(), "session dumps остались в Base/"


def test_archive_does_not_return():
    """archive/ удалён в финальной уборке; legacy восстановим из git history."""
    assert not (ROOT / "archive").exists(), (
        "archive/ появился снова — legacy должен жить в git history, не в дереве"
    )


def test_no_plaintext_credentials_in_tree():
    """Секреты не должны оставаться нигде в дереве проекта."""
    offenders = []
    for base in (ROOT / "Base", ROOT / "tests", ROOT / "docs", ROOT / "scripts"):
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file() or path.suffix in {".exe", ".zip", ".pyc"}:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if ("vfvf" + "123") in text:
                offenders.append(str(path))
    assert offenders == [], f"plaintext password найден: {offenders}"


def test_dumps_moved_to_fixtures():
    fixtures = ROOT / "tests" / "fixtures" / "dumps"
    assert (fixtures / "content_edit_page_dump.html").is_file()
    assert (fixtures / "page_book.html").is_file()


def test_inventory_documented():
    doc = (ROOT / "docs" / "LEGACY_ARTIFACTS.md").read_text(encoding="utf-8")
    for name in ("app_old.py", "dump_livelib.py", "session_dumps", "content_edit_page_dump.html"):
        assert name in doc, f"инвентарь не упоминает {name}"
    assert "git" in doc.lower(), "инвентарь должен указывать recovery path через git history"


def test_no_stray_build_artifacts_in_tree():
    """Регенерируемые build outputs не хранятся в дереве (build.py пересоздаёт)."""
    assert not (ROOT / "Base" / "build").exists()
    assert not (ROOT / "Base" / "dist").exists()
    assert not (ROOT / "build").exists()
    assert not (ROOT / "dist").exists()


def test_no_one_time_scripts_in_root():
    """Одноразовые patch/extract скрипты не должны оставаться в корне."""
    stray = [
        f.name
        for f in ROOT.iterdir()
        if f.is_file() and (f.name.startswith("_") and f.name.endswith(".py") or f.name.startswith("C:Temp"))
    ]
    assert stray == [], f"одноразовые файлы в корне: {stray}"

def test_release_pipeline_cleans_build_outputs_after_publish():
    """release.py убирает build/ и dist/ после успешной публикации,
    чтобы инвариант чистоты дерева не падал после каждого релиза."""
    src = (ROOT / "Base" / "release.py").read_text(encoding="utf-8")
    assert "def cleanup_build_outputs" in src
    # вызов — именно в publish (после загрузки), а не в build: до публикации
    # артефакты нужны для повторной попытки
    publish_body = src.split("def publish(", 1)[1]
    assert "cleanup_build_outputs()" in publish_body

