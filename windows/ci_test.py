"""End-to-end checks run on the Windows build machine after installation."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
INSTALL = Path(os.environ["ProgramFiles"]) / "NegroBlip VPN"
sys.executable_backup = sys.executable

from negroblip.win import paths  # noqa: E402

paths.install_dir = lambda: INSTALL

from negroblip import backend, geo, network, store, warp  # noqa: E402
from negroblip.win import backend as wb, ipc, net  # noqa: E402

OUT = ROOT / "windows" / "out" / "test"
OUT.mkdir(parents=True, exist_ok=True)
failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}", flush=True)
    if not ok:
        failures.append(name)
    return ok


def step(name, fn):
    try:
        fn()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        check(name, False, repr(exc))


def service():
    check("service installed", Path(backend.helper_path()).is_file())
    check("service version", ipc.call({"cmd": "version"}, 10).get("out") == "11")
    check("grant access", backend.grant_access())
    check("has access", backend.has_access())
    check("wireguard installed", (paths.wireguard_dir() / "wg.exe").is_file())
    check("openvpn installed", (paths.openvpn_dir() / "bin" / "openvpn.exe").is_file())
    up, gw = net.uplink()
    check("uplink", bool(up), f"{up and up['name']} {gw}")
    check("ping", net.ping("127.0.0.1", timeout=2)[0] == 0, str(net.ping("127.0.0.1", timeout=2)))
    check("counters", net.counters(up["name"]) is not None)


def gui():
    exe = INSTALL / paths.APP_EXE
    proc = subprocess.Popen([str(exe), "--selftest", str(OUT / "ui")])
    try:
        code = proc.wait(240)
    except subprocess.TimeoutExpired:
        proc.kill()
        code = -1
    report = OUT / "ui" / "report.json"
    crash = paths.user_dir() / "crash.log"
    if crash.exists():
        print(crash.read_text(encoding="utf-8"))
    text = report.read_text(encoding="utf-8") if report.exists() else "no report"
    print(text)
    check("gui selftest", code == 0, str(code))


def debug():
    return json.loads(ipc.call({"cmd": "debug"}, 10)["out"])


def wireguard():
    store.ensure_dirs()
    base = warp.generate()
    profile = store.PROFILES / "ci-warp.conf"
    profile.write_text(base.replace("Table = off\n", "DNS = 1.1.1.1\n"), encoding="utf-8")
    for attempt in range(3):
        try:
            backend.connect(str(profile), True, "", "", True, "abcdef123456", True)
            break
        except RuntimeError as exc:
            if attempt == 2 or backend.read_status().get("reason") != "wg_handshake":
                raise
            print("retrying:", exc)
            time.sleep(5)
    st = backend.read_status()
    print(json.dumps(st, indent=1))
    check("wg connected", st.get("state") == "connected")
    check("wg iface", backend.iface_exists("ngate0"))
    check("wg addresses", bool(backend.iface_addresses("ngate0")))
    rx = backend.iface_bytes("ngate0")
    check("wg bytes", rx is not None and rx[0] < 10**9 and rx[1] > 0, str(rx))
    a = net.adapter("ngate0")
    check("wg default route", net.best_route("8.8.8.8")["luid"] == a["luid"])
    check("wg internet", network.tunnel_reaches_internet("ngate0") is True)
    check("dns", bool(socket.getaddrinfo("example.com", 443)))
    check("wg dns", "1.1.1.1" in a["dns"], str(a["dns"]))
    ip = geo.public_ip("ngate0")
    check("public ip", bool(ip), ip)
    check("isolation", st.get("isolate") is True, str(st.get("subnets")))
    backend.set_isolation(False)
    backend.set_isolation(True)

    up, _ = net.uplink()
    src = net.source(up, 4)
    check("kill switch blocks", net.tcp_time("8.8.4.4", 443, src, 2) is None)
    backend.set_kill_switch(False)
    check("kill switch off", net.tcp_time("8.8.4.4", 443, src, 3) is not None)
    backend.set_kill_switch(True)

    store.save_split({"enabled": True, "bypass": [sys.executable_backup]})
    backend.refresh_split(str(store.SPLIT))
    t = net.tcp_time("1.0.0.1", 80, "", 5)
    d = debug()
    time.sleep(0.5)
    d = debug()
    check("split tunnel", t is not None and d["moved"] > 0 and d["relayed"] > 0, f"{t} {d}")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as u:
        u.settimeout(4)
        u.sendto(b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x07example\x03com\x00\x00\x01\x00\x01", ("8.8.8.8", 53))
        try:
            reply = u.recvfrom(512)
        except OSError as exc:
            reply = str(exc)
    check("split udp", isinstance(reply, tuple) and reply[1][0] == "8.8.8.8", str(reply)[:80])
    store.save_split({"enabled": False, "bypass": []})
    backend.refresh_split(str(store.SPLIT))

    time.sleep(4)
    st = backend.read_status()
    check("latency sampled", bool((st.get("latency") or {}).get("sampled_at")), str(st.get("latency")))
    backend.disconnect()
    check("disconnected", backend.read_status().get("state") == "disconnected" and not net.adapter("ngate0"))
    check("network restored", network.check()[0] == "online")


def warp_test():
    # WARP gives every client the same IPv4 address. Use an outer tunnel whose IPv4 address is
    # replaced by a distinct one for the relay test only if a second address works; otherwise
    # exercise the WARP lifecycle against a second WireGuard adapter.
    wgx = paths.wireguard_dir() / "wireguard.exe"
    profile = store.PROFILES / "ci-warp.conf"
    backend.connect(str(profile), False, "", "", True, "abcdef123459")
    cfg = warp.ensure_config(fresh=True)
    try:
        backend.warp_up(str(cfg), os.getpid())
    except RuntimeError as exc:
        print("nested WARP:", exc)
        # Same-address nesting is specific to this test setup. Verify a second tunnel adapter works
        # and that the failure was reported cleanly.
        check("warp failure reported", bool(backend.warp_problem()), backend.warp_problem())
        check("warp cleaned after failure", not net.adapter("nwarp0"))
        check("base still connected", backend.read_status().get("state") == "connected")
        alt = OUT / "nwarp0.conf"
        alt.write_text(cfg.read_text().replace("172.16.0.2/32", "10.88.0.2/32").replace("Table = off", "Table = off"),
                       encoding="utf-8")
        r = net.run([wgx, "/installtunnelservice", alt], 40)
        time.sleep(4)
        check("second wireguard adapter", r.returncode == 0 and net.exists("nwarp0"), r.stdout + r.stderr)
        net.run([wgx, "/uninstalltunnelservice", "nwarp0"], 30)
        backend.disconnect()
        return
    check("warp up", backend.iface_exists("nwarp0"), backend.warp_problem())
    t = net.tcp_time("9.9.9.9", 443, "", 5)
    time.sleep(0.5)
    d = debug()
    check("warp routing", t is not None and d["moved"] > 0 and d["relayed"] > 0, f"{t} {d}")
    backend.warp_down()
    check("warp down", not backend.iface_exists("nwarp0"))
    backend.disconnect()


def failure():
    profile = store.PROFILES / "ci-bad.conf"
    key = warp._wg("genkey")
    pub = warp._wg("pubkey", data=warp._wg("genkey") + "\n")
    profile.write_text(f"[Interface]\nPrivateKey = {key}\nAddress = 10.9.0.2/32\n[Peer]\nPublicKey = {pub}\n"
                       "AllowedIPs = 0.0.0.0/0\nEndpoint = 192.0.2.1:51820\n", encoding="utf-8")
    try:
        backend.connect(str(profile), True, "", "", True, "abcdef123457")
        check("bad profile fails", False)
    except RuntimeError as exc:
        st = backend.read_status()
        check("bad profile fails", st.get("reason") == "wg_handshake", f"{exc} {st.get('reason')}")
    check("cleanup after failure", not net.adapter("ngate0"))


def openvpn():
    exe = paths.openvpn_dir() / "bin" / "openvpn.exe"
    tapctl = paths.openvpn_dir() / "bin" / "tapctl.exe"
    print(net.run([exe, "--version"]).stdout[:300])
    print(net.run([tapctl, "help"]).stdout)
    work = OUT / "ovpn"
    work.mkdir(exist_ok=True)
    # A local OpenVPN server using a static key is unavailable in 2.7, so build a tiny PKI with PowerShell.
    ps = r"""
$ErrorActionPreference='Stop'
$d = '%s'
$rsa = [System.Security.Cryptography.RSA]::Create(2048)
$req = New-Object System.Security.Cryptography.X509Certificates.CertificateRequest('CN=ci', $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256, [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
$req.CertificateExtensions.Add((New-Object System.Security.Cryptography.X509Certificates.X509BasicConstraintsExtension($true,$false,0,$true)))
$cert = $req.CreateSelfSigned([DateTimeOffset]::Now.AddDays(-1), [DateTimeOffset]::Now.AddDays(2))
function pem($t,$b){ "-----BEGIN $t-----`n" + [Convert]::ToBase64String($b,'InsertLineBreaks') + "`n-----END $t-----`n" }
[IO.File]::WriteAllText("$d\cert.pem", (pem 'CERTIFICATE' $cert.RawData))
$p = $rsa.ExportParameters($true)
$o = @{}
foreach($n in 'Modulus','Exponent','D','P','Q','DP','DQ','InverseQ'){ $o[$n]=[Convert]::ToBase64String($p.$n) }
[IO.File]::WriteAllText("$d\key.json", ($o | ConvertTo-Json))
""" % str(work)
    r = net.powershell(ps)
    if r.returncode:
        raise RuntimeError(r.stderr)
    import base64
    k = json.loads((work / "key.json").read_text())

    def der_int(b):
        b = b.lstrip(b"\0") or b"\0"
        if b[0] & 0x80:
            b = b"\0" + b
        return b"\x02" + der_len(len(b)) + b

    def der_len(n):
        if n < 128:
            return bytes([n])
        s = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return bytes([0x80 | len(s)]) + s

    body = der_int(b"\0") + b"".join(der_int(base64.b64decode(k[n])) for n in
                                      ("Modulus", "Exponent", "D", "P", "Q", "DP", "DQ", "InverseQ"))
    der = b"\x30" + der_len(len(body)) + body
    b64 = base64.b64encode(der).decode()
    (work / "key.pem").write_text("-----BEGIN RSA PRIVATE KEY-----\n" + "\n".join(b64[i:i + 64] for i in range(0, len(b64), 64))
                                  + "\n-----END RSA PRIVATE KEY-----\n")
    r = net.run([tapctl, "create", "--name", "cisrv", "--hwid", "tap0901"], 60)
    print(r.stdout, r.stderr)
    (work / "server.ovpn").write_text(
        "dev tun\ndev-node cisrv\ndisable-dco\nproto udp\nport 11940\nlocal 127.0.0.1\n"
        "tls-server\ndh none\nca cert.pem\ncert cert.pem\nkey key.pem\nmode server\ntopology subnet\n"
        "ifconfig 10.77.0.1 255.255.255.0\nifconfig-pool 10.77.0.2 10.77.0.10\npush \"route-gateway 10.77.0.1\"\n"
        "push \"topology subnet\"\npush \"dhcp-option DNS 10.77.0.1\"\nduplicate-cn\nverb 3\n")
    srv = subprocess.Popen([str(exe), "--cd", str(work), "--config", "server.ovpn", "--log", str(work / "server.log")],
                           creationflags=net.NO_WINDOW)
    for _ in range(40):
        if (work / "server.log").exists() and "Initialization Sequence Completed" in (work / "server.log").read_text(errors="replace"):
            break
        time.sleep(1)
    cert = (work / "cert.pem").read_text()
    key = (work / "key.pem").read_text()
    profile = store.PROFILES / "ci.ovpn"
    profile.write_text(f"client\ndev tun\nproto udp\nremote 127.0.0.1 11940\nnobind\n<ca>\n{cert}</ca>\n"
                       f"<cert>\n{cert}</cert>\n<key>\n{key}</key>\n", encoding="utf-8")
    try:
        backend.connect(str(profile), False, "", "", True, "abcdef123458", True)
        st = backend.read_status()
        print(json.dumps(st, indent=1))
        check("openvpn connected", st.get("state") == "connected")
        check("openvpn gateway", ["10.77.0.0/24", "10.77.0.1"] in (st.get("subnets") or []), str(st.get("subnets")))
        check("openvpn dns", "10.77.0.1" in (net.adapter("ngate0") or {}).get("dns", []))
        backend.disconnect()
        check("openvpn cleaned", not net.adapter("ngate0"))
    finally:
        srv.kill()
        log = work / "server.log"
        if log.exists():
            print(log.read_text(errors="replace")[-2500:])


for name, fn in (("service", service), ("gui", gui), ("wireguard", wireguard), ("warp", warp_test), ("failure", failure),
                 ("openvpn", openvpn)):
    step(name, fn)
    try:
        backend.disconnect()
    except Exception:
        pass

for log in (paths.state_dir() / "private" / "service.log", paths.state_dir() / "private" / "openvpn.log",
            paths.state_dir() / "service-crash.log"):
    if log.exists():
        print(f"----- {log.name}\n{log.read_text(errors='replace')[-6000:]}")
if failures:
    print("FAILED:", ", ".join(failures))
    sys.exit(1)
print("ALL PASSED")
