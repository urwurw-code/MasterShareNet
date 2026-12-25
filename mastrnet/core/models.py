"""Модели данных, разделяемые системными модулями и интерфейсом."""

from __future__ import annotations

import ipaddress
from dataclasses import asdict, dataclass, field
from typing import Any


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


@dataclass
class AdapterInfo:
    """Сетевой адаптер с адресами, шлюзом, DNS и сетевым профилем Windows."""

    name: str
    description: str
    interface_index: int
    mac: str = ""
    status: str = "Unknown"
    link_speed: str = ""
    ipv4_addresses: list[str] = field(default_factory=list)
    ipv4: str = ""
    prefix_length: int | None = None
    subnet_mask: str = ""
    gateways: list[str] = field(default_factory=list)
    dns_servers: list[str] = field(default_factory=list)
    dhcp: str = "Unknown"
    profile_name: str = ""
    network_category: str = "Unknown"
    ipv4_connectivity: str = "Unknown"
    is_primary: bool = False
    is_up: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AdapterInfo":
        ips = [str(x) for x in raw.get("ipv4_addresses") or []]
        ipv4 = str(raw.get("ipv4") or (ips[0] if ips else ""))
        prefix = raw.get("prefix_length")
        prefix_int: int | None
        try:
            prefix_int = int(prefix) if prefix is not None and str(prefix) != "" else None
        except (TypeError, ValueError):
            prefix_int = None
        mask = str(raw.get("subnet_mask") or "")
        if not mask and ipv4 and prefix_int is not None:
            try:
                mask = str(ipaddress.IPv4Interface(f"{ipv4}/{prefix_int}").netmask)
            except ValueError:
                mask = ""
        return cls(
            name=str(raw.get("name") or raw.get("interface_alias") or "Сетевой адаптер"),
            description=str(raw.get("description") or ""),
            interface_index=_as_int(raw.get("interface_index")),
            mac=str(raw.get("mac") or ""),
            status=str(raw.get("status") or "Unknown"),
            link_speed=str(raw.get("link_speed") or ""),
            ipv4_addresses=ips or ([ipv4] if ipv4 else []),
            ipv4=ipv4,
            prefix_length=prefix_int,
            subnet_mask=mask,
            gateways=[str(x) for x in raw.get("gateways") or []],
            dns_servers=[str(x) for x in raw.get("dns_servers") or []],
            dhcp=str(raw.get("dhcp") or "Unknown"),
            profile_name=str(raw.get("profile_name") or ""),
            network_category=str(raw.get("network_category") or "Unknown"),
            ipv4_connectivity=str(raw.get("ipv4_connectivity") or "Unknown"),
            is_primary=_as_bool(raw.get("is_primary")),
            is_up=_as_bool(raw.get("is_up")),
        )

    @property
    def display_label(self) -> str:
        ip = self.ipv4 or "нет IPv4"
        return f"{self.name} — {ip}"

    @property
    def network_label(self) -> str:
        labels = {
            "Private": "Частная сеть",
            "Public": "Общедоступная сеть",
            "DomainAuthenticated": "Доменная сеть",
            "Unknown": "Не определён",
        }
        return labels.get(self.network_category, self.network_category or "Не определён")

    @property
    def is_apipa(self) -> bool:
        return self.ipv4.startswith("169.254.")

    def has_internet(self) -> bool:
        return self.ipv4_connectivity == "Internet"


@dataclass
class SystemInspection:
    """Результат быстрой (только чтение) инвентаризации системы."""

    hostname: str
    captured_at: str
    adapters: list[AdapterInfo]
    services: dict[str, dict[str, Any]]
    smb: dict[str, Any]
    firewall: dict[str, Any]
    is_admin: bool = False
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_raw(cls, raw: dict[str, Any], *, is_admin: bool = False) -> "SystemInspection":
        adapters = [AdapterInfo.from_dict(item) for item in raw.get("adapters") or []]
        return cls(
            hostname=str(raw.get("hostname") or ""),
            captured_at=str(raw.get("captured_at") or ""),
            adapters=adapters,
            services=dict(raw.get("services") or {}),
            smb=dict(raw.get("smb") or {}),
            firewall=dict(raw.get("firewall") or {}),
            is_admin=is_admin,
            raw=raw,
        )

    @property
    def primary_adapter(self) -> AdapterInfo | None:
        for adapter in self.adapters:
            if adapter.is_primary:
                return adapter
        for adapter in self.adapters:
            if adapter.is_up and adapter.ipv4:
                return adapter
        return self.adapters[0] if self.adapters else None

    @property
    def primary_ip(self) -> str:
        adapter = self.primary_adapter
        return adapter.ipv4 if adapter else ""

    def adapter_by_index(self, index: int) -> AdapterInfo | None:
        return next((a for a in self.adapters if a.interface_index == index), None)


@dataclass
class ShareRecord:
    """Опубликованная программой папка и её учтённые NTFS-разрешения."""

    name: str
    path: str
    description: str
    access: str
    principals: list[str]
    ntfs_managed: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ShareRecord":
        return cls(
            name=str(raw.get("name") or ""),
            path=str(raw.get("path") or ""),
            description=str(raw.get("description") or ""),
            access=str(raw.get("access") or "read"),
            principals=[str(p) for p in raw.get("principals") or []],
            ntfs_managed=[
                {"principal": str(m.get("principal") or ""), "rights": _as_int(m.get("rights"))}
                for m in raw.get("ntfs_managed") or []
                if isinstance(m, dict)
            ],
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RemoteShare:
    """Общая папка, найденная на удалённом компьютере."""

    name: str
    comment: str = ""
    share_type: int = 0
    is_disk: bool = True

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RemoteShare":
        return cls(
            name=str(raw.get("name") or ""),
            comment=str(raw.get("comment") or ""),
            share_type=_as_int(raw.get("share_type")),
            is_disk=_as_bool(raw.get("is_disk")),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ConnectionRecord:
    """Сохранённое сетевое подключение. Пароль здесь не хранится."""

    host: str
    share: str
    unc: str
    drive: str = ""
    username: str = ""
    save_credential: bool = False
    auto_reconnect: bool = False
    connected_at: str = ""
    label: str = ""

    @property
    def display_name(self) -> str:
        return self.label or f"{self.host}\\{self.share}"

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ConnectionRecord":
        return cls(
            host=str(raw.get("host") or ""),
            share=str(raw.get("share") or ""),
            unc=str(raw.get("unc") or ""),
            drive=str(raw.get("drive") or ""),
            username=str(raw.get("username") or ""),
            save_credential=_as_bool(raw.get("save_credential")),
            auto_reconnect=_as_bool(raw.get("auto_reconnect")),
            connected_at=str(raw.get("connected_at") or ""),
            label=str(raw.get("label") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NetworkHost:
    """Компьютер или устройство, найденное в локальной сети."""

    name: str
    ip: str
    reachable: bool = False
    smb_open: bool = False
    shares_count: int | None = None
    sources: list[str] = field(default_factory=list)
    mac: str = ""
    note: str = ""

    @property
    def display_name(self) -> str:
        return self.name or "Неизвестное устройство"

    @property
    def availability_text(self) -> str:
        if self.smb_open:
            return "Доступен (SMB)"
        if self.reachable:
            return "В сети, SMB закрыт"
        return "Не отвечает"

    @property
    def smb_text(self) -> str:
        return "Открыт" if self.smb_open else "Недоступен"

    @property
    def shares_text(self) -> str:
        if self.shares_count is None:
            return "—"
        return str(self.shares_count)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "NetworkHost":
        count = raw.get("shares_count")
        return cls(
            name=str(raw.get("name") or ""),
            ip=str(raw.get("ip") or ""),
            reachable=_as_bool(raw.get("reachable")),
            smb_open=_as_bool(raw.get("smb_open")),
            shares_count=int(count) if count is not None else None,
            sources=[str(x) for x in raw.get("sources") or []],
            mac=str(raw.get("mac") or ""),
            note=str(raw.get("note") or ""),
        )


@dataclass
class PreviewPlan:
    """Предварительный просмотр операции перед подтверждением пользователем."""

    title: str
    what: str
    why: str
    changes: list[str]
    expected: str
    confirm_label: str = "Применить изменения"
    backup_note: str = "Перед изменениями будет автоматически создана резервная копия."
    warnings: list[str] = field(default_factory=list)


@dataclass
class OperationOutcome:
    """Итог выполненной операции."""

    message: str
    backup_id: str = ""
    changes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class DiagnosticFinding:
    """Одна проверка диагностики и, при необходимости, способ исправления."""

    id: str
    category: str
    title: str
    severity: str = "ok"          # ok | info | warning | critical
    cause: str = ""
    recommendation: str = ""
    fix_action: str = ""
    evidence: str = ""
    details: list[str] = field(default_factory=list)

    @property
    def is_problem(self) -> bool:
        return self.severity in ("warning", "critical")


@dataclass
class JournalEvent:
    """Событие журнала."""

    timestamp: str
    level: str
    action: str
    summary: str
    result: str = "info"            # success | failed | info | warning
    changes: list[str] = field(default_factory=list)
    error: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    event_id: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "JournalEvent":
        return cls(
            timestamp=str(raw.get("timestamp") or ""),
            level=str(raw.get("level") or "INFO"),
            action=str(raw.get("action") or ""),
            summary=str(raw.get("summary") or ""),
            result=str(raw.get("result") or "info"),
            changes=[str(x) for x in raw.get("changes") or []],
            error=str(raw.get("error") or ""),
            details=dict(raw.get("details") or {}),
            event_id=str(raw.get("event_id") or raw.get("id") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["id"] = data.pop("event_id")
        return data
