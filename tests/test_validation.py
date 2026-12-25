from __future__ import annotations

import os

import pytest

from mastrnet.core.errors import ValidationError
from mastrnet.security.validation import (
    ensure_safe_principals_for_access,
    normalize_host,
    validate_drive_letter,
    validate_local_username,
    validate_password_strength,
    validate_publish_folder,
    validate_share_access,
    validate_share_name,
)


@pytest.mark.parametrize(
    "name",
    ["Shared", "Общая папка", "Docs_2026", "A-1.test", "x"],
)
def test_valid_share_names(name: str) -> None:
    assert validate_share_name(f"  {name}  ") == name.strip()


@pytest.mark.parametrize(
    "name",
    ["", " ", "bad/name", "bad\\name", "bad:name", "bad*name", "name$", "name.", "-bad",
     "a" * 81, "IPC$"],
)
def test_invalid_share_names(name: str) -> None:
    with pytest.raises(ValidationError):
        validate_share_name(name)


def test_share_name_rejects_dot_only() -> None:
    with pytest.raises(ValidationError):
        validate_share_name("..")


@pytest.mark.parametrize("value,expected", [("", ""), ("z", "Z:"), ("Z:", "Z:"), (" X ", "X:")])
def test_drive_validation_valid(value: str, expected: str) -> None:
    assert validate_drive_letter(value) == expected


@pytest.mark.parametrize("value", ["C:", "A:", "B:", "AB:", "1:", "Z:\\", "Я:"])
def test_drive_validation_invalid(value: str) -> None:
    with pytest.raises(ValidationError):
        validate_drive_letter(value)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("PC-NAME", "PC-NAME"),
        ("pc.lan", "pc.lan"),
        ("192.168.1.100", "192.168.1.100"),
        ("\\\\SERVER\\Shared", "SERVER"),
        ("server/share", "server"),
        ("  server  ", "server"),
    ],
)
def test_normalize_host_valid(value: str, expected: str) -> None:
    assert normalize_host(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "PC:445", "bad_host", "-bad", "bad-", "127.0.0.1", "0.0.0.0", "224.0.0.1",
     "300.1.1.1", "999.999.999.999", "::1", "a" * 260],
)
def test_normalize_host_invalid(value: str) -> None:
    with pytest.raises(ValidationError):
        normalize_host(value)


@pytest.mark.parametrize("value", ["netuser", "Иван_1", "user.name", "a-b", "User123"])
def test_username_valid(value: str) -> None:
    assert validate_local_username(value) == value


@pytest.mark.parametrize(
    "value",
    ["", "a" * 21, "bad:name", "bad/name", "bad@name", "123456", "name."],
)
def test_username_invalid(value: str) -> None:
    with pytest.raises(ValidationError):
        validate_local_username(value)


def test_password_strength() -> None:
    validate_password_strength("user", "StrongPass1!x")
    for bad in ("short1A!", "alllowercase1", "USERNAME1!A", "aaaaaaaaa1"):
        with pytest.raises(ValidationError):
            validate_password_strength("username", bad)


def test_share_access_values() -> None:
    assert validate_share_access("READ") == "read"
    assert validate_share_access(" full ") == "full"
    with pytest.raises(ValidationError):
        validate_share_access("write")


def test_dangerous_principals_cannot_write() -> None:
    everyone = [{"name": "Все", "sid": "S-1-1-0"}]
    ensure_safe_principals_for_access(everyone, "read")  # чтение разрешено
    with pytest.raises(ValidationError):
        ensure_safe_principals_for_access(everyone, "change")
    with pytest.raises(ValidationError):
        ensure_safe_principals_for_access(everyone, "full")
    guests = [{"name": "BUILTIN\\Гости", "sid": "S-1-5-32-546"}]
    with pytest.raises(ValidationError):
        ensure_safe_principals_for_access(guests, "change")
    normal = [{"name": "TESTPC\\User", "sid": "S-1-5-21-1-2-3-1000"}]
    ensure_safe_principals_for_access(normal, "full")


@pytest.fixture
def fake_system(monkeypatch, tmp_path):
    """Подменяет системные каталоги во временном дереве.

    Корень реального диска и C:\\Users остаются фактическими: тест не должен
    пытаться создать каталоги в системных местах.
    """
    windows = tmp_path / "Windows"
    program_files = tmp_path / "Program Files"
    program_data = tmp_path / "ProgramData"
    profile = tmp_path / "Profiles" / "alice"
    local_app = profile / "AppData" / "Local"
    roaming = profile / "AppData" / "Roaming"
    work = tmp_path / "Work" / "Shared"
    docs = profile / "Documents" / "Shared"
    for path in (windows / "System32", program_files / "App", program_data / "App",
                 local_app, roaming, work, docs):
        path.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("SystemRoot", str(windows))
    monkeypatch.setenv("ProgramFiles", str(program_files))
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path / "Program Files (x86)"))
    monkeypatch.setenv("ProgramData", str(program_data))
    monkeypatch.setenv("USERPROFILE", str(profile))
    monkeypatch.setenv("LOCALAPPDATA", str(local_app))
    monkeypatch.setenv("APPDATA", str(roaming))
    return {
        "windows": windows,
        "program_files": program_files,
        "program_data": program_data,
        "profile": profile,
        "local_app": local_app,
        "work": work,
        "docs": docs,
    }


def test_publish_folder_allows_regular_and_documents_folder(fake_system) -> None:
    assert validate_publish_folder(fake_system["work"]) == str(fake_system["work"].resolve())
    # Типичный сценарий пользователя: папка внутри Documents под профилем.
    assert validate_publish_folder(fake_system["docs"]) == str(fake_system["docs"].resolve())


@pytest.mark.parametrize("key", ["windows", "program_files", "program_data", "local_app", "profile"])
def test_publish_folder_blocks_system_locations(fake_system, key: str) -> None:
    with pytest.raises(ValidationError):
        validate_publish_folder(fake_system[key])


def test_publish_folder_blocks_subfolders_of_system_dirs(fake_system) -> None:
    with pytest.raises(ValidationError):
        validate_publish_folder(fake_system["windows"] / "System32")
    with pytest.raises(ValidationError):
        validate_publish_folder(fake_system["program_files"] / "App")
    with pytest.raises(ValidationError):
        validate_publish_folder(fake_system["program_data"] / "App")


def test_publish_folder_blocks_appdata(fake_system) -> None:
    appdata = fake_system["profile"] / "AppData" / "Local" / "Temp"
    appdata.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValidationError):
        validate_publish_folder(appdata)


def test_publish_folder_rejects_relative_missing_file_and_network(fake_system) -> None:
    with pytest.raises(ValidationError):
        validate_publish_folder("relative\\folder")
    with pytest.raises(ValidationError):
        validate_publish_folder(fake_system["work"] / "missing")
    file_path = fake_system["work"] / "file.txt"
    file_path.write_text("x", encoding="utf-8")
    with pytest.raises(ValidationError):
        validate_publish_folder(file_path)
    with pytest.raises(ValidationError):
        validate_publish_folder(r"\\server\share")


@pytest.mark.skipif(os.name != "nt", reason="Проверка системных путей Windows")
def test_publish_folder_blocks_real_drive_root() -> None:
    system_drive = os.environ.get("SystemDrive", "C:") + "\\"
    with pytest.raises(ValidationError):
        validate_publish_folder(system_drive)
