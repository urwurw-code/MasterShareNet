from __future__ import annotations

import copy
import json

import pytest

from msn.backup.manager import BackupManager
from msn.config.defaults import BACKUP_SCHEMA
from msn.config.paths import AppPaths
from msn.core.errors import BackupError
from msn.core.models import ShareRecord
from msn.core.state import StateStore
from tests.builders import FakeInspector, make_inspection, make_share


class BackupInspector(FakeInspector):
    def list_shares(self):
        return [
            {
                "name": "Existing",
                "path": r"C:\Existing",
                "description": "Existing third-party share",
                "access": [{"account": "Everyone", "access_right": "Read", "access_type": "Allow"}],
                "path_exists": True,
                "acl_sddl": "O:BAG:BAD:(A;;0x1200a9;;;WD)",
                "acl_error": "",
            }
        ]


@pytest.fixture
def env(tmp_path):
    paths = AppPaths(tmp_path / "data").ensure()
    state = StateStore(paths.state_file)
    state.save_share(make_share("Docs"))
    state.add_created_account("netuser", "S-1-5-21-1-2-3-1000")
    inspector = BackupInspector(make_inspection(category="Public"))
    manager = BackupManager(paths, inspector, state)
    return manager, state, paths, inspector


def test_create_backup_contains_all_required_sections(env) -> None:
    manager, state, paths, inspector = env
    snapshot = manager.create("Тестовая копия")
    assert snapshot["schema"] == BACKUP_SCHEMA
    assert snapshot["id"]
    assert snapshot["description"] == "Тестовая копия"
    assert snapshot["computer"] == "TESTPC"
    assert snapshot["app_version"]
    adapters = snapshot["adapters"]
    assert len(adapters) == 1
    assert adapters[0]["ipv4"] == "192.168.1.10"
    assert adapters[0]["subnet_mask"] == "255.255.255.0"
    assert adapters[0]["gateways"] == ["192.168.1.1"]
    assert adapters[0]["dns_servers"] == ["192.168.1.1"]
    assert adapters[0]["network_category"] == "Public"
    assert snapshot["services"]["LanmanServer"]["status"] == "Running"
    assert snapshot["services"]["LanmanServer"]["start_type"] == "Automatic"
    assert snapshot["smb"]["enable_smb2"] is True
    assert len(snapshot["firewall"]["group_rules"]) == 2
    assert len(snapshot["firewall"]["own_rules"]) == 1
    assert snapshot["managed_shares"][0]["name"] == "Docs"
    assert snapshot["managed_shares"][0]["principals"] == ["TESTPC\\User"]
    assert snapshot["shares"][0]["name"] == "Existing"
    assert snapshot["shares"][0]["acl_sddl"].startswith("O:BA")
    assert snapshot["created_accounts"][0]["name"] == "netuser"
    assert snapshot["passwords_included"] is False
    path = paths.backups_dir / f"backup_{snapshot['id']}.json"
    assert path.is_file()
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["id"] == snapshot["id"]


def test_backup_does_not_store_passwords(env) -> None:
    manager, state, paths, _inspector = env
    snapshot = manager.create("Проверка секретов")
    text = json.dumps(snapshot, ensure_ascii=False).casefold()
    assert "credentialblob" not in text
    assert "neverlogme" not in text
    assert snapshot["passwords_included"] is False


def test_validate_backup_rejects_wrong_schema_and_missing_sections() -> None:
    with pytest.raises(BackupError):
        BackupManager.validate_backup([])
    with pytest.raises(BackupError):
        BackupManager.validate_backup({"schema": "other"})
    minimal = {
        "schema": BACKUP_SCHEMA,
        "created_at": "2026-01-01T00:00:00+00:00",
        "adapters": [],
        "services": {},
        "firewall": {},
        "managed_shares": [],
    }
    validated = BackupManager.validate_backup(minimal)
    assert validated["schema"] == BACKUP_SCHEMA
    for key in ("adapters", "services", "firewall", "managed_shares"):
        broken = copy.deepcopy(minimal)
        broken.pop(key)
        with pytest.raises(BackupError):
            BackupManager.validate_backup(broken)
    broken = copy.deepcopy(minimal)
    broken["adapters"] = {}
    with pytest.raises(BackupError):
        BackupManager.validate_backup(broken)


def test_validate_backup_accepts_pre_rename_schema() -> None:
    """Копия, созданная до переименования MastrNet → MSN, остаётся читаемой."""
    legacy = {
        "schema": "mastrnet.backup.v1",
        "created_at": "2025-12-25T00:00:00+00:00",
        "adapters": [],
        "services": {},
        "firewall": {},
        "managed_shares": [],
    }
    validated = BackupManager.validate_backup(legacy)
    assert validated["schema"] == BACKUP_SCHEMA


def test_validate_backup_drops_unknown_fields_and_untrusted_ntfs_managed() -> None:
    raw = {
        "schema": BACKUP_SCHEMA,
        "created_at": "2026-01-01T00:00:00+00:00",
        "password": "must-be-dropped",
        "adapters": [
            {"interface_index": "bad", "name": "ignored"},
            {
                "interface_index": 7, "name": "Ethernet", "ipv4": "192.168.1.10",
                "network_category": "Private", "gateways": ["192.168.1.1"],
                "dns_servers": ["192.168.1.1"],
            },
        ],
        "services": {
            "LanmanServer": {"status": "Running", "start_type": "Automatic"},
            "UnknownService": {"status": "Running", "start_type": "Automatic"},
            "fdPHost": {"status": "bad", "start_type": "bad"},
        },
        "firewall": {
            "group_rules": [{"name": "NETDIS-X", "enabled": True}, {"name": "", "enabled": True}],
            "own_rules": [
                {"name": "MSN-SMB-TCP445-In", "enabled": True},
                {"name": "Hack-Arbitrary", "enabled": True},
            ],
        },
        "managed_shares": [
            {
                "name": "Docs", "path": r"C:\Shared\Docs", "access": "read",
                "principals": ["TESTPC\\User"], "description": "Docs",
                "ntfs_managed": [{"principal": "Everyone", "rights": 0x1F01FF}],
                "unknown": "ignored",
            }
        ],
        "shares": [{"name": "Existing", "access": [], "acl_sddl": "x", "password": "drop"}],
        "created_accounts": ["netuser", {"name": "bad/name"}, {"sid": "no-name"}],
    }
    validated = BackupManager.validate_backup(raw)
    assert "password" not in validated
    assert "services" in validated and "UnknownService" not in validated["services"]
    assert validated["services"]["fdPHost"] == {"status": "Stopped", "start_type": "Manual"}
    assert validated["firewall"]["own_rules"] == [{"name": "MSN-SMB-TCP445-In", "enabled": True}]
    assert validated["managed_shares"][0]["ntfs_managed"] == []
    assert validated["managed_shares"][0]["access"] == "read"
    assert "unknown" not in validated["managed_shares"][0]
    assert "password" not in validated["shares"][0]
    assert [a["name"] for a in validated["created_accounts"]] == ["netuser"]
    assert len(validated["adapters"]) == 1
    assert validated["passwords_included"] is False


def test_validate_backup_rejects_bad_managed_shares() -> None:
    base = {
        "schema": BACKUP_SCHEMA,
        "created_at": "x",
        "adapters": [],
        "services": {},
        "firewall": {},
        "managed_shares": [],
    }
    cases = [
        "not-a-dict",
        {"name": "bad/name", "path": r"C:\Docs", "access": "read", "principals": ["A"]},
        {"name": "Docs", "path": "relative", "access": "read", "principals": ["A"]},
        {"name": "Docs", "path": r"C:\Docs", "access": "write", "principals": ["A"]},
        {"name": "Docs", "path": r"C:\Docs", "access": "read", "principals": []},
    ]
    for item in cases:
        raw = dict(base, managed_shares=[item])
        with pytest.raises(BackupError):
            BackupManager.validate_backup(raw)
    duplicate = {
        "name": "Docs", "path": r"C:\Docs", "access": "read", "principals": ["A"],
    }
    raw = dict(base, managed_shares=[duplicate, dict(duplicate, name="Docs2")])
    with pytest.raises(BackupError):
        BackupManager.validate_backup(raw)


def test_list_export_import_and_export_current(env, tmp_path) -> None:
    manager, state, paths, inspector = env
    first = manager.create("Первая копия")
    second = manager.create("Вторая копия")
    listed = manager.list_backups()
    assert {item["id"] for item in listed} == {first["id"], second["id"]}
    assert all(item["managed_count"] == 1 for item in listed)
    exported = manager.export_backup(first["id"], tmp_path / "exported")
    assert exported.suffix == ".json"
    data = json.loads(exported.read_text(encoding="utf-8"))
    assert data["description"] == "Первая копия"
    imported = manager.import_backup(exported)
    assert imported["id"] != first["id"]
    assert imported["description"].startswith("Импорт:")
    assert imported["created_at"]
    assert len(manager.list_backups()) == 3
    current = manager.export_current(tmp_path / "current.json")
    current_data = json.loads(current.read_text(encoding="utf-8"))
    assert current_data["schema"] == BACKUP_SCHEMA
    assert current_data["description"] == "Экспорт конфигурации"
    assert current_data["managed_shares"][0]["name"] == "Docs"


def test_import_rejects_invalid_file(env, tmp_path) -> None:
    manager, _state, _paths, _inspector = env
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(BackupError):
        manager.import_backup(bad)
    bad.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
    with pytest.raises(BackupError):
        manager.import_backup(bad)
    with pytest.raises(BackupError):
        manager.load("../../outside")


def test_load_rejects_path_traversal(env) -> None:
    manager, state, paths, inspector = env
    with pytest.raises(BackupError):
        manager.load("../state")
    with pytest.raises(BackupError):
        manager.load("x")
