"""Диагностический модуль: только чтение, без скрытых изменений системы."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable

from mastrnet.config.defaults import (
    DISCOVERY_FIREWALL_GROUP,
    DISCOVERY_SERVICES,
    FILE_SHARING_FIREWALL_GROUP,
    FILE_SHARING_SERVICES,
    OWN_FIREWALL_RULES,
    SERVICES,
    SMB_PORT,
)
from mastrnet.core.models import AdapterInfo, DiagnosticFinding, NetworkHost, SystemInspection
from mastrnet.network.probe import tcp_open


@dataclass
class DiagnosticReport:
    inspected_at: str
    inspection: SystemInspection | None
    adapter: AdapterInfo | None
    findings: list[DiagnosticFinding] = field(default_factory=list)
    peers: list[NetworkHost] = field(default_factory=list)

    @property
    def problems(self) -> list[DiagnosticFinding]:
        return [f for f in self.findings if f.is_problem]

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "critical")

    @property
    def warning_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == "warning")


class DiagnosticEngine:
    def __init__(
        self,
        inspector,
        share_manager,
        *,
        peer_collector: Callable[[], list[NetworkHost]] | None = None,
    ) -> None:
        self.inspector = inspector
        self.share_manager = share_manager
        self.peer_collector = peer_collector

    def run(
        self,
        *,
        adapter_index: int | None = None,
        peers: list[NetworkHost] | None = None,
        include_events: bool = True,
        collect_peers: bool = True,
    ) -> DiagnosticReport:
        inspection = self.inspector.inspect()
        adapter = (
            inspection.adapter_by_index(adapter_index)
            if adapter_index is not None
            else inspection.primary_adapter
        )
        findings: list[DiagnosticFinding] = []
        findings.extend(self._network_findings(inspection, adapter))
        findings.extend(self._service_findings(inspection))
        findings.extend(self._smb_findings(inspection, adapter))
        findings.extend(self._firewall_findings(inspection))
        if include_events:
            findings.extend(self._event_findings())

        if peers is None and collect_peers and self.peer_collector is not None:
            try:
                peers = self.peer_collector()
            except Exception:
                peers = []
        peers = list(peers or [])
        findings.extend(self._peer_findings(peers))
        findings.extend(self._share_findings())
        return DiagnosticReport(
            inspected_at=inspection.captured_at,
            inspection=inspection,
            adapter=adapter,
            findings=findings,
            peers=peers,
        )

    # -------------------------------------------------------------- checks
    def _network_findings(
        self, inspection: SystemInspection, adapter: AdapterInfo | None
    ) -> list[DiagnosticFinding]:
        findings: list[DiagnosticFinding] = []
        if adapter is None or not adapter.is_up:
            findings.append(
                DiagnosticFinding(
                    id="adapter",
                    category="Подключение",
                    title="Нет активного сетевого подключения",
                    severity="critical",
                    cause="Windows не видит подключённый сетевой адаптер с IPv4-адресом.",
                    recommendation="Проверьте кабель или Wi-Fi, включите сетевой адаптер и повторите диагностику.",
                    evidence="Активные адаптеры с IPv4 не найдены.",
                )
            )
            return findings

        findings.append(
            DiagnosticFinding(
                id="adapter",
                category="Подключение",
                title="Сетевое подключение активно",
                severity="ok",
                cause="",
                recommendation="",
                evidence=f"{adapter.name}: {adapter.status}, {adapter.link_speed or 'скорость неизвестна'}",
            )
        )
        if not adapter.ipv4:
            findings.append(
                DiagnosticFinding(
                    id="ipv4",
                    category="Адресация",
                    title="Не получен IPv4-адрес",
                    severity="critical",
                    cause="Адаптер подключён, но не имеет адреса IPv4.",
                    recommendation="Проверьте кабель/Wi-Fi и роутер, затем выполните ipconfig /renew или переподключитесь к сети.",
                    evidence=f"Адаптер: {adapter.name}",
                )
            )
        elif adapter.is_apipa:
            findings.append(
                DiagnosticFinding(
                    id="ipv4",
                    category="Адресация",
                    title="Получен автоматический адрес 169.254.x.x",
                    severity="critical",
                    cause="DHCP-сервер недоступен, Windows назначила сама себе адрес APIPA.",
                    recommendation="Проверьте роутер и кабель/Wi-Fi. Отключите и снова подключите сеть или перезагрузите роутер.",
                    evidence=f"IPv4: {adapter.ipv4}",
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="ipv4",
                    category="Адресация",
                    title="IPv4-адрес получен",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=f"{adapter.ipv4}, маска {adapter.subnet_mask or '—'}, DHCP: {adapter.dhcp}",
                )
            )
        if adapter.prefix_length is None:
            findings.append(
                DiagnosticFinding(
                    id="subnet_mask",
                    category="Адресация",
                    title="Не определена маска подсети",
                    severity="warning",
                    cause="Windows не сообщила длину префикса для адреса адаптера.",
                    recommendation="Проверьте параметры IPv4 адаптера в разделе «Сеть и Интернет».",
                    evidence=f"Адаптер: {adapter.name}",
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="subnet_mask",
                    category="Адресация",
                    title="Маска подсети определена",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=f"{adapter.subnet_mask}, префикс /{adapter.prefix_length}",
                )
            )
        if adapter.gateways:
            findings.append(
                DiagnosticFinding(
                    id="gateway",
                    category="Адресация",
                    title="Основной шлюз указан",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=", ".join(adapter.gateways),
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="gateway",
                    category="Адресация",
                    title="Основной шлюз не указан",
                    severity="warning",
                    cause="В сети нет маршрута по умолчанию. Обмен файлами в локальной сети может работать, но выход в другие сети — нет.",
                    recommendation="Если адрес назначен вручную, укажите шлюз (обычно IP роутера). Если DHCP — проверьте настройки роутера.",
                    evidence=f"Адаптер: {adapter.name}",
                )
            )
        if adapter.dns_servers:
            findings.append(
                DiagnosticFinding(
                    id="dns",
                    category="Адресация",
                    title="DNS-серверы указаны",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=", ".join(adapter.dns_servers),
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="dns",
                    category="Адресация",
                    title="DNS-серверы не указаны",
                    severity="warning",
                    cause="Windows не сможет разрешать имена компьютеров и сайтов по DNS.",
                    recommendation="Укажите DNS-сервер в параметрах IPv4 или включите автоматическое получение DNS.",
                    evidence=f"Адаптер: {adapter.name}",
                )
            )

        category = adapter.network_category
        if category == "Private":
            findings.append(
                DiagnosticFinding(
                    id="profile",
                    category="Профиль сети",
                    title="Сеть настроена как частная",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=f"{adapter.name}: {adapter.network_label}",
                )
            )
        elif category == "Public":
            findings.append(
                DiagnosticFinding(
                    id="profile",
                    category="Профиль сети",
                    title="Сеть имеет общедоступный профиль",
                    severity="warning",
                    cause="В общедоступном профиле Windows блокирует сетевое обнаружение и общий доступ.",
                    recommendation="Если это доверенная домашняя или офисная локальная сеть, переключите профиль на «Частная сеть». Не делайте это для сетей кафе, гостиниц и других публичных сетей.",
                    fix_action="set_private",
                    evidence=f"{adapter.name}: {adapter.network_label}",
                )
            )
        elif category == "DomainAuthenticated":
            findings.append(
                DiagnosticFinding(
                    id="profile",
                    category="Профиль сети",
                    title="Сеть является доменной",
                    severity="ok",
                    cause="",
                    recommendation="Профиль доменной сети управляется администратором домена и не изменяется программой.",
                    evidence=f"{adapter.name}: {adapter.network_label}",
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="profile",
                    category="Профиль сети",
                    title="Не удалось определить профиль сети",
                    severity="warning",
                    cause="Windows не вернула категорию сети для адаптера; возможно, сеть ещё определяется.",
                    recommendation="Подождите несколько секунд, переподключите сеть и повторите диагностику.",
                    evidence=f"{adapter.name}: {category}",
                )
            )
        return findings

    def _service_findings(self, inspection: SystemInspection) -> list[DiagnosticFinding]:
        findings: list[DiagnosticFinding] = []
        for name in FILE_SHARING_SERVICES:
            info = (inspection.services or {}).get(name)
            title = SERVICES.get(name, name)
            if not isinstance(info, dict):
                findings.append(
                    DiagnosticFinding(
                        id=f"service_{name}",
                        category="Службы Windows",
                        title=f"Служба «{title}» не найдена",
                        severity="critical",
                        cause="Компонент Windows, необходимый для общего доступа, не установлен или отключён.",
                        recommendation="Проверьте целостность Windows (sfc /scannow) и наличие компонента SMB.",
                        evidence=f"Служба {name} отсутствует.",
                        fix_action="start_services",
                    )
                )
                continue
            status = str(info.get("status") or "Unknown")
            start_type = str(info.get("start_type") or "Unknown")
            if status != "Running" or start_type == "Disabled":
                fix = "enable_file_sharing" if start_type == "Disabled" else "start_services"
                findings.append(
                    DiagnosticFinding(
                        id=f"service_{name}",
                        category="Службы Windows",
                        title=f"Служба «{title}» не работает",
                        severity="critical",
                        cause=(
                            "Тип запуска службы — Disabled, поэтому Windows не может её запустить."
                            if start_type == "Disabled"
                            else "Служба остановлена, общий доступ к файлам работать не будет."
                        ),
                        recommendation="Запустите службу и при необходимости установите автоматический тип запуска.",
                        fix_action=fix,
                        evidence=f"{name}: {status}, тип запуска: {start_type}",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id=f"service_{name}",
                        category="Службы Windows",
                        title=f"Служба «{title}» работает",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence=f"{name}: {status}, тип запуска: {start_type}",
                    )
                )
        return findings

    def _smb_findings(
        self, inspection: SystemInspection, adapter: AdapterInfo | None
    ) -> list[DiagnosticFinding]:
        findings: list[DiagnosticFinding] = []
        smb = inspection.smb or {}
        if not smb.get("available"):
            findings.append(
                DiagnosticFinding(
                    id="smb_config",
                    category="SMB",
                    title="Не удалось прочитать параметры SMB",
                    severity="warning",
                    cause="Модуль SMB недоступен или команда Get-SmbServerConfiguration завершилась ошибкой.",
                    recommendation="Проверьте компонент SMB в Windows и повторите диагностику.",
                    evidence=str(smb.get("error") or "Параметры SMB недоступны."),
                )
            )
        else:
            if smb.get("enable_smb2"):
                findings.append(
                    DiagnosticFinding(
                        id="smb2",
                        category="SMB",
                        title="Протокол SMB 2/3 включён",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence="EnableSMB2Protocol = True; используется современный безопасный протокол.",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="smb2",
                        category="SMB",
                        title="Протокол SMB 2/3 отключён",
                        severity="critical",
                        cause="Сервер SMB не принимает подключения по современному протоколу SMB 2/3.",
                        recommendation="Включите SMB 2/3. Это не включает устаревший и небезопасный SMBv1.",
                        fix_action="enable_smb2",
                        evidence="EnableSMB2Protocol = False.",
                    )
                )
            if smb.get("enable_smb1"):
                findings.append(
                    DiagnosticFinding(
                        id="smb1",
                        category="SMB",
                        title="Включён устаревший протокол SMBv1",
                        severity="warning",
                        cause="SMBv1 уязвим и не должен использоваться в современной сети.",
                        recommendation="Отключите SMBv1, если у вас нет действительно старых устройств, которым он необходим. Программа сама SMBv1 не включает.",
                        fix_action="disable_smb1",
                        evidence="EnableSMB1Protocol = True.",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="smb1",
                        category="SMB",
                        title="Протокол SMBv1 отключён",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence="EnableSMB1Protocol = False.",
                    )
                )
            signing = bool(smb.get("require_signing")) or bool(smb.get("enable_signing"))
            if not signing:
                findings.append(
                    DiagnosticFinding(
                        id="smb_signing",
                        category="SMB",
                        title="Подписывание SMB не включено",
                        severity="info",
                        cause="Параметры подписывания SMB не требуют подпись пакетов (значение Windows по умолчанию для совместимости).",
                        recommendation="Для домашней сети это допустимо. В организации включите подписывание SMB групповой политикой, проверив совместимость старых клиентов.",
                        evidence="RequireSecuritySignature=False, EnableSecuritySignature=False.",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="smb_signing",
                        category="SMB",
                        title="Подписывание SMB включено",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence="Windows проверяет подпись SMB-пакетов.",
                    )
                )

        if adapter and adapter.ipv4:
            port_open = tcp_open("127.0.0.1", SMB_PORT, timeout=1.2)
            if port_open:
                findings.append(
                    DiagnosticFinding(
                        id="smb_port",
                        category="SMB",
                        title="SMB-порт TCP 445 прослушивается",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence="Локальная проверка 127.0.0.1:445 успешна.",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="smb_port",
                        category="SMB",
                        title="SMB-порт TCP 445 не отвечает",
                        severity="critical",
                        cause="Служба Server не запущена, SMB 2/3 отключён или порт заблокирован.",
                        recommendation="Запустите службу Server, включите SMB 2/3 и разрешите общий доступ к файлам в частной сети.",
                        fix_action="enable_file_sharing",
                        evidence="Подключение к 127.0.0.1:445 не установлено.",
                    )
                )
        return findings

    def _firewall_findings(self, inspection: SystemInspection) -> list[DiagnosticFinding]:
        findings: list[DiagnosticFinding] = []
        firewall = inspection.firewall or {}
        if not firewall.get("available"):
            findings.append(
                DiagnosticFinding(
                    id="firewall_groups",
                    category="Брандмауэр",
                    title="Не удалось проверить правила брандмауэра",
                    severity="warning",
                    cause="Windows не вернула список правил. Возможно, отключена служба брандмауэра или недостаточно прав.",
                    recommendation="Убедитесь, что служба «Брандмауэр Защитника Windows» работает, и повторите диагностику.",
                    evidence=str(firewall.get("error") or "Список правил недоступен."),
                )
            )
            return findings
        rules = [rule for rule in firewall.get("group_rules") or [] if isinstance(rule, dict)]
        profiles = [item for item in firewall.get("profiles") or [] if isinstance(item, dict)]
        disabled_profiles = [
            str(item.get("name")) for item in profiles if not bool(item.get("enabled"))
        ]
        if disabled_profiles:
            names = ", ".join(disabled_profiles)
            findings.append(
                DiagnosticFinding(
                    id="firewall_profiles",
                    category="Брандмауэр",
                    title="Брандмауэр Windows отключён для одного из профилей",
                    severity="critical",
                    cause=f"Защита сети отключена для профиля: {names}. Это снижает безопасность компьютера.",
                    recommendation="Включите брандмауэр Windows для всех профилей. Программа никогда не отключает его целиком.",
                    fix_action="enable_firewall_profiles",
                    evidence=f"Отключённые профили: {names}.",
                )
            )
        elif profiles:
            findings.append(
                DiagnosticFinding(
                    id="firewall_profiles",
                    category="Брандмауэр",
                    title="Брандмауэр Windows включён",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence="Профили Domain, Private и Public защищены брандмауэром.",
                )
            )

        discovery_rules = [r for r in rules if r.get("group") == DISCOVERY_FIREWALL_GROUP]
        if not discovery_rules:
            findings.append(
                DiagnosticFinding(
                    id="firewall_discovery",
                    category="Брандмауэр",
                    title="Правила сетевого обнаружения не найдены",
                    severity="warning",
                    cause="В Windows отсутствуют встроенные правила группы «Сетевое обнаружение» для частной сети.",
                    recommendation="Проверьте целостность Windows и при необходимости включите сетевое обнаружение.",
                    evidence="Группа правил @FirewallAPI.dll,-32752 не содержит правил частного профиля.",
                )
            )
        else:
            disabled = [r for r in discovery_rules if not r.get("enabled")]
            if disabled:
                findings.append(
                    DiagnosticFinding(
                        id="firewall_discovery",
                        category="Брандмауэр",
                        title="Сетевое обнаружение ограничено брандмауэром",
                        severity="warning",
                        cause=f"Отключено правил сетевого обнаружения для частной сети: {len(disabled)} из {len(discovery_rules)}.",
                        recommendation="Включите правила сетевого обнаружения для частного профиля. Правила общедоступного профиля не затрагиваются.",
                        fix_action="enable_discovery",
                        evidence=f"Включено {len(discovery_rules) - len(disabled)} из {len(discovery_rules)} правил.",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="firewall_discovery",
                        category="Брандмауэр",
                        title="Правила сетевого обнаружения включены",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence=f"Включено {len(discovery_rules)} правил частного профиля.",
                    )
                )

        discovery_services = [
            name for name in DISCOVERY_SERVICES
            if str(((inspection.services or {}).get(name) or {}).get("status") or "") != "Running"
        ]
        if discovery_services:
            findings.append(
                DiagnosticFinding(
                    id="discovery_services",
                    category="Сетевое обнаружение",
                    title="Службы сетевого обнаружения работают не все",
                    severity="warning",
                    cause="Не запущены службы: " + ", ".join(discovery_services) + ". Компьютер может не отображаться в списке сети.",
                    recommendation="Запустите службы обнаружения (FDResPub, fdPHost, SSDPSRV, upnphost).",
                    fix_action="enable_discovery",
                    evidence="Не запущены: " + ", ".join(discovery_services) + ".",
                )
            )
        else:
            findings.append(
                DiagnosticFinding(
                    id="discovery_services",
                    category="Сетевое обнаружение",
                    title="Службы сетевого обнаружения работают",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence="FDResPub, fdPHost, SSDPSRV и upnphost запущены.",
                )
            )

        fps_rules = [r for r in rules if r.get("group") == FILE_SHARING_FIREWALL_GROUP]
        own_names = {str(r.get("name")) for r in firewall.get("own_rules") or [] if r.get("enabled")}
        own_rule_ok = all(name in own_names for name in OWN_FIREWALL_RULES)
        if not fps_rules:
            findings.append(
                DiagnosticFinding(
                    id="firewall_file_sharing",
                    category="Брандмауэр",
                    title="Правила общего доступа к файлам и принтерам не найдены",
                    severity="warning",
                    cause="В Windows отсутствуют встроенные правила группы «Общий доступ к файлам и принтерам» для частной сети.",
                    recommendation="Проверьте целостность Windows и включите общий доступ к файлам и принтерам.",
                    fix_action="enable_file_sharing",
                    evidence="Группа правил @FirewallAPI.dll,-28502 не содержит правил частного профиля.",
                )
            )
        else:
            disabled = [r for r in fps_rules if not r.get("enabled")]
            if disabled or not own_rule_ok:
                details = []
                if disabled:
                    details.append(f"отключено встроенных правил: {len(disabled)} из {len(fps_rules)}")
                if not own_rule_ok:
                    details.append("нет собственного правила MastrNet-SMB-TCP445-In (частная сеть, локальная подсеть)")
                findings.append(
                    DiagnosticFinding(
                        id="firewall_file_sharing",
                        category="Брандмауэр",
                        title="Доступ к общим папкам ограничен брандмауэром",
                        severity="warning",
                        cause="Для частной сети разрешены не все необходимые правила: " + "; ".join(details) + ".",
                        recommendation="Включите правила брандмауэра общего доступа к файлам и принтерам для частной сети и правило SMB только для локальной подсети.",
                        fix_action="enable_file_sharing",
                        evidence="; ".join(details) + ".",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id="firewall_file_sharing",
                        category="Брандмауэр",
                        title="Правила общего доступа к файлам и принтерам включены",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence=f"Включено {len(fps_rules)} правил частной сети и правило SMB для локальной подсети.",
                    )
                )
        return findings

    def _event_findings(self) -> list[DiagnosticFinding]:
        try:
            events = self.inspector.smb_events()
        except Exception as exc:
            return [
                DiagnosticFinding(
                    id="smb_events",
                    category="Журналы Windows",
                    title="Не удалось проверить ошибки SMB в журнале Windows",
                    severity="info",
                    cause="Журнал System недоступен или запрос завершился ошибкой.",
                    recommendation="При проблемах с доступом к папкам просмотрите журнал System в «Просмотре событий».",
                    evidence=str(exc)[:300],
                )
            ]
        if not events.get("available"):
            return [
                DiagnosticFinding(
                    id="smb_events",
                    category="Журналы Windows",
                    title="Ошибки SMB в журнале Windows не проверены",
                    severity="info",
                    cause="Не удалось прочитать системный журнал событий.",
                    recommendation="Проверьте журнал System вручную, если есть проблемы с доступом к общим папкам.",
                    evidence=str(events.get("error") or "Журнал недоступен.")[:300],
                )
            ]
        errors = list(events.get("errors") or [])
        if errors:
            parts = []
            for item in errors[:3]:
                parts.append(
                    f"{str(item.get('time') or '')[:19]} — {item.get('provider')} (ID {item.get('id')})"
                )
            return [
                DiagnosticFinding(
                    id="smb_events",
                    category="Журналы Windows",
                    title="За последние сутки в журнале есть ошибки SMB",
                    severity="warning",
                    cause="Системный журнал содержит ошибки поставщиков Srv, SmbClient или служб SMB.",
                    recommendation="Откройте «Просмотр событий → Журналы Windows → Система» и изучите ошибки SMB. Часто помогают проверка сети, учётных данных и перезапуск службы Server.",
                    evidence="; ".join(parts),
                    details=[
                        f"{item.get('provider')} (ID {item.get('id')}): {str(item.get('message') or '')[:240]}"
                        for item in errors[:5]
                    ],
                )
            ]
        return [
            DiagnosticFinding(
                id="smb_events",
                category="Журналы Windows",
                title="Ошибок SMB в системном журнале нет",
                severity="ok",
                cause="",
                recommendation="",
                evidence=f"За последние {int(events.get('hours') or 24)} ч ошибок SMB не найдено.",
            )
        ]

    def _peer_findings(self, peers: list[NetworkHost]) -> list[DiagnosticFinding]:
        if not peers:
            return [
                DiagnosticFinding(
                    id="peers",
                    category="Другие компьютеры",
                    title="Другие компьютеры в сети не проверены",
                    severity="info",
                    cause="Поиск не нашёл доступных для проверки компьютеров или ещё не выполнялся.",
                    recommendation="Откройте раздел «Поиск компьютеров» и обновите список. Убедитесь, что на других компьютерах включены сетевое обнаружение и общий доступ.",
                    evidence="Список обнаруженных компьютеров пуст.",
                )
            ]
        reachable = [h for h in peers if h.reachable or h.smb_open]
        smb_hosts = [h for h in peers if h.smb_open]
        if reachable:
            names = ", ".join(f"{h.display_name} ({h.ip})" for h in reachable[:4])
            more = f" и ещё {len(reachable) - 4}" if len(reachable) > 4 else ""
            return [
                DiagnosticFinding(
                    id="peers",
                    category="Другие компьютеры",
                    title="Другие компьютеры доступны в сети",
                    severity="ok",
                    cause="",
                    recommendation="",
                    evidence=f"Доступно {len(reachable)} из {len(peers)}; SMB открыт у {len(smb_hosts)}: {names}{more}.",
                )
            ]
        return [
            DiagnosticFinding(
                id="peers",
                category="Другие компьютеры",
                title="Ни один из найденных компьютеров не отвечает",
                severity="warning",
                cause="Устройства есть в списке, но не отвечают на ping/SMB. Возможно, они выключены, находятся в другой подсети или блокируют обнаружение.",
                recommendation="Проверьте питание и подключение других компьютеров, их сетевой профиль и брандмауэр. Повторите поиск.",
                evidence=f"Проверено компьютеров: {len(peers)}; доступных: 0.",
            )
        ]

    def _share_findings(self) -> list[DiagnosticFinding]:
        records = self.share_manager.state.managed_share_list()
        if not records:
            return [
                DiagnosticFinding(
                    id="shares",
                    category="Общие папки",
                    title="Опубликованных программой папок пока нет",
                    severity="info",
                    cause="Раздел «Мои папки» ещё не использовался.",
                    recommendation="Если нужно открыть доступ к папке, используйте мастер в разделе «Мои папки».",
                    evidence="Управляемых общих ресурсов нет.",
                )
            ]
        findings: list[DiagnosticFinding] = []
        for record in records:
            try:
                result = self.share_manager.test_share(record.name)
            except Exception as exc:
                findings.append(
                    DiagnosticFinding(
                        id=f"share_{record.name.casefold()}",
                        category="Общие папки",
                        title=f"Не удалось проверить ресурс «{record.name}»",
                        severity="warning",
                        cause="Проверка доступности общей папки завершилась ошибкой.",
                        recommendation="Откройте раздел «Мои папки» и выполните проверку ресурса ещё раз.",
                        evidence=getattr(exc, "message", str(exc))[:300],
                    )
                )
                continue
            if not result.get("exists"):
                findings.append(
                    DiagnosticFinding(
                        id=f"share_{record.name.casefold()}",
                        category="Общие папки",
                        title=f"Ресурс «{record.name}» отсутствует в Windows",
                        severity="critical",
                        cause="Общий доступ был удалён вне программы или не создался.",
                        recommendation="Откройте «Мои папки», удалите устаревшую запись и опубликуйте папку заново.",
                        evidence=f"Ожидался путь: {self.share_manager.unc_for(record)}",
                    )
                )
            elif not result.get("path_exists"):
                findings.append(
                    DiagnosticFinding(
                        id=f"share_{record.name.casefold()}",
                        category="Общие папки",
                        title=f"Папка ресурса «{record.name}» не найдена",
                        severity="critical",
                        cause="Папка, на которую указывает общий ресурс, была перемещена или удалена.",
                        recommendation="Верните папку на прежнее место, измените путь ресурса в Windows или удалите ресурс.",
                        evidence=f"Путь: {record.path}",
                    )
                )
            elif not result.get("accessible"):
                findings.append(
                    DiagnosticFinding(
                        id=f"share_{record.name.casefold()}",
                        category="Общие папки",
                        title=f"Ресурс «{record.name}» не открывается по локальному UNC-пути",
                        severity="warning",
                        cause="SMB-ресурс существует, но Windows не смогла открыть его через \\\\127.0.0.1. Причина может быть в правах, службе или брандмауэре.",
                        recommendation="Проверьте права выбранных пользователей, службу Server и правила брандмауэра. При необходимости измените разрешения ресурса.",
                        evidence=f"{result.get('unc') or self.share_manager.unc_for(record)} не открывается. {str(result.get('error') or '')[:200]}",
                    )
                )
            else:
                findings.append(
                    DiagnosticFinding(
                        id=f"share_{record.name.casefold()}",
                        category="Общие папки",
                        title=f"Ресурс «{record.name}» доступен",
                        severity="ok",
                        cause="",
                        recommendation="",
                        evidence=f"{result.get('unc') or self.share_manager.unc_for(record)} — {self.share_manager.access_label(record.access)} для {len(record.principals)} учётных записей.",
                    )
                )
        return findings
