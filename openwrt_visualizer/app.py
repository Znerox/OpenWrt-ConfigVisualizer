"""Flask app: upload OpenWrt config files, get a rendered network diagram PNG back."""

from __future__ import annotations

from flask import Flask, Response, render_template, request
from werkzeug.datastructures import FileStorage

from . import diagram, render
from .parsing import ParsingError, check_limits, parse_dhcp, parse_hosts_file, parse_network

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # config files are small text files


def _read_upload(upload: FileStorage | None, *, label: str, required: bool) -> str:
    if upload is None or upload.filename == "":
        if required:
            raise ParsingError(f"Missing required '{label}' file upload")
        return ""

    try:
        return upload.read().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ParsingError(f"'{label}' file is not valid UTF-8 text") from exc


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET":
        return render_template("index.html")

    try:
        network_text = _read_upload(request.files.get("network"), label="network", required=True)
        dhcp_text = _read_upload(request.files.get("dhcp"), label="dhcp", required=True)
        hosts_text = _read_upload(request.files.get("hosts"), label="hosts", required=False)
        wg_suffix = request.form.get("wg_suffix", "").strip()

        interfaces, wg_peer_hosts = parse_network(network_text)
        hosts = wg_peer_hosts + parse_dhcp(dhcp_text)
        if hosts_text:
            hosts += parse_hosts_file(hosts_text)
        check_limits(interfaces, hosts)

        diag_text = diagram.build_nwdiag_text(interfaces, hosts, wg_suffix)
        png_bytes = render.render_png(diag_text)
    except ParsingError as exc:
        return render_template("index.html", error=f"Could not parse uploaded files: {exc}"), 400
    except render.RenderError as exc:
        return render_template("index.html", error=f"Could not render diagram: {exc}"), 502

    return Response(png_bytes, mimetype="image/png")


@app.errorhandler(413)
def too_large(_exc):
    return render_template("index.html", error="Uploaded files are too large."), 413
