"""Модуль инвентаризации Windows: сеть, службы, SMB, брандмауэр."""

from __future__ import annotations

import socket
import threading
from datetime import datetime
from typing import Any

from mastrnet.config.defaults import SMB_EVENTS_LOOKBACK_HOURS
from mastrnet.core.errors import PowerShellError
from mastrnet.core.models import SystemInspection
from mastrnet.core.powershell import PowerShellRunner
from mastrnet.security.elevation import is_admin


class SystemInspector:
    """Только чтение. Ни один метод этого класса не изменяет систему."""

    def __init__(self, runner: PowerShellRunner | None = None) -> None:
        self.runner = runner or PowerShellRunner()
        self._cache_lock = threading.Lock()
        self._cache: SystemInspection | None = None
        self._cache_time: float = 0.0

    def inspect(self, *, use_cache: bool = False) -> SystemInspection:
        if use_cache:
            with self._cache_lock:
                if self._cache and (datetime.now().timestamp() - self._cache_time) < 3.0:
                    return self._cache
        raw = self.runner.run_script("inspect.ps1", timeout=40)
        inspection = SystemInspection.from_raw(raw, is_admin=is_admin())
        with self._cache_lock:
            self._cache = inspection
            self._cache_time = datetime.now().timestamp()
        return inspection

    def local_ip(self) -> str:
        """IP-адрес основного адаптера (по возможности без запуска PowerShell)."""
        try:
            inspection = self.inspect(use_cache=True)
            if inspection.primary_ip:
                return inspection.primary_ip
        except Exception:
            pass
        try:
            # UDP-соединение не отправляет пакеты, но помогает ОС выбрать маршрут.
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(0.3)
                sock.connect(("192.0.2.1", 9))
                return sock.getsockname()[0]
        except OSError:
            return ""

    def list_shares(self) -> list[dict[str, Any]]:
        data = self.runner.run_script("share_list.ps1", timeout=45) or {}
        return list(data.get("shares") or [])

    def list_principals(self) -> dict[str, Any]:
        data = self.runner.run_script("principals.ps1", timeout=30) or {}
        return {
            "current_user": str(data.get("current_user") or ""),
            "current_sid": str(data.get("current_sid") or ""),
            "users": list(data.get("users") or []),
            "groups": list(data.get("groups") or []),
        }

    def resolve_principals(self, principals: list[str]) -> dict[str, Any]:
        data = self.runner.run_script(
            "resolve_principals.ps1", {"principals": list(principals)}, timeout=30
        ) or {}
        return {
            "resolved": list(data.get("resolved") or []),
            "errors": list(data.get("errors") or []),
        }

    def smb_events(self, hours: int = SMB_EVENTS_LOOKBACK_HOURS) -> dict[str, Any]:
        try:
            data = self.runner.run_script("smb_events.ps1", {"hours": hours}, timeout=30) or {}
        except PowerShellError as exc:
            return {"available": False, "errors": [], "error": exc.message}
        return {
            "available": bool(data.get("available", True)),
            "errors": list(data.get("errors") or []),
            "hours": int(data.get("hours") or hours),
            "error": str(data.get("error") or ""),
        }
