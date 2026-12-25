"""Бережные сетевые проверки: DNS, ICMP, TCP-порт и доступность UNC."""

from __future__ import annotations

import ipaddress
import os
import socket
import subprocess
from dataclasses import dataclass

from mastrnet.config.defaults import PROBE_TIMEOUT, SMB_PORT
from mastrnet.core.errors import ValidationError
from mastrnet.security.validation import normalize_host

CREATE_NO_WINDOW = 0x08000000


def resolve_ipv4(host: str) -> str | None:
    """Возвращает IPv4-адрес имени/адреса или None, если имя не разрешилось."""
    try:
        infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        return None
    for info in infos:
        try:
            return str(info[4][0])
        except (IndexError, TypeError):
            continue
    return None


def tcp_open(host: str, port: int, timeout: float = PROBE_TIMEOUT) -> bool:
    """Одна попытка TCP-подключения. Не используется для сканирования портов."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except (OSError, TimeoutError, ValueError):
        return False


def ping_host(host: str, timeout_ms: int = 800) -> bool:
    """Один ICMP-запрос штатной утилитой Windows ping."""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(
            ["ping.exe", "-n", "1", "-w", str(int(timeout_ms)), host],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=max(2.0, timeout_ms / 1000.0 + 1.5),
            creationflags=CREATE_NO_WINDOW,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


@dataclass
class HostCheck:
    host: str
    ip: str = ""
    name: str = ""
    reachable: bool = False
    ping_ok: bool = False
    smb_open: bool = False
    error: str = ""

    @property
    def summary(self) -> str:
        if not self.ip:
            return self.error or "Не удалось определить IP-адрес."
        if self.smb_open:
            return "Компьютер доступен, порт SMB 445 открыт."
        if self.ping_ok:
            return "Компьютер отвечает на ping, но SMB (TCP 445) недоступен."
        return "Компьютер не отвечает. Возможно, он выключен или блокирует запросы."


def check_host(value: str) -> HostCheck:
    """Проверяет имя/IP: разрешение имени, ping, TCP 445."""
    host = normalize_host(value)
    result = HostCheck(host=host)
    try:
        ipaddress.IPv4Address(host)
        result.ip = host
    except ipaddress.AddressValueError:
        ip = resolve_ipv4(host)
        if not ip:
            result.error = (
                "Не удалось разрешить имя компьютера. Проверьте имя или введите IP-адрес."
            )
            return result
        result.ip = ip
    result.ping_ok = ping_host(result.ip)
    result.smb_open = tcp_open(result.ip, SMB_PORT)
    result.reachable = result.ping_ok or result.smb_open
    try:
        result.name = socket.gethostbyaddr(result.ip)[0]
    except OSError:
        result.name = ""
    return result


def unc_accessible(unc: str) -> bool:
    """Проверяет доступность UNC-папки от имени текущего пользователя Windows.

    Операция может блокироваться при недоступном сервере, поэтому интерфейс
    вызывает её только в фоновом потоке.
    """
    try:
        return os.path.isdir(unc)
    except OSError:
        return False


def unique_ips(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
