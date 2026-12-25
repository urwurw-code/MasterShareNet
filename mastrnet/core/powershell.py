"""Безопасный запуск сценариев Windows PowerShell.

Пароли и другие секреты передаются сценариям только через стандартный ввод
(stdin) в виде JSON. Они не попадают в командную строку, журнал или файлы.
Сценарии возвращают строго один JSON-объект вида
``{"ok": true, "data": ...}`` либо ``{"ok": false, "error": ...}``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from mastrnet.config.paths import scripts_dir
from mastrnet.core.errors import PlatformError, PowerShellError

CREATE_NO_WINDOW = 0x08000000


def is_windows() -> bool:
    return os.name == "nt"


def find_powershell() -> str:
    """Находит Windows PowerShell 5.1 (не PowerShell 7 — он не нужен)."""
    candidates: list[Path] = []
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    candidates.append(Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    which = shutil.which("powershell.exe") or shutil.which("powershell")
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise PlatformError(
        "Windows PowerShell не найден. Программа поддерживает Windows 10 и Windows 11."
    )


class PowerShellRunner:
    """Запускает .ps1-файлы из пакета и разбирает их JSON-ответ."""

    def __init__(self, srcdir: Path | None = None, timeout: int = 90) -> None:
        self.srcdir = srcdir or scripts_dir()
        self.timeout = timeout

    def run_script(
        self,
        script_name: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: int | None = None,
    ) -> Any:
        if not is_windows():
            raise PlatformError("Системные операции доступны только в Windows 10/11.")
        script = self.srcdir / script_name
        if not script.is_file():
            raise PowerShellError(f"Не найден системный сценарий {script_name}.")
        powershell = find_powershell()
        payload_json = json.dumps(payload or {}, ensure_ascii=True)
        cmd = [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
        ]
        try:
            completed = subprocess.run(
                cmd,
                input=payload_json,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.timeout,
                creationflags=CREATE_NO_WINDOW if is_windows() else 0,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PowerShellError(
                f"Системная операция «{script_name}» не завершилась за отведённое время.",
                details=str(exc),
            ) from exc
        except OSError as exc:
            raise PowerShellError(
                f"Не удалось запустить Windows PowerShell: {exc}", details=str(exc)
            ) from exc

        stdout = (completed.stdout or "").replace("\ufeff", "").strip()
        stderr = (completed.stderr or "").replace("\ufeff", "").strip()
        if not stdout:
            message = "Windows PowerShell не вернул результат."
            if stderr:
                message += f" {stderr.splitlines()[-1][:400]}"
            raise PowerShellError(message, details=stderr or f"Код возврата: {completed.returncode}")
        try:
            parsed = json.loads(stdout)
        except json.JSONDecodeError as exc:
            # Иногда драйверы/модули пишут предупреждения в stdout перед JSON.
            start = stdout.find("{")
            end = stdout.rfind("}")
            parsed = None
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(stdout[start : end + 1])
                except json.JSONDecodeError:
                    parsed = None
            if parsed is None:
                raise PowerShellError(
                    "Не удалось разобрать ответ Windows PowerShell.",
                    details=(stdout[-1500:] + "\n" + stderr[-1500:]).strip(),
                ) from exc
        if not isinstance(parsed, dict):
            raise PowerShellError(
                "Windows PowerShell вернул неожиданный формат данных.", details=stdout[-1500:]
            )
        if not parsed.get("ok"):
            error = parsed.get("error") or {}
            if isinstance(error, dict):
                message = str(error.get("message") or "Системная операция завершилась ошибкой.")
                error_type = str(error.get("type") or "")
            else:
                message = str(error)
                error_type = ""
            details = stderr or json.dumps(parsed, ensure_ascii=False)[:1500]
            raise PowerShellError(_humanize_powershell_error(message), details=details)
        return parsed.get("data")

    def run_inline(self, script: str, payload: dict[str, Any] | None = None) -> Any:
        """Выполняет небольшой встроенный сценарий (используется в тестах/утилитах)."""
        temp = self.srcdir / ".inline.ps1"
        try:
            temp.write_text(script, encoding="ascii")
            return self.run_script(temp.name, payload)
        finally:
            try:
                temp.unlink()
            except OSError:
                pass


def _humanize_powershell_error(message: str) -> str:
    """Добавляет понятную подсказку к типичным ошибкам Windows, не скрывая суть."""
    lower = message.lower()
    if "access is denied" in lower or "отказано в доступе" in lower:
        return f"{message} Проверьте права администратора и доступность ресурса."
    if "cannot find a network name" in lower or "сетевой путь не найден" in lower:
        return f"{message} Проверьте имя компьютера, имя ресурса и доступность сети."
    return message


def current_process_is_admin() -> bool:
    """Проверка членства токена в группе Administrators (без запуска процессов)."""
    if not is_windows():
        return False
    try:
        import ctypes
        from ctypes import wintypes

        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.IsUserAnAdmin.restype = wintypes.BOOL
        return bool(shell32.IsUserAnAdmin())
    except Exception:
        return False
