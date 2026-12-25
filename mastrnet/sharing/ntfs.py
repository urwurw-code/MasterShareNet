"""Синхронизация NTFS-разрешений, добавленных программой для сетевого доступа."""

from __future__ import annotations

from typing import Any

from mastrnet.config.defaults import NTFS_RIGHTS
from mastrnet.core.errors import ValidationError
from mastrnet.core.powershell import PowerShellRunner


class NTFSManager:
    def __init__(self, runner: PowerShellRunner | None = None) -> None:
        self.runner = runner or PowerShellRunner()

    def sync(
        self,
        path: str,
        access: str,
        principals: list[str],
        managed: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Приводит добавленные программой ACE в соответствие с желаемым доступом.

        Сначала удаляются только ранее учтённые ACE. Затем каждому выбранному
        пользователю добавляется явное разрешение с наследованием на подпапки и
        файлы, если у него уже нет достаточных прав. Чужие и унаследованные
        правила не изменяются.
        """
        if not path:
            raise ValidationError("Не указан путь к папке.")
        if access not in NTFS_RIGHTS and principals:
            raise ValidationError("Неизвестный уровень доступа.")
        payload = {
            "path": path,
            "access": access if access in NTFS_RIGHTS else "read",
            "principals": list(principals),
            "managed": list(managed),
        }
        data = self.runner.run_script("ntfs_sync.ps1", payload, timeout=45) or {}
        return {
            "managed": [
                {"principal": str(item.get("principal") or ""), "rights": int(item.get("rights") or 0)}
                for item in data.get("managed") or []
                if isinstance(item, dict)
            ],
            "resolved_principals": [str(x) for x in data.get("resolved_principals") or []],
        }
