from __future__ import annotations

import ipaddress
import struct

from mastrnet.core.models import AdapterInfo
from mastrnet.network.discovery import (
    NetworkDiscovery,
    _format_mac,
    _is_usable_ipv4,
    _netbios_query_packet,
    _parse_netbios_response,
)


def make_netbios_response(names: list[tuple[bytes, int, int]]) -> bytes:
    rdata = bytes([len(names)])
    for name, suffix, flags in names:
        rdata += name.ljust(15, b" ")[:15] + bytes([suffix]) + struct.pack(">H", flags)
    header = struct.pack(">HHHHHH", 0x4D4E, 0x8400, 0, 1, 0, 0)
    answer = b"\xc0\x0c" + struct.pack(">HHIH", 0x0021, 0x0001, 0, len(rdata)) + rdata
    return header + answer


def test_netbios_query_packet_shape() -> None:
    packet = _netbios_query_packet()
    assert len(packet) == 49
    assert packet[:2] == b"\x4d\x4e"
    assert packet[12:14] == b"CK"  # encoded '*' (0x2A)
    assert packet[-4:] == b"\x00\x21\x00\x01"


def test_parse_netbios_prefers_unique_workstation_name() -> None:
    data = make_netbios_response(
        [
            (b"WORKGROUP", 0x00, 0x8000),  # групповое имя
            (b"TESTPC", 0x00, 0x0000),      # уникальное имя рабочей станции
            (b"TESTPC", 0x20, 0x0000),      # файловый сервер
        ]
    )
    assert _parse_netbios_response(data) == "TESTPC"


def test_parse_netbios_falls_back_to_server_name() -> None:
    data = make_netbios_response(
        [
            (b"WORKGROUP", 0x00, 0x8000),
            (b"FILESRV", 0x20, 0x0000),
        ]
    )
    assert _parse_netbios_response(data) == "FILESRV"


def test_parse_netbios_invalid_packets() -> None:
    assert _parse_netbios_response(b"") is None
    assert _parse_netbios_response(b"\x00" * 11) is None
    assert _parse_netbios_response(b"\x00" * 80) is None
    data = make_netbios_response([])
    assert _parse_netbios_response(data) is None


def test_parse_wsd_extracts_ip_and_scope_name() -> None:
    xml = b"""<?xml version="1.0"?>
    <s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
                xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
                xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">
      <s:Body><d:ProbeMatches><d:ProbeMatch>
        <a:EndpointReference><a:Address>urn:uuid:12345678-abcd-ef00-1111-222233334444</a:Address></a:EndpointReference>
        <d:Types>dn:NetworkVideoTransmitter</d:Types>
        <d:Scopes>onvif://www.onvif.org/name/Camera-1 onvif://www.onvif.org/type/video</d:Scopes>
        <d:XAddrs>http://192.168.1.50:5357/wsd/device http://[fe80::1]:5357/</d:XAddrs>
      </d:ProbeMatch></d:ProbeMatches></s:Body>
    </s:Envelope>"""
    ips, name = NetworkDiscovery._parse_wsd(xml)
    assert ips == ["192.168.1.50"]
    assert name == "Camera-1"


def test_parse_wsd_invalid_xml() -> None:
    assert NetworkDiscovery._parse_wsd(b"<not xml") == ([], "")
    assert NetworkDiscovery._parse_wsd(b"") == ([], "")


def test_parse_wsd_uuid_fallback_name() -> None:
    xml = b"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"
       xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing"
       xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><s:Body>
       <d:ProbeMatches><d:ProbeMatch><a:EndpointReference>
       <a:Address>urn:uuid:abcdef12-3456-7890</a:Address></a:EndpointReference>
       <d:XAddrs>http://10.0.0.9:5357/</d:XAddrs></d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>"""
    ips, name = NetworkDiscovery._parse_wsd(xml)
    assert ips == ["10.0.0.9"]
    assert name == "Устройство abcdef12"


def test_usable_ipv4_filters_broadcast_and_multicast() -> None:
    assert _is_usable_ipv4("192.168.1.5")
    assert not _is_usable_ipv4("255.255.255.255")
    assert not _is_usable_ipv4("224.0.0.1")
    assert not _is_usable_ipv4("127.0.0.1")
    assert not _is_usable_ipv4("not-an-ip")


def test_mac_formatting() -> None:
    assert _format_mac(bytes.fromhex("001122aabbcc")) == "00-11-22-AA-BB-CC"


def adapter(ip: str, prefix: int | None) -> AdapterInfo:
    return AdapterInfo(
        name="Ethernet", description="", interface_index=1, ipv4=ip, ipv4_addresses=[ip],
        prefix_length=prefix, is_up=True,
    )


def test_search_network_limits_to_slash24() -> None:
    network = NetworkDiscovery._search_network(adapter("10.1.2.3", 16))
    assert str(network) == "10.1.2.0/24"
    network = NetworkDiscovery._search_network(adapter("10.1.2.3", 25))
    assert str(network) == "10.1.2.0/25"
    assert NetworkDiscovery._search_network(adapter("100.64.1.2", 32)) is None
    assert NetworkDiscovery._search_network(adapter("", 24)) is None
    assert network is not None and network.num_addresses <= 254
