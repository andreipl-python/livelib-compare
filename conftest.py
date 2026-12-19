"""Общая конфигурация pytest и защита проверок реального LiveLib.

Проверки live-уровня никогда не должны запускаться случайно вместе с обычным
автономным набором. Для записи в LiveLib требуются два независимых явных
подтверждения в одной команде запуска.
"""

from pathlib import Path

import pytest


ROOT_DIR = Path(__file__).resolve().parent
LIVE_READONLY_DIR = ROOT_DIR / "tests" / "live" / "readonly"
LIVE_WRITE_DIR = ROOT_DIR / "tests" / "live" / "write"
LIVE_WRITE_CONFIRMATION = "I_ACCEPT_LIVELIB_WRITE"


def pytest_addoption(parser):
    """Регистрирует явные флаги запуска live-проверок."""
    parser.addoption(
        "--live-readonly",
        action="store_true",
        dest="live_readonly",
        default=False,
        help="разрешить read-only проверки реального LiveLib",
    )
    parser.addoption(
        "--live-write",
        action="store_true",
        dest="live_write",
        default=False,
        help="первое явное согласие на проверки, изменяющие данные LiveLib",
    )
    parser.addoption(
        "--live-write-confirm",
        dest="live_write_confirm",
        default=None,
        help=(
            "второе подтверждение write-проверок; требуется значение "
            f"{LIVE_WRITE_CONFIRMATION}"
        ),
    )
    parser.addoption(
        "--live-write-controlled",
        action="store_true",
        dest="live_write_controlled",
        default=False,
        help=(
            "третье подтверждение для controlled write validation: "
            "реальные destructive операции на живом контенте"
        ),
    )


def pytest_collection_modifyitems(config, items):
    """Помечает live-проверки как пропущенные без явного разрешения."""
    for item in items:
        item_path = Path(str(item.path)).resolve()
        is_write_test = (
            item.get_closest_marker("live_write") is not None
            or _path_is_within(item_path, LIVE_WRITE_DIR)
        )
        is_readonly_test = (
            item.get_closest_marker("live_readonly") is not None
            or _path_is_within(item_path, LIVE_READONLY_DIR)
        )
        if is_write_test:
            if not _live_write_allowed(config):
                item.add_marker(
                    pytest.mark.skip(
                        reason=(
                            "проверки live_write пропускаются: требуются оба параметра "
                            f"--live-write и --live-write-confirm={LIVE_WRITE_CONFIRMATION}"
                        )
                    )
                )
            elif item.get_closest_marker("live_write_controlled") is not None and not (
                config.getoption("live_write_controlled")
            ):
                item.add_marker(
                    pytest.mark.skip(
                        reason=(
                            "controlled write validation пропускается: требуется "
                            "дополнительный параметр --live-write-controlled"
                        )
                    )
                )
        elif is_readonly_test:
            if not config.getoption("live_readonly"):
                item.add_marker(
                    pytest.mark.skip(
                        reason="проверки live_readonly пропускаются без явного параметра --live-readonly"
                    )
                )


def _path_is_within(path, directory):
    """Проверяет, находится ли файл внутри защищённого live-каталога."""
    try:
        path.relative_to(directory)
    except ValueError:
        return False
    return True


def _live_write_allowed(config):
    """Проверяет оба независимых подтверждения запуска записи."""
    return (
        config.getoption("live_write")
        and config.getoption("live_write_confirm") == LIVE_WRITE_CONFIRMATION
    )


@pytest.fixture(autouse=True)
def _isolated_snapshot_store(request, tmp_path, monkeypatch):
    """Offline tests не пишут snapshots/reports в реальный %LOCALAPPDATA%.

    Workers импортируют get_snapshot_store лениво внутри вызова, поэтому
    monkeypatch module attribute действует на все production code paths.

    Исключение — live_write validation: аудит реальных destructive операций
    является целью протокола и должен сохраняться в production storage.
    """
    if request.node.get_closest_marker("live_write") is not None:
        return
    try:
        from livelib_compare.infrastructure import snapshot_store as store_module
    except Exception:
        return
    from livelib_compare.infrastructure.snapshot_store import ContentSnapshotStore

    isolated = ContentSnapshotStore(base_dir=str(tmp_path / "content_snapshots"))
    monkeypatch.setattr(store_module, "get_snapshot_store", lambda: isolated)


@pytest.fixture(autouse=True)
def _isolated_settings_file(request, tmp_path, monkeypatch):
    """Offline tests НИКОГДА не читают/не пишут реальный settings.json.

    Defense in depth: production singleton resolves path dynamically через
    config.SETTINGS_FILE, поэтому monkeypatch здесь изолирует все consumers,
    включая API routes — даже если тест забыл свой fixture.
    """
    if request.node.get_closest_marker("live_write") is not None:
        return
    try:
        import config
    except Exception:
        return
    monkeypatch.setattr(
        config, "SETTINGS_FILE", str(tmp_path / "isolated_settings.json")
    )
