"""Windows entry point for NegroBlip VPN."""

import ctypes
import os
import sys
import traceback


def main():
    if len(sys.argv) > 2 and sys.argv[1] == "--elevated":
        from negroblip.win.backend import run_elevated_job

        run_elevated_job(sys.argv[2])
        return
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w")
    try:
        from negroblip.win import desktop, paths

        if paths.portable():
            try:
                paths.user_dir().mkdir(exist_ok=True)
                probe = paths.user_dir() / ".write-test"
                probe.write_text("ok")
                probe.unlink()
            except OSError:
                ctypes.windll.user32.MessageBoxW(
                    None, "This folder is not writable. Extract the portable NegroBlip VPN folder somewhere you can write to.",
                    "NegroBlip VPN", 0x10)
                os._exit(1)

        desktop.set_app_id()
        desktop.load_fonts()
        from negroblip.ui import main as run

        run()
    except Exception:
        text = traceback.format_exc()
        try:
            from negroblip.win import paths

            paths.user_dir().mkdir(parents=True, exist_ok=True)
            (paths.user_dir() / "crash.log").write_text(text, encoding="utf-8")
        except OSError:
            pass
        if "--selftest" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, text[-1500:], "NegroBlip VPN could not start", 0x10)
        os._exit(1)


if __name__ == "__main__":
    main()
