"""Single-instance mutex для packaged exe.

Один экземпляр приложения на пользователя: повторный запуск exe не создаёт
второй сервер и вторую иконку в трее, а просто открывает окно интерфейса
уже работающего экземпляра. Имя mutex совпадает с AppMutex установщика
Inno Setup — при обновлении installer дожидается завершения приложения.
"""

import sys

MUTEX_NAME = "LiveLibCompareSingleInstance"
_mutex_handle = None


def acquire_mutex():
    """Создаёт именованный mutex. True, если это первый экземпляр."""
    global _mutex_handle
    if sys.platform != "win32":
        return True
    import ctypes

    kernel32 = ctypes.windll.kernel32
    handle = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    if not handle:
        return True
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        kernel32.CloseHandle(handle)
        return False
    _mutex_handle = handle
    return True
