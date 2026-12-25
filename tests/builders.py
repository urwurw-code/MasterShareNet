"""Фабрики тестовых данных, не затрагивающие реальную систему."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mastrnet.config.defaults import (
    DISCOVERY_FIREWALL_GROUP,
    DISCOVERY_SERVICES,
    FILE_SHARING_FIREWALL_GROUP,
    FILE_SHARING_SERVICES,
    OWN_FIREWALL_RULES,
    SERVICES,
)
from mastrnet.core.models import ShareRecord, SystemInspection


def make_inspection(
    *,
    category: str = "Private",
    server_status: str = "Running",
    server_start: str = "Automatic",
    workstation_status: str = "Running",
    discovery_services: dict[str, str] | None = None,
    discovery_start_disabled: bool = False,
    smb1: bool = False,
    smb2: bool = True,
    signing: bool = False,
    discovery_rules_enabled: bool = True,
    file_rules_enabled: bool = True,
    own_rule_enabled: bool = True,
    profiles: dict[str, bool] | None = None,
    firewall_available: bool = True,
    missing_services: tuple[str, ...] = (),
    ipv4: str = "192.168.1.10",
    prefix: int = 24,
    is_up: bool = True,
) -> SystemInspection:
    gateway = ["192.168.1.1"] if ipv4 else []
    raw = {
        "hostname": "TESTPC",
        "user": "TESTPC\\User",
        "captured_at": "2026-01-02T10:00:00+00:00",
        "adapters": [
            {
                "name": "Ethernet",
                "description": "Test adapter",
                "interface_index": 7,
                "mac": "00-11-22-33-44-55",
                "status": "Up" if is_up else "Disconnected",
                "link_speed": "1 Gbps",
                "ipv4_addresses": [ipv4] if ipv4 else [],
                "ipv4": ipv4,
                "prefix_length": prefix if ipv4 else None,
                "gateways": gateway,
                "dns_servers": ["192.168.1.1"] if ipv4 else [],
                "dhcp": "Enabled",
                "profile_name": "Test LAN",
                "network_category": category,
                "ipv4_connectivity": "Internet" if ipv4 else "Disconnected",
                "is_primary": True,
                "is_up": is_up,
            }
        ],
        "services": {},
        "smb": {
            "available": True,
            "enable_smb1": smb1,
            "enable_smb2": smb2,
            "require_signing": signing,
            "enable_signing": signing,
            "encrypt_data": False,
            "reject_unencrypted": True,
        },
        "firewall": {
            "available": firewall_available,
            "group_rules": (
                [
                    {
                        "name": "TEST-DISCOVERY",
                        "display_name": "Test discovery rule",
                        "group": DISCOVERY_FIREWALL_GROUP,
                        "enabled": discovery_rules_enabled,
                        "direction": "Inbound",
                    },
                    {
                        "name": "TEST-FPS",
                        "display_name": "Test FPS rule",
                        "group": FILE_SHARING_FIREWALL_GROUP,
                        "enabled": file_rules_enabled,
                        "direction": "Inbound",
                    },
                ]
                if firewall_available
                else []
            ),
            "own_rules": (
                [
                    {
                        "name": next(iter(OWN_FIREWALL_RULES)),
                        "enabled": own_rule_enabled,
                        "display_name": "Own rule",
                    }
                ]
                if firewall_available
                else []
            ),
            "profiles": [
                {"name": "Domain", "enabled": (profiles or {}).get("Domain", True)},
                {"name": "Private", "enabled": (profiles or {}).get("Private", True)},
                {"name": "Public", "enabled": (profiles or {}).get("Public", True)},
            ],
            "error": "",
        },
    }
    disc = discovery_services or {}
    for name in SERVICES:
        if name in missing_services:
            continue
        if name == "LanmanServer":
            status, start = server_status, server_start
        elif name == "LanmanWorkstation":
            status, start = workstation_status, "Automatic"
        else:
            status = disc.get(name, "Running")
            start = "Disabled" if discovery_start_disabled else "Manual"
        raw["services"][name] = {
            "name": name,
            "display_name": name,
            "status": status,
            "start_type": start,
        }
    return SystemInspection.from_raw(raw, is_admin=False)


class FakeInspector:
    def __init__(self, inspection: SystemInspection | None = None, *, events: dict[str, Any] | None = None):
        self.inspection = inspection or make_inspection()
        self.events = events or {"available": True, "errors": [], "hours": 24}

    def inspect(self, use_cache: bool = False) -> SystemInspection:
        return self.inspection

    def list_shares(self) -> list[dict[str, Any]]:
        return []

    def smb_events(self, hours: int = 24) -> dict[str, Any]:
        return self.events


@dataclass
class FakeState:
    shares: list[ShareRecord] = field(default_factory=list)

    def managed_share_list(self) -> list[ShareRecord]:
        return list(self.shares)


class FakeShareManager:
    """Менеджер общего доступа для проверки диагностики без Windows."""

    def __init__(
        self,
        records: list[ShareRecord] | None = None,
        test_results: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.state = FakeState(list(records or []))
        self.results = dict(test_results or {})
        self.access_labels = {"read": "Только чтение", "change": "Чтение и запись", "full": "Полный доступ"}

    def test_share(self, name: str) -> dict[str, Any]:
        if name in self.results:
            return self.results[name]
        return {
            "exists": True,
            "path_exists": True,
            "accessible": True,
            "unc": f"\\\\TESTPC\\{name}",
            "error": "",
        }

    def unc_for(self, record: ShareRecord, hostname: str = "") -> str:
        return f"\\\\{hostname or 'TESTPC'}\\{record.name}"

    @staticmethod
    def access_label(access: str) -> str:
        return {"read": "Только чтение", "change": "Чтение и запись", "full": "Полный доступ"}.get(access, access)


def make_share(name: str = "Docs", access: str = "read") -> ShareRecord:
    return ShareRecord(
        name=name,
        path=r"C:\Shared\Docs",
        description="Test share",
        access=access,
        principals=["TESTPC\\User"],
        ntfs_managed=[{"principal": "TESTPC\\User", "rights": 0x1200A9}],
    )
