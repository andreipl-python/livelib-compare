"""Secure storage секретов через Windows DPAPI (LLC-060).

CryptProtectData/CryptUnprotectData с user-scope scope: расшифровать blob
может только тот же пользователь Windows на той же машине. Реализация через
ctypes — без новых зависимостей, совместимо с PyInstaller EXE (crypt32.dll —
system library).

Fallback: на non-Windows или при недоступности crypt32 секреты хранятся
plaintext с marker — приложение остаётся работоспособным, а контракт
хранения явно отражён в marker prefix.
"""

import base64
import ctypes
import ctypes.wintypes
import sys

PREFIX_DPAPI = "dpapi:"
PREFIX_PLAIN = "plain:"


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _blob_from_bytes(data):
    buf = ctypes.create_string_buffer(data, len(data))
    blob = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf  # buf держим для lifetime


def _blob_to_bytes(blob):
    return ctypes.string_at(blob.pbData, blob.cbData)


def is_dpapi_available():
    """DPAPI доступен только на Windows с crypt32."""
    if sys.platform != "win32":
        return False
    try:
        ctypes.windll.crypt32
        return True
    except (AttributeError, OSError):
        return False


def protect_text(text):
    """Шифрует текст в маркированный base64 blob для хранения в JSON."""
    if not text:
        return ""
    raw = text.encode("utf-8")
    if is_dpapi_available():
        blob_in, _buf = _blob_from_bytes(raw)
        blob_out = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        ok = crypt32.CryptProtectData(
            ctypes.byref(blob_in),
            None,  # описание не нужно
            None,  # entropy не используется — user scope достаточен
            None,
            None,
            0,  # flags: 0 = current user scope
            ctypes.byref(blob_out),
        )
        if not ok:
            raise OSError("CryptProtectData failed")
        try:
            encrypted = _blob_to_bytes(blob_out)
        finally:
            kernel32.LocalFree(blob_out.pbData)
        return PREFIX_DPAPI + base64.b64encode(encrypted).decode("ascii")
    # fallback: plaintext с явным marker — контракт хранения прозрачен
    return PREFIX_PLAIN + base64.b64encode(raw).decode("ascii")


def unprotect_text(stored):
    """Расшифровывает маркированный blob. Legacy plaintext без marker
    возвращается как есть — transparent migration."""
    if not stored:
        return ""
    if stored.startswith(PREFIX_DPAPI):
        if not is_dpapi_available():
            return ""  # не можем расшифровать — лучше пусто, чем мусор
        encrypted = base64.b64decode(stored[len(PREFIX_DPAPI):])
        blob_in, _buf = _blob_from_bytes(encrypted)
        blob_out = DATA_BLOB()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(blob_in),
            None,
            None,
            None,
            None,
            0,
            ctypes.byref(blob_out),
        )
        if not ok:
            return ""  # чужой blob/другая машина — валидное поведение: пусто
        try:
            return _blob_to_bytes(blob_out).decode("utf-8")
        finally:
            kernel32.LocalFree(blob_out.pbData)
    if stored.startswith(PREFIX_PLAIN):
        return base64.b64decode(stored[len(PREFIX_PLAIN):]).decode("utf-8")
    # legacy plaintext без marker — migration path
    return stored
