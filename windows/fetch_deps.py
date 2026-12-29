"""Download and verify the Windows dependencies bundled with NegroBlip VPN."""

import hashlib
import io
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEPS = {
    "wireguard.msi": ("https://download.wireguard.com/windows-client/wireguard-amd64-1.1.1.msi",
                      "7bfed60ad61b785c914b38b61555a975488e1d3ec472dbfb2fcdf498fca75242"),
    "openvpn.msi": ("https://swupdate.openvpn.org/community/releases/OpenVPN-2.7.10-I001-amd64.msi",
                    "77b20c83628280422ca04d8979ff61e5871592283231b258eec63afd1e8f3bc3"),
    "windivert.zip": ("https://github.com/basil00/WinDivert/releases/download/v2.2.2/WinDivert-2.2.2-A.zip",
                      "63cb41763bb4b20f600b6de04e991a9c2be73279e317d4d82f237b150c5f3f15"),
}


def main():
    out = HERE / "deps"
    out.mkdir(exist_ok=True)
    for name, (url, digest) in DEPS.items():
        target = out / name
        data = target.read_bytes() if target.exists() else b""
        if hashlib.sha256(data).hexdigest() != digest:
            req = urllib.request.Request(url, headers={"User-Agent": "negroblip-build"})
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = resp.read()
            if hashlib.sha256(data).hexdigest() != digest:
                raise SystemExit(f"{name} failed its checksum")
            target.write_bytes(data)
        if name == "windivert.zip":
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for src, dst in (("x64/WinDivert.dll", "WinDivert.dll"), ("x64/WinDivert64.sys", "WinDivert64.sys"),
                                 ("LICENSE", "WinDivert-LICENSE.txt")):
                    (out / dst).write_bytes(z.read(f"WinDivert-2.2.2-A/{src}"))


if __name__ == "__main__":
    main()
