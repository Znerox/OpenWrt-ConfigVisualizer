"""Parsers for OpenWrt UCI config files (network, dhcp) and a manual hosts file.

These are pure functions: they take already-read file content as a string and
return plain data, with no filesystem or stdin access and no shared state, so
they're safe to call once per web request.

UCI files are parsed section by section (each `config <type> [<name>]` block
is collected in full before being interpreted), using shell-style tokenizing
so single-quoted, double-quoted and unquoted values are all handled the way
`uci` itself handles them.
"""

from __future__ import annotations

import ipaddress
import shlex
from dataclasses import dataclass, field

# Upper bounds on what a single upload may describe. Real configs are far below
# these; they exist so an oversized upload can't make the renderer spin for long.
MAX_NETWORKS = 64
MAX_HOSTS = 1024


class ParsingError(ValueError):
    """Raised when uploaded config content doesn't look like valid input."""


@dataclass
class UciSection:
    type: str
    name: str | None
    options: dict[str, str] = field(default_factory=dict)
    lists: dict[str, list[str]] = field(default_factory=dict)

    def values(self, key: str) -> list[str]:
        """All values for `key`, whether it was given as an `option` or a `list`."""
        values = list(self.lists.get(key, []))
        if key in self.options:
            values.insert(0, self.options[key])
        return values


@dataclass
class Interface:
    name: str
    address: ipaddress.IPv4Interface  # the router's own address, with prefix
    interface_type: str  # "ethernet" | "wg"

    @property
    def network(self) -> ipaddress.IPv4Network:
        return self.address.network


@dataclass
class Host:
    name: str
    address: ipaddress.IPv4Interface  # prefix is /32 except for routed WireGuard allowed_ips
    host_type: str  # "dhcp" | "manual" | "wg"
    wg_interface_name: str | None = None


def parse_uci(text: str, *, label: str) -> list[UciSection]:
    """Split a UCI config file into its `config` sections."""
    sections: list[UciSection] = []
    current: UciSection | None = None

    for line_number, line in enumerate(text.lstrip("﻿").splitlines(), start=1):
        try:
            tokens = shlex.split(line, comments=True)
        except ValueError as exc:
            raise ParsingError(f"{label} line {line_number}: {exc}") from exc
        if not tokens:
            continue

        keyword = tokens[0]
        if keyword == "config":
            if len(tokens) not in (2, 3):
                raise ParsingError(f"{label} line {line_number}: expected 'config <type> [<name>]'")
            current = UciSection(type=tokens[1], name=tokens[2] if len(tokens) == 3 else None)
            sections.append(current)
        elif keyword in ("option", "list"):
            if current is None:
                raise ParsingError(f"{label} line {line_number}: '{keyword}' outside of a config section")
            if len(tokens) != 3:
                raise ParsingError(f"{label} line {line_number}: expected '{keyword} <name> <value>'")
            _, key, value = tokens
            if keyword == "option":
                current.options[key] = value
            else:
                current.lists.setdefault(key, []).append(value)
        elif keyword == "package":
            continue
        else:
            raise ParsingError(f"{label} line {line_number}: unexpected keyword {keyword!r}")

    return sections


def _ipv4_interface(value: str) -> ipaddress.IPv4Interface | None:
    """Parse "a.b.c.d" or "a.b.c.d/nn"; returns None for IPv6 or anything unparseable."""
    try:
        address = ipaddress.ip_interface(value.strip())
    except ValueError:
        return None
    return address if isinstance(address, ipaddress.IPv4Interface) else None


def _first_ipv4(values: list[str]) -> ipaddress.IPv4Interface | None:
    for value in values:
        address = _ipv4_interface(value)
        if address is not None:
            return address
    return None


def _static_address(section: UciSection) -> ipaddress.IPv4Interface | None:
    """The interface's first IPv4 `ipaddr`, as "a.b.c.d/nn" or "a.b.c.d" + `netmask`."""
    raw = next((value for value in section.values("ipaddr") if _ipv4_interface(value)), None)
    if raw is None:
        return None
    netmask = section.options.get("netmask")
    if "/" in raw or not netmask:
        return _ipv4_interface(raw)  # no prefix and no netmask: netifd treats it as /32
    try:
        return ipaddress.IPv4Interface(f"{raw.strip()}/{netmask}")
    except ValueError as exc:
        raise ParsingError(f"interface {section.name!r}: invalid netmask {netmask!r}") from exc


def parse_network(text: str) -> tuple[list[Interface], list[Host]]:
    """Parse an OpenWrt `network` config file.

    Returns `(interfaces, wireguard_peer_hosts)` — WireGuard peers are declared
    in this same file (as `config wireguard_<ifname>` sections).
    """
    interfaces: list[Interface] = []
    wg_peers: list[Host] = []

    for section in parse_uci(text, label="network"):
        if section.type == "interface" and section.name:
            if section.name == "loopback":
                continue
            if section.options.get("proto") == "wireguard":
                address = _first_ipv4(section.values("addresses"))
                interface_type = "wg"
            else:
                address = _static_address(section)
                interface_type = "ethernet"
            if address is None or address.ip.is_loopback:
                continue  # e.g. a DHCP-client WAN, or an IPv6-only interface
            interfaces.append(Interface(name=section.name, address=address, interface_type=interface_type))

        elif section.type.startswith("wireguard_"):
            address = _first_ipv4(section.values("allowed_ips"))
            if address is None:
                continue
            name = section.options.get("description") or section.name or str(address.ip)
            wg_peers.append(Host(
                name=name,
                address=address,
                host_type="wg",
                wg_interface_name=section.type[len("wireguard_"):],
            ))

    return interfaces, wg_peers


def parse_dhcp(text: str) -> list[Host]:
    """Parse an OpenWrt `dhcp` config file (its static leases, i.e. `config host` sections)."""
    hosts: list[Host] = []

    for section in parse_uci(text, label="dhcp"):
        if section.type != "host":
            continue
        address = _ipv4_interface(section.options.get("ip", ""))
        if address is None:
            continue  # no lease address, or e.g. "ip 'ignore'"
        name = section.options.get("name") or section.options.get("mac") or section.name or str(address.ip)
        hosts.append(Host(name=name, address=ipaddress.IPv4Interface(address.ip), host_type="dhcp"))

    return hosts


def parse_hosts_file(text: str) -> list[Host]:
    """Parse the optional manual hosts file.

    One host per line, as "hostname IP" or the /etc/hosts-style "IP hostname",
    separated by any whitespace. Blank lines and `#` comments are ignored.
    """
    hosts: list[Host] = []

    for line_number, line in enumerate(text.lstrip("﻿").splitlines(), start=1):
        tokens = line.split("#", 1)[0].split()
        if not tokens:
            continue
        if len(tokens) != 2:
            raise ParsingError(f"hosts line {line_number}: expected 'hostname IP', got {line.strip()!r}")

        first, second = tokens
        if (address := _ipv4_interface(second)) is not None and "/" not in second:
            name = first
        elif (address := _ipv4_interface(first)) is not None and "/" not in first:
            name = second
        else:
            raise ParsingError(f"hosts line {line_number}: no valid IPv4 address in {line.strip()!r}")

        hosts.append(Host(name=name, address=address, host_type="manual"))

    return hosts


def check_limits(interfaces: list[Interface], hosts: list[Host]) -> None:
    if len(interfaces) > MAX_NETWORKS:
        raise ParsingError(f"too many networks ({len(interfaces)}, limit {MAX_NETWORKS})")
    if len(hosts) > MAX_HOSTS:
        raise ParsingError(f"too many hosts ({len(hosts)}, limit {MAX_HOSTS})")
