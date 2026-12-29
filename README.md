<p align="center"><img src="media/logo.png" alt="NegroBlip VPN"></p>

# NegroBlip VPN

A desktop client for WireGuard and OpenVPN on Linux and Windows.

> [!WARNING]
> **Stability warning:** NegroBlip VPN is an early release and may be unstable. It has been tested on Debian 13 with XFCE and on Windows Server 2025, so other systems may have bugs or installation problems. The app changes your network routes and firewall rules with administrator access. Use it at your own risk, and do not rely on it for security-critical work.

<p align="center"><img src="media/preview-v3.gif" alt="NegroBlip VPN connecting" width="360"></p>

## Screenshots

<p align="center">
  <img src="media/home-v3.png" alt="Home screen" width="280">
  <img src="media/connected-v3.png" alt="Connected session" width="280">
</p>
<p align="center">
  <img src="media/servers-v2.png" alt="Server list" width="400">
  <img src="media/connection-settings-v2.png" alt="Connection settings" width="400">
</p>
<p align="center">
  <img src="media/ip-history-v2.png" alt="IP history" width="280">
  <img src="media/system-check-v2.png" alt="System check" width="300">
</p>
<p align="center">
  <img src="media/config-editor-v2.png" alt="Config editor" width="360">
  <img src="media/startup.png" alt="Startup screen" width="360">
</p>

<p align="center"><sub>Screenshots use demo profiles and sample data.</sub></p>

## Features

- WireGuard and OpenVPN profiles with custom aliases and a built-in config editor
- Connection verification before traffic is routed, with cancel and retries
- Kill switch that blocks WAN leaks while keeping local network access, plus private subnet isolation and per-app split tunneling
- Optional Cloudflare WARP port routing while connected
- Live speeds, latency tracking and IP/ASN history
- Startup system checks with suggested optimizations and a tested tunnel MTU
- Offline detection, tray controls and Discord/Vesktop rich presence

## Platforms

NegroBlip VPN was built natively for the Linux desktop to make connecting to a VPN client a more familiar and fun experience. A Windows build with the same features is available as its own release.

**A macOS build is under development and coming soon.**

## Install

### Linux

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

For a portable copy, extract `NegroBlip-VPN-*-linux-portable.tar.gz` and run `./NegroBlip-VPN`. Profiles and settings stay in the `userdata` folder next to it.

### Windows

Download `NegroBlip-VPN-*-windows-setup.exe` from the Windows release on [Releases](https://github.com/Adjent-X/negroblip-vpn/releases) and run it. Setup installs WireGuard for Windows, OpenVPN for Windows and the NegroBlip VPN service, and checks that each one works.

For a portable copy, extract `NegroBlip-VPN-*-windows-portable.zip` and run `NegroBlipVPN.exe`. Profiles and settings stay in the `userdata` folder next to it.

## Uninstall

```bash
~/.local/share/negroblip/install.sh --uninstall
```

On Windows, remove NegroBlip VPN from Settings > Apps.

## Build

```bash
./build.sh
```

This writes the Linux installer, the portable archive and their checksums to `dist/`. Windows packages are built by the `Windows build` GitHub Actions workflow.

## Requirements

- Linux with Python 3.10 or newer
- GTK 3, PyGObject, pycairo and dbus-python
- `wireguard-tools`, `openvpn`, `nftables`, `iproute2`, `ping` and `polkit`

Windows:

- Windows 10 version 1809 or newer, or Windows 11, on x64
- Administrator approval during setup. Everything else is included.

## Files

| Path | Purpose |
| --- | --- |
| `negroblip/` | Desktop application |
| `helper/` | Privileged helpers run through pkexec |
| `data/` | Icons and desktop entry |
| `linux/` | Linux dependency checks and portable launcher |
| `windows/` | Windows service, installer and build files |
| `media/` | Screenshots and preview |
| `~/.config/negroblip/` | Your profiles, settings and history on Linux |
| `%APPDATA%\NegroBlip` | Your profiles, settings and history on Windows |
