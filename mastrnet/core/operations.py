"""Оркестрация изменяющих операций: предпросмотр, резервная копия, журнал.

Ни один системный сценарий не запускается из интерфейса напрямую. Все
изменения проходят через этот слой: проверка прав администратора, создание
резервной копии, выполнение, запись в журнал и историю, понятный результат.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from mastrnet.config.defaults import (
    OWN_FIREWALL_RULES,
    SHARE_ACCESS_LABELS,
)
from mastrnet.core.errors import BackupError, SystemOperationError, ValidationError
from mastrnet.core.models import OperationOutcome, PreviewPlan, ShareRecord
from mastrnet.core.powershell import PowerShellError
from mastrnet.security.elevation import require_admin
from mastrnet.security.validation import (
    validate_local_username,
    validate_password_strength,
)
from mastrnet.sharing.manager import ShareDraft


def formatted_date(value: str) -> str:
    """Дата из ISO-строки в коротком русском формате (для заголовков)."""
    try:
        return datetime.fromisoformat(str(value)).astimezone().strftime("%d.%m.%Y, %H:%M")
    except (ValueError, TypeError, OSError):
        return str(value or "без даты")


class Operations:
    def __init__(self, ctx) -> None:
        self.ctx = ctx

    @property
    def journal(self):
        return self.ctx.journal

    @property
    def state(self):
        return self.ctx.state

    @property
    def runner(self):
        return self.ctx.runner

    @property
    def backup(self):
        return self.ctx.backup

    @property
    def shares(self):
        return self.ctx.share_manager

    @property
    def inspector(self):
        return self.ctx.inspector

    # ================================================================ helpers
    def _log_backup(self, snapshot: dict[str, Any]) -> str:
        backup_id = str(snapshot.get("id") or "")
        description = str(snapshot.get("description") or "Резервная копия")
        self.journal.operation(
            "backup_create",
            f"Создана резервная копия: {description}",
            result="success",
            details={"backup_id": backup_id, "description": description},
        )
        self.state.append_history(
            "backup_create", f"Резервная копия: {description}", result="success", backup_id=backup_id
        )
        return backup_id

    def _record_success(
        self,
        action: str,
        summary: str,
        changes: list[str],
        backup_id: str = "",
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        self.journal.operation(
            action,
            summary,
            changes=changes,
            result="success",
            details={"backup_id": backup_id, **(details or {})},
        )
        self.state.append_history(
            action, summary, result="success", changes=changes, backup_id=backup_id
        )

    def _record_failure(
        self,
        action: str,
        summary: str,
        exc: Exception,
        backup_id: str = "",
        changes: list[str] | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        message = str(getattr(exc, "message", "") or exc or "Неизвестная ошибка")
        self.journal.operation(
            action,
            summary,
            changes=list(changes or []),
            result="failed",
            error=message,
            details={"backup_id": backup_id, **(details or {})},
        )
        self.state.append_history(
            action,
            summary,
            result="failed",
            changes=list(changes or []),
            backup_id=backup_id,
            error=message,
        )
        try:
            setattr(exc, "backup_id", backup_id)
        except Exception:
            pass

    def _perform(
        self,
        action: str,
        summary: str,
        backup_description: str,
        operation: Callable[[], tuple[str, list[str], list[str]]],
        *,
        details: dict[str, Any] | None = None,
    ) -> OperationOutcome:
        """Автоматическая копия → операция → журнал. При ошибке — запись и проброс."""
        backup_id = ""
        try:
            snapshot = self.backup.create(backup_description)
            backup_id = self._log_backup(snapshot)
            message, changes, warnings = operation()
        except Exception as exc:
            self._record_failure(action, summary, exc, backup_id, details=details)
            if backup_id and isinstance(exc, (PowerShellError, BackupError, SystemOperationError)):
                try:
                    setattr(
                        exc,
                        "message",
                        f"{getattr(exc, 'message', str(exc))}\n\nАвтоматическая резервная копия: {backup_id}. "
                        "Изменившиеся настройки можно вернуть в разделе «Резервные копии».",
                    )
                except Exception:
                    pass
            raise
        self._record_success(action, summary, changes, backup_id, details=details)
        return OperationOutcome(
            message=message, backup_id=backup_id, changes=changes, warnings=warnings
        )

    @staticmethod
    def _translate_warning(text: str) -> str:
        raw = str(text or "")
        if raw.startswith("SMBv1 is currently enabled"):
            return (
                "Сейчас SMBv1 включён. Программа не включает и не отключает его в этом "
                "действии; при необходимости отключите SMBv1 в разделе «Диагностика»."
            )
        if raw.startswith("Could not start "):
            return "Не удалось запустить службу: " + raw[len("Could not start "):]
        if raw.startswith("Service ") and raw.endswith(" is not installed."):
            return "Служба не установлена: " + raw[len("Service "):-len(" is not installed.")]
        if raw.startswith("Service not installed:"):
            return "Служба не установлена:" + raw[len("Service not installed:"):]
        if raw.startswith("Could not restore "):
            return "Не удалось восстановить службу: " + raw[len("Could not restore "):]
        return raw

    @staticmethod
    def _translate_change(code: str) -> str:
        if code == "smb2_enabled":
            return "Включён протокол SMB 2/3 (SMBv1 не включался)."
        if code == "smb1_disabled":
            return "Протокол SMBv1 отключён."
        if code == "firewall_own_rule_created":
            return (
                "Создано правило брандмауэра MastrNet-SMB-TCP445-In: TCP 445, только частная "
                "сеть и локальная подсеть."
            )
        if code == "firewall_own_rule_enabled":
            return "Включено правило брандмауэра MastrNet-SMB-TCP445-In (SMB, локальная подсеть)."
        if code.startswith("firewall_discovery_rules:"):
            return (
                "Включены правила сетевого обнаружения для частного профиля: "
                + code.split(":", 1)[1]
                + "."
            )
        if code.startswith("firewall_file_sharing_rules:"):
            return (
                "Включены встроенные правила общего доступа к файлам и принтерам для частного "
                "профиля: " + code.split(":", 1)[1] + "."
            )
        if code.startswith("firewall_profile_enabled:"):
            return "Включён брандмауэр Windows для профиля " + code.split(":", 1)[1] + "."
        if code.startswith("service_started:"):
            return "Запущена служба " + code.split(":", 1)[1] + "."
        if code.startswith("service_stopped:"):
            return "Остановлена служба " + code.split(":", 1)[1] + "."
        if code.startswith("service_starttype:"):
            name, _, value = code.split(":", 1)[1].partition("=")
            label = {"Automatic": "Автоматически", "Manual": "Вручную", "Disabled": "Отключена"}.get(
                value, value
            )
            return f"Служба {name}: тип запуска изменён на «{label}»."
        if code == "smb1_untouched":
            return "SMBv1 не изменялся."
        return code

    def _humanize_script_result(self, result: dict[str, Any]) -> tuple[list[str], list[str]]:
        changes = [self._translate_change(str(code)) for code in result.get("changed") or []]
        warnings = [self._translate_warning(str(item)) for item in result.get("warnings") or []]
        return changes, warnings

    # ====================================================== computer setup
    def _setup_adapter(self, adapter_index: int, inspection=None):
        inspection = inspection or self.inspector.inspect()
        adapter = inspection.adapter_by_index(int(adapter_index))
        if adapter is None:
            raise ValidationError("Выбранный сетевой адаптер не найден. Обновите состояние.")
        return inspection, adapter

    def preview_computer_setup(
        self,
        adapter_index: int,
        *,
        make_private: bool,
        enable_discovery: bool,
        enable_file_sharing: bool,
    ) -> PreviewPlan:
        if not any((make_private, enable_discovery, enable_file_sharing)):
            raise ValidationError("Выберите хотя бы один шаг настройки.")
        inspection, adapter = self._setup_adapter(adapter_index)
        changes: list[str] = []
        warnings: list[str] = []
        if make_private:
            if adapter.network_category == "DomainAuthenticated":
                raise ValidationError(
                    "Доменная сеть управляется администратором домена; переключение её профиля не выполняется."
                )
            if adapter.network_category == "Private":
                changes.append(
                    f"Профиль сети «{adapter.name}» уже частный — переключение не потребуется."
                )
            else:
                changes.append(
                    f"Профиль сети «{adapter.name}»: {adapter.network_label} → Частная сеть."
                )
        if enable_discovery:
            changes.append(
                "Сетевое обнаружение: включить правила брандмауэра частного профиля для "
                "обнаружения и запустить службы FDResPub, fdPHost, SSDPSRV, upnphost."
            )
        if enable_file_sharing:
            changes.append(
                "Общий доступ к файлам и принтерам: включить SMB 2/3, службы Server (LanmanServer) "
                "и Workstation (LanmanWorkstation) в автоматическом режиме, встроенные правила "
                "брандмауэра частного профиля."
            )
            changes.append(
                "Создать/включить правило MastrNet-SMB-TCP445-In: входящий TCP 445 только для "
                "частной сети и локальной подсети."
            )
            warnings.append(
                "Правила частной сети не защищают от доступа из Интернета, но действуют для "
                "всех устройств в вашей локальной сети. Используйте частный профиль только в "
                "доверенной сети."
            )
        if not make_private and adapter.network_category == "Public":
            warnings.append(
                "Сеть остаётся общедоступной: правила для частного профиля не начнут действовать, "
                "пока профиль не будет переключён (это можно сделать отдельным шагом)."
            )
        if (inspection.smb or {}).get("enable_smb1"):
            warnings.append(
                "Сейчас SMBv1 включён. Мастер не включает SMBv1 и не отключает его без вашего "
                "отдельного решения; проверьте это в разделе «Диагностика»."
            )
        return PreviewPlan(
            title="Настройка этого компьютера",
            what=(
                "Будут выполнены выбранные шаги для адаптера "
                f"«{adapter.name}» ({adapter.ipv4 or 'нет IPv4'})."
            ),
            why=(
                "Windows разрешает обнаружение и общий доступ к файлам только в частной сети "
                "с включёнными службами и правилами брандмауэра для нужных портов."
            ),
            changes=changes,
            expected=(
                "Компьютер сможет видеть другие компьютеры в локальной сети и принимать "
                "подключения к опубликованным папкам. Для завершения настройки может "
                "потребоваться опубликовать папки и настроить доступ на других компьютерах."
            ),
            confirm_label="Настроить компьютер",
            warnings=warnings,
        )

    def apply_computer_setup(
        self,
        adapter_index: int,
        *,
        make_private: bool,
        enable_discovery: bool,
        enable_file_sharing: bool,
    ) -> OperationOutcome:
        require_admin("Настройка компьютера")
        plan = self.preview_computer_setup(
            adapter_index,
            make_private=make_private,
            enable_discovery=enable_discovery,
            enable_file_sharing=enable_file_sharing,
        )
        inspection = self.inspector.inspect()
        adapter = inspection.adapter_by_index(int(adapter_index))
        if adapter is None:
            raise ValidationError("Сетевой адаптер не найден.")

        def work() -> tuple[str, list[str], list[str]]:
            changes: list[str] = []
            warnings: list[str] = []
            if make_private:
                result = self.runner.run_script(
                    "set_profile.ps1",
                    {"interface_index": int(adapter_index), "category": "Private"},
                    timeout=30,
                ) or {}
                if result.get("changed"):
                    changes.append(
                        f"Профиль сети «{adapter.name}» переключён: "
                        f"{result.get('previous')} → {result.get('current')}."
                    )
                else:
                    changes.append(f"Профиль сети «{adapter.name}» уже был частным.")
            if enable_discovery:
                result = self.runner.run_script("enable_discovery.ps1", timeout=60) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            if enable_file_sharing:
                result = self.runner.run_script("enable_file_sharing.ps1", timeout=75) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            if not changes:
                changes.append("Все выбранные параметры уже соответствуют требуемым.")
            warnings = list(dict.fromkeys(warnings + plan.warnings))
            return (
                f"Настройка компьютера завершена. Резервная копия позволяет вернуть прежние параметры.",
                changes,
                warnings,
            )

        return self._perform(
            "computer_setup",
            f"Настройка этого компьютера ({adapter.name})",
            f"Перед настройкой компьютера ({adapter.name})",
            work,
            details={"adapter": adapter.name, "steps": [n for n, v in (("profile", make_private), ("discovery", enable_discovery), ("sharing", enable_file_sharing)) if v]},
        )

    # ========================================================= diagnostic fixes
    FIX_TITLES: dict[str, str] = {
        "set_private": "Переключить сеть в частный профиль",
        "start_services": "Запустить службы общего доступа",
        "enable_smb2": "Включить протокол SMB 2/3",
        "disable_smb1": "Отключить устаревший SMBv1",
        "enable_file_sharing": "Настроить общий доступ к файлам и принтерам",
        "enable_discovery": "Включить сетевое обнаружение",
        "enable_firewall_profiles": "Включить брандмауэр Windows для всех профилей",
    }

    def preview_fix(self, fix_action: str, adapter_index: int | None = None) -> PreviewPlan:
        if fix_action not in self.FIX_TITLES:
            raise ValidationError("Для этой проблемы нет автоматического исправления.")
        inspection = self.inspector.inspect()
        adapter = (
            inspection.adapter_by_index(int(adapter_index))
            if adapter_index is not None
            else inspection.primary_adapter
        )
        title = self.FIX_TITLES[fix_action]
        warnings: list[str] = []
        if fix_action == "set_private":
            if adapter is None:
                raise ValidationError("Не найден сетевой адаптер для переключения профиля.")
            if adapter.network_category == "DomainAuthenticated":
                raise ValidationError("Профиль доменной сети не изменяется программой.")
            changes = [
                f"Адаптер «{adapter.name}» ({adapter.ipv4}): профиль сети будет переключён в «Частная сеть»."
            ]
            why = "В частной сети Windows разрешает сетевое обнаружение и общий доступ, не ослабляя защиту общедоступных сетей."
            expected = f"Сеть «{adapter.name}» станет частной. IP-адрес и подключение не изменятся."
            warnings.append(
                "Переключайте профиль только для доверенной домашней или офисной сети. Для общественного Wi-Fi оставьте «Общедоступная сеть»."
            )
        elif fix_action == "start_services":
            changes = [
                "Службы Server (LanmanServer) и Workstation (LanmanWorkstation): тип запуска «Автоматически», затем запуск, если они остановлены."
            ]
            why = "Без этих служб Windows не может предоставлять и открывать общие папки по SMB."
            expected = "Обе службы будут работать; общий доступ к файлам станет возможен."
        elif fix_action == "enable_smb2":
            changes = ["Параметр SMB-сервера EnableSMB2Protocol: False → True.", "SMBv1 не изменяется и не включается."]
            why = "Современный SMB 2/3 нужен для общего доступа и безопаснее устаревшего SMBv1."
            expected = "Сервер SMB начнёт принимать подключения по SMB 2/3."
        elif fix_action == "disable_smb1":
            changes = ["Параметр SMB-сервера EnableSMB1Protocol: True → False."]
            why = "SMBv1 устарел и содержит известные уязвимости; современные Windows его не используют."
            expected = "Протокол SMBv1 будет отключён. SMB 2/3 продолжит работать."
            warnings.append(
                "Старые устройства (например, некоторые сетевые хранилища или принтеры) могут перестать работать. Отключайте SMBv1, только если такие устройства не нужны."
            )
        elif fix_action == "enable_file_sharing":
            changes = [
                "Включить SMB 2/3 (если отключён).",
                "Службы Server и Workstation: автоматический запуск и запуск.",
                "Включить встроенные правила брандмауэра «Общий доступ к файлам и принтерам» только для частного профиля.",
                "Создать/включить правило MastrNet-SMB-TCP445-In для TCP 445: частная сеть, локальная подсеть.",
            ]
            why = "Общий доступ работает, когда SMB-сервер запущен, а брандмауэр пропускает SMB только в доверенной частной сети."
            expected = "Компьютер будет готов принимать подключения к общим папкам в частной сети."
            warnings.append(
                "Правила частной сети не защищают от доступа из Интернета, но действуют для всех устройств в вашей локальной сети. Используйте частный профиль только в доверенной сети."
            )
        elif fix_action == "enable_discovery":
            changes = [
                "Включить встроенные правила брандмауэра «Сетевое обнаружение» только для частного профиля.",
                "Запустить службы FDResPub, fdPHost, SSDPSRV и upnphost (при необходимости — снять тип запуска Disabled).",
            ]
            why = "Эти службы и правила позволяют Windows объявлять компьютер в сети и видеть другие устройства."
            expected = "Компьютер сможет отображаться в списке сети и обнаруживать другие компьютеры."
            warnings.append(
                "Правила действуют только в частной сети. В общедоступной сети компьютер по-прежнему не будет виден."
            )
        elif fix_action == "enable_firewall_profiles":
            changes = ["Включить брандмауэр Windows для профилей Domain, Private и Public, если какой-либо из них отключён."]
            why = "Брандмауэр должен быть включён; программа не отключает его целиком и не ослабляет правила."
            expected = "Все три профиля брандмауэра Windows будут включены."
        else:  # pragma: no cover - защищено проверкой выше
            raise ValidationError("Неизвестное автоматическое исправление.")
        return PreviewPlan(
            title=title,
            what=f"Автоматическое исправление: {title}.",
            why=why,
            changes=changes,
            expected=expected,
            confirm_label="Исправить автоматически",
            warnings=warnings,
        )

    def apply_fix(self, fix_action: str, adapter_index: int | None = None) -> OperationOutcome:
        require_admin("Автоматическое исправление")
        plan = self.preview_fix(fix_action, adapter_index)
        inspection = self.inspector.inspect()
        adapter = (
            inspection.adapter_by_index(int(adapter_index))
            if adapter_index is not None
            else inspection.primary_adapter
        )

        def work() -> tuple[str, list[str], list[str]]:
            changes: list[str] = []
            warnings: list[str] = []
            if fix_action == "set_private":
                if adapter is None:
                    raise ValidationError("Сетевой адаптер не найден.")
                result = self.runner.run_script(
                    "set_profile.ps1",
                    {"interface_index": adapter.interface_index, "category": "Private"},
                    timeout=30,
                ) or {}
                if result.get("changed"):
                    changes.append(
                        f"Профиль сети «{adapter.name}» переключён: {result.get('previous')} → {result.get('current')}."
                    )
                else:
                    changes.append(f"Профиль сети «{adapter.name}» уже был частным.")
            elif fix_action == "start_services":
                result = self.runner.run_script("start_file_services.ps1", timeout=45) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            elif fix_action == "enable_smb2":
                result = self.runner.run_script("enable_smb2.ps1", timeout=45) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            elif fix_action == "disable_smb1":
                result = self.runner.run_script("disable_smb1.ps1", timeout=45) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            elif fix_action == "enable_discovery":
                result = self.runner.run_script("enable_discovery.ps1", timeout=60) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            elif fix_action == "enable_firewall_profiles":
                result = self.runner.run_script("enable_firewall_profiles.ps1", timeout=45) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            elif fix_action == "enable_file_sharing":
                result = self.runner.run_script("enable_file_sharing.ps1", timeout=75) or {}
                c, w = self._humanize_script_result(result)
                changes.extend(c)
                warnings.extend(w)
            else:  # pragma: no cover
                raise ValidationError("Неизвестное автоматическое исправление.")
            if not changes:
                changes.append("Изменений не потребовалось: параметры уже соответствуют требуемым.")
            warnings = list(dict.fromkeys(warnings + plan.warnings))
            return (f"Исправление «{plan.title}» выполнено. Рекомендуется повторить диагностику.", changes, warnings)

        return self._perform(
            "diagnostic_fix",
            f"Автоматическое исправление: {plan.title}",
            f"Перед исправлением: {plan.title}",
            work,
            details={"fix_action": fix_action, "adapter": adapter.name if adapter else ""},
        )

    # ================================================================ shares
    def _build_share_plan(
        self, validated: ShareDraft, old: ShareRecord | None
    ) -> PreviewPlan:
        names = ", ".join(validated.principals)
        access_label = SHARE_ACCESS_LABELS[validated.access]
        hostname = self.inspector.inspect(use_cache=True).hostname or os.environ.get("COMPUTERNAME", "")
        unc = f"\\\\{hostname}\\{validated.name}"
        access_words = {
            "read": "чтение и выполнение (без изменения файлов)",
            "change": "изменение содержимого, чтение и выполнение",
            "full": "полный доступ, включая изменение разрешений и удаление",
        }[validated.access]
        changes: list[str] = []
        if validated.is_edit:
            assert old is not None
            changes.append(
                f"Сетевой ресурс «{validated.name}»: уровень SMB-доступа "
                f"{SHARE_ACCESS_LABELS.get(old.access, old.access)} → {access_label}."
            )
            removed = [p for p in old.principals if p.casefold() not in {x.casefold() for x in validated.principals}]
            added = [p for p in validated.principals if p.casefold() not in {x.casefold() for x in old.principals}]
            if removed:
                changes.append("Будет закрыт доступ для: " + ", ".join(removed) + ".")
            if added:
                changes.append("Получат доступ: " + ", ".join(added) + ".")
            if old.description != validated.description:
                changes.append("Описание сетевого ресурса будет изменено.")
            changes.append(
                "SMB-разрешения будут перечислены заново для выбранных пользователей; NTFS-права "
                "синхронизируются. Будут удалены только ACE, ранее добавленные программой для "
                "снятых пользователей; остальные права владельца и пользователей не изменяются."
            )
            title = f"Изменение доступа к «{validated.name}»"
            what = f"Разрешения общей папки «{validated.path}» будут обновлены."
        else:
            changes.append(
                f"Будет создан сетевой ресурс «{validated.name}» для папки «{validated.path}»; "
                f"UNC-путь: {unc}."
            )
            changes.append(
                f"Уровень доступа «{access_label}» для: {names}. Другие пользователи и группа "
                "«Все» не получат доступ, если вы не выбрали их явно."
            )
            changes.append(
                f"NTFS: для выбранных учётных записей будут добавлены явные разрешения на папку, "
                f"подпапки и файлы (для режима «{access_label}»: {access_words}), если им не хватает "
                "существующих прав. Существующие ACE других пользователей не изменяются."
            )
            title = f"Публикация папки «{validated.name}»"
            what = f"Папка «{validated.path}» станет доступна в сети как {unc}."
        why = (
            "Доступ к общей папке проверяется дважды: разрешением SMB и правами NTFS. "
            "Программа настраивает оба слоя согласованно, чтобы выбранные пользователи "
            "получили ровно выбранный уровень, а не полный доступ всем."
        )
        expected = (
            f"Выбранные пользователи ({names}) смогут открыть {unc} с уровнем «{access_label}». "
            "Права вступят в силу сразу."
        )
        warnings: list[str] = []
        inspection = self.inspector.inspect(use_cache=True)
        adapter = inspection.primary_adapter
        if adapter is not None and adapter.network_category == "Public":
            warnings.append(
                "Сеть сейчас имеет общедоступный профиль: Windows может блокировать доступ к "
                "ресурсу. Настройте этот компьютер (частная сеть, общий доступ и брандмауэр) "
                "или не публикуйте папку в недоверенной сети."
            )
        file_state = inspection.services.get("LanmanServer") or {}
        if str(file_state.get("status") or "") != "Running":
            warnings.append(
                "Служба Server (LanmanServer) сейчас не работает. После публикации выполните "
                "«Настроить этот компьютер», иначе папка не будет доступна по сети."
            )
        if not any(
            rule.get("name") == "MastrNet-SMB-TCP445-In" and rule.get("enabled")
            for rule in (inspection.firewall or {}).get("own_rules") or []
        ):
            warnings.append(
                "Правило брандмауэра программы для SMB ещё не включено. После публикации "
                "выполните «Настроить этот компьютер», чтобы разрешить подключения из "
                "локальной подсети."
            )
        warnings.append(
            "Другие компьютеры должны входить под учётной записью, существующей на этом "
            "компьютере, с указанным паролем. Гостевой доступ Windows по умолчанию не используется."
        )
        return PreviewPlan(
            title=title,
            what=what,
            why=why,
            changes=changes,
            expected=expected,
            confirm_label="Опубликовать папку" if not validated.is_edit else "Сохранить изменения",
            warnings=warnings,
        )

    def preview_share_apply(self, draft: ShareDraft) -> tuple[ShareDraft, PreviewPlan]:
        validated = self.shares.validate_draft(draft)
        old: ShareRecord | None = None
        if validated.is_edit:
            old = self.state.get_share(validated.editing_name)
            if old is None:
                raise ValidationError("Ресурс не найден. Обновите список папок.")
        else:
            self.shares.check_new_share_conflicts(validated.name, validated.path)
        return validated, self._build_share_plan(validated, old)

    def apply_share(self, draft: ShareDraft) -> OperationOutcome:
        require_admin("Публикация общей папки")
        validated, plan = self.preview_share_apply(draft)
        old = self.state.get_share(validated.editing_name) if validated.is_edit else None
        if validated.is_edit and old is not None:
            same_access = old.access == validated.access
            same_principals = {p.casefold() for p in old.principals} == {
                p.casefold() for p in validated.principals
            } and len(old.principals) == len(validated.principals)
            if same_access and same_principals and old.description == validated.description:
                return OperationOutcome(message="Изменений не потребовалось: разрешения уже актуальны.")

        def work() -> tuple[str, list[str], list[str]]:
            record = self.shares.apply(validated)
            if validated.is_edit:
                message = f"Разрешения общей папки «{record.name}» обновлены."
                changes = [
                    f"Ресурс «{record.name}»: уровень доступа «{SHARE_ACCESS_LABELS[record.access]}».",
                    "Пользователи: " + ", ".join(record.principals) + ".",
                    "SMB- и NTFS-разрешения синхронизированы; папка не удалялась.",
                ]
            else:
                message = f"Папка опубликована: {self.shares.unc_for(record, self.inspector.inspect(use_cache=True).hostname)}"
                changes = [
                    f"Создан сетевой ресурс «{record.name}» для папки «{record.path}».",
                    f"Уровень доступа: «{SHARE_ACCESS_LABELS[record.access]}».",
                    "Пользователи: " + ", ".join(record.principals) + ".",
                    "SMB- и NTFS-разрешения настроены согласованно.",
                ]
            return message, changes, list(plan.warnings)

        return self._perform(
            "share_publish" if not validated.is_edit else "share_update",
            (
                f"Изменение общего доступа «{validated.name}»"
                if validated.is_edit
                else f"Публикация папки «{validated.name}»"
            ),
            (
                f"Перед изменением общего доступа «{validated.name}»"
                if validated.is_edit
                else f"Перед публикацией папки «{validated.name}»"
            ),
            work,
            details={"share": validated.name, "access": validated.access, "principals": validated.principals},
        )

    def preview_share_remove(self, name: str) -> PreviewPlan:
        record = self.state.get_share(name)
        if record is None:
            raise ValidationError("Опубликованная папка не найдена. Обновите список.")
        changes = [
            f"Сетевой ресурс «{record.name}» будет удалён из общего доступа Windows.",
            "Папка «" + record.path + "» и её содержимое НЕ будут удалены.",
        ]
        if record.ntfs_managed:
            changes.append(
                "Будут удалены только явные NTFS-разрешения, ранее добавленные программой для "
                f"{len(record.ntfs_managed)} учётных записей. Права, которые были у пользователей "
                "до публикации, сохранятся."
            )
        else:
            changes.append(
                "Программа не добавляла собственных NTFS-разрешений для этого ресурса, поэтому "
                "права на папку не изменятся."
            )
        warnings: list[str] = []
        if not os.path.isdir(record.path):
            warnings.append(
                "Папка ресурса сейчас не найдена. Будет удалена только запись об общем ресурсе."
            )
        return PreviewPlan(
            title=f"Удаление общего доступа к «{record.name}»",
            what=f"Общий доступ к папке «{record.path}» будет закрыт. Папка останется на диске.",
            why=(
                "Закрытие SMB-ресурса прекращает сетевой доступ. Учётные записи и файлы не "
                "удаляются; при необходимости папку можно опубликовать снова."
            ),
            changes=changes,
            expected=f"Ресурс {self.shares.unc_for(record)} больше не будет доступен по сети.",
            confirm_label="Закрыть общий доступ",
            warnings=warnings,
        )

    def remove_share(self, name: str) -> OperationOutcome:
        require_admin("Удаление общего доступа")
        record = self.state.get_share(name)
        if record is None:
            raise ValidationError("Опубликованная папка не найдена. Обновите список.")
        plan = self.preview_share_remove(name)

        def work() -> tuple[str, list[str], list[str]]:
            result = self.shares.remove(record.name)
            message = (
                f"Общий доступ к «{record.name}» закрыт. Папка «{record.path}» сохранена."
                if result.get("folder_kept")
                else f"Общий доступ к «{record.name}» закрыт. Папка отсутствовала и не изменялась."
            )
            changes = [
                f"SMB-ресурс «{record.name}» " + ("удалён." if result.get("smb_removed", True) else "уже отсутствовал."),
                "Папка и её содержимое не удалялись.",
            ]
            if record.ntfs_managed:
                changes.append(
                    "Удалены только добавленные программой явные NTFS-разрешения; прежние права сохранены."
                )
            return message, changes, list(plan.warnings)

        return self._perform(
            "share_remove",
            f"Удаление общего доступа к «{record.name}»",
            f"Перед удалением общего доступа «{record.name}»",
            work,
            details={"share": record.name, "folder_removed": False},
        )

    def test_share(self, name: str) -> dict[str, Any]:
        return self.shares.test_share(name)

    # =============================================================== accounts
    def create_network_account(self, username: str, password: str, description: str = "") -> OperationOutcome:
        require_admin("Создание локальной учётной записи")
        username = validate_local_username(username)
        validate_password_strength(username, password)
        principals = self.ctx.accounts.list_principals()
        for collection in ("users", "groups"):
            for item in principals.get(collection) or []:
                if str(item.get("name") or "").casefold() == username.casefold():
                    raise ValidationError("Учётная запись или группа с таким именем уже существует.")
        description = (
            description.strip()
            or "Для сетевого доступа (Мастер сети)"
        )[:48]

        def work() -> tuple[str, list[str], list[str]]:
            created = self.ctx.accounts.create_network_account(username, password, description)
            name = str(created.get("name") or username)
            self.state.add_created_account(name, str(created.get("sid") or ""))
            return (
                f"Локальная учётная запись «{name}» создана для сетевого доступа.",
                [
                    f"Создана локальная учётная запись «{name}» без прав администратора.",
                    "Пароль не сохранён в файлах и журнале. При подключении с другого компьютера используйте этот логин и пароль.",
                ],
                [
                    "Передайте имя и пароль учётной записи пользователям доверенных компьютеров. "
                    "Пароль можно сменить в управлении учётными записями Windows."
                ],
            )

        return self._perform(
            "account_create",
            f"Создание сетевой учётной записи «{username}»",
            f"Перед созданием сетевой учётной записи «{username}»",
            work,
            details={"username": username, "is_admin_account": False},
        )

    # ================================================================ backups
    def create_backup(self, description: str = "Ручная резервная копия") -> OperationOutcome:
        try:
            snapshot = self.backup.create(description)
            backup_id = self._log_backup(snapshot)
            return OperationOutcome(
                message=f"Резервная копия создана: {backup_id}",
                backup_id=backup_id,
                changes=["Сохранены сетевые параметры, службы, брандмауэр, общие папки и состояние программы."],
            )
        except Exception:
            raise

    def preview_restore_backup(self, backup_id: str) -> PreviewPlan:
        """Предпросмотр восстановления без изменения системы и без прав администратора."""
        backup = self.backup.load(backup_id)
        changes: list[str] = []
        warnings: list[str] = []
        created = str(backup.get("created_at") or "")
        adapters = backup.get("adapters") or []
        profile_notes = []
        for adapter in adapters:
            if adapter.get("network_category") in ("Private", "Public"):
                label = "Частная сеть" if adapter["network_category"] == "Private" else "Общедоступная сеть"
                profile_notes.append(f"{adapter.get('name') or adapter.get('interface_index')} → {label}")
        if profile_notes:
            changes.append("Профили сети (категория Private/Public): " + "; ".join(profile_notes) + ".")
        services = backup.get("services") or {}
        if services:
            parts = []
            for name, info in services.items():
                parts.append(f"{name}: {info.get('start_type') or '—'} / {info.get('status') or '—'}")
            changes.append("Службы (тип запуска / состояние): " + "; ".join(parts) + ".")
        firewall = backup.get("firewall") or {}
        changes.append(
            "Брандмауэр: состояние встроенных правил сетевого обнаружения и общего доступа "
            "для частного профиля будет приведено к копии; собственные правила MastrNet-* "
            "будут пересозданы по копии."
        )
        wanted = {str(s.get("name") or "").casefold(): str(s.get("name") or "") for s in backup.get("managed_shares") or []}
        current = {r.name.casefold(): r for r in self.state.managed_share_list()}
        if wanted:
            changes.append("Будут восстановлены разрешения опубликованных папок: " + ", ".join(wanted.values()) + ".")
        else:
            changes.append("В копии нет опубликованных программой папок; все такие ресурсы будут закрыты.")
        extra = [record.name for key, record in current.items() if key not in wanted]
        if extra:
            changes.append("Ресурсы, опубликованные после этой копии, будут закрыты: " + ", ".join(extra) + ".")
        saved_accounts = {
            str(item.get("name") or "").casefold() for item in backup.get("created_accounts") or [] if isinstance(item, dict)
        }
        extra_accounts = [item["name"] for item in self.state.created_accounts() if item["name"].casefold() not in saved_accounts]
        if extra_accounts:
            changes.append("Учётные записи, созданные программой после этой копии, будут удалены: " + ", ".join(extra_accounts) + ".")
        missing_accounts = [
            str(item.get("name") or "") for item in backup.get("created_accounts") or []
            if isinstance(item, dict) and item.get("name") and str(item.get("name")).casefold() not in {a["name"].casefold() for a in self.state.created_accounts()}
        ]
        if missing_accounts:
            warnings.append(
                "Учётные записи из копии отсутствуют в системе: " + ", ".join(missing_accounts) + ". "
                "Пароли не сохраняются, поэтому их нужно создать заново; связанные папки могут не восстановиться."
            )
        warnings.append(
            "Папки и файлы не удаляются и не перезаписываются. IP-адреса, DNS и статические "
            "маршруты сохраняются в копии для справки, но не изменяются автоматически, "
            "чтобы восстановление не разорвало сетевое соединение."
        )
        warnings.append(
            "Общие папки, созданные не через «Мастер сети», не изменяются. Перед восстановлением "
            "автоматически создаётся ещё одна резервная копия текущего состояния."
        )
        return PreviewPlan(
            title=f"Восстановление из копии от {formatted_date(created)}",
            what=(
                "Будут восстановлены настройки, которые изменяет «Мастер сети»: сетевой профиль, "
                "службы, правила брандмауэра, опубликованные программой папки и учётные записи."
            ),
            why=(
                "Восстановление возвращает состояние до изменений, сохраняя управляемость сети. "
                "Настройки, не входящие в область программы, остаются как есть."
            ),
            changes=changes,
            expected="Параметры сети, общий доступ и правила программы будут соответствовать выбранной копии.",
            confirm_label="Восстановить настройки",
            warnings=warnings,
        )

    def restore_backup(self, backup_id: str) -> OperationOutcome:
        require_admin("Восстановление настроек")
        selected = self.backup.load(backup_id)  # проверка до создания копии

        def work() -> tuple[str, list[str], list[str]]:
            result = self.backup.restore(backup_id, self.shares)
            changes = list(result.get("changes") or [])
            warnings = list(result.get("warnings") or [])
            if not changes:
                changes.append("Настройки уже соответствуют выбранной резервной копии.")
            return (
                "Настройки из резервной копии восстановлены. Рекомендуется повторить диагностику.",
                changes,
                warnings,
            )

        return self._perform(
            "backup_restore",
            f"Восстановление из копии {backup_id}",
            f"Автоматическая копия перед восстановлением из {backup_id}",
            work,
            details={
                "source_backup_id": backup_id,
                "source_created_at": selected.get("created_at"),
            },
        )

    def export_backup(self, backup_id: str, destination: str | os.PathLike[str]) -> Path:
        path = self.backup.export_backup(backup_id, destination)
        self.journal.operation(
            "backup_export",
            f"Резервная копия {backup_id} экспортирована в JSON",
            result="success",
            details={"backup_id": backup_id, "file": str(path)},
        )
        self.state.append_history(
            "backup_export", f"Экспорт резервной копии {backup_id}", result="success", backup_id=backup_id
        )
        return path

    def export_current(self, destination: str | os.PathLike[str]) -> Path:
        path = self.backup.export_current(destination)
        self.journal.operation(
            "config_export",
            "Текущая конфигурация экспортирована в JSON",
            result="success",
            details={"file": str(path)},
        )
        self.state.append_history("config_export", "Экспорт конфигурации в JSON", result="success")
        return path

    def import_backup(self, source: str | os.PathLike[str]) -> dict[str, Any]:
        imported = self.backup.import_backup(source)
        backup_id = str(imported.get("id") or "")
        self.journal.operation(
            "backup_import",
            f"Импортирована резервная копия {backup_id}",
            result="success",
            details={"backup_id": backup_id, "source": str(source)},
        )
        self.state.append_history(
            "backup_import", f"Импорт резервной копии {backup_id}", result="success", backup_id=backup_id
        )
        return {
            "id": backup_id,
            "created_at": imported.get("created_at"),
            "description": imported.get("description"),
            "computer": imported.get("computer"),
        }
