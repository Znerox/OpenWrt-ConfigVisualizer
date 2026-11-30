import base64
import io
import re

import pytest

from openwrt_visualizer import app as app_module
from openwrt_visualizer import render

NETWORK = b"config interface 'lan'\n\toption ipaddr '192.168.1.1'\n\toption netmask '255.255.255.0'\n"
DHCP = b"config host\n\toption name 'NAS'\n\toption ip '192.168.1.10'\n"


@pytest.fixture
def client(monkeypatch):
    rendered = []

    def fake_render(diag_text):
        rendered.append(diag_text)
        return b"\x89PNG fake"

    monkeypatch.setattr(render, "render_png", fake_render)
    app_module.app.config["TESTING"] = True
    with app_module.app.test_client() as client:
        client.rendered = rendered
        yield client


def upload(client, **files):
    data = {name: (io.BytesIO(content), name) for name, content in files.items() if content is not None}
    return client.post("/", data=data, content_type="multipart/form-data")


def test_form_page(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b'name="network"' in response.data


def test_successful_upload_shows_diagram_with_download_link(client):
    response = upload(client, network=NETWORK, dhcp=DHCP, hosts=b"Printer 192.168.1.20\n")
    assert response.status_code == 200
    assert '"NAS"' in client.rendered[0] and '"Printer"' in client.rendered[0]

    # The PNG is embedded in the page, both as the shown image and as the download link
    page = response.get_data(as_text=True)
    embedded = re.findall(r'"data:image/png;base64,([A-Za-z0-9+/=]+)"', page)
    assert len(embedded) == 2 and all(base64.b64decode(e) == b"\x89PNG fake" for e in embedded)
    assert 'download="network-diagram.png"' in page


def test_missing_required_file(client):
    response = upload(client, network=NETWORK)
    assert response.status_code == 400
    assert b"Missing required" in response.data


@pytest.mark.parametrize("files", [
    {"network": b"\xff\xfe not utf-8", "dhcp": DHCP},
    {"network": b"config interface 'lan\n", "dhcp": DHCP},
    {"network": NETWORK, "dhcp": DHCP, "hosts": b"just-a-name\n"},
])
def test_bad_input_is_a_clean_400(client, files):
    response = upload(client, **files)
    assert response.status_code == 400
    assert b"Traceback" not in response.data


def test_render_failure(client, monkeypatch):
    def failing_render(_text):
        raise render.RenderError("nwdiag failed")

    monkeypatch.setattr(render, "render_png", failing_render)
    response = upload(client, network=NETWORK, dhcp=DHCP)
    assert response.status_code == 502


def test_oversized_upload(client):
    response = upload(client, network=b"#" * (3 * 1024 * 1024), dhcp=DHCP)
    assert response.status_code == 413
