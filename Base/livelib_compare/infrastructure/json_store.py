"""Shared atomic JSON writer (LLC-062).

Единый механизм безопасной записи JSON для saved/viz/settings/diagnostics:
- tmp file в том же каталоге + `os.replace` — interrupted write никогда
  не создаёт truncated target JSON;
- fsync перед replace — durability при crash/power loss;
- fsync каталога best-effort (POSIX; на Windows игнорируется);
- Windows locking: retry при transient PermissionError (антивирус/OneDrive
  могут кратковременно удерживать файл).
"""

import json
import os
import tempfile
import time

REPLACE_RETRIES = 5
RETRY_DELAY_SECONDS = 0.05


def atomic_write_json(path, payload, indent=1):
    """Атомарно записывает payload как JSON в path.

    При serialization error tmp file удаляется, target не изменяется.
    Возвращает path. Может выбросить OSError при фатальных ошибках FS.
    """
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(
        prefix=os.path.basename(path) + ".", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=indent)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        _replace_with_retry(tmp_path, path)
        _fsync_dir(directory)
    except BaseException:
        # serialization/OS error: tmp cleanup, target остаётся прежним
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise
    return path


def _replace_with_retry(tmp_path, path):
    """os.replace с retry для transient Windows locking."""
    last_error = None
    for attempt in range(REPLACE_RETRIES):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError as err:
            last_error = err
            time.sleep(RETRY_DELAY_SECONDS * (attempt + 1))
    if last_error is not None:
        raise last_error


def _fsync_dir(directory):
    """Best-effort fsync каталога — durability rename. На Windows нет API."""
    if os.name != "posix":
        return
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass
