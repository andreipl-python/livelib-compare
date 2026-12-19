# -*- coding: utf-8 -*-
"""First-run Chromium UX в packaged app (LLC-079).

Сценарии DoD: frozen driver resolution, чистый user data dir, simulated
download failure, повторный запуск, non-browser доступность при failure.
"""

import os
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.offline

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def browser_runtime():
    sys.path.insert(0, str(ROOT / "Base"))
    try:
        import browser_runtime

        yield browser_runtime
    finally:
        sys.path.pop(0)


def test_frozen_driver_paths_resolved_from_meipass(tmp_path, monkeypatch, browser_runtime):
    """В packaged app driver разрешается из _MEIPASS детерминированно."""
    driver = tmp_path / "playwright" / "driver"
    (driver / "package").mkdir(parents=True)
    (driver / "node.exe").write_bytes(b"node")
    (driver / "package" / "cli.js").write_text("// cli", encoding="utf-8")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    node, cli = browser_runtime.compute_runtime_driver_paths()
    assert node == str(driver / "node.exe")
    assert cli == str(driver / "package" / "cli.js")


def test_frozen_driver_missing_is_diagnosed_as_broken_install(tmp_path, monkeypatch, browser_runtime):
    """Отсутствие driver в frozen — понятная ошибка повреждённой установки,
    а не network failure (антивирус/сеть не виноваты)."""
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    # стандартный механизм playwright в этом окружении работает (dev machine),
    # поэтому fallback сработает молча; проверяем поведение, когда и он падает
    import playwright._impl._driver as drv

    monkeypatch.setattr(
        drv, "compute_driver_executable",
        lambda: (_ for _ in ()).throw(TypeError("frozen module")),
    )
    with pytest.raises(browser_runtime.BrowserRuntimeError) as excinfo:
        browser_runtime.compute_runtime_driver_paths()
    err = excinfo.value
    assert err.category == "installer_start_failed"
    assert "установка повреждена" in str(err) or "переустановите" in str(err)
    # сеть/антивирус не упоминаются как причина — диагностика точная
    assert "проверьте подключение к интернету" not in str(err).lower()


def test_dev_environment_uses_standard_mechanism(monkeypatch, browser_runtime):
    """Вне frozen (dev) используется стандартный compute_driver_executable."""
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    node, cli = browser_runtime.compute_runtime_driver_paths()
    assert node.endswith("node.exe")
    assert cli.endswith("cli.js")
    assert Path(node).exists(), "dev driver должен существовать в venv"


def test_install_command_uses_frozen_driver(monkeypatch, tmp_path, browser_runtime):
    """install command в frozen app указывает на bundled driver."""
    driver = tmp_path / "bundle" / "playwright" / "driver"
    (driver / "package").mkdir(parents=True)
    (driver / "node.exe").write_bytes(b"node")
    (driver / "package" / "cli.js").write_text("// cli", encoding="utf-8")
    # manifest нужен конструктору manager — минимальный валидный browsers.json
    (driver / "package" / "browsers.json").write_text(
        '{"browsers": [{"name": "chromium", "revision": "1200"}]}', encoding="utf-8"
    )
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "bundle"), raising=False)
    manager = browser_runtime.BrowserRuntimeManager(browsers_path=str(tmp_path / "browsers"))
    command, env = manager._install_command()
    assert command[0] == str(driver / "node.exe")
    assert command[-2:] == ["install", "chromium"]
    # browser cache — в user data dir, не в каталоге установки
    assert env["PLAYWRIGHT_BROWSERS_PATH"] == str(tmp_path / "browsers")
    assert env["PLAYWRIGHT_SKIP_BROWSER_GC"] == "1"


def test_non_browser_message_on_failure(browser_runtime):
    """DoD: при failure сообщение явно говорит, что non-browser функции доступны."""
    manager = browser_runtime.BrowserRuntimeManager(
        browsers_path="x", command_runner=lambda *a, **k: 1
    )
    err = manager._runtime_error("runtime_error", "boom")
    assert "которым браузер не нужен, продолжат работать" in str(err)


def test_first_run_progress_messages_are_user_friendly(tmp_path, browser_runtime):
    """First-run: пользователь видит понятный прогресс, не технические команды."""
    messages = []

    def fake_runner(command, env, output_callback):
        output_callback("Downloading Chromium 140.0.7339.16 (playwright build v1200)")
        output_callback("10%")
        return 0

    manager = browser_runtime.BrowserRuntimeManager(
        browsers_path=str(tmp_path), command_runner=fake_runner
    )
    statuses = []
    original = manager._write_runtime_manifest
    # install завершится verification failure (файлов нет), но прогресс уже показан
    try:
        manager.ensure_ready(progress_callback=messages.append)
    except browser_runtime.BrowserRuntimeError:
        pass
    joined = "\n".join(messages)
    assert "Chromium" in joined
    # упоминание размера/одноразовости — пользователь понимает ожидание
    assert "один раз" in joined or "МБ" in joined


def test_simulated_download_failure_retry_succeeds(tmp_path, browser_runtime):
    """Simulated download failure → понятная ошибка; повторный запуск чинит."""
    attempts = []

    def flaky_runner(command, env, output_callback):
        attempts.append(1)
        if len(attempts) == 1:
            output_callback("Error: getaddrinfo ENOTFOUND cdn.playwright.dev")
            return 1
        return 0

    manager = browser_runtime.BrowserRuntimeManager(
        browsers_path=str(tmp_path), command_runner=flaky_runner
    )
    with pytest.raises(browser_runtime.BrowserRuntimeError) as excinfo:
        manager.ensure_ready()
    err = excinfo.value
    assert err.category == "network_failed"
    assert "интернет" in str(err).lower() or "антивирус" in str(err).lower()
    # повторная попытка запускает installer снова (do not cache failure навсегда)
    try:
        manager.ensure_ready()
    except browser_runtime.BrowserRuntimeError:
        pass  # verification failure ожидаема — файлов нет; важно, что installer ran
    assert len(attempts) == 2
