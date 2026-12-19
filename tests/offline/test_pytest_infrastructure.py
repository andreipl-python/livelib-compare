"""Проверки инфраструктуры pytest.

Эти тесты остаются автономными и не импортируют runtime приложения. Сетевые
проверки LiveLib здесь не выполняются: запускаются только structural smoke tests.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


def test_pytest_is_available():
    major, _minor, *_rest = pytest.__version__.split(".")
    assert int(major) >= 8


def test_expected_test_directories_exist():
    for relative_path in (
        "tests/offline",
        "tests/live/readonly",
        "tests/live/write",
        "tests/fixtures",
    ):
        assert (ROOT / relative_path).is_dir(), relative_path


def test_default_testpaths_are_offline_only(pytestconfig):
    testpaths = pytestconfig.getini("testpaths")
    assert testpaths == ["tests/offline"]


def test_required_markers_are_registered(pytestconfig):
    marker_lines = pytestconfig.getini("markers")
    for marker in ("offline", "live_readonly", "live_write"):
        assert any(line.startswith(f"{marker}:") for line in marker_lines), marker


def run_pytest(*args, extra_env=None):
    """Запускает pytest в отдельном процессе только для structural live tests."""
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "pytest", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def combined_output(result):
    return result.stdout + result.stderr


def test_live_suites_are_discoverable_in_dry_run():
    result = run_pytest("tests/live", "--collect-only", "-q")

    assert result.returncode == 0, combined_output(result)
    output = combined_output(result)
    assert "test_live_readonly_suite_can_be_selected_explicitly" in output
    assert "test_live_write_suite_can_be_selected_with_double_confirmation" in output
    assert "test_public_author_pagination_second_page" in output
    assert "test_editor_popup_search_and_close_without_save" in output
    assert "22 tests collected" in output


def test_default_pytest_collection_does_not_include_live_tests():
    result = run_pytest("--collect-only", "-q")

    assert result.returncode == 0, combined_output(result)
    assert "tests/live/" not in combined_output(result)
    assert "tests\\live\\" not in combined_output(result)


def test_live_readonly_requires_and_accepts_explicit_flag():
    structural_target = "tests/live/readonly/test_live_readonly_infrastructure.py"
    without_flag = run_pytest(structural_target, "-q")
    with_flag = run_pytest(structural_target, "--live-readonly", "-q")

    assert without_flag.returncode == 0, combined_output(without_flag)
    assert "1 skipped" in combined_output(without_flag)
    assert with_flag.returncode == 0, combined_output(with_flag)
    assert "1 passed" in combined_output(with_flag)


def test_live_write_is_skipped_without_both_confirmations():
    misleading_env = {
        "LIVELIB_TEST_ACCOUNT": "present",
        "LIVELIB_ENABLE_LIVE_WRITE": "1",
        "LIVELIB_LIVE_WRITE_CONFIRM": "I_ACCEPT_LIVELIB_WRITE",
    }
    without_flags = run_pytest("tests/live/write", "-q", extra_env=misleading_env)
    only_opt_in = run_pytest("tests/live/write", "--live-write", "-q")
    wrong_confirmation = run_pytest(
        "tests/live/write",
        "--live-write",
        "--live-write-confirm=wrong",
        "-q",
    )

    for result in (without_flags, only_opt_in, wrong_confirmation):
        assert result.returncode == 0, combined_output(result)
        # 1 structural smoke + 12 controlled/acceptance write tests — все пропущены
        assert "13 skipped" in combined_output(result)


def test_live_write_runs_only_with_opt_in_and_exact_confirmation():
    result = run_pytest(
        "tests/live/write",
        "--live-write",
        "--live-write-confirm=I_ACCEPT_LIVELIB_WRITE",
        "-q",
    )

    assert result.returncode == 0, combined_output(result)
    # smoke проходит, controlled/acceptance tests пропускаются без --live-write-controlled
    assert "1 passed" in combined_output(result)
    assert "12 skipped" in combined_output(result)


def test_live_directories_are_protected_even_if_marker_is_forgotten():
    import conftest as live_guard

    class FakeConfig:
        def getoption(self, name):
            return {
                "live_readonly": False,
                "live_write": False,
                "live_write_confirm": None,
            }[name]

    class FakeItem:
        def __init__(self, path):
            self.path = path
            self.markers = []

        def get_closest_marker(self, name):
            return None

        def add_marker(self, marker):
            self.markers.append(marker)

    readonly_item = FakeItem(ROOT / "tests" / "live" / "readonly" / "test_unmarked.py")
    write_item = FakeItem(ROOT / "tests" / "live" / "write" / "test_unmarked.py")

    live_guard.pytest_collection_modifyitems(FakeConfig(), [readonly_item, write_item])

    assert len(readonly_item.markers) == 1
    assert len(write_item.markers) == 1
