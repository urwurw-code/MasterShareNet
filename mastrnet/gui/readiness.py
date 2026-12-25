"""Краткая сводка готовности компьютера к обмену файлами (для карточек)."""

from __future__ import annotations

from dataclasses import dataclass

from mastrnet.config.defaults import (
    DISCOVERY_FIREWALL_GROUP,
    DISCOVERY_SERVICES,
    FILE_SHARING_FIREWALL_GROUP,
    FILE_SHARING_SERVICES,
    OWN_FIREWALL_RULES,
)
from mastrnet.core.models import SystemInspection


@dataclass
class ReadinessItem:
    key: str
    title: str
    ready: bool
    detail: str
    hint: str = ""


def build_readiness(inspection: SystemInspection | None) -> list[ReadinessItem]:
    if inspection is None:
        return []
    adapter = inspection.primary_adapter
    items: list[ReadinessItem] = []
    is_private = bool(adapter and adapter.network_category == "Private")
    items.append(
        ReadinessItem(
            key="profile",
            title="Частная сеть",
            ready=is_private,
            detail=(adapter.network_label if adapter else "Нет активного подключения"),
            hint="В общедоступной сети Windows блокирует обнаружение и общий доступ.",
        )
    )
    services_ok = all(
        str((inspection.services.get(name) or {}).get("status") or "") == "Running"
        for name in FILE_SHARING_SERVICES
    )
    items.append(
        ReadinessItem(
            key="services",
            title="Службы общего доступа",
            ready=services_ok,
            detail="Server и Workstation работают" if services_ok else "Есть остановленные службы",
            hint="Без служб Server и Workstation обмен файлами по SMB невозможен.",
        )
    )
    smb = inspection.smb or {}
    smb_ok = bool(smb.get("available") and smb.get("enable_smb2"))
    items.append(
        ReadinessItem(
            key="smb",
            title="Протокол SMB 2/3",
            ready=smb_ok,
            detail="Включён" if smb_ok else "Отключён или недоступен",
            hint="Используется современный протокол; SMBv1 не требуется.",
        )
    )
    rules = [
        rule
        for rule in ((inspection.firewall or {}).get("group_rules") or [])
        if isinstance(rule, dict)
    ]
    fps_rules = [r for r in rules if r.get("group") == FILE_SHARING_FIREWALL_GROUP]
    own_names = {
        str(rule.get("name"))
        for rule in ((inspection.firewall or {}).get("own_rules") or [])
        if isinstance(rule, dict) and rule.get("enabled")
    }
    own_ok = all(name in own_names for name in OWN_FIREWALL_RULES)
    firewall_ok = bool(fps_rules) and all(r.get("enabled") for r in fps_rules) and own_ok
    items.append(
        ReadinessItem(
            key="firewall",
            title="Брандмауэр для общих папок",
            ready=firewall_ok,
            detail=(
                "Правила частной сети включены"
                if firewall_ok
                else "Нужные правила частной сети отключены"
            ),
            hint="Брандмауэр не отключается — включаются только нужные правила для частной сети.",
        )
    )
    discovery_rules = [r for r in rules if r.get("group") == DISCOVERY_FIREWALL_GROUP]
    discovery_rules_ok = bool(discovery_rules) and all(r.get("enabled") for r in discovery_rules)
    discovery_services_ok = all(
        str((inspection.services.get(name) or {}).get("status") or "") == "Running"
        for name in DISCOVERY_SERVICES
    )
    discovery_ok = discovery_rules_ok and discovery_services_ok
    items.append(
        ReadinessItem(
            key="discovery",
            title="Сетевое обнаружение",
            ready=discovery_ok,
            detail=(
                "Правила и службы обнаружения работают"
                if discovery_ok
                else "Обнаружение настроено не полностью"
            ),
            hint="Сетевое обнаружение помогает видеть другие компьютеры в списке сети.",
        )
    )
    return items
