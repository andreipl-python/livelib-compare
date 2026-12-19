"""Offline tests для Browser Runtime Manager.

Тесты используют только временные installation directories и fake installer.
Они не скачивают Chromium, не запускают браузер и не обращаются к сети.
"""

import importlib.metadata
import json
import os
import subprocess
import sys
import threading
import time

import pytest

import browser as browser_module
from browser_runtime import (
    RUNTIME_MANIFEST_NAME,
    STATE_FAILED,
    STATE_INSTALLING,
    STATE_MISSING,
    STATE_VERIFIED,
    BrowserRuntimeError,
    BrowserRuntimeManager,
    BrowserRuntimeManifest,
    get_browser_runtime_manager,
    load_playwright_manifest,
)
from diagnostics_store import DiagnosticsStore

pytestmark = pytest.mark.offline

REVISION = "1208"


@pytest.fixture
def manifest():
    return BrowserRuntimeManifest(
        playwright_version="1.58.0",
        chromium_revision=REVISION,
        browser_version="145.0.7632.6",
        source_path="test-manifest",
    )


@pytest.fixture
def diagnostics_file(tmp_path):
    return tmp_path / "diagnostics" / "browser-events.jsonl"


@pytest.fixture
def store(diagnostics_file):
    return DiagnosticsStore(str(diagnostics_file), max_file_bytes=100 * 1024)


class NullDiagnosticsStore:
    """Заглушка diagnostics store, исключающая writes в реальный %LOCALAPPDATA%."""

    def append_event(self, payload):
        return payload


def _manager(tmp_path, manifest, runner=None, store=None, launch_verifier=None):
    return BrowserRuntimeManager(
        browsers_path=str(tmp_path / "browsers"),
        manifest=manifest,
        diagnostics_store=store if store is not None else NullDiagnosticsStore(),
        command_runner=runner,
        launch_verifier=launch_verifier,
        platform_name="win32",
    )


def _component_paths(root, revision=REVISION):
    chromium_dir = root / f"chromium-{revision}"
    shell_dir = root / f"chromium_headless_shell-{revision}"
    return {
        "chromium_dir": chromium_dir,
        "shell_dir": shell_dir,
        "chromium_exe": chromium_dir / "chrome-win64" / "chrome.exe",
        "shell_exe": shell_dir
        / "chrome-headless-shell-win64"
        / "chrome-headless-shell.exe",
    }


def _write_file(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def create_fake_install(
    root,
    revision=REVISION,
    chromium=True,
    shell=True,
    chromium_marker=True,
    shell_marker=True,
    chromium_executable=True,
    shell_executable=True,
    executable_size=1,
):
    paths = _component_paths(root, revision)
    if chromium:
        paths["chromium_dir"].mkdir(parents=True, exist_ok=True)
        if chromium_marker:
            _write_file(paths["chromium_dir"] / "INSTALLATION_COMPLETE", b"")
        if chromium_executable:
            _write_file(paths["chromium_exe"], b"x" * executable_size)
    if shell:
        paths["shell_dir"].mkdir(parents=True, exist_ok=True)
        if shell_marker:
            _write_file(paths["shell_dir"] / "INSTALLATION_COMPLETE", b"")
        if shell_executable:
            _write_file(paths["shell_exe"], b"x" * executable_size)
    return paths


def successful_runner(root, output=()):
    calls = []

    def runner(command, env, output_callback):
        calls.append((command, env))
        for line in output:
            output_callback(line)
        create_fake_install(root)
        return 0

    runner.calls = calls
    return runner


def read_events(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


# ── Импорт модуля ──


def test_module_import_has_no_install_side_effects(tmp_path):
    base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "Base"))
    env = os.environ.copy()
    env["LOCALAPPDATA"] = str(tmp_path)
    env["PYTHONPATH"] = base_dir

    result = subprocess.run(
        [sys.executable, "-c", "import browser_runtime"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "ms-playwright").exists()
    assert not (tmp_path / "LiveLibCompare").exists()


# ── Manifest ──


def test_load_playwright_manifest_reads_installed_package():
    manifest = load_playwright_manifest()

    assert manifest.playwright_version
    assert manifest.chromium_revision.isdigit()
    assert manifest.browser_version
    assert manifest.source_path.endswith("browsers.json")


def test_process_runtime_manager_is_reused():
    first = get_browser_runtime_manager()
    second = get_browser_runtime_manager()

    assert first is second


def test_manifest_version_has_packaged_app_fallback(monkeypatch):
    def missing_package(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing_package)

    assert load_playwright_manifest().playwright_version == "unknown"


# ── Проверка installation на диске ──


def test_empty_cache_is_missing(tmp_path, manifest):
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_MISSING
    assert manager.state == STATE_MISSING
    assert "chromium_directory_missing" in status.verification_errors
    assert "headless_shell_directory_missing" in status.verification_errors


def test_valid_installation_is_verified(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    paths = create_fake_install(browsers)
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_VERIFIED
    assert status.chromium_executable == str(paths["chromium_exe"])
    assert status.headless_shell_executable == str(paths["shell_exe"])
    assert status.verification_errors == ()


def test_wrong_revision_is_ignored_and_preserved(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    wrong = browsers / "chromium-9999"
    wrong.mkdir(parents=True)
    foreign = wrong / "foreign.txt"
    foreign.write_text("не удалять", encoding="utf-8")
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_MISSING
    assert foreign.read_text(encoding="utf-8") == "не удалять"


@pytest.mark.parametrize(
    "kwargs,expected_error",
    [
        ({"chromium_marker": False}, "chromium_installation_incomplete"),
        ({"chromium_executable": False}, "chromium_executable_missing"),
        ({"shell_marker": False}, "headless_shell_installation_incomplete"),
        ({"shell_executable": False}, "headless_shell_executable_missing"),
        ({"executable_size": 0}, "chromium_executable_empty"),
    ],
)
def test_corrupt_installation_is_missing(tmp_path, manifest, kwargs, expected_error):
    create_fake_install(tmp_path / "browsers", **kwargs)
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_MISSING
    assert expected_error in status.verification_errors


def test_missing_headless_shell_component_is_detected(tmp_path, manifest):
    create_fake_install(tmp_path / "browsers", shell=False)
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_MISSING
    assert "headless_shell_directory_missing" in status.verification_errors


def test_foreign_executable_in_wrong_location_is_not_accepted(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    paths = create_fake_install(browsers, chromium_executable=False)
    wrong_executable = paths["chromium_dir"] / "backup" / "chrome.exe"
    _write_file(wrong_executable, b"x")
    manager = _manager(tmp_path, manifest)

    status = manager.inspect()

    assert status.state == STATE_MISSING
    assert "chromium_executable_missing" in status.verification_errors


# ── Установка и state machine ──


def test_successful_install_reaches_verified_and_writes_manifest(tmp_path, manifest, store, diagnostics_file):
    browsers = tmp_path / "browsers"
    runner = successful_runner(browsers, output=("Downloading Chromium 45%",))
    manager = _manager(tmp_path, manifest, runner=runner, store=store)
    progress = []

    status = manager.ensure_ready(progress_callback=progress.append)

    assert status.state == STATE_VERIFIED
    assert manager.state == STATE_VERIFIED
    assert len(runner.calls) == 1
    command, env = runner.calls[0]
    assert command[-2:] == ["install", "chromium"]
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(browsers)
    assert env["PLAYWRIGHT_SKIP_BROWSER_GC"] == "1"
    assert any("45%" in item for item in progress)
    assert progress[-1] == "[+] Браузер установлен и проверен!"

    runtime_manifest = json.loads((browsers / RUNTIME_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert runtime_manifest["playwright_version"] == "1.58.0"
    assert runtime_manifest["chromium_revision"] == REVISION
    assert runtime_manifest["browser_version"] == "145.0.7632.6"
    assert runtime_manifest["state"] == STATE_VERIFIED

    events = read_events(diagnostics_file)
    assert [event["type"] for event in events] == [
        "chromium_runtime_missing",
        "chromium_runtime_install_started",
        "chromium_runtime_verified",
    ]
    assert events[-1]["result"] == "verified"


def test_state_is_installing_while_installer_runs(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    observed_states = []

    def runner(command, env, output_callback):
        observed_states.append(manager.state)
        create_fake_install(browsers)
        return 0

    manager = _manager(tmp_path, manifest, runner=runner)
    assert manager.state == STATE_MISSING

    status = manager.ensure_ready()

    assert observed_states == [STATE_INSTALLING]
    assert status.state == STATE_VERIFIED


def test_verified_runtime_is_reused_without_installer(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    paths = create_fake_install(browsers)
    foreign = paths["chromium_dir"] / "foreign.txt"
    foreign.write_text("не трогать", encoding="utf-8")

    def forbidden_runner(command, env, output_callback):
        raise AssertionError("installer не должен запускаться для verified runtime")

    manager = _manager(tmp_path, manifest, runner=forbidden_runner)
    status = manager.ensure_ready()

    assert status.state == STATE_VERIFIED
    assert foreign.read_text(encoding="utf-8") == "не трогать"


def test_repeated_ensure_after_success_does_not_install_twice(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    runner = successful_runner(browsers)
    manager = _manager(tmp_path, manifest, runner=runner)

    first = manager.ensure_ready()
    second = manager.ensure_ready()

    assert first.state == STATE_VERIFIED
    assert second.state == STATE_VERIFIED
    assert len(runner.calls) == 1


def test_concurrent_ensure_runs_installer_once(tmp_path, manifest):
    browsers = tmp_path / "browsers"

    install_count = 0

    def runner(command, env, output_callback):
        nonlocal install_count
        install_count += 1
        time.sleep(0.03)
        create_fake_install(browsers)
        return 0

    manager = _manager(tmp_path, manifest, runner=runner)
    results = []
    errors = []

    def worker():
        try:
            results.append(manager.ensure_ready())
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert len(results) == 4
    assert all(item.state == STATE_VERIFIED for item in results)
    assert install_count == 1


# ── Ошибки install/verification ──


def test_installer_nonzero_exit_marks_failed_and_emits_diagnostic(tmp_path, manifest, store, diagnostics_file):
    def runner(command, env, output_callback):
        output_callback("installer stopped unexpectedly")
        return 7

    manager = _manager(tmp_path, manifest, runner=runner, store=store)

    with pytest.raises(BrowserRuntimeError, match="кодом 7") as exc_info:
        manager.ensure_ready()

    assert exc_info.value.category == "download_failed"
    assert manager.state == STATE_FAILED
    events = read_events(diagnostics_file)
    assert events[-1]["type"] == "chromium_download_failed"
    assert events[-1]["error_category"] == "download_failed"


def test_installer_start_error_is_wrapped_as_download_failure(tmp_path, manifest, store, diagnostics_file):
    def runner(command, env, output_callback):
        raise BrowserRuntimeError("node missing", "installer_start_failed")

    manager = _manager(tmp_path, manifest, runner=runner, store=store)

    with pytest.raises(BrowserRuntimeError, match="node missing"):
        manager.ensure_ready()

    assert manager.state == STATE_FAILED
    assert read_events(diagnostics_file)[-1]["type"] == "chromium_download_failed"


def test_successful_installer_with_missing_files_fails_verification(tmp_path, manifest, store, diagnostics_file):
    def runner(command, env, output_callback):
        return 0

    manager = _manager(tmp_path, manifest, runner=runner, store=store)

    with pytest.raises(BrowserRuntimeError, match="не полностью") as exc_info:
        manager.ensure_ready()

    assert exc_info.value.category == "verification_failed"
    assert "не прошли проверку" in str(exc_info.value)
    assert "при следующем запуске" in str(exc_info.value)
    assert manager.state == STATE_FAILED
    events = read_events(diagnostics_file)
    assert events[-1]["type"] == "chromium_verification_failed"
    assert events[-1]["error_category"] == "verification_failed"


def test_unexpected_installer_error_is_wrapped(tmp_path, manifest):
    def runner(command, env, output_callback):
        raise OSError("disk unavailable")

    manager = _manager(tmp_path, manifest, runner=runner)

    with pytest.raises(BrowserRuntimeError, match="disk unavailable") as exc_info:
        manager.ensure_ready()

    assert exc_info.value.category == "runtime_error"
    assert manager.state == STATE_FAILED
    assert "продолжат работать" in str(exc_info.value)


def test_network_install_failure_is_classified_and_explained(tmp_path, manifest, store, diagnostics_file):
    def runner(command, env, output_callback):
        output_callback("Downloading Chromium 145.0.7632.6 from https://cdn.example.test/chromium.zip")
        output_callback("|■■■■■■■■                                                                        |  10% of 171.4 MiB")
        output_callback("Error: connect ECONNRESET 203.0.113.10:443")
        return 1

    manager = _manager(tmp_path, manifest, runner=runner, store=store)

    with pytest.raises(BrowserRuntimeError, match="проблемы сети") as exc_info:
        manager.ensure_ready()

    assert exc_info.value.category == "network_failed"
    assert "Проверьте подключение к интернету" in str(exc_info.value)
    assert manager.state == STATE_FAILED
    events = read_events(diagnostics_file)
    assert events[-1]["type"] == "chromium_download_failed"
    assert events[-1]["error_category"] == "network_failed"


def test_write_install_failure_is_classified_and_explained(tmp_path, manifest, store, diagnostics_file):
    def runner(command, env, output_callback):
        output_callback("Error: ENOSPC: no space left on device, write")
        return 1

    manager = _manager(tmp_path, manifest, runner=runner, store=store)

    with pytest.raises(BrowserRuntimeError, match="записать файлы Chromium") as exc_info:
        manager.ensure_ready()

    assert exc_info.value.category == "write_failed"
    assert "свободное место" in str(exc_info.value)
    assert str(tmp_path / "browsers") in str(exc_info.value)
    events = read_events(diagnostics_file)
    assert events[-1]["type"] == "chromium_download_failed"
    assert events[-1]["error_category"] == "write_failed"


def test_failed_install_can_be_retried_by_next_operation(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    calls = []

    def runner(command, env, output_callback):
        calls.append(1)
        if len(calls) == 1:
            output_callback("Error: connect ETIMEDOUT")
            return 1
        create_fake_install(browsers)
        return 0

    manager = _manager(tmp_path, manifest, runner=runner)

    with pytest.raises(BrowserRuntimeError, match="проблемы сети"):
        manager.ensure_ready()
    assert manager.ensure_ready().state == STATE_VERIFIED
    assert len(calls) == 2


# ── Repair и сохранение чужих файлов ──


def test_corrupt_directory_is_quarantined_not_deleted(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    corrupt_dir = browsers / f"chromium-{REVISION}"
    corrupt_dir.mkdir(parents=True)
    foreign = corrupt_dir / "user-file.txt"
    foreign.write_text("важные данные", encoding="utf-8")
    runner = successful_runner(browsers)
    manager = _manager(tmp_path, manifest, runner=runner)

    status = manager.ensure_ready()

    assert status.state == STATE_VERIFIED
    assert (corrupt_dir / "INSTALLATION_COMPLETE").exists()
    assert not (corrupt_dir / "user-file.txt").exists()
    quarantines = list(browsers.glob(f"livelib-quarantine-chromium-{REVISION}-*"))
    assert len(quarantines) == 1
    assert (quarantines[0] / "user-file.txt").read_text(encoding="utf-8") == "важные данные"


def test_valid_component_foreign_file_survives_repair_of_other_component(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    create_fake_install(browsers, chromium=False)
    paths = _component_paths(browsers)
    foreign = paths["shell_dir"] / "foreign.txt"
    foreign.write_text("не удалять", encoding="utf-8")
    runner = successful_runner(browsers)
    manager = _manager(tmp_path, manifest, runner=runner)

    status = manager.ensure_ready()

    assert status.state == STATE_VERIFIED
    assert foreign.read_text(encoding="utf-8") == "не удалять"
    assert not list(browsers.glob("livelib-quarantine-chromium_headless_shell-*"))


def test_unrelated_files_in_browser_cache_survive_install(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    browsers.mkdir()
    foreign_file = browsers / "unrelated.txt"
    foreign_dir = browsers / "other-tool-cache"
    foreign_file.write_text("file", encoding="utf-8")
    foreign_dir.mkdir()
    (foreign_dir / "data.bin").write_bytes(b"data")
    runner = successful_runner(browsers)
    manager = _manager(tmp_path, manifest, runner=runner)

    assert manager.ensure_ready().state == STATE_VERIFIED

    assert foreign_file.read_text(encoding="utf-8") == "file"
    assert (foreign_dir / "data.bin").read_bytes() == b"data"


def test_wrong_revision_directory_survives_install(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    wrong = browsers / "chromium-9999"
    wrong.mkdir(parents=True)
    (wrong / "foreign.txt").write_text("old", encoding="utf-8")
    runner = successful_runner(browsers)
    manager = _manager(tmp_path, manifest, runner=runner)

    assert manager.ensure_ready().state == STATE_VERIFIED

    assert (wrong / "foreign.txt").read_text(encoding="utf-8") == "old"


# ── Launch verification ──


def test_verified_runtime_launch_is_checked_once_per_process(tmp_path, manifest):
    create_fake_install(tmp_path / "browsers")
    calls = []

    def verifier(timeout_ms):
        calls.append(timeout_ms)

    manager = _manager(tmp_path, manifest, launch_verifier=verifier)

    assert manager.ensure_ready(verify_launch=True).state == STATE_VERIFIED
    assert manager.ensure_ready(verify_launch=True).state == STATE_VERIFIED

    assert calls == [10000]


def test_verified_runtime_launch_failure_is_repaired(tmp_path, manifest, store, diagnostics_file):
    browsers = tmp_path / "browsers"
    paths = create_fake_install(browsers)
    chromium_foreign = paths["chromium_dir"] / "foreign.txt"
    shell_foreign = paths["shell_dir"] / "foreign.txt"
    chromium_foreign.write_text("chromium data", encoding="utf-8")
    shell_foreign.write_text("shell data", encoding="utf-8")
    runner = successful_runner(browsers)
    launch_calls = []

    def verifier(timeout_ms):
        launch_calls.append(timeout_ms)
        if len(launch_calls) == 1:
            raise RuntimeError("missing dll")

    manager = _manager(tmp_path, manifest, runner=runner, store=store, launch_verifier=verifier)

    status = manager.ensure_ready(verify_launch=True)

    assert status.state == STATE_VERIFIED
    assert launch_calls == [10000, 10000]
    assert len(runner.calls) == 1
    chromium_quarantines = list(browsers.glob(f"livelib-quarantine-chromium-{REVISION}-*"))
    shell_quarantines = list(browsers.glob(f"livelib-quarantine-chromium_headless_shell-{REVISION}-*"))
    assert len(chromium_quarantines) == 1
    assert len(shell_quarantines) == 1
    assert (chromium_quarantines[0] / "foreign.txt").read_text(encoding="utf-8") == "chromium data"
    assert (shell_quarantines[0] / "foreign.txt").read_text(encoding="utf-8") == "shell data"
    events = read_events(diagnostics_file)
    assert events[0]["type"] == "chromium_verification_failed"
    assert events[-1]["type"] == "chromium_runtime_verified"


def test_verified_runtime_launch_failure_marks_failed_when_repair_cannot_launch(tmp_path, manifest, store, diagnostics_file):
    browsers = tmp_path / "browsers"
    create_fake_install(browsers)
    runner = successful_runner(browsers)

    def verifier(timeout_ms):
        raise RuntimeError("missing dll")

    manager = _manager(tmp_path, manifest, runner=runner, store=store, launch_verifier=verifier)

    with pytest.raises(BrowserRuntimeError, match="не запускается"):
        manager.ensure_ready(verify_launch=True)

    assert manager.state == STATE_FAILED
    assert len(runner.calls) == 1
    events = read_events(diagnostics_file)
    failure_events = [event for event in events if event["type"] == "chromium_verification_failed"]
    assert len(failure_events) == 2
    assert failure_events[-1]["error_category"] == "launch_verification_failed"


def test_explicit_launch_verification_uses_verified_runtime(tmp_path, manifest):
    create_fake_install(tmp_path / "browsers")
    calls = []

    def verifier(timeout_ms):
        calls.append(timeout_ms)

    manager = _manager(tmp_path, manifest, launch_verifier=verifier)

    status = manager.verify_launch(timeout_ms=1234)

    assert status.state == STATE_VERIFIED
    assert calls == [1234]


def test_launch_verification_failure_marks_failed(tmp_path, manifest, store, diagnostics_file):
    create_fake_install(tmp_path / "browsers")

    def verifier(timeout_ms):
        raise RuntimeError("missing dll")

    manager = _manager(tmp_path, manifest, store=store, launch_verifier=verifier)

    with pytest.raises(BrowserRuntimeError, match="не запускается") as exc_info:
        manager.verify_launch()

    assert exc_info.value.category == "launch_verification_failed"
    assert manager.state == STATE_FAILED
    events = read_events(diagnostics_file)
    assert events[-1]["type"] == "chromium_verification_failed"
    assert events[-1]["error_category"] == "launch_verification_failed"


def test_launch_verification_requires_installed_runtime(tmp_path, manifest):
    manager = _manager(tmp_path, manifest, launch_verifier=lambda timeout_ms: None)

    with pytest.raises(BrowserRuntimeError, match="не установлен"):
        manager.verify_launch()


def test_ensure_can_run_launch_verification_after_install(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    runner = successful_runner(browsers)
    calls = []

    def verifier(timeout_ms):
        calls.append(timeout_ms)

    manager = _manager(tmp_path, manifest, runner=runner, launch_verifier=verifier)

    assert manager.ensure_ready(verify_launch=True).state == STATE_VERIFIED
    assert manager.ensure_ready(verify_launch=True).state == STATE_VERIFIED
    assert calls == [10000]


def test_ensure_launch_failure_is_reported_once(tmp_path, manifest, store, diagnostics_file):
    browsers = tmp_path / "browsers"
    runner = successful_runner(browsers)

    def verifier(timeout_ms):
        raise RuntimeError("missing dll")

    manager = _manager(tmp_path, manifest, runner=runner, store=store, launch_verifier=verifier)

    with pytest.raises(BrowserRuntimeError, match="не запускается") as exc_info:
        manager.ensure_ready(verify_launch=True)

    assert exc_info.value.category == "launch_verification_failed"
    assert manager.state == STATE_FAILED
    events = read_events(diagnostics_file)
    failure_events = [event for event in events if event["type"] == "chromium_verification_failed"]
    assert len(failure_events) == 1
    assert failure_events[0]["error_category"] == "launch_verification_failed"


# ── Прогресс и интеграция browser.py ──


def test_installer_output_progress_formatting_and_filtering(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    runner = successful_runner(
        browsers,
        output=("(noise)", "download 12% complete", "plain installer line", "x" * 600),
    )
    manager = _manager(tmp_path, manifest, runner=runner)
    progress = []

    manager.ensure_ready(progress_callback=progress.append)

    assert not any("(noise)" in item for item in progress)
    assert any("[##------------------] 12%" in item for item in progress)
    assert any("plain installer line" in item for item in progress)
    assert max(len(item) for item in progress) <= 520


def test_install_retry_is_reported_to_user_and_diagnostics(tmp_path, manifest, store, diagnostics_file):
    browsers = tmp_path / "browsers"
    runner = successful_runner(
        browsers,
        output=(
            "Downloading Chromium 145.0.7632.6 from https://cdn.example.test/chromium.zip",
            "|■■■■■■■■                                                                        |  10% of 171.4 MiB",
            "pw:install downloading Chromium 145.0.7632.6 - attempt #2",
            "Downloading Chromium 145.0.7632.6 from https://cdn2.example.test/chromium.zip",
            "|████████████████                                                                |  20% of 171.4 MiB",
            "Chromium 145.0.7632.6 downloaded to C:\\cache\\chromium-1208",
        ),
    )
    manager = _manager(tmp_path, manifest, runner=runner, store=store)
    progress = []

    assert manager.ensure_ready(progress_callback=progress.append).state == STATE_VERIFIED

    retry_messages = [item for item in progress if "Повторяю попытку 2 из 5" in item]
    assert len(retry_messages) == 1
    assert "Chromium" in retry_messages[0]
    assert any("10% из 171.4 МБ" in item for item in progress)
    assert any("20% из 171.4 МБ" in item for item in progress)
    assert any("Загрузка компонента завершена: Chromium" in item for item in progress)
    retry_events = [event for event in read_events(diagnostics_file) if event["type"] == "chromium_runtime_install_retry"]
    assert len(retry_events) == 1
    assert retry_events[0]["result"] == "retry"
    assert retry_events[0]["context"]["attempt"] == 2
    assert retry_events[0]["context"]["max_attempts"] == 5


def test_percent_progress_is_throttled(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    runner = successful_runner(
        browsers,
        output=(
            "download 10% complete",
            "download 11% complete",
            "download 12% complete",
            "download 16% complete",
            "download 100% complete",
        ),
    )
    manager = _manager(tmp_path, manifest, runner=runner)
    progress = []

    manager.ensure_ready(progress_callback=progress.append)

    assert any("10%" in item for item in progress)
    assert not any("11%" in item for item in progress)
    assert not any("12%" in item for item in progress)
    assert any("16%" in item for item in progress)
    assert any("100%" in item for item in progress)


def test_progress_callback_errors_do_not_break_install(tmp_path, manifest):
    browsers = tmp_path / "browsers"
    runner = successful_runner(browsers, output=("10%",))
    manager = _manager(tmp_path, manifest, runner=runner)

    def broken_callback(message):
        raise RuntimeError("queue closed")

    assert manager.ensure_ready(progress_callback=broken_callback).state == STATE_VERIFIED


def test_browser_ensure_chromium_delegates_to_runtime_manager():
    class FakeManager:
        def __init__(self):
            self.calls = []

        def ensure_ready(self, progress_callback=None, verify_launch=False):
            self.calls.append(verify_launch)
            progress_callback("progress")
            return "ready"

    class Queue:
        def __init__(self):
            self.messages = []

        def put(self, message):
            self.messages.append(message)

    queue = Queue()
    fake = FakeManager()

    result = browser_module.ensure_chromium(queue, runtime_manager=fake)

    assert result == "ready"
    assert fake.calls == [True]
    assert queue.messages == ["progress"]


def test_non_browser_endpoint_does_not_initialize_browser_runtime(monkeypatch):
    import app as app_module

    def forbidden_runtime_manager():
        raise AssertionError("non-browser endpoint не должен обращаться к Chromium runtime")

    monkeypatch.setattr(browser_module, "get_browser_runtime_manager", forbidden_runtime_manager)

    response = app_module.app.test_client().get("/api/fun-fact")

    assert response.status_code == 200
    assert response.get_json()["text"]


def test_non_browser_endpoint_remains_available_while_install_runs(tmp_path, manifest, monkeypatch):
    import app as app_module

    browsers = tmp_path / "browsers"
    installer_started = threading.Event()
    release_installer = threading.Event()

    def runner(command, env, output_callback):
        installer_started.set()
        assert release_installer.wait(timeout=2)
        create_fake_install(browsers)
        return 0

    def forbidden_runtime_manager():
        raise AssertionError("non-browser endpoint не должен обращаться к Chromium runtime")

    monkeypatch.setattr(browser_module, "get_browser_runtime_manager", forbidden_runtime_manager)
    manager = _manager(tmp_path, manifest, runner=runner)
    errors = []

    def install_worker():
        try:
            manager.ensure_ready()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=install_worker)
    thread.start()
    try:
        assert installer_started.wait(timeout=1)
        response = app_module.app.test_client().get("/api/fun-fact")
        assert response.status_code == 200
        assert response.get_json()["text"]
    finally:
        release_installer.set()
        thread.join(timeout=2)

    assert not thread.is_alive()
    assert not errors


def test_browser_install_failure_does_not_break_non_browser_endpoint(tmp_path, manifest, monkeypatch):
    import app as app_module

    def runner(command, env, output_callback):
        output_callback("Error: connect ECONNRESET")
        return 1

    def forbidden_runtime_manager():
        raise AssertionError("non-browser endpoint не должен обращаться к Chromium runtime")

    monkeypatch.setattr(browser_module, "get_browser_runtime_manager", forbidden_runtime_manager)
    manager = _manager(tmp_path, manifest, runner=runner)
    errors = []

    def install_worker():
        try:
            manager.ensure_ready()
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=install_worker)
    thread.start()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert len(errors) == 1
    assert isinstance(errors[0], BrowserRuntimeError)
    response = app_module.app.test_client().get("/api/fun-fact")
    assert response.status_code == 200
    assert response.get_json()["text"]


def test_browser_ensure_chromium_reports_runtime_error():
    class FakeManager:
        def ensure_ready(self, progress_callback=None, verify_launch=False):
            raise BrowserRuntimeError("runtime broken", "verification_failed")

    class Queue:
        def __init__(self):
            self.messages = []

        def put(self, message):
            self.messages.append(message)

    queue = Queue()

    with pytest.raises(BrowserRuntimeError, match="runtime broken"):
        browser_module.ensure_chromium(queue, runtime_manager=FakeManager())

    assert queue.messages == [
        "[!] Не удалось подготовить браузер: runtime broken "
        "Функции приложения, которым браузер не нужен, продолжат работать."
    ]
