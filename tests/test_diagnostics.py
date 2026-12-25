from __future__ import annotations

import pytest

import mastrnet.diagnostics.engine as engine_module
from mastrnet.config.defaults import OWN_FIREWALL_RULES
from mastrnet.core.models import NetworkHost
from mastrnet.core.operations import Operations
from mastrnet.diagnostics.engine import DiagnosticEngine
from tests.builders import FakeInspector, FakeShareManager, make_inspection, make_share


@pytest.fixture(autouse=True)
def smb_port_open(monkeypatch):
    monkeypatch.setattr(engine_module, "tcp_open", lambda host, port, timeout=1.2: True)


def run_engine(
    inspection=None,
    *,
    shares=None,
    peers=None,
    include_events=False,
    events=None,
):
    inspector = FakeInspector(inspection or make_inspection(), events=events)
    share_manager = shares or FakeShareManager()
    engine = DiagnosticEngine(inspector, share_manager)
    return engine.run(
        peers=[] if peers is None else peers,
        include_events=include_events,
        collect_peers=False,
    )


def by_id(report):
    return {finding.id: finding for finding in report.findings}


def test_healthy_configuration_has_no_problems() -> None:
    report = run_engine()
    assert report.problems == []
    findings = by_id(report)
    assert findings["profile"].severity == "ok"
    assert findings["smb2"].severity == "ok"
    assert findings["smb1"].severity == "ok"
    assert findings["service_LanmanServer"].severity == "ok"
    assert findings["firewall_discovery"].severity == "ok"
    assert findings["firewall_file_sharing"].severity == "ok"
    assert findings["discovery_services"].severity == "ok"
    assert findings["smb_port"].severity == "ok"
    assert findings["shares"].severity == "info"  # ресурсов нет — это не проблема


def test_public_profile_offers_private_switch() -> None:
    report = run_engine(make_inspection(category="Public"))
    finding = by_id(report)["profile"]
    assert finding.severity == "warning"
    assert finding.fix_action == "set_private"
    assert "доверенная" in finding.recommendation.casefold()


def test_domain_profile_is_not_switched() -> None:
    report = run_engine(make_inspection(category="DomainAuthenticated"))
    finding = by_id(report)["profile"]
    assert finding.severity == "ok"
    assert finding.fix_action == ""
    assert "домен" in finding.recommendation.casefold()


def test_stopped_lanman_server_is_critical() -> None:
    report = run_engine(make_inspection(server_status="Stopped"))
    finding = by_id(report)["service_LanmanServer"]
    assert finding.severity == "critical"
    assert finding.fix_action == "start_services"
    assert "Server" in finding.title or "Сервер" in finding.title


def test_disabled_lanman_server_uses_full_sharing_fix() -> None:
    report = run_engine(make_inspection(server_status="Stopped", server_start="Disabled"))
    finding = by_id(report)["service_LanmanServer"]
    assert finding.severity == "critical"
    assert finding.fix_action == "enable_file_sharing"
    assert "disabled" in finding.cause.casefold()


def test_smb2_disabled_and_smb1_enabled() -> None:
    report = run_engine(make_inspection(smb2=False, smb1=True))
    findings = by_id(report)
    assert findings["smb2"].severity == "critical" and findings["smb2"].fix_action == "enable_smb2"
    assert findings["smb1"].severity == "warning" and findings["smb1"].fix_action == "disable_smb1"
    assert "smbv1" in findings["smb2"].recommendation.casefold()


def test_smb_port_closed_is_critical(monkeypatch) -> None:
    monkeypatch.setattr(engine_module, "tcp_open", lambda host, port, timeout=1.2: False)
    report = run_engine()
    finding = by_id(report)["smb_port"]
    assert finding.severity == "critical"
    assert finding.fix_action == "enable_file_sharing"


def test_discovery_firewall_and_services() -> None:
    report = run_engine(
        make_inspection(discovery_rules_enabled=False, discovery_services={"upnphost": "Stopped"})
    )
    findings = by_id(report)
    assert findings["firewall_discovery"].severity == "warning"
    assert findings["firewall_discovery"].fix_action == "enable_discovery"
    assert findings["discovery_services"].severity == "warning"
    assert findings["discovery_services"].fix_action == "enable_discovery"
    assert "upnphost" in findings["discovery_services"].cause
    assert findings["discovery_services"].evidence.startswith("Не запущены")


def test_file_sharing_firewall_and_own_rule() -> None:
    report = run_engine(make_inspection(file_rules_enabled=False, own_rule_enabled=False))
    finding = by_id(report)["firewall_file_sharing"]
    assert finding.severity == "warning"
    assert finding.fix_action == "enable_file_sharing"
    assert next(iter(OWN_FIREWALL_RULES)) in finding.cause
    assert "брандмауэр" in finding.recommendation.casefold()


def test_firewall_profile_disabled_is_critical() -> None:
    report = run_engine(make_inspection(profiles={"Private": False}))
    finding = by_id(report)["firewall_profiles"]
    assert finding.severity == "critical"
    assert finding.fix_action == "enable_firewall_profiles"
    assert "Private" in finding.evidence
    assert "не отключает" in finding.recommendation.casefold()


def test_firewall_unavailable_is_warning_not_crash() -> None:
    report = run_engine(make_inspection(firewall_available=False))
    finding = by_id(report)["firewall_groups"]
    assert finding.severity == "warning"
    assert finding.fix_action == ""


def test_adapter_disconnected_shortcut() -> None:
    report = run_engine(make_inspection(ipv4="", is_up=False))
    findings = by_id(report)
    assert findings["adapter"].severity == "critical"
    assert "ipv4" not in findings  # без адаптера остальные проверки не запускаются
    assert "smb_port" not in findings


def test_ipv4_and_apipa_findings() -> None:
    report = run_engine(make_inspection(ipv4="169.254.10.20"))
    finding = by_id(report)["ipv4"]
    assert finding.severity == "critical"
    assert "169.254" in finding.title
    report = run_engine(make_inspection(ipv4=""))
    finding = by_id(report)["ipv4"]
    assert finding.severity == "critical"
    assert finding.title == "Не получен IPv4-адрес"


def test_no_gateway_and_dns_are_warnings() -> None:
    inspection = make_inspection()
    inspection.primary_adapter.gateways.clear()
    inspection.primary_adapter.dns_servers.clear()
    report = run_engine(inspection)
    findings = by_id(report)
    assert findings["gateway"].severity == "warning"
    assert findings["dns"].severity == "warning"
    assert findings["gateway"].fix_action == ""


def test_peers_findings() -> None:
    report = run_engine(peers=[])
    assert by_id(report)["peers"].severity == "info"
    down = NetworkHost(name="PC2", ip="192.168.1.20", reachable=False, smb_open=False)
    report = run_engine(peers=[down])
    assert by_id(report)["peers"].severity == "warning"
    up = NetworkHost(name="PC2", ip="192.168.1.20", reachable=True, smb_open=True)
    report = run_engine(peers=[down, up])
    assert by_id(report)["peers"].severity == "ok"
    assert "PC2" in by_id(report)["peers"].evidence


def test_smb_events_findings() -> None:
    events = {
        "available": True,
        "hours": 24,
        "errors": [
            {"time": "2026-01-02T09:00:00", "provider": "Srv", "id": 551, "message": "Access denied"}
        ],
    }
    report = run_engine(events=events, include_events=True)
    finding = by_id(report)["smb_events"]
    assert finding.severity == "warning"
    assert finding.fix_action == ""
    assert "Srv" in finding.evidence and "551" in finding.evidence
    report = run_engine(events={"available": False, "errors": [], "error": "no log"}, include_events=True)
    assert by_id(report)["smb_events"].severity == "info"


@pytest.mark.parametrize(
    "test_result,severity",
    [
        ({"exists": True, "path_exists": True, "accessible": True, "unc": "\\\\TESTPC\\Docs", "error": ""}, "ok"),
        ({"exists": False, "path_exists": False, "accessible": False, "unc": "\\\\TESTPC\\Docs", "error": ""}, "critical"),
        ({"exists": True, "path_exists": False, "accessible": False, "unc": "\\\\TESTPC\\Docs", "error": ""}, "critical"),
        ({"exists": True, "path_exists": True, "accessible": False, "unc": "\\\\TESTPC\\Docs", "error": "denied"}, "warning"),
    ],
)
def test_managed_share_accessibility(test_result, severity) -> None:
    manager = FakeShareManager([make_share("Docs")], {"Docs": test_result})
    report = run_engine(shares=manager)
    finding = by_id(report)["share_docs"]
    assert finding.severity == severity
    assert finding.fix_action == ""  # для ресурсов автоматического исправления нет


def test_all_offered_fix_actions_exist_in_operations() -> None:
    report = run_engine(
        make_inspection(
            category="Public", smb2=False, smb1=True, file_rules_enabled=False,
            own_rule_enabled=False, discovery_rules_enabled=False,
            discovery_services={"upnphost": "Stopped"}, profiles={"Public": False},
        )
    )
    offered = {finding.fix_action for finding in report.problems if finding.fix_action}
    assert offered <= set(Operations.FIX_TITLES)
    assert "set_private" in offered
    assert "enable_file_sharing" in offered


def test_report_counts() -> None:
    report = run_engine(make_inspection(category="Public", smb2=False))
    assert report.critical_count >= 1
    assert report.warning_count >= 1
    assert len(report.problems) == report.critical_count + report.warning_count
