"""Снимки конфигурации, экспорт/импорт JSON и безопасное восстановление.

Резервная копия сохраняет:
* сетевые параметры и сетевой профиль каждого адаптера;
* состояние служб и их тип запуска;
* параметры SMB и брандмауэра;
* все общие папки (инвентаризация, включая SDDL) и опубликованные программой
  ресурсы с выбранными пользователями.

При восстановлении автоматически возвращаются только те настройки, которые
может изменять программа: категория сети, службы, правила брандмауэра,
опубликованные ею папки и добавленные ею ACE. IP-адреса, DNS и статические
маршруты сохраняются в копии для справки, но не переписываются, чтобы
восстановление не разорвало сетевое соединение. Пароли не сохраняются.
"""

from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from typing import Any

from msn import APP_VERSION
from msn.config.defaults import (
    BACKUP_SCHEMA,
    LEGACY_BACKUP_SCHEMA,
    KEEP_BACKUPS,
    OWN_FIREWALL_RULES,
    SERVICES,
    SHARE_ACCESS_LABELS,
)
from msn.config.paths import AppPaths
from msn.core.errors import BackupError, PowerShellError, ValidationError
from msn.core.models import ShareRecord
from msn.core.powershell import PowerShellRunner
from msn.core.state import StateStore, now_iso
from msn.security.elevation import require_admin
from msn.security.validation import (
    validate_local_username,
    validate_share_access,
    validate_share_name,
)
from msn.sharing.manager import ShareDraft, ShareManager

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
_VALID_START_TYPES = {"Automatic", "Manual", "Disabled"}
_VALID_STATUSES = {"Running", "Stopped"}


class BackupManager:
    def __init__(
        self,
        paths: AppPaths,
        inspector,
        state: StateStore,
        runner: PowerShellRunner | None = None,
    ) -> None:
        self.paths = paths
        self.inspector = inspector
        self.state = state
        self.runner = runner or getattr(inspector, "runner", None)
        self.paths.backups_dir.mkdir(parents=True, exist_ok=True)

    # --------------------------------------------------------------- creation
    def _new_id(self) -> str:
        base = datetime.now().strftime("%Y%m%d-%H%M%S")
        for _ in range(20):
            candidate = f"{base}-{secrets.token_hex(2)}"
            if not (self.paths.backups_dir / f"backup_{candidate}.json").exists():
                return candidate
        return f"{base}-{secrets.token_hex(4)}"

    def _capture(self) -> dict[str, Any]:
        inspection = self.inspector.inspect()
        shares = self.inspector.list_shares()
        firewall = inspection.firewall or {}
        adapters = []
        for adapter in inspection.adapters:
            adapters.append(
                {
                    "name": adapter.name,
                    "description": adapter.description,
                    "interface_index": adapter.interface_index,
                    "mac": adapter.mac,
                    "status": adapter.status,
                    "link_speed": adapter.link_speed,
                    "ipv4_addresses": list(adapter.ipv4_addresses),
                    "ipv4": adapter.ipv4,
                    "prefix_length": adapter.prefix_length,
                    "subnet_mask": adapter.subnet_mask,
                    "gateways": list(adapter.gateways),
                    "dns_servers": list(adapter.dns_servers),
                    "dhcp": adapter.dhcp,
                    "profile_name": adapter.profile_name,
                    "network_category": adapter.network_category,
                    "ipv4_connectivity": adapter.ipv4_connectivity,
                    "is_primary": adapter.is_primary,
                }
            )
        return {
            "schema": BACKUP_SCHEMA,
            "id": self._new_id(),
            "created_at": now_iso(),
            "app_version": APP_VERSION,
            "description": "",
            "computer": inspection.hostname,
            "adapters": adapters,
            "services": {
                name: {
                    "status": str(info.get("status") or ""),
                    "start_type": str(info.get("start_type") or ""),
                    "display_name": str(info.get("display_name") or ""),
                }
                for name, info in (inspection.services or {}).items()
                if name in SERVICES and isinstance(info, dict)
            },
            "smb": {
                key: inspection.smb.get(key)
                for key in (
                    "available", "enable_smb1", "enable_smb2", "require_signing",
                    "enable_signing", "encrypt_data", "reject_unencrypted",
                )
                if key in (inspection.smb or {})
            },
            "firewall": {
                "group_rules": [
                    {"name": str(rule.get("name") or ""), "enabled": bool(rule.get("enabled"))}
                    for rule in (firewall.get("group_rules") or [])
                    if isinstance(rule, dict)
                ],
                "own_rules": [
                    {"name": str(rule.get("name") or ""), "enabled": bool(rule.get("enabled"))}
                    for rule in (firewall.get("own_rules") or [])
                    if isinstance(rule, dict)
                ],
            },
            "shares": [
                {
                    "name": str(share.get("name") or ""),
                    "path": str(share.get("path") or ""),
                    "description": str(share.get("description") or ""),
                    "access": share.get("access") or [],
                    "path_exists": bool(share.get("path_exists")),
                    "acl_sddl": str(share.get("acl_sddl") or ""),
                }
                for share in shares
                if isinstance(share, dict)
            ],
            "managed_shares": [record.to_dict() for record in self.state.managed_share_list()],
            "created_accounts": self.state.created_accounts(),
            "passwords_included": False,
        }

    def create(self, description: str = "Ручная резервная копия") -> dict[str, Any]:
        """Создаёт и сохраняет резервную копию. Секреты не сохраняются."""
        try:
            snapshot = self._capture()
        except Exception as exc:
            if isinstance(exc, BackupError):
                raise
            raise BackupError(f"Не удалось собрать параметры системы для резервной копии: {exc}") from exc
        snapshot["description"] = (description or "Резервная копия")[:200]
        self._write_backup(snapshot)
        self._prune()
        return snapshot

    def _path_for(self, backup_id: str) -> Path:
        if not _ID_RE.match(backup_id):
            raise BackupError("Некорректный идентификатор резервной копии.")
        path = (self.paths.backups_dir / f"backup_{backup_id}.json").resolve()
        try:
            path.relative_to(self.paths.backups_dir.resolve())
        except ValueError as exc:
            raise BackupError("Некорректный путь резервной копии.") from exc
        return path

    def _write_backup(self, snapshot: dict[str, Any]) -> Path:
        self.paths.backups_dir.mkdir(parents=True, exist_ok=True)
        path = self._path_for(str(snapshot["id"]))
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
        return path

    def _prune(self) -> None:
        backups = self.list_backups()
        for entry in backups[KEEP_BACKUPS:]:
            try:
                self._path_for(entry["id"]).unlink(missing_ok=True)
            except (OSError, BackupError):
                pass

    # ----------------------------------------------------------------- listing
    def list_backups(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        if not self.paths.backups_dir.exists():
            return result
        for path in self.paths.backups_dir.glob("backup_*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(data, dict) or data.get("schema") not in (
                    BACKUP_SCHEMA,
                    LEGACY_BACKUP_SCHEMA,
                ):
                    continue
                backup_id = path.stem[len("backup_"):]
                result.append(
                    {
                        "id": backup_id,
                        "created_at": str(data.get("created_at") or ""),
                        "description": str(data.get("description") or "Резервная копия"),
                        "computer": str(data.get("computer") or ""),
                        "app_version": str(data.get("app_version") or ""),
                        "managed_count": len(data.get("managed_shares") or []),
                        "share_count": len(data.get("shares") or []),
                        "_mtime": path.stat().st_mtime,
                    }
                )
            except (OSError, ValueError, TypeError):
                continue
        result.sort(key=lambda item: (item.get("created_at", ""), item.get("_mtime", 0)), reverse=True)
        for item in result:
            item.pop("_mtime", None)
        return result

    def load(self, backup_id: str) -> dict[str, Any]:
        path = self._path_for(backup_id)
        if not path.is_file():
            raise BackupError("Резервная копия не найдена.")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BackupError(f"Не удалось прочитать резервную копию: {exc}") from exc
        return self.validate_backup(data)

    # -------------------------------------------------------------- validation
    @staticmethod
    def validate_backup(raw: dict[str, Any]) -> dict[str, Any]:
        """Проверяет структуру JSON и отбрасывает неизвестные/секретные поля."""
        if not isinstance(raw, dict):
            raise BackupError("Файл конфигурации должен содержать JSON-объект.")
        if raw.get("schema") not in (BACKUP_SCHEMA, LEGACY_BACKUP_SCHEMA):
            raise BackupError(
                "Файл не является резервной копией «Мастера сети» поддерживаемой версии."
            )
        for required in ("created_at", "adapters", "services", "firewall", "managed_shares"):
            if required not in raw:
                raise BackupError(f"В файле конфигурации отсутствует раздел «{required}».")
        if not isinstance(raw.get("adapters"), list):
            raise BackupError("Раздел адаптеров имеет неверный формат.")
        if not isinstance(raw.get("services"), dict):
            raise BackupError("Раздел служб имеет неверный формат.")
        if not isinstance(raw.get("firewall"), dict):
            raise BackupError("Раздел брандмауэра имеет неверный формат.")
        if not isinstance(raw.get("managed_shares"), list):
            raise BackupError("Раздел опубликованных папок имеет неверный формат.")

        adapters: list[dict[str, Any]] = []
        for item in raw.get("adapters") or []:
            if not isinstance(item, dict):
                continue
            try:
                index = int(item.get("interface_index"))
            except (TypeError, ValueError):
                continue
            category = str(item.get("network_category") or "Unknown")
            if category not in ("Private", "Public", "DomainAuthenticated", "Unknown"):
                category = "Unknown"
            adapters.append(
                {
                    "name": str(item.get("name") or "")[:120],
                    "interface_index": index,
                    "ipv4": str(item.get("ipv4") or "")[:64],
                    "prefix_length": item.get("prefix_length"),
                    "subnet_mask": str(item.get("subnet_mask") or "")[:64],
                    "gateways": [str(x)[:64] for x in item.get("gateways") or []][:16],
                    "dns_servers": [str(x)[:64] for x in item.get("dns_servers") or []][:16],
                    "dhcp": str(item.get("dhcp") or "Unknown")[:32],
                    "profile_name": str(item.get("profile_name") or "")[:120],
                    "network_category": category,
                    "is_primary": bool(item.get("is_primary")),
                }
            )

        services: dict[str, dict[str, str]] = {}
        for name, info in (raw.get("services") or {}).items():
            if name not in SERVICES or not isinstance(info, dict):
                continue
            start_type = str(info.get("start_type") or "Manual")
            if start_type not in _VALID_START_TYPES:
                start_type = "Manual"
            status = str(info.get("status") or "Stopped")
            if status not in _VALID_STATUSES:
                status = "Stopped"
            services[name] = {"status": status, "start_type": start_type}

        firewall_raw = raw.get("firewall") or {}
        group_rules: list[dict[str, Any]] = []
        for item in firewall_raw.get("group_rules") or []:
            if isinstance(item, dict) and item.get("name"):
                group_rules.append({"name": str(item["name"])[:200], "enabled": bool(item.get("enabled"))})
        own_rules: list[dict[str, Any]] = []
        for item in firewall_raw.get("own_rules") or []:
            if isinstance(item, dict) and item.get("name"):
                name = str(item["name"])[:200]
                if name.startswith("MSN-"):
                    own_rules.append({"name": name, "enabled": bool(item.get("enabled"))})

        managed: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        seen_paths: set[str] = set()
        for item in raw.get("managed_shares") or []:
            if not isinstance(item, dict):
                raise BackupError("Описание опубликованной папки имеет неверный формат.")
            try:
                name = validate_share_name(str(item.get("name") or ""))
                access = validate_share_access(str(item.get("access") or ""))
            except ValidationError as exc:
                raise BackupError(f"Повреждена запись опубликованной папки: {exc.message}") from exc
            path = str(item.get("path") or "")
            if not path or not os.path.isabs(path):
                raise BackupError(f"Папка ресурса «{name}» должна иметь абсолютный локальный путь.")
            principals = [str(p)[:256] for p in item.get("principals") or [] if str(p).strip()]
            if not principals:
                raise BackupError(f"Для ресурса «{name}» не указан ни один пользователь.")
            if name.casefold() in seen_names or os.path.normcase(path) in seen_paths:
                raise BackupError("В файле есть повторяющиеся опубликованные папки или пути.")
            seen_names.add(name.casefold())
            seen_paths.add(os.path.normcase(path))
            managed.append(
                {
                    "name": name,
                    "path": path,
                    "description": str(item.get("description") or "")[:256],
                    "access": access,
                    "principals": principals,
                    # ntfs_managed из внешнего файла не используется для удаления ACE:
                    # при восстановлении удаляются только ACE из локального состояния.
                    "ntfs_managed": [],
                    "created_at": str(item.get("created_at") or "")[:64],
                    "updated_at": str(item.get("updated_at") or "")[:64],
                }
            )

        shares: list[dict[str, Any]] = []
        for item in raw.get("shares") or []:
            if not isinstance(item, dict):
                continue
            shares.append(
                {
                    "name": str(item.get("name") or "")[:256],
                    "path": str(item.get("path") or "")[:1024],
                    "description": str(item.get("description") or "")[:256],
                    "access": item.get("access") if isinstance(item.get("access"), list) else [],
                    "path_exists": bool(item.get("path_exists")),
                    "acl_sddl": str(item.get("acl_sddl") or "")[:8192],
                }
            )

        created_accounts: list[dict[str, str]] = []
        for item in raw.get("created_accounts") or []:
            if isinstance(item, str):
                name = item.strip()
                sid = ""
                created_at = ""
            elif isinstance(item, dict):
                name = str(item.get("name") or "").strip()
                sid = str(item.get("sid") or "")[:128]
                created_at = str(item.get("created_at") or "")[:64]
            else:
                continue
            if name:
                try:
                    name = validate_local_username(name)
                except ValidationError:
                    continue
                created_accounts.append({"name": name, "sid": sid, "created_at": created_at})

        smb_raw = raw.get("smb") if isinstance(raw.get("smb"), dict) else {}
        return {
            "schema": BACKUP_SCHEMA,
            "id": str(raw.get("id") or ""),
            "created_at": str(raw.get("created_at") or ""),
            "app_version": str(raw.get("app_version") or "")[:32],
            "description": str(raw.get("description") or "")[:200],
            "computer": str(raw.get("computer") or "")[:256],
            "adapters": adapters,
            "services": services,
            "smb": smb_raw,
            "firewall": {"group_rules": group_rules, "own_rules": own_rules},
            "shares": shares,
            "managed_shares": managed,
            "created_accounts": created_accounts,
            "passwords_included": False,
        }

    # ------------------------------------------------------------- export/import
    def export_backup(self, backup_id: str, destination: str | Path) -> Path:
        data = self.load(backup_id)
        return self._export_dict(data, Path(destination))

    def export_current(self, destination: str | Path) -> Path:
        """Экспортирует текущую конфигурацию без создания новой записи в списке копий."""
        snapshot = self._capture()
        snapshot["description"] = "Экспорт конфигурации"
        snapshot["id"] = ""
        return self._export_dict(snapshot, Path(destination))

    @staticmethod
    def _export_dict(data: dict[str, Any], destination: Path) -> Path:
        if destination.suffix.lower() != ".json":
            destination = destination.with_suffix(".json")
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return destination

    def import_backup(self, source: str | Path) -> dict[str, Any]:
        """Проверяет внешний JSON и сохраняет его как новую резервную копию.

        Восстановление не запускается автоматически: пользователь сначала
        видит импортированную копию в списке и подтверждает восстановление.
        """
        source = Path(source)
        try:
            raw = json.loads(source.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise BackupError(f"Не удалось прочитать JSON-файл: {exc}") from exc
        validated = self.validate_backup(raw)
        validated["id"] = self._new_id()
        validated["created_at"] = now_iso()
        old_description = validated.get("description") or "Конфигурация"
        validated["description"] = (f"Импорт: {old_description}")[:200]
        self._write_backup(validated)
        return validated

    # ---------------------------------------------------------------- restore
    def restore(self, backup_id: str, share_manager: ShareManager) -> dict[str, Any]:
        """Восстанавливает настройки из копии. Требует прав администратора.

        Предварительная резервная копия и журналирование выполняются Operations.
        """
        require_admin("Восстановление настроек")
        backup = self.load(backup_id)
        changes: list[str] = []
        warnings: list[str] = []
        current = self.inspector.inspect()

        # 1. Сетевой профиль (категория Private/Public). IP/DNS не переписываем.
        for saved in backup.get("adapters") or []:
            target = saved.get("network_category")
            if target not in ("Private", "Public"):
                continue
            index = int(saved["interface_index"])
            adapter = current.adapter_by_index(index)
            if adapter is None:
                warnings.append(
                    f"Адаптер «{saved.get('name') or index}» не найден; профиль сети не восстановлен."
                )
                continue
            if adapter.network_category == "DomainAuthenticated":
                warnings.append(
                    f"Сеть «{adapter.name}» является доменной; её профиль не изменяется."
                )
                continue
            if adapter.network_category == target:
                continue
            try:
                result = self.runner.run_script(
                    "set_profile.ps1", {"interface_index": index, "category": target}, timeout=30
                ) or {}
                if result.get("changed"):
                    changes.append(
                        f"Профиль сети «{adapter.name}»: {adapter.network_label} → "
                        f"{'Частная сеть' if target == 'Private' else 'Общедоступная сеть'}."
                    )
            except PowerShellError as exc:
                warnings.append(f"Не удалось восстановить профиль «{adapter.name}»: {exc.message}")

        # 2. Службы.
        services_payload = [
            {"name": name, **info} for name, info in (backup.get("services") or {}).items()
        ]
        if services_payload:
            try:
                result = self.runner.run_script(
                    "restore_services.ps1", {"services": services_payload}, timeout=60
                ) or {}
                for item in result.get("changed") or []:
                    changes.append(_describe_service_change(str(item)))
                warnings.extend(str(w) for w in result.get("warnings") or [])
            except PowerShellError as exc:
                warnings.append(f"Не удалось восстановить службы: {exc.message}")

        # 3. Брандмауэр: только известные встроенные правила и собственные правила.
        known_group_names = {
            str(rule.get("name"))
            for rule in ((current.firewall or {}).get("group_rules") or [])
            if isinstance(rule, dict)
        }
        saved_group_rules = [
            rule
            for rule in (backup.get("firewall") or {}).get("group_rules") or []
            if rule.get("name") in known_group_names
        ]
        saved_own_rules = [
            rule
            for rule in (backup.get("firewall") or {}).get("own_rules") or []
            if rule.get("name") in OWN_FIREWALL_RULES
        ]
        known_own_names = set(OWN_FIREWALL_RULES)
        if saved_group_rules or saved_own_rules:
            try:
                result = self.runner.run_script(
                    "firewall_restore.ps1",
                    {
                        "group_rules": saved_group_rules,
                        "own_rules": saved_own_rules,
                        "definitions": {
                            key: value for key, value in OWN_FIREWALL_RULES.items() if key in known_own_names
                        },
                    },
                    timeout=60,
                ) or {}
                firewall_changes = [str(x) for x in result.get("changed") or []]
                if firewall_changes:
                    changes.append(
                        f"Правила брандмауэра приведены к состоянию из копии "
                        f"({len(firewall_changes)} изменений; только частный профиль)."
                    )
                warnings.extend(str(w) for w in result.get("warnings") or [])
            except PowerShellError as exc:
                warnings.append(f"Не удалось восстановить правила брандмауэра: {exc.message}")

        # 4. Опубликованные программой папки.
        share_changes, share_warnings = self._restore_managed_shares(backup, share_manager)
        changes.extend(share_changes)
        warnings.extend(share_warnings)

        # 5. Учётные записи, созданные программой. Пароли не хранятся, поэтому
        # отсутствующие учётные записи автоматически воссоздать нельзя.
        account_changes, account_warnings = self._restore_created_accounts(backup)
        changes.extend(account_changes)
        warnings.extend(account_warnings)
        return {"changes": changes, "warnings": warnings, "backup": backup}

    def _restore_created_accounts(self, backup: dict[str, Any]) -> tuple[list[str], list[str]]:
        changes: list[str] = []
        warnings: list[str] = []
        wanted = {
            str(item.get("name") or "").casefold(): str(item.get("name") or "")
            for item in backup.get("created_accounts") or []
            if isinstance(item, dict) and item.get("name")
        }
        current = {item["name"].casefold(): item["name"] for item in self.state.created_accounts()}
        for key, name in current.items():
            if key in wanted:
                continue
            try:
                result = self.runner.run_script("remove_local_account.ps1", {"name": name}, timeout=30) or {}
                self.state.remove_created_account(name)
                if result.get("removed"):
                    changes.append(f"Учётная запись «{name}», созданная после этой копии, удалена.")
                else:
                    changes.append(f"Учётная запись «{name}» уже отсутствовала.")
            except Exception as exc:
                message = getattr(exc, "message", str(exc))
                warnings.append(f"Не удалось удалить созданную программой учётную запись «{name}»: {message}")
        for key, name in wanted.items():
            if key not in current:
                warnings.append(
                    f"Учётная запись «{name}» из копии отсутствует. Пароль в копии не хранится — "
                    "создайте учётную запись заново и снова опубликуйте папки с её участием."
                )
        return changes, warnings

    def _restore_managed_shares(
        self, backup: dict[str, Any], share_manager: ShareManager
    ) -> tuple[list[str], list[str]]:
        changes: list[str] = []
        warnings: list[str] = []
        wanted = {item["name"].casefold(): item for item in backup.get("managed_shares") or []}
        current_state = self.state.managed_shares()
        try:
            existing_shares = {str(s.get("name") or "").casefold() for s in self.inspector.list_shares()}
        except Exception:
            existing_shares = set()

        # Сначала закрываем ресурсы, которых нет в восстанавливаемой конфигурации.
        for name_cf, record in current_state.items():
            if name_cf in wanted:
                continue
            try:
                share_manager.remove(record.name)
                changes.append(f"Общий доступ к «{record.name}» закрыт (папка сохранена).")
            except Exception as exc:
                message = getattr(exc, "message", str(exc))
                warnings.append(f"Не удалось закрыть ресурс «{record.name}»: {message}")

        for item in backup.get("managed_shares") or []:
            name = item["name"]
            path = item["path"]
            current = self.state.get_share(name)
            same_path = bool(current and os.path.normcase(os.path.abspath(current.path)) == os.path.normcase(os.path.abspath(path)))
            try:
                if current is not None and same_path and name.casefold() in existing_shares:
                    draft = ShareDraft(
                        name=name,
                        path=path,
                        description=item.get("description") or "",
                        access=item["access"],
                        principals=list(item.get("principals") or []),
                        editing_name=name,
                    )
                    share_manager.apply(draft)
                    changes.append(f"Разрешения ресурса «{name}» восстановлены из копии.")
                    continue
                # Ресурса нет, он повреждён или путь отличается — закрываем старую
                # запись и публикуем заново с проверкой безопасности пути.
                if current is not None:
                    try:
                        share_manager.remove(current.name)
                    except Exception as exc:
                        message = getattr(exc, "message", str(exc))
                        warnings.append(f"Не удалось убрать прежний ресурс «{name}»: {message}")
                draft = ShareDraft(
                    name=name,
                    path=path,
                    description=item.get("description") or "",
                    access=item["access"],
                    principals=list(item.get("principals") or []),
                )
                share_manager.apply(draft)
                changes.append(f"Опубликована папка «{name}» с разрешениями из копии.")
            except Exception as exc:
                message = getattr(exc, "message", str(exc))
                warnings.append(f"Не удалось восстановить ресурс «{name}»: {message}")
        return changes, warnings


def _describe_service_change(item: str) -> str:
    try:
        kind, rest = item.split(":", 1)
    except ValueError:
        return item
    if kind == "service_started":
        return f"Служба {rest} запущена."
    if kind == "service_stopped":
        return f"Служба {rest} остановлена."
    if kind == "service_starttype":
        name, _, start_type = rest.partition("=")
        return f"Тип запуска службы {name} изменён на {start_type}."
    if kind == "rule_enabled":
        return f"Включено встроенное правило брандмауэра {rest}."
    if kind == "rule_disabled":
        return f"Отключено встроенное правило брандмауэра {rest}."
    return item
