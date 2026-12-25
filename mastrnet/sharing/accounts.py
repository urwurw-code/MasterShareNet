"""Создание отдельной локальной учётной записи для сетевого доступа."""

from __future__ import annotations

from typing import Any

from mastrnet.config.defaults import MIN_PASSWORD_LENGTH
from mastrnet.core.errors import ValidationError
from mastrnet.core.powershell import PowerShellRunner
from mastrnet.security.elevation import require_admin
from mastrnet.security.validation import validate_local_username, validate_password_strength


class LocalAccountManager:
    def __init__(self, inspector, runner: PowerShellRunner | None = None) -> None:
        self.inspector = inspector
        self.runner = runner or inspector.runner

    def list_principals(self) -> dict[str, Any]:
        return self.inspector.list_principals()

    def resolve(self, principals: list[str]) -> dict[str, Any]:
        return self.inspector.resolve_principals(principals)

    def create_network_account(
        self,
        username: str,
        password: str,
        description: str = "Для сетевого доступа (Мастер сети)",
    ) -> dict[str, Any]:
        """Создаёт обычную локальную учётную запись без прав администратора.

        Пароль передаётся сценарию только через stdin и нигде не сохраняется.
        Учётная запись не добавляется в группу администраторов. Для неё
        отключено истечение срока действия пароля, чтобы сетевой доступ не
        прекратился неожиданно; пароль можно сменить в управлении Windows.
        """
        username = validate_local_username(username)
        validate_password_strength(username, password)
        principals = self.list_principals()
        for collection in ("users", "groups"):
            for item in principals.get(collection) or []:
                if str(item.get("name") or "").casefold() == username.casefold():
                    raise ValidationError("Учётная запись или группа с таким именем уже существует.")
        require_admin("Создание локальной учётной записи")
        description = (description or "").strip()[:48] or "Для сетевого доступа (Мастер сети)"
        payload = {
            "username": username,
            "password": password,
            "description": description,
        }
        data = self.runner.run_script("service_account_create.ps1", payload, timeout=45) or {}
        return {
            "name": str(data.get("name") or username),
            "sid": str(data.get("sid") or ""),
            "enabled": bool(data.get("enabled", True)),
        }
