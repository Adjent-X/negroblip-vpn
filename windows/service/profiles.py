"""Profile parsing and tunnel checks shared with the Linux helper.

Generated from helper/negroblip-helper by windows/extract_profiles.py.
The Windows service supplies the platform hooks listed in HOOKS.
"""

import ipaddress
import os
import re
import shlex
import socket
import time
from pathlib import Path

HOOKS = ("die", "write_private", "read_user_file", "RUN", "openvpn_env", "iface_addresses", "has_route",
         "stage", "setup_probe_routes", "wireguard_handshake", "tunnel_nudge", "pause", "iface_up", "ping_ms",
         "check_cancel", "tunnel_tcp", "read_status", "write_status")

WARP_PORTS = "80, 443, 19302, 8080, 8443, 3478-3480"


WAN_TARGETS = (("1.1.1.1", 443), ("8.8.8.8", 443), ("9.9.9.9", 443))


WAN_TARGETS6 = (("2606:4700:4700::1111", 443), ("2001:4860:4860::8888", 443))


WG_KEYS = {
    "privatekey", "address", "dns", "mtu", "listenport", "fwmark", "table",
    "publickey", "presharedkey", "allowedips", "endpoint", "persistentkeepalive",
}


OVPN_INLINE = {
    "ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12",
    "crl-verify", "dh", "secret", "extra-certs", "http-proxy-user-pass",
    "peer-fingerprint", "auth-user-pass",
}


OVPN_FILES = {
    "ca", "cert", "key", "tls-auth", "tls-crypt", "tls-crypt-v2", "pkcs12",
    "crl-verify", "dh", "secret", "extra-certs", "auth-user-pass",
}


OVPN_ALLOWED = OVPN_FILES | {
    "client", "tls-client", "pull", "pull-filter", "dev", "dev-type", "proto",
    "remote", "remote-random", "remote-random-hostname", "port", "rport", "lport",
    "nobind", "bind", "local", "float", "resolv-retry", "persist-key", "persist-tun",
    "persist-remote-ip", "cipher", "data-ciphers", "data-ciphers-fallback", "ncp-ciphers",
    "ncp-disable", "auth", "auth-nocache", "auth-retry", "auth-token", "static-challenge",
    "comp-lzo", "compress", "allow-compression", "verb", "mute", "mute-replay-warnings",
    "remote-cert-tls", "remote-cert-ku", "remote-cert-eku", "ns-cert-type",
    "verify-x509-name", "peer-fingerprint", "tls-version-min", "tls-version-max",
    "tls-cipher", "tls-ciphersuites", "tls-cert-profile", "tls-timeout", "key-direction",
    "keysize", "reneg-sec", "reneg-bytes", "reneg-pkts", "hand-window", "tran-window",
    "keepalive", "ping", "ping-restart", "ping-exit", "ping-timer-rem", "inactive",
    "explicit-exit-notify", "connect-retry", "connect-retry-max", "connect-timeout",
    "server-poll-timeout", "single-session", "tun-mtu", "tun-mtu-extra", "link-mtu",
    "mssfix", "fragment", "mtu-disc", "sndbuf", "rcvbuf", "fast-io", "txqueuelen",
    "redirect-gateway", "redirect-private", "route", "route-ipv6", "route-gateway",
    "route-metric", "route-delay", "route-nopull", "route-noexec", "max-routes",
    "allow-pull-fqdn", "dhcp-option", "dns", "block-outside-dns", "block-ipv6",
    "topology", "ifconfig", "ifconfig-ipv6", "ifconfig-nowarn", "push-peer-info",
    "setenv", "setenv-safe", "ignore-unknown-option", "disable-dco", "disable-occ",
    "http-proxy", "http-proxy-retry", "http-proxy-timeout", "socks-proxy",
    "socks-proxy-retry", "proto-force", "compat-mode", "providers", "engine",
    "machine-readable-output", "replay-window", "no-replay", "ecdh-curve",
    "tls-groups", "prng", "shaper", "passtos", "mark", "bind-dev", "ip-win32",
    "register-dns", "route-method", "windows-driver", "tap-sleep", "show-net-up",
    "dhcp-renew", "dhcp-release", "dhcp-pre-release", "dhcp-internal",
    "allow-recursive-routing", "session-name", "tls-exit", "x509-username-field",
    "remote-cert-tls", "client-cert-not-required", "verify-client-cert",
    "tls-crypt-v2-verify", "data-channel-offload", "ignore-unknown-option",
    "keepalive-timeout", "connect-freq", "auth-gen-token", "reneg-sec",
}


OVPN_DROP = {
    "dev", "dev-type", "verb", "machine-readable-output", "engine", "providers",
    "tls-crypt-v2-verify", "mark", "bind-dev", "route-noexec", "user", "group",
    "script-security", "up", "down", "down-pre", "up-restart", "up-delay",
    "route-up", "route-pre-down", "ipchange", "tls-verify", "auth-user-pass-verify",
    "client-connect", "client-disconnect", "learn-address", "log", "log-append",
    "status", "status-version", "writepid", "daemon", "syslog", "management",
    "management-hold", "management-query-passwords", "management-client-auth",
    "management-client-user", "management-client-group", "management-signal",
    "management-forget-disconnect", "management-up-down", "management-log-cache",
    "management-query-proxy", "management-query-remote", "management-external-key",
    "management-external-cert", "management-client", "suppress-timestamps",
    "errors-to-stderr", "nice", "mlock", "ifconfig-noexec", "ifconfig-pool-persist",
    "client-config-dir", "ccd-exclusive", "tmp-dir", "chroot", "cd", "plugin",
    "askpass", "config", "setcon", "pkcs11-providers", "pkcs11-id",
    "pkcs11-id-management", "pkcs11-pin-cache", "pkcs11-cert-private",
    "cryptoapicert", "capath", "tls-export-cert", "genkey", "test-crypto",
    "show-ciphers", "show-digests", "show-engines", "show-tls", "show-curves",
    "show-groups", "mktun", "rmtun", "dev-node", "lladdr", "iproute", "service",
    "replay-persist", "tls-crypt-v2-max-age", "x509-track", "memstats",
    "client-crresponse", "server", "server-ipv6", "server-bridge", "mode",
    "tls-server", "push", "client-to-client", "duplicate-cn",
}


OVPN_REJECT = {
    "plugin", "config", "cd", "chroot", "askpass", "pkcs11-providers", "pkcs11-id",
    "server", "server-ipv6", "server-bridge", "mode", "tls-server", "mktun", "rmtun",
    "genkey", "test-crypto", "show-ciphers", "show-digests", "show-engines",
    "show-tls", "show-curves", "show-groups", "iproute", "service", "capath",
}


def sanitize_wireguard(text):
    lines = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if line.lower() in ("[interface]", "[peer]"):
            lines.append(line)
            continue
        if "=" not in line:
            die("WireGuard profile has an invalid line.")
        key, value = (part.strip() for part in line.split("=", 1))
        lowered = key.lower()
        if lowered in ("preup", "postup", "predown", "postdown", "saveconfig"):
            die(f"WireGuard option {key} is not allowed.")
        if lowered not in WG_KEYS:
            die(f"Unsupported WireGuard option {key}.")
        if lowered in ("fwmark", "table"):
            continue
        if not re.fullmatch(r"[A-Za-z0-9+/=.:_,\[\] \t-]*", value):
            die(f"WireGuard option {key} has an invalid value.")
        lines.append(f"{key} = {value}")
    return "\n".join(lines) + "\n"


def ovpn_quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def ovpn_tokens(line):
    lexer = shlex.shlex(line, posix=True)
    lexer.whitespace_split = True
    lexer.commenters = "#;"
    try:
        return list(lexer)
    except ValueError:
        die("OpenVPN profile has an invalid line.")


def sanitize_openvpn(text, base_dir, work_dir):
    out = []
    counter = 0
    lines = iter(text.splitlines())
    depth = 0

    def stage_file(name, value):
        nonlocal counter
        source = Path(value)
        if not source.is_absolute():
            source = base_dir / source
        counter += 1
        target = work_dir / f"{name}-{counter}"
        write_private(target, read_user_file(source))
        return str(target)

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped[0] in "#;":
            continue
        tag = re.fullmatch(r"<(/?)([A-Za-z0-9_-]+)>", stripped)
        if tag:
            closing, name = tag.group(1), tag.group(2)
            if name == "connection":
                depth += -1 if closing else 1
                if depth < 0 or depth > 1:
                    die("OpenVPN profile has an invalid connection block.")
                out.append(stripped)
                continue
            if closing or name not in OVPN_INLINE:
                die(f"Unsupported OpenVPN block <{name}>.")
            body = []
            for inner in lines:
                if inner.strip() == f"</{name}>":
                    break
                if inner.strip().startswith(f"</{name}>"):
                    die(f"OpenVPN block <{name}> is malformed.")
                body.append(inner)
            else:
                die(f"OpenVPN block <{name}> is not closed.")
            out.append(f"<{name}>")
            out.extend(body)
            out.append(f"</{name}>")
            continue
        if stripped.startswith("<"):
            die("OpenVPN profile has an invalid block.")
        tokens = ovpn_tokens(stripped)
        if not tokens:
            continue
        name = tokens[0][2:] if tokens[0].startswith("--") else tokens[0]
        args = tokens[1:]
        if name in OVPN_REJECT:
            die(f"OpenVPN option {name} is not allowed.")
        if name in OVPN_DROP or name.startswith("management"):
            continue
        if name not in OVPN_ALLOWED:
            die(f"Unsupported OpenVPN option {name}.")
        if name in ("setenv", "setenv-safe"):
            if args and args[0] == "opt" and len(args) > 1:
                name, args = args[1], args[2:]
                if name in OVPN_REJECT:
                    die(f"OpenVPN option {name} is not allowed.")
                if name in OVPN_DROP or name not in OVPN_ALLOWED or name in ("setenv", "setenv-safe"):
                    continue
            elif args and args[0] in ("CLIENT_CERT", "CLIENT_KEY", "FORWARD_COMPATIBLE", "PUSH_PEER_INFO"):
                pass
            else:
                continue
        if name in OVPN_FILES and args and args[0] != "[inline]":
            if not (name == "dh" and args[0] == "none"):
                args = [stage_file(name, args[0]), *args[1:]]
        if name in ("http-proxy", "socks-proxy"):
            args = args[:2]
        if name == "crl-verify" and len(args) > 1:
            die("OpenVPN crl-verify directories are not supported.")
        out.append(" ".join([name, *(ovpn_quote(arg) for arg in args)]))
    if depth:
        die("OpenVPN profile has an unclosed connection block.")
    return "\n".join(out) + "\n"


def resolve_host(host):
    host = host.strip().strip("[]")
    found = []
    try:
        for family, _type, _proto, _canon, sockaddr in socket.getaddrinfo(host, None):
            if family == socket.AF_INET:
                found.append(sockaddr[0])
            elif family == socket.AF_INET6:
                found.append(sockaddr[0])
    except (OSError, UnicodeError) as exc:
        die(f"Could not resolve VPN server {host}: {exc}", reason="resolve", value=host)
    if not found:
        die(f"Could not resolve VPN server {host}.", reason="resolve", value=host)
    return sorted(set(found))


def endpoints_for(kind, text):
    hosts = []
    if kind == "openvpn":
        hosts = list(dict.fromkeys(host for host, _port, _proto in openvpn_remotes(text)))
    else:
        for line in text.splitlines():
            if line.strip().lower().startswith("endpoint"):
                value = line.split("=", 1)[-1].strip()
                host = value.rsplit(":", 1)[0]
                hosts.append(host)
    addresses = []
    for host in hosts:
        if len(hosts) > 1:
            try:
                socket.getaddrinfo(host.strip().strip("[]"), None)
            except (OSError, UnicodeError):
                continue
        addresses.extend(resolve_host(host))
    if hosts and not addresses:
        resolve_host(hosts[0])
    return addresses


def profile_dns(text):
    servers = []
    for line in text.splitlines():
        if line.strip().lower().startswith("dns"):
            value = line.split("=", 1)[-1]
            for part in value.split(","):
                part = part.strip()
                if not part:
                    continue
                try:
                    servers.append(str(ipaddress.ip_address(part)))
                except ValueError:
                    continue
    return servers


def strip_dns(text):
    lines = [line for line in text.splitlines() if not line.strip().lower().startswith("dns")]
    return "\n".join(lines) + "\n"


def wg_values(text, key):
    values = []
    for line in text.splitlines():
        if "=" in line and line.split("=", 1)[0].strip().lower() == key:
            values.append(line.split("=", 1)[1].strip())
    return values


def wg_allowed(text):
    networks = []
    for value in wg_values(text, "allowedips"):
        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                networks.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                die(f"Invalid WireGuard AllowedIPs entry {part}.")
    return networks


def openvpn_options(config):
    options = []
    block = None
    for line in config.splitlines():
        stripped = line.strip()
        if block:
            if stripped == f"</{block}>":
                block = None
            continue
        tag = re.fullmatch(r"<([A-Za-z0-9_-]+)>", stripped)
        if tag and tag.group(1) != "connection":
            block = tag.group(1)
            continue
        if stripped.startswith("<"):
            options.append((stripped, []))
            continue
        tokens = ovpn_tokens(stripped)
        if tokens:
            name = tokens[0][2:] if tokens[0].startswith("--") else tokens[0]
            options.append((name, tokens[1:]))
    return options


def openvpn_redirect(config):
    redirect = None
    for name, args in openvpn_options(config):
        if name == "redirect-gateway":
            redirect = args
    log = RUN / "openvpn.log"
    text = log.read_text(errors="replace") if log.exists() else ""
    for match in re.finditer(r"PUSH_REPLY,([^']*)'", text):
        for item in match.group(1).split(","):
            parts = item.split()
            if parts and parts[0] == "redirect-gateway":
                redirect = parts[1:]
    return redirect


def openvpn_dns(env):
    servers = []
    for key in sorted(env):
        value = env[key]
        candidate = ""
        if key.startswith("foreign_option_"):
            parts = value.split()
            if len(parts) >= 3 and parts[0] == "dhcp-option" and parts[1] in ("DNS", "DNS6"):
                candidate = parts[2]
        elif re.fullmatch(r"dns_server_\d+_address_\d+", key):
            candidate = value
        if candidate:
            try:
                servers.append(str(ipaddress.ip_address(candidate)))
            except ValueError:
                continue
    return list(dict.fromkeys(servers))


def openvpn_routes(env):
    routes = []
    index = 1
    while f"route_network_{index}" in env:
        try:
            net = ipaddress.ip_network(f"{env[f'route_network_{index}']}/{env.get(f'route_netmask_{index}', '255.255.255.255')}", strict=False)
            gateway = str(ipaddress.ip_address(env.get(f"route_gateway_{index}") or env.get("route_vpn_gateway")))
            routes.append((net, gateway))
        except (ValueError, TypeError):
            pass
        index += 1
    index = 1
    while f"route_ipv6_network_{index}" in env:
        try:
            net = ipaddress.ip_network(env[f"route_ipv6_network_{index}"], strict=False)
            gateway = str(ipaddress.ip_address(env.get(f"route_ipv6_gateway_{index}") or env.get("ifconfig_ipv6_remote")))
            routes.append((net, gateway))
        except (ValueError, TypeError):
            pass
        index += 1
    return routes


def private_subnets(kind, text, iface, gateway):
    """Private subnets of the tunnel, paired with the gateway allowed to reach us."""
    try:
        gw = ipaddress.ip_address(gateway) if gateway else None
    except ValueError:
        gw = None
    allowed = wg_allowed(text) if kind == "wireguard" else []
    env = openvpn_env() if kind == "openvpn" else {}
    result = []
    for address in iface_addresses(iface):
        try:
            interface = ipaddress.ip_interface(address)
        except ValueError:
            continue
        ip = interface.ip
        if ip.is_link_local or ip.is_loopback or not (ip.is_private or (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10"))):
            continue
        net = interface.network
        host_bits = 32 if ip.version == 4 else 128
        if net.prefixlen >= host_bits - 1:
            covering = [n for n in allowed if n.version == ip.version and n.prefixlen > 0 and ip in n]
            if covering:
                net = max(covering, key=lambda n: n.prefixlen)
            else:
                net = ipaddress.ip_network(f"{ip}/{24 if ip.version == 4 else 64}", strict=False)
        peer = gw if gw is not None and gw.version == ip.version else None
        if peer is None and ip.version == 6 and env.get("ifconfig_ipv6_remote"):
            try:
                peer = ipaddress.ip_address(env["ifconfig_ipv6_remote"])
            except ValueError:
                peer = None
        if peer is None and kind == "wireguard":
            for server in profile_dns(text):
                candidate = ipaddress.ip_address(server)
                if candidate.version == ip.version and candidate in net:
                    peer = candidate
                    break
        if peer is None:
            peer = net.network_address + 1
            if peer == ip:
                continue
        if peer.version == ip.version and peer not in net and ip.version == 4:
            # Gateway sits outside the inferred subnet; widen to include it when close.
            for bits in range(net.prefixlen - 1, 15, -1):
                wider = ipaddress.ip_network(f"{ip}/{bits}", strict=False)
                if peer in wider:
                    net = wider
                    break
        result.append((str(net), str(peer)))
    return result


def sample_latency(status):
    iface = status.get("iface") or ""
    latency = dict(status.get("latency") or {})
    gateway = status.get("gateway") or ""
    wan = status.get("wan_target") or ""
    samples = {
        "gateway": ping_ms(gateway, "" if status.get("gateway_outside") else iface) if gateway else None,
        "wan": ping_ms(wan, iface) if wan else None,
    }
    for name, value in samples.items():
        latency[name] = value
        if value is not None:
            latency[f"{name}_sum"] = round(float(latency.get(f"{name}_sum") or 0) + value, 3)
            latency[f"{name}_count"] = int(latency.get(f"{name}_count") or 0) + 1
    latency["sampled_at"] = int(time.time())
    if read_status().get("state") == "connected":
        write_status(latency=latency)


def openvpn_remotes(text):
    default_port, default_proto = "1194", "udp"
    remotes = []
    proxies = []
    block = None
    current = {}
    for name, args in openvpn_options(text):
        if name == "<connection>":
            block = {}
            continue
        if name == "</connection>":
            if block and "host" in block:
                remotes.append(block)
            block = None
            continue
        target = block if block is not None else current
        if name in ("port", "rport") and args:
            if block is None:
                default_port = args[0]
            else:
                block["port"] = args[0]
        elif name == "proto" and args:
            if block is None:
                default_proto = args[0]
            else:
                block["proto"] = args[0]
        elif name == "remote" and args:
            entry = {"host": args[0]}
            if len(args) > 1:
                entry["port"] = args[1]
            if len(args) > 2:
                entry["proto"] = args[2]
            if block is None:
                remotes.append(entry)
            else:
                target.update(entry)
        elif name in ("http-proxy", "socks-proxy") and args:
            port = args[1] if len(args) > 1 else ("1080" if name == "socks-proxy" else "80")
            proxies.append({"host": args[0], "port": port, "proto": "tcp"})
    result = []
    for entry in proxies or remotes:
        port = entry.get("port", default_port)
        if not str(port).isdigit():
            try:
                port = socket.getservbyname(port)
            except OSError:
                die(f"Invalid OpenVPN port {port}.")
        result.append((entry["host"], int(port), entry.get("proto", default_proto)))
    return result


def probe_remote(host, port, proto):
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP if proto.startswith("tcp") else socket.IPPROTO_UDP)
    except (OSError, UnicodeError):
        return f"could not resolve {host}"
    error = f"no route to {host}"
    for family, socktype, _p, _c, sockaddr in infos:
        if not has_route(sockaddr[0]):
            continue
        sock = socket.socket(family, socktype)
        try:
            if socktype == socket.SOCK_STREAM:
                sock.settimeout(4)
                sock.connect(sockaddr)
                return ""
            sock.settimeout(1.5)
            sock.connect(sockaddr)
            # OpenVPN P_CONTROL_HARD_RESET_CLIENT_V2; servers may ignore it, but a closed port answers.
            sock.send(bytes([0x38]) + os.urandom(8) + bytes(5))
            try:
                sock.recv(2048)
            except socket.timeout:
                pass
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


def screen_profile(kind, text):
    if kind == "openvpn":
        remotes = openvpn_remotes(text)
        if not remotes:
            die("OpenVPN profile has no remote server.")
        errors = []
        for host, port, proto in remotes[:4]:
            stage(f"Checking {host}:{port} ({'TCP' if proto.startswith('tcp') else 'UDP'})")
            error = probe_remote(host, port, proto)
            if not error:
                return
            errors.append(error)
        die("OpenVPN server check failed: " + "; ".join(errors), reason="ovpn_screen", value="; ".join(errors))
    endpoints = wg_values(text, "endpoint")
    if not endpoints:
        die("WireGuard profile has no Endpoint.")
    for endpoint in endpoints:
        host, _sep, port = endpoint.rpartition(":")
        if not port.isdigit():
            die(f"Invalid WireGuard Endpoint {endpoint}.")
        stage(f"Checking {endpoint}")
        if not any(has_route(address) for address in resolve_host(host)):
            die(f"No network route to WireGuard server {host}.", reason="no_route", value=host)


def iface_families(iface):
    families = set()
    for address in iface_addresses(iface):
        try:
            ip = ipaddress.ip_interface(address).ip
        except ValueError:
            continue
        if not ip.is_link_local:
            families.add(ip.version)
    return families


def tunnel_gateway(kind, text, iface):
    if kind == "openvpn":
        env = openvpn_env()
        return env.get("route_vpn_gateway") or env.get("ifconfig_remote") or ""
    allowed = wg_allowed(text)
    for server in profile_dns(text):
        ip = ipaddress.ip_address(server)
        if ip.is_private and any(ip in net for net in allowed):
            return server
    for address in iface_addresses(iface):
        try:
            interface = ipaddress.ip_interface(address)
        except ValueError:
            continue
        if interface.version == 4:
            network = ipaddress.ip_network(f"{interface.ip}/24", strict=False)
            candidate = network.network_address + 1
            if candidate != interface.ip and any(candidate in net for net in allowed):
                return str(candidate)
    return ""


def full_tunnel(kind, text):
    if kind == "wireguard":
        return any(net.prefixlen == 0 for net in wg_allowed(text))
    if openvpn_redirect(text) is not None:
        return True
    return any(net.prefixlen <= 1 for net, _gw in openvpn_routes(openvpn_env()))


def verify_tunnel(kind, text, iface, wan_check):
    setup_probe_routes(iface)
    gateway = tunnel_gateway(kind, text, iface)
    families = iface_families(iface)
    targets = list(WAN_TARGETS if 4 in families else ()) + list(WAN_TARGETS6 if 6 in families else ())
    if kind == "wireguard":
        stage("Waiting for WireGuard handshake")
        allowed = wg_allowed(text)
        nudge = gateway
        if not nudge:
            for address, _port in targets:
                if any(ipaddress.ip_address(address) in net for net in allowed):
                    nudge = address
                    break
        if not nudge and allowed:
            net = allowed[0]
            nudge = str(net.network_address + 1 if net.num_addresses > 1 else net.network_address)
        deadline = time.time() + 12
        while True:
            if wireguard_handshake(iface)[0]:
                break
            if time.time() > deadline:
                die("WireGuard handshake failed. The server did not respond to this config.", reason="wg_handshake")
            if nudge:
                tunnel_nudge(iface, nudge)
            pause(0.5)
    elif not iface_up(iface):
        die("OpenVPN tunnel interface is not up.", reason="ovpn_interface")
    if not wan_check:
        return gateway
    if not full_tunnel(kind, text):
        stage("Checking tunnel gateway")
        if gateway and ping_ms(gateway, iface) is None and ping_ms(gateway, iface) is None:
            die(f"The tunnel came up, but its gateway {gateway} did not respond.", reason="gateway", value=gateway)
        return gateway
    stage("Checking internet access through the tunnel")
    if kind == "wireguard":
        allowed = wg_allowed(text)
        targets = [t for t in targets if any(ipaddress.ip_address(t[0]) in net for net in allowed)]
    for _attempt in range(2):
        for address, port in targets:
            check_cancel()
            if ping_ms(address, iface) is not None or tunnel_tcp(iface, address, port):
                return gateway
    die("The tunnel came up, but internet access through it failed. Your normal connection was kept.", reason="wan")
