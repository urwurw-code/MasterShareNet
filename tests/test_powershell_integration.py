"""Интеграционные проверки реальных сценариев PowerShell (только чтение)."""

from __future__ import annotations

import os

import pytest

from mastrnet.core.models import SystemInspection
from mastrnet.core.powershell import PowerShellRunner

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell доступен только в Windows")


@pytest.fixture(scope="module")
def runner() -> PowerShellRunner:
    return PowerShellRunner()


def test_inspect_script_returns_real_structure(runner: PowerShellRunner) -> None:
    raw = runner.run_script("inspect.ps1", timeout=40)
    assert raw["hostname"]
    assert isinstance(raw["adapters"], list)
    for adapter in raw["adapters"]:
        assert "interface_index" in adapter
        assert "ipv4" in adapter
    assert "LanmanServer" in raw["services"]
    # Get-SmbServerConfiguration может быть недоступна без прав администратора;
    # в этом случае сценарий корректно возвращает available=False и текст ошибки.
    assert "enable_smb2" in raw["smb"] or raw["smb"].get("available") is False
    assert "profiles" in raw["firewall"]
    inspection = SystemInspection.from_raw(raw)
    assert inspection.hostname == raw["hostname"]
    assert inspection.primary_adapter is not None or not inspection.adapters


def test_share_list_and_principals_read_only(runner: PowerShellRunner) -> None:
    shares = runner.run_script("share_list.ps1", timeout=40)
    assert isinstance(shares.get("shares"), list)
    principals = runner.run_script("principals.ps1", timeout=30)
    assert principals["current_user"]
    assert isinstance(principals["users"], list)
    resolved = runner.run_script(
        "resolve_principals.ps1", {"principals": [principals["current_user"]]}, timeout=30
    )
    assert resolved["resolved"][0]["name"] == principals["current_user"]
    assert resolved["resolved"][0]["sid"].startswith("S-1-")
    missing = runner.run_script(
        "resolve_principals.ps1", {"principals": ["NoSuchPrincipalXYZ123"]}, timeout=30
    )
    assert missing["resolved"] == [] or missing["errors"]


def test_smb_events_script_does_not_fail_when_log_empty(runner: PowerShellRunner) -> None:
    events = runner.run_script("smb_events.ps1", {"hours": 24}, timeout=30)
    assert events["available"] is True
    assert isinstance(events["errors"], list)
