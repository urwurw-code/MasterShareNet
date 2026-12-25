"""Перечисление общих папок удалённого компьютера через NetShareEnum (netapi32)."""

from __future__ import annotations

import ctypes
import ipaddress
import os
from ctypes import wintypes

from mastrnet.core.errors import PlatformError, SMBError, ValidationError
from mastrnet.core.models import RemoteShare
from mastrnet.security.validation import normalize_host
from mastrnet.smb import win32_net
from mastrnet.smb.win32_net import error_text

MAX_PREFERRED_LENGTH = 0xFFFFFFFF


class SHARE_INFO_1(ctypes.Structure):
    _fields_ = [
        ("shi1_netname", wintypes.LPWSTR),
        ("shi1_type", wintypes.DWORD),
        ("shi1_remark", wintypes.LPWSTR),
    ]


def _netapi():
    if os.name != "nt":
        raise PlatformError("Перечисление общих папок Windows доступно только в Windows.")
    dll = ctypes.WinDLL("netapi32", use_last_error=True)
    dll.NetShareEnum.argtypes = [
        wintypes.LPWSTR,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    dll.NetShareEnum.restype = wintypes.DWORD
    dll.NetApiBufferFree.argtypes = [ctypes.c_void_p]
    dll.NetApiBufferFree.restype = wintypes.DWORD
    return dll


def enumerate_shares(
    host: str,
    *,
    username: str = "",
    password: str = "",
    include_admin_shares: bool = False,
    include_special: bool = False,
) -> list[RemoteShare]:
    """Возвращает общие папки удалённого компьютера.

    Если переданы логин/пароль, на время запроса устанавливается подключение
    к IPC$ без сохранения и без буквы диска, а затем оно отменяется. Пароль
    не попадает в журнал и командную строку.
    """
    host = normalize_host(host)
    netapi = _netapi()
    use_temp_session = bool(username or password)
    temp_remote = f"\\\\{host}\\IPC$"
    if use_temp_session:
        try:
            win32_net.add_connection(
                temp_remote, username=username, password=password, persistent=False
            )
        except SMBError:
            # 1219 означает чужой активный сеанс. Перечислим ресурсы в его
            # контексте — это может сработать. Остальные ошибки пробрасываем.
            raise
    try:
        return _net_share_enum(
            netapi, host, include_admin_shares=include_admin_shares, include_special=include_special
        )
    finally:
        if use_temp_session:
            try:
                win32_net.cancel_connection(temp_remote, force=True)
            except SMBError:
                # Отмена временного IPC$-сеанса не должна скрывать результат.
                pass


def _net_share_enum(
    netapi,
    host: str,
    *,
    include_admin_shares: bool,
    include_special: bool,
) -> list[RemoteShare]:
    buffer = ctypes.c_void_p()
    entries_read = wintypes.DWORD()
    entries_total = wintypes.DWORD()
    resume = wintypes.DWORD()
    rc = netapi.NetShareEnum(
        f"\\\\{host}",
        1,
        ctypes.byref(buffer),
        MAX_PREFERRED_LENGTH,
        ctypes.byref(entries_read),
        ctypes.byref(entries_total),
        ctypes.byref(resume),
    )
    if rc != 0:
        code = int(rc)
        if code == 5:
            raise SMBError(
                "Доступ к списку общих папок запрещён. Введите имя пользователя и пароль "
                "учётной записи, существующей на этом компьютере.",
                code=code,
            )
        raise SMBError(error_text(code), code=code)
    shares: list[RemoteShare] = []
    try:
        if not buffer.value:
            return shares
        count = int(entries_read.value)
        # NetShareEnum(level=1) возвращает массив структур SHARE_INFO_1,
        # расположенных подряд (а не массив указателей на них).
        items = ctypes.cast(buffer, ctypes.POINTER(SHARE_INFO_1))
        for index in range(count):
            info = items[index]
            name = str(info.shi1_netname or "")
            if not name:
                continue
            raw_type = int(info.shi1_type)
            share_type = raw_type & 0x0000FFFF
            is_special = (raw_type & 0x80000000) != 0
            is_disk = share_type == 0
            is_ipc = share_type == 3
            if not is_disk and not (include_special and share_type in (1, 2, 3)):
                continue
            if is_ipc and not include_special:
                continue
            if name.endswith("$") and not include_admin_shares:
                continue
            if is_special and not include_special:
                continue
            shares.append(
                RemoteShare(
                    name=name,
                    comment=str(info.shi1_remark or ""),
                    share_type=share_type,
                    is_disk=is_disk,
                )
            )
    finally:
        try:
            netapi.NetApiBufferFree(buffer)
        except Exception:
            pass
    shares.sort(key=lambda share: share.name.casefold())
    return shares


def is_valid_remote_share_name(name: str) -> bool:
    value = (name or "").strip()
    return bool(value) and len(value) <= 255 and not any(ch in value for ch in '/\\') and "\x00" not in value
