from __future__ import annotations

from types import SimpleNamespace

import pytest

from mastrnet.core.errors import ValidationError
from mastrnet.core.operations import Operations, formatted_date
from mastrnet.core.state import StateStore, now_iso
from tests.builders import FakeInspector, make_inspection


def make_ops(inspection=None, **extra):
    ctx = SimpleNamespace(inspector=FakeInspector(inspection or make_inspection()), **extra)
    return Operations(ctx)


def test_computer_setup_preview_lists_safe_changes() -> None:
    ops = make_ops(make_inspection(category="Public", smb1=True))
    plan = ops.preview_computer_setup(
        7, make_private=True, enable_discovery=True, enable_file_sharing=True
    )
    assert plan.title == "Настройка этого компьютера"
    assert plan.what and plan.why and plan.expected
    text = " ".join(plan.changes)
    assert "Частная сеть" in text
    assert "SMB 2/3" in text
    assert "MastrNet-SMB-TCP445-In" in text
    assert "локальной подсети" in text
    assert any("SMBv1" in item for item in plan.warnings)
    assert any("подтверждения" in plan.backup_note or "резервная" in plan.backup_note.casefold() for _ in [0])


def test_computer_setup_preview_without_private_warns_about_public_profile() -> None:
    ops = make_ops(make_inspection(category="Public"))
    plan = ops.preview_computer_setup(
        7, make_private=False, enable_discovery=True, enable_file_sharing=False
    )
    assert any("остаётся общедоступной" in warning for warning in plan.warnings)
    assert not any("Профиль сети" in change for change in plan.changes)


def test_computer_setup_preview_validates_input() -> None:
    ops = make_ops()
    with pytest.raises(ValidationError):
        ops.preview_computer_setup(7, make_private=False, enable_discovery=False, enable_file_sharing=False)
    with pytest.raises(ValidationError):
        ops.preview_computer_setup(999, make_private=True, enable_discovery=False, enable_file_sharing=False)
    domain_ops = make_ops(make_inspection(category="DomainAuthenticated"))
    with pytest.raises(ValidationError):
        domain_ops.preview_computer_setup(7, make_private=True, enable_discovery=False, enable_file_sharing=False)
    domain_plan = domain_ops.preview_computer_setup(
        7, make_private=False, enable_discovery=True, enable_file_sharing=False
    )
    assert domain_plan.changes


def test_computer_setup_preview_marks_already_private_as_noop() -> None:
    ops = make_ops(make_inspection(category="Private"))
    plan = ops.preview_computer_setup(
        7, make_private=True, enable_discovery=False, enable_file_sharing=False
    )
    assert "уже частный" in " ".join(plan.changes)


@pytest.mark.parametrize("action", list(Operations.FIX_TITLES))
def test_all_fix_previews_have_required_sections(action: str) -> None:
    text = action
    inspection = make_inspection(category="Public", smb1=True, smb2=False)
    plan = make_ops(inspection).preview_fix(text, 7)
    assert plan.title == Operations.FIX_TITLES[action]
    assert plan.what and plan.why and plan.changes and plan.expected
    assert plan.confirm_label == "Исправить автоматически"


def test_fix_previews_specific_actions() -> None:
    ops = make_ops(make_inspection(category="Public", smb1=True, smb2=False))
    private = ops.preview_fix("set_private", 7)
    assert "Частная сеть" in " ".join(private.changes)
    assert any("только" in w.casefold() and "доверен" in w.casefold() for w in private.warnings)
    smb2 = ops.preview_fix("enable_smb2", 7)
    assert any("SMBv1 не изменяется" in c for c in smb2.changes)
    smb1 = ops.preview_fix("disable_smb1", 7)
    assert any("SMBv1" in w for w in smb1.warnings)
    sharing = ops.preview_fix("enable_file_sharing", 7)
    assert any("TCP 445" in c for c in sharing.changes)
    assert any("брандмауэр" in c.casefold() for c in sharing.changes)
    discovery = ops.preview_fix("enable_discovery", 7)
    assert any("частного профиля" in c for c in discovery.changes)
    profiles = ops.preview_fix("enable_firewall_profiles", 7)
    assert any("Domain, Private и Public" in c for c in profiles.changes)
    with pytest.raises(ValidationError):
        ops.preview_fix("format_disk", 7)


def test_set_private_fix_rejects_domain_network() -> None:
    ops = make_ops(make_inspection(category="DomainAuthenticated"))
    with pytest.raises(ValidationError):
        ops.preview_fix("set_private", 7)


def test_change_and_warning_translation() -> None:
    tr = Operations._translate_change
    assert "SMB 2/3" in tr("smb2_enabled")
    assert "SMBv1" in tr("smb2_enabled")
    assert "SMBv1 отключён" in tr("smb1_disabled")
    assert "TCP 445" in tr("firewall_own_rule_created")
    assert "локальная подсеть" in tr("firewall_own_rule_created")
    assert "3" in tr("firewall_discovery_rules:3")
    assert "LanmanServer" in tr("service_started:LanmanServer")
    assert "Автоматически" in tr("service_starttype:LanmanServer=Automatic")
    assert "Private" in tr("firewall_profile_enabled:Private")
    warning = Operations._translate_warning("SMBv1 is currently enabled. The program does not change it automatically.")
    assert "SMBv1" in warning and "не включает" in warning
    assert "службу" in Operations._translate_warning("Could not start FDResPub: denied").casefold()


def test_formatted_date() -> None:
    assert formatted_date("2026-12-25T02:05:02+04:00").startswith("25.12.2026")
    assert formatted_date("bad") == "bad"
    assert formatted_date("") == "без даты"


class FakeBackup:
    def __init__(self, data):
        self.data = data
        self.requested = []

    def load(self, backup_id):
        self.requested.append(backup_id)
        return self.data


def test_restore_preview_explains_scope_and_irreversible_accounts(tmp_path) -> None:
    state = StateStore(tmp_path / "state.json")
    state.add_created_account("ephemeral")
    backup_data = {
        "created_at": "2026-01-02T10:00:00+00:00",
        "computer": "TESTPC",
        "adapters": [
            {"interface_index": 7, "name": "Ethernet", "network_category": "Private"},
        ],
        "services": {
            "LanmanServer": {"start_type": "Automatic", "status": "Running"},
            "FDResPub": {"start_type": "Manual", "status": "Stopped"},
        },
        "firewall": {"group_rules": [], "own_rules": []},
        "managed_shares": [
            {"name": "Docs", "path": r"C:\Docs", "access": "read", "principals": ["A"]}
        ],
        "created_accounts": [{"name": "saved_user"}],
    }
    backup = FakeBackup(backup_data)
    ops = make_ops(state=state, backup=backup)
    plan = ops.preview_restore_backup("backup-123")
    assert backup.requested == ["backup-123"]
    assert "Восстановление из копии" in plan.title
    text = " ".join(plan.changes + plan.warnings)
    assert "Private" in text
    assert "LanmanServer" in text
    assert "Docs" in text
    assert "ephemeral" in text
    assert "saved_user" in " ".join(plan.warnings)
    assert "IP-адреса" in " ".join(plan.warnings)
    assert "не через «Мастер сети»" in " ".join(plan.warnings)
    assert "не удаляются" in " ".join(plan.changes + plan.warnings)
    assert plan.confirm_label == "Восстановить настройки"
