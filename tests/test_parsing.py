import ipaddress

import pytest

from openwrt_visualizer.parsing import (
    MAX_HOSTS,
    ParsingError,
    check_limits,
    parse_dhcp,
    parse_hosts_file,
    parse_network,
    parse_uci,
)

NETWORK = """\
config interface 'loopback'
\toption device 'lo'
\toption proto 'static'
\toption ipaddr '127.0.0.1'
\toption netmask '255.0.0.0'

config globals 'globals'
\toption ula_prefix 'fd12:3456:789a::/48'

config interface 'wan'
\toption device 'eth1'
\toption proto 'dhcp'

config route
\toption interface 'wan'
\toption target '10.9.0.0'
\toption netmask '255.255.0.0'

config interface 'lan'
\toption device 'br-lan'
\toption proto 'static'
\toption ipaddr '192.168.1.1'
\toption netmask '255.255.255.0'
\toption ip6assign '60'

config interface 'wg0'
\toption proto 'wireguard'
\toption private_key 'secret'
\tlist addresses '10.0.0.1/24'

config wireguard_wg0
\toption description 'Phone'
\tlist allowed_ips '10.0.0.2/32'

config wireguard_wg0
\toption public_key 'abc'
\tlist allowed_ips '10.0.0.3/32'
\tlist allowed_ips 'fd00::3/128'

config interface 'guest'
\toption proto 'static'
\tlist ipaddr '192.168.2.1/24'
"""


def names(interfaces):
    return [interface.name for interface in interfaces]


def test_realistic_network_config():
    interfaces, peers = parse_network(NETWORK)

    assert names(interfaces) == ["lan", "wg0", "guest"]  # loopback and DHCP-client wan skipped
    lan, wg0, guest = interfaces
    assert lan.address == ipaddress.IPv4Interface("192.168.1.1/24")  # route's netmask doesn't leak in
    assert lan.interface_type == "ethernet"
    assert wg0.address == ipaddress.IPv4Interface("10.0.0.1/24")
    assert wg0.interface_type == "wg"
    assert guest.address == ipaddress.IPv4Interface("192.168.2.1/24")  # LuCI-style CIDR list

    assert [(p.name, str(p.address), p.wg_interface_name) for p in peers] == [
        ("Phone", "10.0.0.2/32", "wg0"),
        ("10.0.0.3", "10.0.0.3/32", "wg0"),  # no description: falls back to its address
    ]


def test_peer_without_description_does_not_hide_later_interfaces():
    text = """\
config interface 'wg0'
\toption proto 'wireguard'
\tlist addresses '10.0.0.1/24'

config wireguard_wg0
\tlist allowed_ips '10.0.0.2/32'

config interface 'guest'
\toption ipaddr '192.168.2.1'
\toption netmask '255.255.255.0'
"""
    interfaces, _ = parse_network(text)
    assert names(interfaces) == ["wg0", "guest"]


def test_unquoted_and_double_quoted_values():
    text = 'config interface lan\n\toption ipaddr 192.168.1.1\n\toption netmask "255.255.255.0"\n'
    (lan,), _ = parse_network(text)
    assert lan.name == "lan"
    assert lan.address == ipaddress.IPv4Interface("192.168.1.1/24")


def test_byte_order_mark_and_crlf():
    text = "﻿config interface 'lan'\r\n\toption ipaddr '192.168.1.1'\r\n\toption netmask '255.255.255.0'\r\n"
    assert names(parse_network(text)[0]) == ["lan"]


def test_non_24_netmask():
    text = "config interface 'lan'\n\toption ipaddr '10.1.2.3'\n\toption netmask '255.255.0.0'\n"
    (lan,), _ = parse_network(text)
    assert str(lan.network) == "10.1.0.0/16"


def test_ipv6_only_interface_skipped():
    text = "config interface 'lan6'\n\tlist ipaddr 'fd00::1/64'\n"
    assert parse_network(text) == ([], [])


def test_invalid_netmask_is_an_error():
    with pytest.raises(ParsingError, match="netmask"):
        parse_network("config interface 'lan'\n\toption ipaddr '192.168.1.1'\n\toption netmask '255.0.255.0'\n")


def test_uci_syntax_errors_name_the_line():
    with pytest.raises(ParsingError, match="line 2"):
        parse_uci("config interface 'lan'\n\toption ipaddr '192.168.1.1\n", label="network")
    with pytest.raises(ParsingError, match="outside of a config section"):
        parse_uci("option ipaddr '192.168.1.1'\n", label="network")
    with pytest.raises(ParsingError, match="unexpected keyword"):
        parse_uci("this is not uci\n", label="network")


def test_uci_comments_and_package_lines():
    sections = parse_uci("package network\n# a comment\nconfig interface 'lan' # trailing\n\toption proto static\n", label="network")
    assert [(s.type, s.name, s.options) for s in sections] == [("interface", "lan", {"proto": "static"})]


DHCP = """\
config dnsmasq
\toption domainneeded '1'

config domain
\toption name 'router'
\toption ip '192.168.1.1'

config host
\toption mac 'aa:bb:cc:dd:ee:01'
\toption ip '192.168.1.5'

config host
\toption name 'NAS'
\toption ip '192.168.1.10'

config host
\toption name 'Blocked'
\toption mac 'aa:bb:cc:dd:ee:02'
\toption ip 'ignore'
"""


def test_dhcp_static_leases():
    hosts = parse_dhcp(DHCP)
    assert [(h.name, str(h.address.ip), h.host_type) for h in hosts] == [
        ("aa:bb:cc:dd:ee:01", "192.168.1.5", "dhcp"),  # nameless lease labelled by MAC, keeps its own IP
        ("NAS", "192.168.1.10", "dhcp"),
    ]  # `config domain` and the `ip 'ignore'` lease are not hosts


@pytest.mark.parametrize("line", [
    "Printer 192.168.1.20",
    "Printer  192.168.1.20",
    "Printer\t192.168.1.20",
    "192.168.1.20 Printer",
    "  Printer 192.168.1.20  # office printer",
])
def test_hosts_file_formats(line):
    (host,) = parse_hosts_file(f"# comment\n\n{line}\n")
    assert (host.name, str(host.address.ip), host.host_type) == ("Printer", "192.168.1.20", "manual")


@pytest.mark.parametrize("line", ["x 999.1", "Printer", "a b c", "x 192.168.1.0/24"])
def test_hosts_file_rejects_invalid_lines(line):
    with pytest.raises(ParsingError, match="line 1"):
        parse_hosts_file(line + "\n")


def test_check_limits():
    many = parse_hosts_file("".join(f"h{i} 10.0.{i // 250}.{i % 250 + 1}\n" for i in range(MAX_HOSTS + 1)))
    with pytest.raises(ParsingError, match="too many hosts"):
        check_limits([], many)
    check_limits([], many[:MAX_HOSTS])
