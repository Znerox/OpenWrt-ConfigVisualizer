"""Builds nwdiag-syntax diagram text from parsed interfaces and hosts."""

from __future__ import annotations

import re

from .parsing import Host, Interface

MAX_LABEL_LENGTH = 64

# Everything taken from an upload is emitted only inside a double-quoted nwdiag
# string; node/network identifiers are generated here and never come from input.
# nwdiag strings end at the first `"` not preceded by `\`, so removing both
# characters (plus control characters) makes it impossible to end the string
# early and inject diagram syntax such as `background="http://..."`.
_UNSAFE_LABEL_CHARS = re.compile(r'["\\\x00-\x1f\x7f]')


def _quote(value: str) -> str:
    cleaned = _UNSAFE_LABEL_CHARS.sub("", value).strip()[:MAX_LABEL_LENGTH]
    return f'"{cleaned}"'


def _host_address(host: Host) -> str:
    # A WireGuard peer's allowed_ips can be a whole routed subnet (site-to-site); show that as-is
    if host.address.network.prefixlen < 32:
        return str(host.address.network)
    return str(host.address.ip)


def _hosts_for(interface: Interface, hosts: list[Host], interfaces: list[Interface]) -> list[Host]:
    if interface.interface_type == "wg":
        return [host for host in hosts if host.host_type == "wg" and host.wg_interface_name == interface.name]

    matched = []
    for host in hosts:
        if host.host_type == "wg" or host.address.ip not in interface.network:
            continue
        # With overlapping subnets, a host belongs only to the most specific one
        containing = [i for i in interfaces if i.interface_type == "ethernet" and host.address.ip in i.network]
        if max(containing, key=lambda i: i.network.prefixlen) is interface:
            matched.append(host)
    return matched


def build_nwdiag_text(interfaces: list[Interface], hosts: list[Host], wg_suffix: str = "") -> str:
    """Build nwdiag-syntax text describing the given interfaces and hosts.

    `wg_suffix`, if non-empty, is appended to the displayed name of every
    WireGuard network (e.g. "-WG").
    """
    interfaces_sorted = sorted(interfaces, key=lambda i: (i.network.network_address, i.network.prefixlen))
    hosts_sorted = sorted(hosts, key=lambda host: host.address.ip)

    # Hosts with the same name in several networks are drawn as one multi-homed node.
    # Only hosts placed in some network get an id: nwdiag rejects a declared node
    # that belongs to no network.
    host_ids: dict[str, str] = {}
    network_blocks: list[str] = []

    for index, interface in enumerate(interfaces_sorted, start=1):
        name = interface.name
        if interface.interface_type == "wg" and wg_suffix:
            name += wg_suffix

        network_blocks.append(f"  network net{index} {{")
        network_blocks.append(f"    label = {_quote(name)};")
        network_blocks.append(f'    address = "{interface.network}";')
        network_blocks.append(f'    router [address = "{interface.address.ip}"];')
        for host in _hosts_for(interface, hosts_sorted, interfaces):
            host_id = host_ids.setdefault(host.name, f"host{len(host_ids) + 1}")
            network_blocks.append(f'    {host_id} [address = "{_host_address(host)}"];')
        network_blocks.append("  }")

    lines = [
        "nwdiag {",
        '  internet [shape = cloud, label = "Internet"];',
        '  router [label = "OpenWrt"];',
        "  internet -- router;",
    ]
    lines += [f"  {host_id} [label = {_quote(host_name)}];" for host_name, host_id in host_ids.items()]
    lines += network_blocks
    lines.append("}")
    return "\n".join(lines) + "\n"
