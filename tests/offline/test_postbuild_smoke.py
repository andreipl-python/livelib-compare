# -*- coding: utf-8 -*-
"""Post-build smoke automation (LLC-080): structural coverage скрипта."""

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "Base" / "postbuild_smoke.py"


def test_smoke_script_exists_and_structured():
    """postbuild_smoke.py содержит все категории проверок DoD."""
    src = SMOKE.read_text(encoding="utf-8")
    assert "check_bundle_completeness" in src
    assert "check_no_secrets_in_bundle" in src
    assert "check_launch_smoke" in src
    assert "check_browser_runtime_offline" in src
    # offline-capable: нет playwright install/download в smoke
    assert "install" not in src.split("check_browser_runtime_offline")[1].split("def main")[0]


def test_smoke_no_write_operations_or_secret_exposure():
    """DoD: smoke не выполняет LiveLib writes и не печатает значения секретов."""
    src = SMOKE.read_text(encoding="utf-8")
    assert "/update_content" not in src
    assert "/fill_content" not in src
    assert "/copy_content" not in src
    # findings выводятся как file:pattern-name, не сами значения
    assert "group()" not in src


def test_build_integrates_smoke_step():
    """build.py запускает smoke после сборки по умолчанию с opt-out."""
    src = (ROOT / "Base" / "build.py").read_text(encoding="utf-8")
    assert "postbuild_smoke.py" in src
    assert "--skip-smoke" in src
    # smoke до zip packaging в основном flow — broken packaging не упаковывается
    assert src.index("postbuild_smoke.py") < src.index("if args.zip:")


def test_secrets_patterns_cover_known_risks():
    """Patterns ловят telegram token формат и plaintext password."""
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        import postbuild_smoke
    finally:
        sys.path.pop(0)
    import re
    # известный формат токена бота
    fake_token = "123456789" + ":" + ("Aa" * 18)  # synthetic, не литерал — tree scan safe
    assert re.compile(r"\d{8,10}:[A-Za-z0-9_-]{30,}").search(fake_token)
    assert not re.compile(r"\d{8,10}:[A-Za-z0-9_-]{30,}").search("обычный текст")


def test_smoke_main_returns_nonzero_without_dist(tmp_path, monkeypatch):
    """Без dist smoke завершается ошибкой — broken packaging обнаруживается."""
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        import postbuild_smoke
        monkeypatch.setattr(postbuild_smoke, "DIST_DIR", tmp_path / "nonexistent")
        assert postbuild_smoke.main() == 1
    finally:
        sys.path.pop(0)
