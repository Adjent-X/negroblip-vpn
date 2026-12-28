<p align="center"><img src="data/icons/negroblip-128.png" alt="NegroBlip VPN"></p>

# NegroBlip VPN

A Linux desktop client for WireGuard and OpenVPN.

## Features

- WireGuard and OpenVPN profiles with custom aliases and a built-in config editor
- Connection verification before traffic is routed, with cancel and retries
- Kill switch, private subnet isolation and per-app split tunneling
- Optional Cloudflare WARP port routing while connected
- Live speeds, latency tracking and IP/ASN history
- Startup system checks with suggested optimizations and a tested tunnel MTU
- Offline detection, tray controls and Discord/Vesktop rich presence

## Install

Download the latest installer from [Releases](https://github.com/Adjent-X/negroblip-vpn/releases/latest) and run:

```bash
bash NegroBlip-VPN-*-linux.run
```

Or install from source:

```bash
git clone https://github.com/Adjent-X/negroblip-vpn.git
cd negroblip-vpn
./install.sh
```

The installer detects your package manager, installs the dependencies and adds NegroBlip VPN to your app menu. Supported package managers are `apt`, `dnf`, `pacman`, `zypper` and `xbps`.

On first launch, allow VPN access once so the privileged helper can be installed.

## Uninstall

```bash
~/.local/share/negroblip/install.sh --uninstall
```

## Build

```bash
./build.sh
```

This writes a single-file installer and its checksum to `dist/`.

## Requirements

- Linux with Python 3.10 or newer
- GTK 3, PyGObject, pycairo and dbus-python
- `wireguard-tools`, `openvpn`, `nftables`, `iproute2`, `ping` and `polkit`

## Files

| Path | Purpose |
| --- | --- |
| `negroblip/` | Desktop application |
| `helper/` | Privileged helpers run through pkexec |
| `data/` | Icons and desktop entry |
| `~/.config/negroblip/` | Your profiles, settings and history |
