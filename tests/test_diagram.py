import re

from openwrt_visualizer.diagram import build_nwdiag_text
from openwrt_visualizer.parsing import parse_dhcp, parse_hosts_file, parse_network

NETWORK = """\
config interface 'lan'
\toption ipaddr '10.1.0.1'
\toption netmask '255.255.0.0'

config interface 'iot'
\toption ipaddr '10.1.50.1'
\toption netmask '255.255.255.0'

config interface 'wg0'
\toption proto 'wireguard'
\tlist addresses '10.0.0.1/24'

config wireguard_wg0
\toption description 'Phone'
\tlist allowed_ips '10.0.0.2/32'

config wireguard_wg0
\toption description 'Office'
\tlist allowed_ips '192.168.50.0/24'
"""


def network_blocks(text):
    """Map each network's label to the lines inside its block."""
    blocks = {}
    for match in re.finditer(r"network net\d+ \{\n(.*?)\n  \}", text, re.DOTALL):
        body = match.group(1)
        label = re.search(r'label = "([^"]*)"', body).group(1)
        blocks[label] = body
    return blocks


def host_ids(text):
    return dict(re.findall(r'^  (host\d+) \[label = "([^"]*)"\];$', text, re.MULTILINE))


def build(hosts_text="", wg_suffix=""):
    interfaces, peers = parse_network(NETWORK)
    hosts = peers + parse_hosts_file(hosts_text)
    return build_nwdiag_text(interfaces, hosts, wg_suffix)


def test_hosts_assigned_by_subnet_including_non_24():
    text = build("NAS 10.1.7.20\nCamera 10.1.50.9\nStray 172.16.0.1\n")
    blocks = network_blocks(text)
    ids = {label: host_id for host_id, label in host_ids(text).items()}

    assert f'{ids["NAS"]} [address = "10.1.7.20"]' in blocks["lan"]  # inside the /16
    # Camera is in both 10.1.0.0/16 and 10.1.50.0/24: only the more specific network gets it
    assert f'{ids["Camera"]} [address = "10.1.50.9"]' in blocks["iot"]
    assert ids["Camera"] not in blocks["lan"]
    assert "Stray" not in ids  # matches no network, so it's not declared (nwdiag would reject it)


def test_network_labels_and_router_addresses():
    blocks = network_blocks(build(wg_suffix="-WG"))
    assert list(blocks) == ["wg0-WG", "lan", "iot"]  # sorted by network address
    assert 'address = "10.1.0.0/16"' in blocks["lan"]
    assert 'router [address = "10.1.0.1"]' in blocks["lan"]
    assert 'address = "10.0.0.0/24"' in blocks["wg0-WG"]


def test_wireguard_peers_attach_to_their_interface():
    text = build()
    ids = {label: host_id for host_id, label in host_ids(text).items()}
    wg = network_blocks(text)["wg0"]
    assert f'{ids["Phone"]} [address = "10.0.0.2"]' in wg  # /32 shown as a plain address
    assert f'{ids["Office"]} [address = "192.168.50.0/24"]' in wg  # routed subnet kept as CIDR


def test_same_name_in_two_networks_is_one_node():
    text = build("Server 10.1.7.20\nServer 10.1.50.20\n")
    ids = {label: host_id for host_id, label in host_ids(text).items()}
    assert list(host_ids(text).values()).count("Server") == 1
    blocks = network_blocks(text)
    assert f'{ids["Server"]} [address = "10.1.7.20"]' in blocks["lan"]  # one node, in both networks
    assert f'{ids["Server"]} [address = "10.1.50.20"]' in blocks["iot"]


def test_hostile_names_cannot_escape_their_string():
    evil = "lan{router[background='http://127.0.0.1:9/x.png'];}network z"
    network = (
        f"config interface \"{evil}\"\n\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n"
        "config interface 'wg0'\n\toption proto 'wireguard'\n\tlist addresses '10.0.0.1/24'\n"
    )
    dhcp = (
        "config host\n\toption name 'a\"];x[background=\"http://127.0.0.1:9/y.png'\n\toption ip '192.168.1.5'\n"
        "config host\n\toption name 'trailing\\\\'\n\toption ip '192.168.1.6'\n"
    )
    interfaces, peers = parse_network(network)
    text = build_nwdiag_text(interfaces, peers + parse_dhcp(dhcp), wg_suffix='"];evil[x="')

    # Every line from the input is a single well-formed `key = "string"` with no quote or backslash inside
    for line in text.splitlines():
        for value in re.findall(r'"(.*?)"', line):
            assert '"' not in value and "\\" not in value
        assert line.count('"') in (0, 2)
    # Identifiers are all generated; none come from the input
    assert set(re.findall(r"^\s*network (\S+) \{", text, re.MULTILINE)) == {"net1", "net2"}
