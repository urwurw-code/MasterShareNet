"""Проверка пользовательского ввода и ограничения безопасности."""

from __future__ import annotations

import ipaddress
import os
import re
import stat
from pathlib import Path
from typing import Iterable

from mastrnet.config.defaults import (
    DANGEROUS_WRITE_SIDS,
    LOCAL_USERNAME_MAX,
    MIN_PASSWORD_LENGTH,
    SHARE_NAME_MAX,
)
from mastrnet.core.errors import ValidationError

_SHARE_NAME_RE = re.compile(r"^[\w .-]+$", re.UNICODE)
_HOST_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
_USERNAME_BAD = set('"/\\[]:;|=,+*?<>@')
_DRIVE_RE = re.compile(r"^[D-Z]:$")


def normalize_share_name(name: str) -> str:
    return (name or "").strip()


def validate_share_name(name: str) -> str:
    name = normalize_share_name(name)
    if not name:
        raise ValidationError("Укажите имя сетевого ресурса.")
    if len(name) > SHARE_NAME_MAX:
        raise ValidationError(f"Имя ресурса не должно превышать {SHARE_NAME_MAX} символов.")
    if name in (".", "..") or name.endswith((".", " ")):
        raise ValidationError("Имя ресурса не может заканчиваться точкой или пробелом.")
    if name.endswith("$"):
        raise ValidationError(
            "Имена, заканчивающиеся на «$», зарезервированы Windows для скрытых "
            "административных ресурсов."
        )
    if not _SHARE_NAME_RE.match(name):
        raise ValidationError(
            "Имя ресурса может содержать буквы, цифры, пробелы, точку, дефис и "
            "подчёркивание; недопустимы символы / \\ : * ? \" < > |."
        )
    if not name[0].isalnum():
        raise ValidationError("Имя ресурса должно начинаться с буквы или цифры.")
    if name.casefold() in {"ipc$", "admin$", "print$"}:
        raise ValidationError("Это системное имя зарезервировано Windows.")
    return name


def validate_share_access(access: str) -> str:
    access = (access or "").strip().lower()
    if access not in ("read", "change", "full"):
        raise ValidationError("Выберите один из уровней доступа: чтение, чтение и запись или полный доступ.")
    return access


def validate_drive_letter(drive: str) -> str:
    drive = (drive or "").strip().upper()
    if not drive:
        return ""
    if len(drive) == 1 and drive.isalpha():
        drive += ":"
    if not _DRIVE_RE.match(drive):
        raise ValidationError(
            "Буква сетевого диска должна быть латинской от D: до Z: (A:, B:, C: заняты системой)."
        )
    return drive


def normalize_host(host: str) -> str:
    """Принимает имя компьютера или IPv4; возвращает очищенное значение."""
    value = (host or "").strip()
    if not value:
        raise ValidationError("Укажите имя компьютера или IP-адрес.")
    # Пользователь может вставить UNC-путь \\server\share — берём сервер.
    value = value.lstrip("\\/").split("\\")[0].split("/")[0].strip()
    if not value:
        raise ValidationError("Укажите имя компьютера или IP-адрес.")
    if ":" in value:
        raise ValidationError(
            "Укажите имя компьютера или IPv4-адрес без порта и без IPv6."
        )
    try:
        ip = ipaddress.IPv4Address(value)
        ip_text = str(ip)
        if ip.is_loopback or ip.is_unspecified or ip.is_multicast:
            raise ValidationError("Этот IP-адрес нельзя использовать для подключения к другому компьютеру.")
        return ip_text
    except ipaddress.AddressValueError:
        pass
    if len(value) > 253:
        raise ValidationError("Слишком длинное имя компьютера.")
    # NetBIOS-имя может быть одним именем без точек; DNS — несколькими метками.
    if "." in value and value.replace(".", "").isdigit():
        # Похоже на некорректный IPv4.
        raise ValidationError("Некорректный IPv4-адрес. Проверьте четыре числа от 0 до 255.")
    labels = value.rstrip(".").split(".")
    if not labels or any(not _HOST_LABEL_RE.match(label) for label in labels):
        raise ValidationError(
            "Имя компьютера может содержать латинские буквы, цифры и дефис; "
            "метка не должна начинаться или заканчиваться дефисом."
        )
    return value.rstrip(".")


def _blocked_paths() -> tuple[list[Path], list[Path]]:
    """Возвращает (точные запрещённые пути, запрещённые поддеревья).

    Важно различать их: корень диска и корень профиля пользователя нельзя
    публиковать сами по себе, но папки внутри профиля (Documents, Desktop и
    т. п.) публиковать можно. При этом AppData и системные каталоги Windows
    запрещены вместе со всем содержимым.
    """
    env = os.environ
    system_drive = env.get("SystemDrive", "C:")
    exact_raw = [
        system_drive + "\\",
        system_drive + "\\Users",
        env.get("USERPROFILE"),
    ]
    subtree_raw = [
        env.get("SystemRoot", r"C:\Windows"),
        env.get("ProgramFiles", r"C:\Program Files"),
        env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        env.get("ProgramData", r"C:\ProgramData"),
        env.get("LOCALAPPDATA"),
        env.get("APPDATA"),
        system_drive + "\\Boot",
        system_drive + "\\Recovery",
        system_drive + "\\Windows.old",
        system_drive + "\\PerfLogs",
        system_drive + "\\$Recycle.Bin",
        system_drive + "\\System Volume Information",
    ]
    profile = env.get("USERPROFILE")
    if profile:
        subtree_raw.append(str(Path(profile) / "AppData"))
    exact: list[Path] = []
    subtrees: list[Path] = []
    for item in exact_raw:
        if not item:
            continue
        try:
            exact.append(Path(item).resolve())
        except OSError:
            continue
    for item in subtree_raw:
        if not item:
            continue
        try:
            subtrees.append(Path(item).resolve())
        except OSError:
            continue
    return exact, subtrees


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def validate_publish_folder(folder: str | os.PathLike[str]) -> str:
    """Проверяет папку для публикации и возвращает абсолютный путь.

    Запрещены системные каталоги, корень диска, корень профиля пользователя,
    каталог данных программы и точки повторной обработки (символы/стыки),
    чтобы нельзя было обойти запрет через ссылку.
    """
    text = os.fspath(folder or "").strip().strip('"')
    if not text:
        raise ValidationError("Выберите папку для публикации.")
    if text.startswith(("\\\\", "//")):
        raise ValidationError("Опубликовать можно только локальную папку, а не сетевую.")
    raw = Path(text).expanduser()
    if not raw.is_absolute():
        raise ValidationError("Укажите полный путь к локальной папке.")
    if not raw.exists():
        raise ValidationError("Папка не найдена. Проверьте путь.")
    if not raw.is_dir():
        raise ValidationError("Выбранный путь не является папкой.")
    try:
        attrs = getattr(raw.lstat(), "st_file_attributes", 0)
        if attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise ValidationError(
                "Нельзя опубликовать символическую ссылку или стык (точку повторной "
                "обработки). Выберите обычную папку."
            )
        resolved = raw.resolve(strict=True)
    except OSError as exc:
        raise ValidationError(f"Не удалось проверить папку: {exc}") from exc

    exact_roots, blocked_roots = _blocked_paths()
    # Особые системные имена на любом локальном диске.
    try:
        for part in resolved.parts:
            if part.casefold() in {"system volume information", "$recycle.bin"}:
                blocked_roots.append(resolved.parent / part)
    except Exception:
        pass
    blocked = False
    for root in exact_roots:
        if resolved == root:
            blocked = True
            break
    if not blocked:
        for root in blocked_roots:
            try:
                if resolved == root or _is_within(resolved, root):
                    blocked = True
                    break
            except ValueError:
                continue
    if blocked:
        raise ValidationError(
            "Нельзя публиковать системный каталог, корень диска, корень профиля "
            "пользователя, AppData или каталог данных Windows. Выберите отдельную папку, "
            "например C:\\Users\\Имя\\Documents\\Общая."
        )
    return str(resolved)


def validate_local_username(username: str) -> str:
    name = (username or "").strip()
    if not name:
        raise ValidationError("Укажите имя локальной учётной записи.")
    if len(name) > LOCAL_USERNAME_MAX:
        raise ValidationError(f"Имя локальной учётной записи не длиннее {LOCAL_USERNAME_MAX} символов.")
    if name.endswith(".") or name.endswith(" "):
        raise ValidationError("Имя учётной записи не может заканчиваться точкой или пробелом.")
    if any(ch in _USERNAME_BAD for ch in name) or any(ord(ch) < 32 for ch in name):
        raise ValidationError(
            'Имя учётной записи не должно содержать символы / \\ [ ] : ; | = , + * ? < > @ " и управляющие символы.'
        )
    if not any(ch.isalpha() for ch in name):
        raise ValidationError("Имя учётной записи должно содержать хотя бы одну букву.")
    return name


def validate_password_strength(username: str, password: str) -> None:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(f"Пароль должен содержать не менее {MIN_PASSWORD_LENGTH} символов.")
    if len(password) > 127:
        raise ValidationError("Пароль слишком длинный (максимум 127 символов).")
    classes = sum(
        [
            any(ch.islower() for ch in password),
            any(ch.isupper() for ch in password),
            any(ch.isdigit() for ch in password),
            any(not ch.isalnum() for ch in password),
        ]
    )
    if classes < 3:
        raise ValidationError(
            "Пароль должен содержать минимум три из четырёх типов символов: "
            "строчные, заглавные, цифры и знаки."
        )
    if username and username.casefold() in password.casefold():
        raise ValidationError("Пароль не должен содержать имя учётной записи.")


def ensure_safe_principals_for_access(
    resolved: Iterable[dict[str, object]], access: str
) -> None:
    """Не разрешает давать запись/полный доступ группам «Все» и «Гости»."""
    access = validate_share_access(access)
    if access == "read":
        return
    for principal in resolved:
        sid = str(principal.get("sid") or "")
        name = str(principal.get("name") or "")
        if sid in DANGEROUS_WRITE_SIDS or name.casefold() in {
            "everyone", "все", "guests", "гости", "anonymous logon", "анонимный вход",
        }:
            raise ValidationError(
                "Группе «Все» и «Гости» нельзя предоставлять запись или полный доступ. "
                "Выберите конкретную локальную учётную запись или группу либо установите "
                "режим «Только чтение»."
            )
