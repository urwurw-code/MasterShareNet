from __future__ import annotations

import pytest

from mastrnet.core.errors import ValidationError
from mastrnet.core.state import StateStore
from mastrnet.security.credentials import credential_target
from mastrnet.smb.connections import ConnectionManager


class DummyCredentials:
    def write(self, *args, **kwargs):
        raise AssertionError("Не должно вызываться при ошибке валидации")

    def exists(self, host: str) -> bool:
        return False

    def read(self, host: str):
        return None

    def delete(self, host: str) -> bool:
        return False


@pytest.fixture
def manager(tmp_path):
    state = StateStore(tmp_path / "state.json")
    return ConnectionManager(state, DummyCredentials(), is_admin=False)


def test_connection_requires_username_for_password(manager) -> None:
    with pytest.raises(ValidationError):
        manager.connect("192.168.1.50", "Docs", username="", password="secret")
    with pytest.raises(ValidationError):
        manager.connect("192.168.1.50", "Docs", username="user", password="", save_credential=True, auto_reconnect=False, drive="C:")


def test_auto_reconnect_with_password_requires_saving(manager) -> None:
    with pytest.raises(ValidationError):
        manager.connect(
            "192.168.1.50", "Docs", username="user", password="secret",
            save_credential=False, auto_reconnect=True,
        )
    with pytest.raises(ValidationError):
        manager.connect("192.168.1.50", "bad/share", username="user")
    with pytest.raises(ValidationError):
        manager.connect("127.0.0.1", "Docs")
    assert manager.state.connections() == []


def test_credential_target_normalization() -> None:
    assert credential_target("  \\\\SERVER\\ ") == "server"
    assert credential_target("192.168.1.50") == "192.168.1.50"
    assert credential_target("") == ""
