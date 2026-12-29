"""Smoke test for the portable Windows build."""

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DIR = Path(sys.argv[1])

from negroblip.win import paths  # noqa: E402

paths.install_dir = lambda: DIR

from negroblip import backend, store  # noqa: E402

assert store.PORTABLE and store.CONFIG == DIR / "userdata", store.CONFIG
owner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
from negroblip.win import backend as wb, ipc  # noqa: E402

helper = subprocess.Popen([backend.helper_path(), "--portable", str(owner.pid), wb.user_sid()])
for _ in range(120):
    if wb._service_up():
        break
    time.sleep(0.5)
assert backend.has_access(), "portable helper did not grant access"
assert backend.read_status().get("state") == "disconnected"
owner.kill()
helper.wait(60)
time.sleep(1)
assert not wb._service_up(), "portable helper kept running"
print("portable ok")
