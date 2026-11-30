"""End-to-end tests that run the real nwdiag renderer. Skipped where it isn't installed."""

import http.server
import importlib.util
import io
import os
import subprocess
import sys
import threading

import pytest

from openwrt_visualizer.diagram import build_nwdiag_text
from openwrt_visualizer.parsing import parse_dhcp, parse_network
from openwrt_visualizer.render import DEFAULT_FONT_PATH, NWDIAG_SCRIPT, render_png

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("nwdiag") is None or not os.path.exists(DEFAULT_FONT_PATH),
    reason="needs nwdiag and the DejaVu font installed (or run inside the Docker image)",
)

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def test_renders_png():
    interfaces, peers = parse_network(
        "config interface 'lan'\n\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n"
    )
    hosts = peers + parse_dhcp("config host\n\toption name 'NAS'\n\toption ip '192.168.1.10'\n")
    assert render_png(build_nwdiag_text(interfaces, hosts)).startswith(PNG_MAGIC)


def test_background_is_white_not_transparent():
    from PIL import Image

    png = render_png("nwdiag { network n { a; } }")
    with Image.open(io.BytesIO(png)) as image:
        assert image.convert("RGBA").getpixel((0, 0)) == (255, 255, 255, 255)


def test_missing_font_falls_back_instead_of_failing():
    assert render_png("nwdiag { network n { a; } }", font_path="/missing/font.ttf").startswith(PNG_MAGIC)


def test_label_too_big_for_its_box_is_skipped_not_fatal():
    # Draws straight into a 2px-tall box, which no font size fits; blockdiag
    # shrinks the font to 0, which current Pillow rejects unless patched.
    # Runs in a subprocess so the compat patches stay out of the test process.
    script = f"""
import runpy, sys
compat = runpy.run_path({NWDIAG_SCRIPT!r})
for install in ("_install_pkg_resources_shim", "_install_pillow_shims", "_install_blockdiag_textarea_fix"):
    compat[install]()
from blockdiag.imagedraw.png import ImageDrawEx
from blockdiag.utils import Box
from blockdiag.utils.fontmap import FontInfo
drawer = ImageDrawEx("unused.png")
drawer.set_canvas_size((200, 200))
drawer.textarea(Box(0, 0, 100, 2), "192.168.1.10", FontInfo("sansserif", {DEFAULT_FONT_PATH!r}, 11))
"""
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def request_log():
    requests = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            self.send_response(404)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], requests
    server.shutdown()


def test_uploaded_names_cannot_make_nwdiag_fetch_urls(request_log):
    port, requests = request_log
    url = f"http://127.0.0.1:{port}"
    network = (
        f"config interface \"lan{{router[background='{url}/a.png'];}}network z\"\n"
        "\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n"
    )
    dhcp = f"config host\n\toption name 'x\"];y[background=\"{url}/b.png'\n\toption ip '192.168.1.5'\n"
    interfaces, peers = parse_network(network)

    assert render_png(build_nwdiag_text(interfaces, peers + parse_dhcp(dhcp))).startswith(PNG_MAGIC)
    assert requests == []
