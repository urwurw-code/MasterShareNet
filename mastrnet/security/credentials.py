"""Работа с диспетчером учётных данных Windows через CredWrite/CredRead."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from mastrnet.core.errors import PlatformError, SMBError

CRED_TYPE_DOMAIN_PASSWORD = 2
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", _FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _advapi():
    if os.name != "nt":
        raise PlatformError("Диспетчер учётных данных доступен только в Windows.")
    dll = ctypes.WinDLL("advapi32", use_last_error=True)
    dll.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
    dll.CredWriteW.restype = wintypes.BOOL
    dll.CredReadW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
    ]
    dll.CredReadW.restype = wintypes.BOOL
    dll.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    dll.CredDeleteW.restype = wintypes.BOOL
    dll.CredFree.argtypes = [ctypes.c_void_p]
    dll.CredFree.restype = None
    return dll


def credential_target(host: str) -> str:
    """Цель Windows Credential Manager для SMB-сервера (имя или IP)."""
    return (host or "").strip().strip("\\/" ).lower()


class CredentialStore:
    """Сохраняет пароль как Windows Credential (Domain Password) для сервера.

    Пароль передаётся в CredWriteW в памяти и не пишется в командную строку
    или файлы. Windows использует такую запись при повторном подключении к
    серверу и показывает её в «Диспетчере учётных данных».
    """

    def write(self, host: str, username: str, password: str) -> None:
        dll = _advapi()
        target = credential_target(host)
        if not target:
            raise SMBError("Не указан сервер для сохранения учётных данных.")
        if not password:
            # Пустой пароль не сохраняем: это либо гостевой вход, либо ошибка ввода.
            return
        blob = ctypes.create_string_buffer(password.encode("utf-16-le"))
        cred = _CREDENTIALW()
        cred.Flags = 0
        cred.Type = CRED_TYPE_DOMAIN_PASSWORD
        cred.TargetName = target
        cred.Comment = "Мастер сети — доступ к общим папкам"
        cred.CredentialBlobSize = len(password.encode("utf-16-le"))
        cred.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
        cred.Persist = CRED_PERSIST_LOCAL_MACHINE
        cred.UserName = username or ""
        if not dll.CredWriteW(ctypes.byref(cred), 0):
            code = ctypes.get_last_error()
            raise SMBError(
                f"Windows не смогла сохранить учётные данные (код {code}). "
                "Пароль не был сохранён; подключение можно выполнить без сохранения.",
                code=code,
            )
        # Явно затираем промежуточную копию пароля в памяти.
        ctypes.memset(blob, 0, len(blob))

    def read(self, host: str) -> tuple[str, str] | None:
        """Возвращает (логин, пароль) из памяти Windows или None."""
        dll = _advapi()
        target = credential_target(host)
        ptr = ctypes.POINTER(_CREDENTIALW)()
        if not dll.CredReadW(target, CRED_TYPE_DOMAIN_PASSWORD, 0, ctypes.byref(ptr)):
            code = ctypes.get_last_error()
            if code == ERROR_NOT_FOUND:
                return None
            raise SMBError(f"Не удалось прочитать учётные данные (код {code}).", code=code)
        try:
            cred = ptr.contents
            size = int(cred.CredentialBlobSize)
            raw = ctypes.string_at(cred.CredentialBlob, size) if size else b""
            password = raw.decode("utf-16-le", errors="replace")
            return str(cred.UserName or ""), password
        finally:
            dll.CredFree(ptr)

    def exists(self, host: str) -> bool:
        try:
            return self.read(host) is not None
        except SMBError:
            return False

    def delete(self, host: str) -> bool:
        dll = _advapi()
        target = credential_target(host)
        if not dll.CredDeleteW(target, CRED_TYPE_DOMAIN_PASSWORD, 0):
            code = ctypes.get_last_error()
            if code == ERROR_NOT_FOUND:
                return False
            raise SMBError(f"Не удалось удалить учётные данные (код {code}).", code=code)
        return True
