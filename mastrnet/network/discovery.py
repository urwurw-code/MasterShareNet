"""Бережное автоматическое обнаружение компьютеров в локальной сети.

Используются только штатные механизмы, не создающие высокой нагрузки:
* список «Сеть» Windows (WNetOpenEnum / сетевое обнаружение и обозреватель);
* WS-Discovery — один multicast-запрос Probe;
* NetBIOS Node Status: один широковещательный запрос и короткие unicast-запросы;
* ARP-таблица и (в глубоком режиме) один ARP-запрос SendARP на адрес подсети;
* DNS-имена (обратное разрешение — по возможности);
* одна проверка TCP 445 для найденных устройств.

Никакого перебора портов или повторяющихся «штормов» пакетов нет. Глубокий
режим ограничен 254 адресами и имеет смысл только в локальной подсети.
"""

from __future__ import annotations

import concurrent.futures
import ctypes
import ipaddress
import os
import re
import socket
import struct
import subprocess
import threading
import uuid
import xml.etree.ElementTree as ET
from ctypes import wintypes
from dataclasses import dataclass, field
from typing import Any, Callable

from mastrnet.config.defaults import (
    DISCOVERY_MAX_HOSTS,
    SMB_PORT,
)
from mastrnet.core.errors import SMBError
from mastrnet.core.models import AdapterInfo, NetworkHost
from mastrnet.network.probe import ping_host, resolve_ipv4, tcp_open

ProgressCallback = Callable[[str, int], None]

_MAC_RE = re.compile(r"([0-9a-fA-F]{2}(?:[-:][0-9a-fA-F]{2}){5})")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


@dataclass
class _Candidate:
    ip: str
    mac: str = ""
    name: str = ""
    reachable: bool = False
    sources: list[str] = field(default_factory=list)
    note: str = ""

    def add_source(self, source: str) -> None:
        if source not in self.sources:
            self.sources.append(source)


def _is_usable_ipv4(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return isinstance(ip, ipaddress.IPv4Address) and not (
        ip.is_multicast or ip.is_unspecified or ip.is_loopback or ip == ipaddress.IPv4Address("255.255.255.255")
    )


def _format_mac(raw: bytes) -> str:
    return "-".join(f"{byte:02X}" for byte in raw)


def _netbios_query_packet() -> bytes:
    """Стандартный запрос NetBIOS Node Status (NBSTAT, тип 0x21)."""
    first_level = b"*" + b"\x00" * 15
    encoded = bytearray()
    for byte in first_level:
        encoded.append(0x41 + (byte >> 4))
        encoded.append(0x41 + (byte & 0x0F))
    header = struct.pack(">HHHHHH", 0x4D4E, 0x0000, 1, 0, 0, 0)
    return header + bytes(encoded) + b"\x00" + struct.pack(">HH", 0x0021, 0x0001)


def _parse_netbios_response(data: bytes) -> str | None:
    """Извлекает имя компьютера из ответа NBSTAT. Возвращает None при ошибке."""
    try:
        if len(data) < 12:
            return None
        _, flags, qdcount, ancount, _, _ = struct.unpack(">HHHHHH", data[:12])
        if ancount < 1:
            return None
        offset = 12
        # Пропускаем секцию вопроса (если она есть).
        for _ in range(qdcount):
            while offset < len(data) and data[offset] != 0:
                if data[offset] & 0xC0 == 0xC0:
                    offset += 1
                    break
                offset += 1
            offset += 1 + 4
        # Ищем ответ типа NBSTAT (0x0021). Имя RR может быть указателем.
        for _ in range(ancount):
            if offset + 2 > len(data):
                return None
            if data[offset] & 0xC0 == 0xC0:
                offset += 2
            else:
                while offset < len(data) and data[offset] != 0:
                    offset += 1
                offset += 1
            if offset + 10 > len(data):
                return None
            rtype, rclass, ttl, rdlength = struct.unpack(">HHIH", data[offset : offset + 10])
            offset += 10
            rdata = data[offset : offset + rdlength]
            offset += rdlength
            if rtype != 0x0021 or len(rdata) < 1:
                continue
            count = rdata[0]
            entries: list[tuple[str, int, int]] = []
            cursor = 1
            for _ in range(count):
                if cursor + 18 > len(rdata):
                    break
                raw_name = rdata[cursor : cursor + 15]
                suffix = rdata[cursor + 15]
                name_flags = struct.unpack(">H", rdata[cursor + 16 : cursor + 18])[0]
                name = raw_name.split(b"\x00", 1)[0].decode("ascii", errors="ignore").strip()
                if name:
                    entries.append((name, suffix, name_flags))
                cursor += 18
            # Предпочитаем уникальное имя рабочей станции (суффикс 0x00).
            for name, suffix, name_flags in entries:
                if suffix == 0x00 and not (name_flags & 0x8000):
                    return name
            for name, suffix, name_flags in entries:
                if suffix in (0x00, 0x20) and not (name_flags & 0x8000):
                    return name
        return None
    except (struct.error, IndexError, UnicodeError, ValueError):
        return None


def netbios_name_for(ip: str, timeout: float = 0.7) -> str | None:
    """Один unicast-запрос NBSTAT к уже найденному компьютеру."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(timeout)
            sock.sendto(_netbios_query_packet(), (ip, 137))
            data, _ = sock.recvfrom(2048)
            return _parse_netbios_response(data)
    except OSError:
        return None


class NetworkDiscovery:
    def __init__(
        self,
        interface,
        *,
        share_counter: Callable[[str], list[Any]] | None = None,
    ) -> None:
        # interface — SystemInspector (duck typing, чтобы упростить тесты).
        self.interface = interface
        self._share_counter = share_counter
        self.max_hosts = DISCOVERY_MAX_HOSTS

    # ------------------------------------------------------------------ public
    def discover(
        self,
        adapter: AdapterInfo | None,
        *,
        deep: bool = True,
        progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        include_self: bool = False,
    ) -> list[NetworkHost]:
        if not adapter or not adapter.ipv4:
            if progress:
                progress("Нет активного IPv4-подключения для поиска.", 100)
            return []

        def emit(text: str, percent: int) -> None:
            if progress:
                try:
                    progress(text, percent)
                except Exception:
                    pass

        def cancelled() -> bool:
            return bool(cancel_event and cancel_event.is_set())

        own_ip = adapter.ipv4
        try:
            own = ipaddress.IPv4Address(own_ip)
        except ipaddress.AddressValueError:
            emit("Некорректный IP-адрес адаптера.", 100)
            return []
        subnet = self._search_network(adapter)
        candidates: dict[str, _Candidate] = {}

        def put(ip: str, *, name: str = "", mac: str = "", reachable: bool = False,
                source: str = "", note: str = "") -> None:
            if not _is_usable_ipv4(ip):
                return
            if not include_self and ip == own_ip:
                return
            item = candidates.setdefault(ip, _Candidate(ip=ip))
            if name and not item.name:
                item.name = name
            if mac and not item.mac:
                item.mac = mac
            item.reachable = item.reachable or reachable
            if note and not item.note:
                item.note = note
            if source:
                item.add_source(source)

        emit("Собираем список из кэша соседей и списка «Сеть»…", 8)
        for ip, mac in self._neighbor_cache():
            if subnet is None or ipaddress.IPv4Address(ip) in subnet:
                put(ip, mac=mac, reachable=True, source="Кэш соседей")
        if cancelled():
            return self._finish(candidates, [], emit)

        # Один широковещательный запрос NetBIOS Node Status.
        for ip, name in self._netbios_broadcast(subnet):
            put(ip, name=name, reachable=True, source="NetBIOS")
        if cancelled():
            return self._finish(candidates, [], emit)
        emit("Спрашиваем устройства через WS-Discovery…", 22)
        for ip, name in self._ws_discovery():
            put(ip, name=name, reachable=True, source="WS-Discovery")
        if cancelled():
            return self._finish(candidates, [], emit)

        emit("Читаем список компьютеров сети Windows…", 35)
        for name in self._windows_browse():
            ip = resolve_ipv4(name)
            if ip:
                put(ip, name=name, reachable=True, source="Сеть Windows")
            else:
                # Имя без IP может быть полезно после широковещательного NetBIOS.
                for known_ip, candidate in list(candidates.items()):
                    if candidate.name.casefold() == name.casefold():
                        candidate.add_source("Сеть Windows")
                        break
        if cancelled():
            return self._finish(candidates, [], emit)

        if deep and subnet is not None:
            emit("Проверяем вашу подсеть одним ARP-запросом на адрес…", 45)
            for ip, mac in self._arp_sweep(
                subnet, own_ip, cancel_event, emit, skip_ips=set(candidates.keys()) | {own_ip}
            ):
                put(ip, mac=mac, reachable=True, source="ARP (ваша подсеть)")
        if cancelled():
            return self._finish(candidates, [], emit)

        # Имена: NetBIOS для «безымянных» адресов, затем обратный DNS.
        emit("Уточняем имена найденных устройств…", 67)
        unnamed = [c for c in candidates.values() if not c.name]
        self._fill_netbios_names(unnamed, cancelled)
        self._fill_reverse_dns(unnamed, cancelled)
        for c in candidates.values():
            if not c.name:
                c.name = "Устройство " + c.ip.split(".")[-1]
        if cancelled():
            return self._finish(candidates, [], emit)

        emit("Проверяем доступность SMB (порт 445)…", 78)
        hosts = self._probe_candidates(list(candidates.values()), cancel_event)
        if cancelled():
            return self._finish(candidates, [], emit)

        emit("Уточняем количество общих папок…", 88)
        self._count_shares(hosts, cancel_event)

        emit("Поиск завершён.", 100)
        return self._finish(candidates, hosts, emit)

    # ------------------------------------------------------------- preparation
    @staticmethod
    def _search_network(adapter: AdapterInfo) -> ipaddress.IPv4Network | None:
        try:
            ip = ipaddress.IPv4Address(adapter.ipv4)
            prefix = adapter.prefix_length
            if prefix is None:
                return None
            if prefix >= 31:
                return None
            # Не сканируем огромные корпоративные сети: максимум /24 вокруг нас.
            effective_prefix = max(24, int(prefix))
            return ipaddress.IPv4Network(f"{ip}/{effective_prefix}", strict=False)
        except (ipaddress.AddressValueError, ipaddress.NetmaskValueError):
            return None

    def _neighbor_cache(self) -> list[tuple[str, str]]:
        if os.name != "nt":
            return []
        try:
            completed = subprocess.run(
                ["arp.exe", "-a"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=0x08000000,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        result: list[tuple[str, str]] = []
        for line in (completed.stdout or "").splitlines():
            ip_match = _IPV4_RE.search(line)
            mac_match = _MAC_RE.search(line)
            if ip_match and mac_match:
                ip = ip_match.group(0)
                if _is_usable_ipv4(ip) and not ip.endswith(".255"):
                    result.append((ip, mac_match.group(1).upper().replace(":", "-")))
        return result

    def _netbios_broadcast(self, subnet: ipaddress.IPv4Network | None) -> list[tuple[str, str]]:
        if os.name != "nt" or subnet is None:
            return []
        result: list[tuple[str, str]] = []
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.settimeout(0.45)
                sock.sendto(_netbios_query_packet(), (str(subnet.broadcast_address), 137))
                deadline = 1.2
                while True:
                    try:
                        data, address = sock.recvfrom(2048)
                    except socket.timeout:
                        break
                    ip = address[0]
                    name = _parse_netbios_response(data)
                    if name and _is_usable_ipv4(str(ip)):
                        entry = (str(ip), name)
                        if entry not in result:
                            result.append(entry)
                    deadline -= 0.2
                    if deadline <= 0:
                        break
        except OSError:
            return result
        return result

    def _ws_discovery(self) -> list[tuple[str, str]]:
        if os.name != "nt":
            return []
        message = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
            'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
            "<e:Header>"
            f"<w:MessageID>urn:uuid:{uuid.uuid4()}</w:MessageID>"
            '<w:To e:mustUnderstand="true">urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
            '<w:Action e:mustUnderstand="true">'
            "http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action>"
            "</e:Header><e:Body><d:Probe/></e:Body></e:Envelope>"
        ).encode("utf-8")
        result: list[tuple[str, str]] = []
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
                sock.settimeout(0.4)
                sock.sendto(message, ("239.255.255.250", 3702))
                for _ in range(6):
                    try:
                        data, address = sock.recvfrom(65535)
                    except socket.timeout:
                        break
                    ips, name = self._parse_wsd(data)
                    source_ip = str(address[0])
                    if not ips and _is_usable_ipv4(source_ip):
                        ips = [source_ip]
                    for ip in ips:
                        if _is_usable_ipv4(ip) and (ip, name) not in result:
                            result.append((ip, name))
                    if len(result) >= 64:
                        break
        except OSError:
            return result
        return result

    @staticmethod
    def _parse_wsd(data: bytes) -> tuple[list[str], str]:
        try:
            root = ET.fromstring(data)
        except ET.ParseError:
            return [], ""
        ips: list[str] = []
        name = ""
        scopes: list[str] = []
        for element in root.iter():
            local = element.tag.split("}", 1)[-1]
            text = (element.text or "").strip()
            if not text:
                continue
            if local == "XAddrs" or local == "XAddrs".lower():
                for candidate in _IPV4_RE.findall(text):
                    if _is_usable_ipv4(candidate) and candidate not in ips:
                        ips.append(candidate)
            elif local == "Scopes":
                scopes.extend(text.split())
            elif local in ("Address", "EndpointReference") and not name:
                match = re.search(r"uuid:([0-9a-fA-F-]+)", text)
                if match:
                    name = f"Устройство {match.group(1)[:8]}"
        for scope in scopes:
            # Имена встречаются в видах onvif://.../name/PC и wsd:... .
            lowered = scope.lower()
            marker = "/name/"
            if marker in lowered:
                value = scope[lowered.index(marker) + len(marker):].split("/")[0]
                if value and "%" not in value:
                    name = value
                    break
        return ips, name

    def _windows_browse(self) -> list[str]:
        """Перечисляет имена серверов из сетевой папки Windows (WNet API)."""
        if os.name != "nt":
            return []
        names: list[str] = []
        try:
            netapi = ctypes.WinDLL("mpr", use_last_error=True)
        except OSError:
            return []

        class NETRESOURCEW(ctypes.Structure):
            _fields_ = [
                ("dwScope", wintypes.DWORD),
                ("dwType", wintypes.DWORD),
                ("dwDisplayType", wintypes.DWORD),
                ("dwUsage", wintypes.DWORD),
                ("lpLocalName", wintypes.LPWSTR),
                ("lpRemoteName", wintypes.LPWSTR),
                ("lpComment", wintypes.LPWSTR),
                ("lpProvider", wintypes.LPWSTR),
            ]

        netapi.WNetOpenEnumW.argtypes = [
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(NETRESOURCEW), ctypes.POINTER(wintypes.HANDLE),
        ]
        netapi.WNetOpenEnumW.restype = wintypes.DWORD
        netapi.WNetEnumResourceW.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
        ]
        netapi.WNetEnumResourceW.restype = wintypes.DWORD
        netapi.WNetCloseEnum.argtypes = [wintypes.HANDLE]
        netapi.WNetCloseEnum.restype = wintypes.DWORD

        def enumerate_level(depth: int) -> None:
            if depth > 2 or len(names) >= 64:
                return
            handle = wintypes.HANDLE()
            rc = netapi.WNetOpenEnumW(0, 1, 0, None, ctypes.byref(handle))
            if rc != 0 or not handle.value:
                return
            try:
                buffer_size = 65536
                buffer = ctypes.create_string_buffer(buffer_size)
                while len(names) < 64:
                    count = wintypes.DWORD(0xFFFFFFFF)
                    size = wintypes.DWORD(buffer_size)
                    rc = netapi.WNetEnumResourceW(handle, ctypes.byref(count), buffer, ctypes.byref(size))
                    if rc == 234:  # ERROR_MORE_DATA
                        if size.value > buffer_size and size.value < 4 * 1024 * 1024:
                            buffer_size = int(size.value)
                            buffer = ctypes.create_string_buffer(buffer_size)
                            continue
                    if rc != 0:
                        break
                    if count.value == 0:
                        break
                    stride = ctypes.sizeof(NETRESOURCEW)
                    for index in range(int(count.value)):
                        entry = NETRESOURCEW.from_address(ctypes.addressof(buffer) + index * stride)
                        remote = entry.lpRemoteName or ""
                        if remote.startswith("\\\\"):
                            tail = remote.lstrip("\\")
                            if tail and "\\" not in tail and tail.casefold() != os.environ.get("COMPUTERNAME", "").casefold():
                                if tail not in names:
                                    names.append(tail)
                            elif depth < 2:
                                enumerate_level(depth + 1)
                    if rc != 234:
                        break
            except Exception:
                return
            finally:
                try:
                    netapi.WNetCloseEnum(handle)
                except Exception:
                    pass

        try:
            enumerate_level(0)
        except Exception:
            pass
        return names

    def _arp_sweep(
        self,
        network: ipaddress.IPv4Network,
        own_ip: str,
        cancel_event: threading.Event | None,
        emit: Callable[[str, int], None],
        skip_ips: set[str] | None = None,
    ) -> list[tuple[str, str]]:
        if os.name != "nt":
            return []
        try:
            iphlpapi = ctypes.WinDLL("iphlpapi")
        except OSError:
            return []
        iphlpapi.SendARP.argtypes = [
            wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG)
        ]
        iphlpapi.SendARP.restype = wintypes.DWORD

        def send_arp(ip: str) -> tuple[str, str] | None:
            try:
                target = struct.unpack("<I", socket.inet_aton(ip))[0]
                mac = (ctypes.c_ubyte * 6)()
                length = wintypes.ULONG(6)
                rc = iphlpapi.SendARP(wintypes.ULONG(target), 0, mac, ctypes.byref(length))
                if rc == 0 and length.value >= 6:
                    return ip, _format_mac(bytes(mac))
            except Exception:
                return None
            return None

        skip = set(skip_ips or {own_ip})
        addresses = [str(ip) for ip in network.hosts() if str(ip) not in skip][: self.max_hosts]
        result: list[tuple[str, str]] = []
        total = max(1, len(addresses))
        done = 0
        # 64 одновременных SendARP — это не более одного ARP-запроса на адрес,
        # но позволяет уложиться примерно в 15-25 секунд даже на /24.
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=64, thread_name_prefix="arp")
        try:
            futures = {executor.submit(send_arp, ip): ip for ip in addresses}
            for future in concurrent.futures.as_completed(futures):
                done += 1
                if cancel_event and cancel_event.is_set():
                    break
                try:
                    entry = future.result()
                except Exception:
                    entry = None
                if entry:
                    result.append(entry)
                if done % 12 == 0 or done == len(futures):
                    emit("Проверяем вашу подсеть одним ARP-запросом на адрес…", 45 + int(20 * done / total))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
        return result

    # -------------------------------------------------------------- enrichment
    def _fill_netbios_names(self, candidates: list[_Candidate], cancelled: Callable[[], bool]) -> None:
        if not candidates:
            return
        def work(candidate: _Candidate) -> None:
            if cancelled():
                return
            name = netbios_name_for(candidate.ip)
            if name and not candidate.name:
                candidate.name = name
                candidate.add_source("NetBIOS")
        with concurrent.futures.ThreadPoolExecutor(max_workers=10, thread_name_prefix="nb") as pool:
            list(pool.map(work, candidates[:48]))

    def _fill_reverse_dns(self, candidates: list[_Candidate], cancelled: Callable[[], bool]) -> None:
        if not candidates:
            return
        def work(candidate: _Candidate) -> None:
            if cancelled():
                return
            try:
                name = socket.gethostbyaddr(candidate.ip)[0]
            except OSError:
                return
            if name and not candidate.name:
                candidate.name = name.split(".")[0]
                candidate.add_source("DNS")
        # Не запускаем больше 16 обратных DNS-запросов и не ждём дольше 4 секунд.
        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="dns")
        try:
            futures = [pool.submit(work, candidate) for candidate in candidates[:12]]
            concurrent.futures.wait(futures, timeout=2.5)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    def _probe_candidates(
        self, candidates: list[_Candidate], cancel_event: threading.Event | None
    ) -> list[NetworkHost]:
        """Одна проверка SMB и, для кандидатов без ARP/NetBIOS, одна проверка ping."""
        def work(candidate: _Candidate) -> NetworkHost:
            smb_open = False
            reachable = candidate.reachable
            if not (cancel_event and cancel_event.is_set()):
                smb_open = tcp_open(candidate.ip, SMB_PORT, timeout=0.8)
            if not reachable and not (cancel_event and cancel_event.is_set()):
                reachable = ping_host(candidate.ip, timeout_ms=600)
            return NetworkHost(
                name=candidate.name,
                ip=candidate.ip,
                reachable=reachable or smb_open,
                smb_open=smb_open,
                sources=list(candidate.sources),
                mac=candidate.mac,
                note=candidate.note,
            )

        hosts: list[NetworkHost] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=16, thread_name_prefix="smb-probe") as pool:
            futures = [pool.submit(work, candidate) for candidate in candidates]
            for future in concurrent.futures.as_completed(futures):
                if cancel_event and cancel_event.is_set():
                    break
                try:
                    host = future.result()
                except Exception:
                    continue
                if host.reachable or host.smb_open:
                    hosts.append(host)
        hosts.sort(key=_host_sort_key)
        return hosts

    def _count_shares(self, hosts: list[NetworkHost], cancel_event: threading.Event | None) -> None:
        targets = [host for host in hosts if host.smb_open]
        if not targets:
            return
        if self._share_counter is None:
            try:
                from mastrnet.smb.remote import enumerate_shares
                counter = lambda ip: enumerate_shares(ip)
            except Exception:
                return
        else:
            counter = lambda ip: self._share_counter(ip)

        def work(host: NetworkHost) -> None:
            if cancel_event and cancel_event.is_set():
                return
            try:
                shares = counter(host.ip)
                host.shares_count = len([s for s in shares if getattr(s, "is_disk", True)])
            except SMBError as exc:
                if exc.code == 5:
                    host.shares_count = 0
                    host.note = "Нужен вход"
                else:
                    host.shares_count = None
            except Exception:
                host.shares_count = None

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="shares")
        try:
            futures = [pool.submit(work, host) for host in targets[:64]]
            concurrent.futures.wait(futures, timeout=6.0)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _finish(
        candidates: dict[str, _Candidate],
        hosts: list[NetworkHost],
        emit: Callable[[str, int], None],
    ) -> list[NetworkHost]:
        if hosts:
            return hosts
        # Если проверка кандидатов не выполнялась из-за отмены, возвращаем то,
        # что уже известно как отвечающее (не выдаём непроверенные адреса).
        result: list[NetworkHost] = []
        for candidate in candidates.values():
            if candidate.reachable:
                result.append(
                    NetworkHost(
                        name=candidate.name or ("Устройство " + candidate.ip.split(".")[-1]),
                        ip=candidate.ip,
                        reachable=True,
                        smb_open=False,
                        shares_count=None,
                        sources=list(candidate.sources),
                        mac=candidate.mac,
                    )
                )
        result.sort(key=_host_sort_key)
        return result


def _host_sort_key(host: NetworkHost) -> tuple[int, str]:
    try:
        return (0, f"{int(ipaddress.IPv4Address(host.ip)):010d}")
    except ValueError:
        return (1, host.ip)
