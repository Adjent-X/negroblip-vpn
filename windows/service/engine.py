"""Tunnel management for the Windows NegroBlip service."""

import base64
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import traceback
import winreg
from pathlib import Path

import divert
import procs
import profiles as P
import wfp
from negroblip.win import net, paths

IFACE = "ngate0"
WARP = "nwarp0"
STATE = paths.state_dir()
RUN = STATE / "private"
STATUS = STATE / "status.json"
WARP_ERROR = STATE / "warp-error"
NO_WAN_IPV6 = RUN / "no-wan-ipv6.json"
NRPT = r"SYSTEM\CurrentControlSet\Services\Dnscache\Parameters\DnsPolicyConfig"
NRPT_KEY = "{6E656772-6F62-4C69-9076-706E00000001}"
IDLE = {"state": "disconnected", "detail": "", "profile": "", "kind": "", "iface": "", "kill_switch": False}


class Failure(Exception):
    def __init__(self, message, code=1, reason="", value=""):
        super().__init__(message)
        self.code, self.reason, self.value = code, reason, value


class Cancelled(Exception):
    pass


def log(message):
    try:
        target = RUN / "service.log"
        if target.exists() and target.stat().st_size > 1_000_000:
            target.replace(RUN / "service.old.log")
        with open(target, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


def replace_file(path, data):
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.02)
    tmp.unlink(missing_ok=True)


def write_private(path, data):
    Path(path).write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def die(message, code=1, reason="", value=""):
    raise Failure(message, code, reason, value)


def wg_exe():
    return paths.wireguard_dir() / "wg.exe"


def wireguard_exe():
    return paths.wireguard_dir() / "wireguard.exe"


def ovpn_exe():
    return paths.openvpn_dir() / "bin" / "openvpn.exe"


def tapctl_exe():
    return paths.openvpn_dir() / "bin" / "tapctl.exe"


def wg(*args):
    return net.run([wg_exe(), *args], timeout=10)


def wireguard_handshake(iface):
    latest, endpoint = 0, ""
    out = wg("show", iface, "dump").stdout.splitlines()
    for line in out[1:]:
        f = line.split("\t")
        if len(f) >= 5:
            try:
                latest = max(latest, int(f[4]))
            except ValueError:
                pass
            if not endpoint and f[2] != "(none)":
                endpoint = f[2]
    return latest, endpoint


def start_wg(name, config, mtu=None):
    if not wireguard_exe().is_file():
        die("WireGuard for Windows is not installed. Reinstall NegroBlip VPN.", reason="wg_interface")
    stop_wg(name)
    lines = []
    for line in P.strip_dns(config).splitlines():
        key = line.split("=", 1)[0].strip().lower()
        if mtu and key in ("mtu", "listenport"):
            continue
        lines.append(line)
        if line.strip().lower() == "[interface]":
            lines.append("Table = off")
            if mtu:
                lines.append(f"MTU = {mtu}")
    target = RUN / f"{name}.conf"
    write_private(target, "\r\n".join(lines) + "\r\n")
    result = net.run([wireguard_exe(), "/installtunnelservice", target], timeout=40)
    if result.returncode:
        log(f"wireguard install failed: {result.stdout} {result.stderr}")
        return None
    end = time.time() + 15
    while time.time() < end:
        a = net.adapter(name)
        if a and a["up"] and (net.source(a, 4) or net.source(a, 6)):
            return a
        time.sleep(0.3)
    dump = net.run([wireguard_exe(), "/dumplog"], timeout=10).stdout
    log(f"{name} did not come up: {net.adapter(name)}\n" + "\n".join(dump.splitlines()[-25:]))
    return None


def stop_wg(name):
    target = RUN / f"{name}.conf"
    if wireguard_exe().is_file() and (target.exists() or net.adapter(name)):
        net.run([wireguard_exe(), "/uninstalltunnelservice", name], timeout=30)
        end = time.time() + 10
        while net.adapter(name) and time.time() < end:
            time.sleep(0.2)
    target.unlink(missing_ok=True)


def set_nrpt(servers):
    clear_nrpt()
    if not servers:
        return
    try:
        with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, f"{NRPT}\\{NRPT_KEY}", 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "Version", 0, winreg.REG_DWORD, 2)
            winreg.SetValueEx(k, "ConfigOptions", 0, winreg.REG_DWORD, 8)
            winreg.SetValueEx(k, "Name", 0, winreg.REG_MULTI_SZ, ["."])
            winreg.SetValueEx(k, "GenericDNSServers", 0, winreg.REG_SZ, ";".join(servers))
            winreg.SetValueEx(k, "IPSECCARestriction", 0, winreg.REG_SZ, "")
    except OSError as exc:
        log(f"nrpt failed: {exc}")
    net.flush_dns()


def clear_nrpt():
    try:
        winreg.DeleteKey(winreg.HKEY_LOCAL_MACHINE, f"{NRPT}\\{NRPT_KEY}")
    except OSError:
        pass


def decode(value, limit=1_000_000):
    data = base64.b64decode(value or "", validate=True)
    if len(data) > limit:
        die("File is too large.")
    return data


def probe_remote(host, port, proto):
    tcp = proto.startswith("tcp")
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM if tcp else socket.SOCK_DGRAM)
    except (OSError, UnicodeError):
        return f"could not resolve {host}"
    error = f"no route to {host}"
    for family, socktype, _p, _c, sockaddr in infos:
        if net.best_route(sockaddr[0]) is None:
            continue
        sock = socket.socket(family, socktype)
        try:
            if tcp:
                sock.settimeout(4)
                sock.connect(sockaddr)
                return ""
            sock.sendto(bytes([0x38]) + os.urandom(8) + bytes(5), sockaddr)
            return ""
        except ConnectionRefusedError:
            error = f"{host}:{port} refused the connection"
        except socket.timeout:
            error = f"{host}:{port} timed out"
        except OSError as exc:
            error = f"{host}:{port} unreachable ({exc.strerror or exc})"
        finally:
            sock.close()
    return error


class Engine:
    def __init__(self):
        self.lock = threading.RLock()
        self.warp_lock = threading.RLock()
        self.router_lock = threading.RLock()
        self.status_lock = threading.Lock()
        self.status = dict(IDLE)
        self.routes = []
        self.probes = []
        self.warp_routes = []
        self.ks = None
        self.iso = None
        self.router = None
        self.split_apps = []
        self.split_sid = ""
        self.warp_on = False
        self.warp_gen = 0
        self.ovpn = None
        self.attempt = ""
        self.cancelled = ""
        self.session = 0
        self.dns = []
        self.uplink = (None, "")
        self.files = {}
        self.base = Path(r"C:\negroblip-profile")
        hooks = {
            "die": die, "write_private": write_private, "read_user_file": self.read_user_file, "RUN": RUN,
            "openvpn_env": self.openvpn_env, "iface_addresses": net.addresses,
            "has_route": lambda a: net.best_route(a) is not None, "stage": self.stage,
            "setup_probe_routes": self.setup_probe_routes, "wireguard_handshake": wireguard_handshake,
            "tunnel_nudge": self.tunnel_nudge, "pause": self.pause, "iface_up": net.exists,
            "ping_ms": self.ping_ms, "check_cancel": self.check_cancel, "tunnel_tcp": self.tunnel_tcp,
            "read_status": self.read_status, "write_status": self.write_status,
        }
        for name in P.HOOKS:
            setattr(P, name, hooks[name])
        P.probe_remote = probe_remote
        self.cleanup()
        exe = paths.service_dir() / paths.HELPER_EXE
        net.netsh("advfirewall", "firewall", "delete", "rule", "name=NegroBlip VPN relay")
        net.netsh("advfirewall", "firewall", "add", "rule", "name=NegroBlip VPN relay", "dir=in", "action=allow",
                  f"program={exe}", "protocol=TCP", "enable=yes")

    # status -------------------------------------------------------------
    def read_status(self):
        with self.status_lock:
            return dict(self.status)

    def write_status(self, **fields):
        with self.status_lock:
            self.status.update(fields)
            self.status["updated"] = int(time.time())
            replace_file(STATUS, json.dumps(self.status))

    def stage(self, detail):
        self.check_cancel()
        self.write_status(state="connecting", detail=detail)

    def check_cancel(self):
        if self.attempt and self.cancelled == self.attempt:
            raise Cancelled()

    def pause(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.check_cancel()
            time.sleep(min(0.1, max(0, end - time.time())))

    def read_user_file(self, path, limit=1_000_000):
        key = os.path.normcase(os.path.normpath(str(path)))
        if key not in self.files:
            die(f"Could not read {Path(path).name}.")
        return decode(self.files[key], limit)

    # probes -------------------------------------------------------------
    def _bound(self, iface, address, kind):
        a = net.adapter(iface)
        version = 6 if ":" in address else 4
        src = net.source(a, version)
        if not src:
            raise OSError("no tunnel address")
        sock = socket.socket(socket.AF_INET6 if version == 6 else socket.AF_INET, kind)
        try:
            net.bind_interface(sock, a)
            sock.bind((src, 0))
        except OSError:
            sock.close()
            raise
        return sock

    def tunnel_tcp(self, iface, address, port, timeout=3):
        try:
            sock = self._bound(iface, address, socket.SOCK_STREAM)
        except OSError:
            return False
        try:
            sock.settimeout(timeout)
            sock.connect((address, port))
            return True
        except OSError:
            return False
        finally:
            sock.close()

    def tunnel_nudge(self, iface, address):
        try:
            sock = self._bound(iface, address, socket.SOCK_DGRAM)
        except OSError:
            return
        try:
            sock.sendto(b"\0", (address, 9))
        except OSError:
            pass
        finally:
            sock.close()

    def ping_ms(self, host, iface=""):
        if not host:
            return None
        src = ""
        if iface:
            src = net.source(net.adapter(iface), 6 if ":" in host else 4)
            if not src:
                return None
        try:
            status, rtt = net.ping(host, src, 1.0)
        except (OSError, ValueError):
            return None
        return rtt if status == 0 else None

    def latency_ms(self, host, iface=""):
        value = self.ping_ms(host, iface)
        if value is not None or not host:
            return value
        src = net.source(net.adapter(iface), 6 if ":" in host else 4) if iface else ""
        if iface and not src:
            return None
        port = 53 if iface else 443
        value = net.tcp_time(host, port, src, 1.0)
        return round(value, 3) if value is not None else None

    def _probe_routes(self, iface, store):
        a = net.adapter(iface)
        if not a:
            return
        hop4 = self.openvpn_env().get("route_vpn_gateway") if iface == IFACE and self.ovpn else None
        for version, dest in ((4, "0.0.0.0/0"), (6, "::/0")):
            if net.source(a, version):
                try:
                    store.append(net.add_route(a, dest, hop4 if version == 4 else None, metric=9000))
                except OSError as exc:
                    log(str(exc))

    def setup_probe_routes(self, iface):
        self._probe_routes(iface, self.probes)

    def _clear(self, store):
        while store:
            net.delete_route(store.pop())

    # openvpn ------------------------------------------------------------
    def openvpn_env(self):
        data = {}
        for name in ("up.env", "route.env"):
            try:
                text = (RUN / "openvpn" / name).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                key, sep, value = line.partition("=")
                if sep and key.startswith(("route_", "ifconfig_", "foreign_option_", "dns_", "trusted_ip")):
                    data[key] = value
        return data

    def _tap(self, hwid):
        tapctl = tapctl_exe()
        self._drop_tap()
        result = net.run([tapctl, "create", "--name", IFACE, "--hwid", hwid], timeout=60)
        if result.returncode:
            log(f"tapctl {hwid}: {result.stdout} {result.stderr}")
            return False
        end = time.time() + 15
        while time.time() < end:
            if net.adapter(IFACE):
                return True
            time.sleep(0.3)
        return False

    def _drop_tap(self):
        if not tapctl_exe().is_file():
            return
        for line in net.run([tapctl_exe(), "list"]).stdout.splitlines():
            parts = [p.strip() for p in line.split("\t")]
            if len(parts) >= 2 and parts[1] == IFACE:
                net.run([tapctl_exe(), "delete", parts[0]], timeout=30)

    def start_openvpn(self, config, auth):
        if not ovpn_exe().is_file():
            die("OpenVPN for Windows is not installed. Reinstall NegroBlip VPN.", reason="ovpn_interface")
        work = RUN / "openvpn"
        drop = {"windows-driver", "ip-win32", "route-method", "block-outside-dns", "register-dns", "txqueuelen",
                "route-delay", "connect-retry-max", "dhcp-renew", "dhcp-release", "dhcp-pre-release", "dhcp-internal",
                "tap-sleep", "show-net-up", "block-ipv6", "fast-io", "mtu-disc"}
        kept = [line for line in config.splitlines() if line.split(" ", 1)[0] not in drop]
        profile = work / "client.ovpn"
        write_private(profile, "\n".join(kept) + "\n")
        for name in ("up", "route"):
            write_private(work / f"{name}.bat", f'@echo off\r\nset > "{work / (name + ".env")}"\r\nexit /b 0\r\n')
        needs_tap = any(line.split(" ", 1)[0] in ("fragment", "disable-dco") for line in kept)
        drivers = [("tap0901", "tap-windows6")] if needs_tap else [("ovpn-dco", "ovpn-dco"), ("tap0901", "tap-windows6")]
        logf = RUN / "openvpn.log"
        for hwid, driver in drivers:
            if not self._tap(hwid):
                continue
            cmd = [str(ovpn_exe()), "--config", str(profile), "--dev", "tun", "--dev-node", IFACE]
            if driver == "tap-windows6":
                cmd.append("--disable-dco")
            cmd += ["--log", str(logf), "--verb", "3", "--route-noexec",
                   "--route-delay", "0", "--script-security", "2", "--up", str(work / "up.bat"),
                   "--route-up", str(work / "route.bat"), "--connect-retry-max", "2"]
            if auth:
                write_private(work / "auth", auth)
                cmd += ["--auth-user-pass", str(work / "auth"), "--auth-nocache"]
            logf.unlink(missing_ok=True)
            self.ovpn = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, creationflags=net.NO_WINDOW, cwd=str(work))
            end = time.time() + 40
            retry = False
            while time.time() < end:
                text = logf.read_text(encoding="utf-8", errors="replace") if logf.exists() else ""
                if "Initialization Sequence Completed" in text:
                    a = net.adapter(IFACE)
                    if a:
                        net.set_dns(a, [])
                    return IFACE
                if "AUTH_FAILED" in text:
                    die("OpenVPN authentication failed. Check the username and password.", reason="ovpn_auth")
                if "VERIFY ERROR" in text or "VERIFY X509NAME ERROR" in text:
                    die("OpenVPN could not verify the server certificate.", reason="ovpn_cert")
                if self.ovpn.poll() is not None or "Exiting due to fatal error" in text:
                    if driver == "ovpn-dco" and re.search(r"dco|ovpn-dco|Options error", text, re.I) \
                            and "TLS key negotiation failed" not in text:
                        log("DCO failed, retrying with TAP: " + text[-600:])
                        self._kill_ovpn()
                        retry = True
                        break
                    log(text[-1500:])
                    die("OpenVPN failed to connect. Check the profile and credentials.", reason="ovpn_failed")
                self.pause(0.4)
            if retry:
                continue
            text = logf.read_text(encoding="utf-8", errors="replace") if logf.exists() else ""
            log(text[-1500:])
            if "TLS key negotiation failed" in text or "TLS Error" in text:
                die("OpenVPN TLS negotiation failed. The server did not answer or the keys do not match.",
                    reason="ovpn_tls")
            die("OpenVPN timed out before the tunnel came up.", reason="ovpn_timeout")
        die("OpenVPN could not create its network adapter.", reason="ovpn_interface")

    def _kill_ovpn(self):
        if self.ovpn:
            self.ovpn.kill()
            try:
                self.ovpn.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.ovpn = None

    def stop_openvpn(self):
        self._kill_ovpn()
        if (RUN / "openvpn").exists() or net.adapter(IFACE):
            self._drop_tap()
        shutil.rmtree(RUN / "openvpn", ignore_errors=True)

    # routing ------------------------------------------------------------
    def _bypass(self, endpoints):
        by_luid = {a["luid"]: a for a in net.adapters()}
        for ep in endpoints:
            r = net.best_route(ep)
            a = by_luid.get(r["luid"]) if r else None
            if not a or a["name"].startswith(net.OWN):
                continue
            ip = ipaddress.ip_address(ep)
            hop = r["hop"] if r["hop"] and not ipaddress.ip_address(r["hop"]).is_unspecified else None
            if hop is None:
                continue
            try:
                self.routes.append(net.add_route(a, f"{ep}/{ip.max_prefixlen}", hop, metric=0))
            except OSError as exc:
                log(str(exc))

    def _promote(self, a, networks, hop4=None, hop6=None):
        for n in networks:
            if not net.source(a, n.version):
                continue
            hop = hop4 if n.version == 4 else hop6
            parts = list(n.subnets(1)) if n.prefixlen == 0 else [n]
            for part in parts:
                try:
                    self.routes.append(net.add_route(a, str(part), hop, metric=0))
                except OSError as exc:
                    if n.prefixlen <= 1:
                        raise
                    log(str(exc))

    def promote(self, kind, config, endpoints):
        a = net.adapter(IFACE)
        if not a:
            die("The tunnel interface disappeared.", reason="wg_interface" if kind == "wireguard" else "ovpn_interface")
        self._bypass(endpoints)
        if kind == "wireguard":
            self._promote(a, P.wg_allowed(config))
            self.dns = P.profile_dns(config)
        else:
            env = self.openvpn_env()
            gw = env.get("route_vpn_gateway") or env.get("ifconfig_remote") or None
            gw6 = env.get("ifconfig_ipv6_remote") or None
            outside = env.get("route_net_gateway") or ""
            redirect = P.openvpn_redirect(config)
            for n, via in P.openvpn_routes(env):
                if via == outside:
                    continue
                self._promote(a, [n], via if n.version == 4 else None, via if n.version == 6 else None)
            if redirect is not None and gw:
                self._promote(a, [ipaddress.ip_network("0.0.0.0/0")], gw)
                if "ipv6" in redirect and gw6:
                    self._promote(a, [ipaddress.ip_network("::/0")], None, gw6)
            self.dns = P.openvpn_dns(env) or self._openvpn_dns_fallback(config)
        net.set_metric(a, 1)
        self.apply_dns(a)

    def _openvpn_dns_fallback(self, config):
        options = list(P.openvpn_options(config))
        logf = RUN / "openvpn.log"
        text = logf.read_text(encoding="utf-8", errors="replace") if logf.exists() else ""
        for match in re.finditer(r"PUSH_REPLY,([^']*)'", text):
            for item in match.group(1).split(","):
                parts = item.split()
                if parts:
                    options.append((parts[0], parts[1:]))
        servers = []
        for name, args in options:
            candidates = []
            if name == "dhcp-option" and len(args) >= 2 and args[0] in ("DNS", "DNS6"):
                candidates = [args[1]]
            elif name == "dns" and "address" in args:
                candidates = args[args.index("address") + 1:]
            for c in candidates:
                try:
                    servers.append(str(ipaddress.ip_address(c.strip("[]"))))
                except ValueError:
                    pass
        return list(dict.fromkeys(servers))

    def apply_dns(self, a):
        families = P.iface_families(IFACE)
        servers = [s for s in self.dns if ipaddress.ip_address(s).version in families] or list(self.dns)
        if servers:
            net.set_dns(a, servers)
            set_nrpt(servers)

    def ensure_dns(self):
        if self.dns:
            return
        a = net.adapter(IFACE)
        if not a:
            return
        families = P.iface_families(IFACE)
        self.dns = ["1.1.1.1", "9.9.9.9"] if 4 in families else ["2606:4700:4700::1111", "2620:fe::fe"]
        self.apply_dns(a)

    # firewall -----------------------------------------------------------
    def enable_kill_switch(self, endpoints):
        luids = [a["luid"] for a in net.adapters() if a["name"] in (IFACE, WARP)]
        apps = [p for p in self.split_apps if os.path.isfile(p)]
        if self.split_apps:
            apps.append(str(paths.service_dir() / paths.HELPER_EXE))
        if self.ovpn:
            apps.append(str(ovpn_exe()))
        try:
            fresh = wfp.kill_switch(luids, endpoints, apps)
        except OSError as exc:
            die(f"Kill switch failed: {exc}")
        old, self.ks = self.ks, fresh
        if old:
            old.close()

    def disable_kill_switch(self):
        if self.ks:
            self.ks.close()
            self.ks = None

    def refresh_kill_switch(self):
        if self.ks:
            try:
                self.enable_kill_switch(self.read_status().get("endpoints") or [])
            except Failure as exc:
                log(str(exc))

    def enable_isolation(self, subnets):
        self.disable_isolation()
        a = net.adapter(IFACE)
        if not subnets or not a:
            return False
        try:
            self.iso = wfp.isolation(a["luid"], subnets)
        except OSError as exc:
            die(f"Subnet isolation failed: {exc}")
        return True

    def disable_isolation(self):
        if self.iso:
            self.iso.close()
            self.iso = None

    # split and divert ---------------------------------------------------
    def apply_split(self, data, sid):
        apps = []
        if isinstance(data, dict) and data.get("enabled") and isinstance(data.get("bypass"), list):
            for item in data["bypass"][:500]:
                if isinstance(item, str) and item.lower().endswith(".exe") and os.path.isabs(item):
                    apps.append(item)
        self.split_apps, self.split_sid = apps, sid
        try:
            self.rebuild_router()
        except OSError as exc:
            self.split_apps = []
            die(f"Split tunnel failed: {exc}")

    def rebuild_router(self):
        with self.router_lock:
            self._rebuild_router()

    def _rebuild_router(self):
        old, self.router = self.router, None
        if old:
            old.stop()
        base = net.adapter(IFACE)
        if not base:
            return
        split = warp = None
        if self.split_apps:
            up, _gw = net.uplink()
            if up:
                split = divert.Target(up)
        if self.warp_on:
            wa = net.adapter(WARP)
            if wa:
                warp = divert.Target(wa, 1280)
        if split or warp:
            skip = self.read_status().get("endpoints") or getattr(self, "endpoints", [])
            self.router = divert.Router(base, split, self.split_apps, self.split_sid, warp, P.WARP_PORTS, skip)

    # lifecycle ----------------------------------------------------------
    def cleanup(self):
        clear_nrpt()
        stop_wg(WARP)
        stop_wg(IFACE)
        self.stop_openpid()
        self.stop_openvpn()
        WARP_ERROR.unlink(missing_ok=True)
        self.write_status(**IDLE)

    def stop_openpid(self):
        pidf = RUN / "openvpn.pid"
        try:
            pid = int(pidf.read_text())
            if procs.image(pid).lower().endswith("openvpn.exe"):
                net.run([paths.system32("taskkill.exe"), "/F", "/PID", pid])
        except (OSError, ValueError):
            pass
        pidf.unlink(missing_ok=True)

    def disconnect(self):
        self.session += 1
        self.disable_kill_switch()
        self._clear(self.routes)
        clear_nrpt()
        self.dns = []
        self.warp_down()
        WARP_ERROR.unlink(missing_ok=True)
        self._clear(self.probes)
        self.split_apps = []
        if self.router:
            self.router.stop()
            self.router = None
        self.disable_isolation()
        stop_wg(IFACE)
        self.stop_openvpn()
        (RUN / "openvpn.pid").unlink(missing_ok=True)
        net.flush_dns()
        self.write_status(state="disconnected", detail="", profile="", kind="", iface="", kill_switch=False,
                          split_path="", reason="", reason_value="", isolate=False, subnets=[], endpoints=[])

    def connect(self, req, sid):
        attempt = str(req.get("attempt") or "")
        self.attempt = attempt if re.fullmatch(r"[A-Za-z0-9]{8,64}", attempt) else ""
        try:
            self.check_cancel()
        except Cancelled:
            self.cancelled = ""
            self.write_status(state="disconnected", detail="Connection attempt cancelled.", reason="cancelled")
            raise Failure("Connection attempt cancelled.", 3, "cancelled")
        if self.read_status().get("state") in ("connected", "blocked", "connecting"):
            self.disconnect()
        name = os.path.basename(str(req.get("name") or "profile"))
        try:
            text = decode(req.get("profile")).decode("utf-8", errors="replace")
            if "\x00" in text:
                die("Profile file contains invalid characters.")
            if name.lower().endswith(".ovpn") or re.search(r"(?m)^\s*remote\s+", text):
                kind = "openvpn"
            elif "[Interface]" in text and "PrivateKey" in text:
                kind = "wireguard"
                text = P.sanitize_wireguard(text)
            else:
                die("File is not an OpenVPN or WireGuard client profile.")
            self.files = {}
            for rel, data in (req.get("files") or {}).items():
                self.files[os.path.normcase(os.path.normpath(str(self.base / rel)))] = data
            auth = decode(req.get("auth"), 4096) if req.get("auth") else b""
            self.enforce_no_wan_ipv6()
            endpoints = P.endpoints_for(kind, text)
        except Failure as exc:
            self.write_status(state="error", detail=str(exc), reason=exc.reason, reason_value=exc.value)
            raise
        if NO_WAN_IPV6.exists() and any(":" not in e for e in endpoints):
            endpoints = [e for e in endpoints if ":" not in e]
        self.disconnect()
        self.endpoints = endpoints
        kill_switch = bool(req.get("kill_switch"))
        split = req.get("split")
        split_path = str(req.get("split_path") or "") if split else ""
        self.write_status(state="connecting", detail="Starting tunnel", profile=name, kind=kind, kill_switch=False,
                          latency={}, endpoints=endpoints)
        self.uplink = net.uplink()
        try:
            P.screen_profile(kind, text)
            self.stage("Starting tunnel")
            if kind == "wireguard":
                config = text
                if not start_wg(IFACE, config):
                    die("WireGuard interface did not come up.", reason="wg_interface")
            else:
                work = RUN / "openvpn"
                shutil.rmtree(work, ignore_errors=True)
                work.mkdir()
                config = P.sanitize_openvpn(text, self.base, work)
                try:
                    self.start_openvpn(config, auth)
                finally:
                    if self.ovpn:
                        write_private(RUN / "openvpn.pid", str(self.ovpn.pid))
            gateway = P.verify_tunnel(kind, config, IFACE, req.get("wan_check", True) is not False)
            subnets = P.private_subnets(kind, config, IFACE, gateway)
            isolated = self.enable_isolation(subnets) if req.get("isolate") else False
            outside = False
            if not gateway or (self.ping_ms(gateway, IFACE) is None and self.ping_ms(gateway, IFACE) is None):
                if endpoints:
                    gateway, outside = endpoints[0], True
            self.stage("Enabling tunnel routing")
            self.promote(kind, config, endpoints)
            full = P.full_tunnel(kind, config)
            if split:
                self.apply_split(split, sid)
            if kill_switch:
                if full:
                    self.ensure_dns()
                self.enable_kill_switch(endpoints)
            up = self.uplink[0]
            if up and (full or kill_switch):
                try:
                    net.reset_connections([net.source(up, 4)] if net.source(up, 4) else [])
                except Exception:
                    pass
            self.write_status(
                state="connected", detail="Connected", profile=name, kind=kind, iface=IFACE,
                kill_switch=kill_switch, isolate=isolated, subnets=subnets, split_path=split_path,
                endpoints=endpoints, connected_at=int(time.time()), handshake=0, rx_bytes=0, tx_bytes=0,
                addresses=[], endpoint=endpoints[0] if endpoints else "", gateway=gateway, gateway_outside=outside,
                wan_target="1.1.1.1" if full else "",
                latency={"gateway_sum": 0.0, "gateway_count": 0, "wan_sum": 0.0, "wan_count": 0},
            )
            self.publish_stats(self.read_status())
            self.check_cancel()
        except Cancelled:
            self.disconnect()
            self.cancelled = ""
            self.write_status(detail="Connection attempt cancelled.", reason="cancelled")
            raise Failure("Connection attempt cancelled.", 3, "cancelled")
        except Failure as exc:
            log(f"connect failed: {exc}")
            self.disconnect()
            self.write_status(state="error", detail=str(exc), reason=exc.reason, reason_value=exc.value)
            raise
        except Exception as exc:
            log(traceback.format_exc())
            self.disconnect()
            self.write_status(state="error", detail=str(exc), reason="", reason_value="")
            raise Failure(str(exc) or exc.__class__.__name__)
        finally:
            self.files = {}
            self.attempt = ""
        threading.Thread(target=self.watch, args=(self.session,), daemon=True).start()

    def publish_stats(self, status):
        rx, tx = net.counters(IFACE) or (0, 0)
        fields = {"rx_bytes": rx, "tx_bytes": tx, "addresses": net.addresses(IFACE)}
        if status.get("kind") == "wireguard":
            hs, ep = wireguard_handshake(IFACE)
            fields["handshake"] = hs
            if ep:
                fields["endpoint"] = ep
        elif status.get("endpoints"):
            fields["endpoint"] = status["endpoints"][0]
        if self.read_status().get("state") in ("connected", "blocked", "connecting"):
            self.write_status(**fields)

    def watch(self, session):
        ticks = 0
        while session == self.session:
            status = self.read_status()
            if status.get("state") != "connected":
                return
            alive = net.exists(IFACE) and (self.ovpn is None or self.ovpn.poll() is None)
            if not alive:
                time.sleep(1.5)
                if net.exists(IFACE) and (self.ovpn is None or self.ovpn.poll() is None):
                    continue
                with self.lock:
                    if session != self.session:
                        return
                    self.disable_isolation()
                    self.warp_down()
                    if self.router:
                        self.router.stop()
                        self.router = None
                    if self.read_status().get("kill_switch"):
                        self.write_status(state="blocked", detail="Tunnel dropped. Kill switch is blocking WAN traffic.")
                    else:
                        self.disconnect()
                        self.write_status(detail="Tunnel dropped. Your normal connection was restored.")
                return
            try:
                if ticks % 2 == 0:
                    self.publish_stats(status)
                if ticks % 10 == 0:
                    self.enforce_no_wan_ipv6()
                if ticks % 3 == 0:
                    self.sample_latency(status)
            except Exception:
                log(traceback.format_exc())
            ticks += 1
            time.sleep(1)

    def sample_latency(self, status):
        latency = dict(status.get("latency") or {})
        gateway, wan = status.get("gateway") or "", status.get("wan_target") or ""
        samples = {
            "gateway": self.latency_ms(gateway, "" if status.get("gateway_outside") else IFACE) if gateway else None,
            "wan": self.latency_ms(wan, IFACE) if wan else None,
        }
        for name, value in samples.items():
            latency[name] = value
            if value is not None:
                latency[f"{name}_sum"] = round(float(latency.get(f"{name}_sum") or 0) + value, 3)
                latency[f"{name}_count"] = int(latency.get(f"{name}_count") or 0) + 1
        latency["sampled_at"] = int(time.time())
        if self.read_status().get("state") == "connected":
            self.write_status(latency=latency)

    def enforce_no_wan_ipv6(self):
        if not NO_WAN_IPV6.exists():
            return
        up, _ = net.uplink()
        if up and any(":" in x for x in up["addrs"]):
            name = up["name"].replace("'", "''")
            net.powershell(f"Disable-NetAdapterBinding -Name '{name}' -ComponentID ms_tcpip6")

    # warp ---------------------------------------------------------------
    def warp_note(self, message):
        replace_file(WARP_ERROR, message)

    def warp_error(self, message):
        self.warp_down()
        self.warp_note(message)
        raise Failure(message)

    def warp_down(self):
        with self.warp_lock:
            self.warp_gen += 1
            was = self.warp_on
            self.warp_on = False
            if was:
                try:
                    self.rebuild_router()
                except OSError as exc:
                    log(str(exc))
            self._clear(self.warp_routes)
            stop_wg(WARP)
            if was:
                self.refresh_kill_switch()

    def warp_alive(self):
        for address, port in P.WAN_TARGETS:
            if self.ping_ms(address, WARP) is not None or self.tunnel_tcp(WARP, address, port, 2):
                return True
        return False

    def warp_handshake(self, timeout):
        end = time.time() + timeout
        while time.time() < end:
            if wireguard_handshake(WARP)[0]:
                return True
            if self.read_status().get("state") != "connected" or self.warp_session != self.session:
                self.warp_error("The VPN disconnected before WARP started.")
            self.tunnel_nudge(WARP, "1.1.1.1")
            time.sleep(0.4)
        return False

    def warp_up(self, req, sid):
        before = self.read_status()
        if before.get("state") != "connected":
            self.warp_error("Connect to a server before using WARP routing.")
        owner = int(req.get("owner") or 0)
        started = procs.started(owner)
        if not started:
            self.warp_error("Owner process is not running.")
        if sid and procs.owner(owner) != sid:
            self.warp_error("Owner process belongs to another user.")
        self.warp_down()
        WARP_ERROR.unlink(missing_ok=True)
        try:
            config = P.strip_dns(P.sanitize_wireguard(decode(req.get("config"), 64_000).decode("utf-8", "replace")))
        except (Failure, ValueError):
            self.warp_error("WARP config is invalid.")
        try:
            self._warp_start(config, owner, started, before)
        except Failure:
            raise
        except Exception as exc:
            log(traceback.format_exc())
            self.warp_error(f"WARP routing failed: {exc}")

    def _warp_start(self, config, owner, started, before):
        session = before.get("connected_at")
        self.warp_session = self.session
        endpoints, peers = P.wg_values(config, "endpoint"), P.wg_values(config, "publickey")
        if len(endpoints) != 1 or len(peers) != 1:
            self.warp_error("WARP config is invalid.")
        host, _, port = endpoints[0].rpartition(":")
        host = host.strip("[]")
        try:
            infos = socket.getaddrinfo(host, int(port), type=socket.SOCK_DGRAM)
        except (OSError, ValueError, UnicodeError):
            self.warp_error(f"Could not resolve WARP server {host}.")
        base = net.adapter(IFACE)
        addresses = sorted({i[4][0] for i in infos}, key=lambda a: ":" in a)
        address = next((a for a in addresses if (net.best_route(a) or {}).get("luid") == base["luid"]), "")
        if not address:
            self.warp_error("WARP can only run when the VPN routes internet traffic.")
        target = f"[{address}]" if ":" in address else address
        lines = [f"Endpoint = {target}:{port}" if l.split("=", 1)[0].strip().lower() == "endpoint" else l
                 for l in config.splitlines()]
        mine = {a.split("/")[0] for v in P.wg_values(config, "address") for a in v.split(",")}
        if any(a.split("/")[0] in {m.strip() for m in mine} for a in base["addrs"]):
            self.warp_error("WARP cannot run on top of another WARP tunnel on Windows.")
        wa = start_wg(WARP, "\n".join(lines), mtu=1280)
        if not wa:
            self.warp_error("WARP tunnel did not start.")
        net.set_metric(wa, 5000)
        self._probe_routes(WARP, self.warp_routes)
        self.refresh_kill_switch()
        if not self.warp_handshake(8):
            for alt in ("500", "4500", "1701", "2408"):
                if alt == port:
                    continue
                wg("set", WARP, "peer", peers[0], "endpoint", f"{target}:{alt}")
                if self.warp_handshake(5):
                    break
            else:
                self.warp_error("WARP handshake timed out.")
        if not self.warp_alive() and not self.warp_alive():
            self.warp_error("WARP connected, but no traffic came back through it.")
        status = self.read_status()
        if status.get("state") != "connected" or status.get("connected_at") != session \
                or self.warp_session != self.session:
            self.warp_error("The VPN disconnected before WARP started.")
        if procs.started(owner) != started:
            self.warp_error("NegroBlip closed before WARP started.")
        self.warp_on = True
        self.rebuild_router()
        gen = self.warp_gen
        threading.Thread(target=self.warp_watch, args=(owner, started, session, gen), daemon=True).start()

    def warp_watch(self, owner, started, session, gen):
        misses, nxt = 0, time.time() + 15
        while gen == self.warp_gen and procs.started(owner) == started and net.exists(WARP):
            status = self.read_status()
            if status.get("state") != "connected" or status.get("connected_at") != session:
                break
            if self.router and self.router.error:
                self.warp_note(self.router.error)
                break
            if time.time() >= nxt:
                nxt = time.time() + 15
                if time.time() - wireguard_handshake(WARP)[0] > 200 or not self.warp_alive():
                    misses += 1
                    nxt = time.time() + 5
                else:
                    misses = 0
                if misses >= 3:
                    self.warp_note("WARP stopped responding.")
                    break
            time.sleep(1)
        with self.warp_lock:
            if gen == self.warp_gen:
                self.warp_down()
