"""Проверка прав администратора и запрос UAC по требованию."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from mastrnet.core.errors import AdminRequiredError, PlatformError
from mastrnet.core.powershell import current_process_is_admin

SW_SHOWNORMAL = 1
_ERROR_CANCELLED = 1223
ADMIN_BROKER_HEARTBEAT = "admin_broker.json"
ADMIN_REQUEST_FILE = "admin_request.json"
ADMIN_ACK_FILE = "admin_ack.json"


def current_integrity_level() -> int | None:
    """Уровень целостности токена Windows (0x1000 — Low, 0x2000 — Medium,
    0x3000 — High). Возвращает None, если определить не удалось.

    В некоторых песочницах процесс может иметь формальный признак
    администратора (IsUserAnAdmin), но низкий уровень целостности. Такой
    процесс не может менять сетевой профиль, службы и брандмауэр, поэтому
    для системных операций он считается неадминистративным и требует UAC.
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        advapi32.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        token_query = 0x0008
        token_integrity_level = 25
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), token_query, ctypes.byref(token)
        ):
            return None
        try:
            needed = wintypes.DWORD(0)
            advapi32.GetTokenInformation(
                token, token_integrity_level, None, 0, ctypes.byref(needed)
            )
            if not needed.value:
                return None
            buffer = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(
                token, token_integrity_level, buffer, needed.value, ctypes.byref(needed)
            ):
                return None
            sid_ptr = ctypes.c_void_p.from_buffer(buffer).value
            if not sid_ptr:
                return None
            subauthority_count = ctypes.cast(
                sid_ptr + 1, ctypes.POINTER(ctypes.c_ubyte)
            ).contents.value
            if subauthority_count < 1:
                return None
            # SID: Revision(1), SubAuthorityCount(1), IdentifierAuthority(6),
            # SubAuthority[SubAuthorityCount] (DWORD each). Последний RID —
            # уровень целостности (SECURITY_MANDATORY_LABEL).
            rid = ctypes.c_uint32.from_address(
                sid_ptr + 8 + 4 * (subauthority_count - 1)
            ).value
            return int(rid)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return None


def is_admin() -> bool:
    """Права, достаточные для реального изменения системных параметров."""
    if not current_process_is_admin():
        return False
    integrity = current_integrity_level()
    if integrity is not None and integrity < 0x2000:
        # Low-integrity token: IsUserAnAdmin может быть True, но запись в
        # защищённые объекты Windows (сетевой профиль, службы, брандмауэр)
        # всё равно будет запрещена.
        return False
    return True


def admin_broker_available(data_dir: str | os.PathLike[str]) -> bool:
    """Запущен ли высокоцелостный административный помощник.

    Помощник используется только в особых средах, где UAC не может поднять
    права обычного EXE. На обычных компьютерах файла heartbeat нет, и
    приложение использует штатный запрос UAC.
    """
    try:
        path = Path(data_dir) / ADMIN_BROKER_HEARTBEAT
        if not path.is_file():
            return False
        if time.time() - path.stat().st_mtime > 5.0:
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        return bool(data.get("admin")) and time.time() - float(data.get("timestamp", 0)) <= 5.0
    except (OSError, ValueError, TypeError):
        return False


def request_admin_handoff(data_dir: str | os.PathLike[str], timeout: float = 12.0) -> bool:
    """Просит административного помощника открыть копию программы с правами.

    Запрос и подтверждение передаются через JSON-файлы в каталоге данных.
    Помощник умеет выполнять только одно действие — запуск этой же программы
    от имени администратора, поэтому запрос не даёт низкоцелостному процессу
    произвольных административных прав.
    """
    base = Path(data_dir)
    request_id = uuid.uuid4().hex
    request_path = base / ADMIN_REQUEST_FILE
    ack_path = base / ADMIN_ACK_FILE
    payload = {
        "action": "launch_admin_gui",
        "request_id": request_id,
        "requested_at": time.time(),
        "pid": os.getpid(),
    }
    temp_path = base / f".admin-request-{os.getpid()}.tmp"
    try:
        temp_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(temp_path, request_path)
    except OSError:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        return False
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline:
            try:
                if ack_path.is_file():
                    ack = json.loads(ack_path.read_text(encoding="utf-8"))
                    if str(ack.get("request_id")) == request_id and ack.get("ok"):
                        return True
            except (OSError, ValueError, TypeError):
                pass
            time.sleep(0.2)
    finally:
        try:
            request_path.unlink(missing_ok=True)
        except OSError:
            pass
    return False


def require_admin(action: str = "Изменение системных параметров") -> None:
    """Единая точка проверки перед любым изменением системы."""
    if not is_admin():
        raise AdminRequiredError(
            f"{action} требует прав администратора. Перезапустите программу "
            "от имени администратора и повторите действие."
        )


def _command_line() -> tuple[str, str]:
    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = subprocess.list2cmdline(sys.argv[1:])
        return executable, params
    # В исходном режиме запускаем тот же main.py через pythonw.exe, чтобы
    # после перезапуска не появлялось лишнее консольное окно.
    script = Path(sys.argv[0]).resolve()
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe")
    executable = str(pythonw if pythonw.exists() else python)
    params = subprocess.list2cmdline([str(script), *sys.argv[1:]])
    return executable, params


def relaunch_as_admin() -> None:
    """Показывает стандартный запрос UAC и запускает новую копию программы.

    Текущий экземпляр должен завершиться сразу после успешного вызова.
    Если пользователь отклонил UAC, выбрасывается AdminRequiredError.
    """
    if not os.name == "nt":
        raise PlatformError("Запрос UAC доступен только в Windows.")
    executable, params = _command_line()
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    shell32.ShellExecuteW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    result = shell32.ShellExecuteW(
        None, "runas", executable, params, str(Path.cwd()), SW_SHOWNORMAL
    )
    # ShellExecuteW возвращает значение > 32 при успехе.
    if not result or int(result) <= 32:
        code = ctypes.get_last_error() or (int(result) if result else 0)
        if code == _ERROR_CANCELLED:
            raise AdminRequiredError("Запрос прав администратора отменён пользователем.")
        raise AdminRequiredError(
            f"Не удалось перезапустить программу с правами администратора (код {code})."
        )
