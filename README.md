## OpenWrt-ConfigVisualizer
A small web app that takes standard OpenWrt config files and renders a network diagram image (interfaces, subnets, and clients), using [nwdiag](https://github.com/blockdiag/nwdiag). It currently supports both Ethernet and WireGuard interfaces.

The final result will be something like this:
<img width="608" height="732" alt="network-diagram" src="https://github.com/user-attachments/assets/7735a782-236e-4349-9c38-eaabef14b9af" />

## Usage

### Run with Docker

```
docker run --rm -p 8000:8000 ghcr.io/znerox/openwrt-configvisualizer:latest
```

Then open `http://localhost:8000/` in a browser.

### Run locally

```
pip install -r requirements.txt
python wsgi.py
```

Then open `http://localhost:8000/`.

### Using the app

Upload these files from your OpenWrt device:
```
/etc/config/network
/etc/config/dhcp
```
Optionally also upload a plain text "hosts" file for clients with a static IP, one per line. Either order works (so an existing `/etc/hosts`-style file can be reused), and `#` comments are ignored:
```
hostname1 192.168.1.20
192.168.1.21 hostname2
```
Each client is placed in the network whose subnet contains its IP (the most specific one, if subnets overlap); clients that match no network are left out. Only IPv4 is shown.
You can optionally give WireGuard networks a name suffix (e.g. `-WG`) to distinguish them from Ethernet networks in the diagram.

Submit the form and the diagram is shown on the page, with a link to download it as a PNG.

## Building the Docker image yourself

```
docker build -t openwrt-configvisualizer .
docker run --rm -p 8000:8000 openwrt-configvisualizer
```
