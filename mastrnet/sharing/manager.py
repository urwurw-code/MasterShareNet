"""Публикация папок с согласованной настройкой SMB и NTFS."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from mastrnet.config.defaults import SHARE_ACCESS_LABELS
from mastrnet.core.errors import (
    SystemOperationError,
    ValidationError,
)
from mastrnet.core.models import ShareRecord
from mastrnet.core.powershell import PowerShellRunner
from mastrnet.core.state import StateStore
from mastrnet.security.elevation import require_admin
from mastrnet.security.validation import (
    ensure_safe_principals_for_access,
    validate_publish_folder,
    validate_share_access,
    validate_share_name,
)
from mastrnet.sharing.ntfs import NTFSManager


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass
class ShareDraft:
    """Данные мастера публикации/изменения общей папки."""

    name: str
    path: str
    description: str
    access: str = "read"
    principals: list[str] = field(default_factory=list)
    editing_name: str = ""

    @property
    def is_edit(self) -> bool:
        return bool(self.editing_name)


class ShareManager:
    def __init__(
        self,
        state: StateStore,
        inspector,
        runner: PowerShellRunner | None = None,
        ntfs: NTFSManager | None = None,
    ) -> None:
        self.state = state
        self.inspector = inspector
        self.runner = runner or inspector.runner
        self.ntfs = ntfs or NTFSManager(self.runner)

    # -------------------------------------------------------------- validation
    def validate_draft(self, draft: ShareDraft) -> ShareDraft:
        """Проверяет черновик и возвращает копию с каноническими именами входа."""
        access = validate_share_access(draft.access)
        editing = draft.editing_name.strip()
        if editing:
            record = self.state.get_share(editing)
            if record is None:
                raise ValidationError(
                    "Опубликованная папка не найдена в состоянии программы. Обновите список."
                )
            name = record.name
            path = record.path
            if not os.path.isdir(path):
                raise ValidationError(
                    "Папка ресурса больше не существует. Верните её на место или удалите ресурс."
                )
            if draft.name and validate_share_name(draft.name).casefold() != name.casefold():
                raise ValidationError("Имя сетевого ресурса нельзя изменить. Создайте новый ресурс.")
            if draft.path and os.path.normcase(os.path.abspath(draft.path)) != os.path.normcase(os.path.abspath(path)):
                raise ValidationError("Папку существующего ресурса нельзя изменить. Создайте новый ресурс.")
        else:
            name = validate_share_name(draft.name)
            path = validate_publish_folder(draft.path)
        description = (draft.description or "").strip()
        if len(description) > 256:
            raise ValidationError("Описание не должно превышать 256 символов.")

        raw_principals: list[str] = []
        seen: set[str] = set()
        for item in draft.principals:
            text = str(item or "").strip()
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                raw_principals.append(text)
        if not raw_principals:
            raise ValidationError("Выберите хотя бы одного пользователя или группу для доступа.")

        resolution = self.inspector.resolve_principals(raw_principals)
        errors = resolution.get("errors") or []
        resolved = resolution.get("resolved") or []
        if errors or len(resolved) != len(raw_principals):
            names = ", ".join(str(e.get("principal") or "") for e in errors) or "неизвестное имя"
            raise ValidationError(
                f"Не удалось найти учётную запись или группу: {names}. "
                "Используйте локального пользователя, группу или имя в формате КОМПЬЮТЕР\\Пользователь."
            )
        ensure_safe_principals_for_access(resolved, access)
        canonical: list[str] = []
        canonical_seen: set[str] = set()
        for item in resolved:
            canonical_name = str(item.get("name") or "").strip()
            if canonical_name.casefold() not in canonical_seen:
                canonical_seen.add(canonical_name.casefold())
                canonical.append(canonical_name)
        return ShareDraft(
            name=name,
            path=path,
            description=description,
            access=access,
            principals=canonical,
            editing_name=editing,
        )

    def check_new_share_conflicts(self, name: str, path: str) -> None:
        for record in self.state.managed_share_list():
            if record.name.casefold() == name.casefold():
                raise ValidationError(
                    f"Ресурс с именем «{name}» уже опубликован. Измените существующий ресурс."
                )
            if os.path.normcase(os.path.abspath(record.path)) == os.path.normcase(os.path.abspath(path)):
                raise ValidationError(
                    f"Эта папка уже опубликована под именем «{record.name}». "
                    "Измените разрешения существующего ресурса."
                )
        shares = self.inspector.list_shares()
        for share in shares:
            share_name = str(share.get("name") or "")
            if share_name.casefold() == name.casefold():
                raise ValidationError(
                    f"В Windows уже есть общий ресурс с именем «{name}» (создан не программой). "
                    "Выберите другое имя."
                )
            share_path = str(share.get("path") or "")
            if share_path and os.path.normcase(os.path.abspath(share_path)) == os.path.normcase(
                os.path.abspath(path)
            ):
                raise ValidationError(
                    f"Эта папка уже опубликована в Windows как «{share_name}». "
                    "Изменить чужие ресурсы через мастер нельзя."
                )

    # ------------------------------------------------------------------- apply
    def _share_apply(
        self,
        name: str,
        path: str,
        description: str,
        access: str,
        principals: list[str],
        mode: str,
    ) -> dict[str, Any]:
        payload = {
            "name": name,
            "path": path,
            "description": description,
            "access": access,
            "principals": list(principals),
            "mode": mode,
        }
        return self.runner.run_script("share_apply.ps1", payload, timeout=45) or {}

    def _share_remove(self, name: str) -> dict[str, Any]:
        return self.runner.run_script("share_remove.ps1", {"name": name}, timeout=45) or {}

    def apply(self, draft: ShareDraft) -> ShareRecord:
        """Создаёт или изменяет ресурс. Требует прав администратора.

        Резервная копия и журналирование выполняются слоем Operations.
        """
        require_admin("Публикация общей папки")
        validated = self.validate_draft(draft)
        old: ShareRecord | None = None
        if validated.is_edit:
            old = self.state.get_share(validated.editing_name)
            if old is None:
                raise ValidationError("Ресурс не найден. Обновите список папок.")
            # Для изменения путь и имя берём из сохранённой записи.
            name, path = old.name, old.path
            if not os.path.isdir(path):
                raise ValidationError("Папка ресурса больше не существует. Восстановите её или удалите ресурс.")
            if old.access == validated.access and old.principals == validated.principals and old.description == validated.description:
                return old
            mode = "edit"
            old_principals, old_access, old_managed = old.principals, old.access, old.ntfs_managed
        else:
            validate_publish_folder(validated.path)
            self.check_new_share_conflicts(validated.name, validated.path)
            name, path = validated.name, validated.path
            mode = "new"
            old_principals, old_access, old_managed = [], "read", []

        # 1. Сначала NTFS: если не удастся раздать права, SMB-ресурс ещё не создан.
        ntfs_result = self.ntfs.sync(
            path, validated.access, validated.principals, old_managed
        )
        current_managed = ntfs_result.get("managed") or []
        try:
            # 2. Затем SMB-ресурс с тем же уровнем доступа для тех же пользователей.
            self._share_apply(
                name=name,
                path=path,
                description=validated.description,
                access=validated.access,
                principals=validated.principals,
                mode=mode,
            )
        except Exception as exc:
            # Откатываем только что изменённые учтённые ACE.
            try:
                self.ntfs.sync(path, old_access, old_principals, current_managed)
            except Exception as rollback_exc:
                raise SystemOperationError(
                    "Не удалось применить разрешения SMB. Изменения NTFS также не удалось "
                    f"отменить ({rollback_exc}). Восстановите настройки из резервной копии.",
                    details=str(exc),
                ) from exc
            raise

        now = now_iso()
        record = ShareRecord(
            name=name,
            path=path,
            description=validated.description,
            access=validated.access,
            principals=list(validated.principals),
            ntfs_managed=current_managed,
            created_at=old.created_at if old else now,
            updated_at=now,
        )
        self.state.save_share(record)
        return record

    def remove(self, name: str) -> dict[str, Any]:
        """Закрывает SMB-доступ и убирает только добавленные программой ACE.

        Сама папка и её содержимое не удаляются.
        """
        require_admin("Удаление общего доступа")
        record = self.state.get_share(name)
        if record is None:
            raise ValidationError("Опубликованная папка не найдена. Обновите список.")
        path_exists = os.path.isdir(record.path)
        current_managed = record.ntfs_managed
        if path_exists:
            ntfs_result = self.ntfs.sync(record.path, record.access, [], record.ntfs_managed)
            current_managed = ntfs_result.get("managed") or []
        try:
            result = self._share_remove(record.name)
        except Exception as exc:
            if path_exists:
                try:
                    self.ntfs.sync(record.path, record.access, record.principals, current_managed)
                except Exception as rollback_exc:
                    raise SystemOperationError(
                        "Не удалось удалить общий ресурс SMB, а права NTFS не удалось вернуть "
                        f"({rollback_exc}). Восстановите настройки из резервной копии.",
                        details=str(exc),
                    ) from exc
            raise
        self.state.remove_share(record.name)
        return {
            "name": record.name,
            "path": record.path,
            "smb_removed": bool(result.get("removed", True)),
            "folder_kept": path_exists,
        }

    # -------------------------------------------------------------------- test
    def test_share(self, name: str) -> dict[str, Any]:
        data = self.runner.run_script("test_share.ps1", {"name": name}, timeout=30) or {}
        return {
            "exists": bool(data.get("exists")),
            "path_exists": bool(data.get("path_exists")),
            "accessible": bool(data.get("accessible")),
            "unc": str(data.get("unc") or ""),
            "path": str(data.get("path") or ""),
            "error": str(data.get("error") or ""),
        }

    @staticmethod
    def unc_for(record: ShareRecord, hostname: str = "") -> str:
        host = hostname or os.environ.get("COMPUTERNAME", "")
        return f"\\\\{host}\\{record.name}"

    @staticmethod
    def access_label(access: str) -> str:
        return SHARE_ACCESS_LABELS.get(access, access)
