"""Минимальная обёртка Win32 WNet API (mpr.dll) без паролей в командной строке."""

from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from mastrnet.core.errors import PlatformError, SMBError

CONNECT_UPDATE_PROFILE = 0x00000001
RESOURCETYPE_DISK = 0x00000001
ERROR_MORE_DATA = 234
ERROR_NOT_CONNECTED = 2250
ERROR_DEVICE_ALREADY_REMEMBERED = 1200

ERROR_MESSAGES: dict[int, str] = {
    5: "Доступ запрещён. Проверьте имя пользователя, пароль и разрешения на сервере.",
    53: "Сетевой путь не найден. Проверьте имя компьютера и доступность сети.",
    67: "Сетевое имя не найдено. Проверьте имя общей папки.",
    85: "Эта буква диска уже используется для другого ресурса.",
    86: "Неверный пароль сети.",
    87: "Неверный параметр сетевого подключения.",
    1200: "Устройство уже запомнено с другими учётными данными.",
    1219: (
        "К этому компьютеру уже есть подключение под другой учётной записью. "
        "Отключите существующее подключение к серверу и повторите попытку."
    ),
    1326: "Неверное имя пользователя или пароль.",
    1327: "Ограничение учётной записи: вход невозможен (например, пустой пароль запрещён политикой).",
    1331: "Учётная запись отключена.",
    1385: "Учётной записи не разрешён этот тип входа.",
    1909: "Учётная запись заблокирована.",
    2250: "Сетевое подключение не найдено — возможно, оно уже отключено.",
    2401: "Сеанс используется открытыми файлами или папками. Закройте их и повторите отключение.",
    2404: "Устройство используется активными процессами. Закройте файлы и повторите отключение.",
}


def error_text(code: int) -> str:
    base = ERROR_MESSAGES.get(int(code), "Windows не смогла выполнить сетевую операцию.")
    return f"{base} (код {int(code)})"


class NETRESOURCEW(ctypes.Structure):
    _fields_ = [
        ("dwScope", wintypes.DWORD),
        ("dwType", wintypes.DWORD),
        ("dwDisplayType", wintypes.DWORD),
        ("dwUsage", wintypes.DWORD),
        ("lpLocalName", wintypes.LPWSTR),
        ("lpRemoteName", wintypes.LPWSTR),
        ("lpComment", wintypes.LPWSTR),
        ("lpProvider", wintypes.LPWSTR),
    ]


def _mpr():
    if os.name != "nt":
        raise PlatformError("Сетевые подключения Windows доступны только в Windows.")
    dll = ctypes.WinDLL("mpr", use_last_error=True)
    dll.WNetAddConnection2W.argtypes = [
        ctypes.POINTER(NETRESOURCEW),
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
    ]
    dll.WNetAddConnection2W.restype = wintypes.DWORD
    dll.WNetCancelConnection2W.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL]
    dll.WNetCancelConnection2W.restype = wintypes.DWORD
    dll.WNetGetConnectionW.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    dll.WNetGetConnectionW.restype = wintypes.DWORD
    return dll


def add_connection(
    remote: str,
    username: str = "",
    password: str = "",
    local_drive: str = "",
    *,
    persistent: bool = False,
) -> None:
    """Подключает сетевой ресурс. Пароль передаётся в память, не в командную строку."""
    dll = _mpr()
    resource = NETRESOURCEW()
    resource.dwType = RESOURCETYPE_DISK
    resource.lpRemoteName = remote
    resource.lpLocalName = local_drive.rstrip("\\") if local_drive else None
    flags = CONNECT_UPDATE_PROFILE if persistent else 0
    rc = dll.WNetAddConnection2W(
        ctypes.byref(resource),
        password or None,
        username or None,
        flags,
    )
    if rc != 0:
        raise SMBError(error_text(int(rc)), code=int(rc))


def cancel_connection(name: str, *, force: bool = False, update_profile: bool = True) -> None:
    """Отключает локальный диск (``Z:``) или сетевое имя (``\\\\server\\share``).

    update_profile=True удаляет сохранённое в профиле пользователя подключение,
    чтобы оно не восстановилось при следующем входе в Windows.
    """
    dll = _mpr()
    flags = CONNECT_UPDATE_PROFILE if update_profile else 0
    rc = dll.WNetCancelConnection2W(name, flags, bool(force))
    if rc != 0:
        raise SMBError(error_text(int(rc)), code=int(rc))


def get_remote_name(local_drive: str) -> str | None:
    """Возвращает UNC-путь для сопоставленного локального диска или None."""
    dll = _mpr()
    buffer = ctypes.create_unicode_buffer(2048)
    size = wintypes.DWORD(len(buffer))
    rc = dll.WNetGetConnectionW(local_drive.rstrip("\\"), buffer, ctypes.byref(size))
    if rc == 0:
        return buffer.value
    if rc in (ERROR_NOT_CONNECTED, 2250, 1222, 1222):
        return None
    if rc == ERROR_MORE_DATA and size.value:
        bigger = ctypes.create_unicode_buffer(int(size.value) + 2)
        size = wintypes.DWORD(len(bigger))
        rc = dll.WNetGetConnectionW(local_drive.rstrip("\\"), bigger, ctypes.byref(size))
        return bigger.value if rc == 0 else None
    return None


def get_mapped_drives() -> dict[str, str]:
    """Словарь сопоставленных сетевых дисков: ``{"Z:": "\\\\server\\share"}``."""
    if os.name != "nt":
        return {}
    result: dict[str, str] = {}
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        drive = letter + ":"
        remote = get_remote_name(drive)
        if remote:
            result[drive] = remote
    return result
