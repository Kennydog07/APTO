"""Automatic dependency and setup check (run by Start Factory.bat).

Exit code 0 = all good, 1 = warnings (app still starts), 2 = cannot start.
"""
from __future__ import annotations

import importlib
import shutil
import subprocess
import sys


def main() -> int:
    worst = 0
    ok = lambda m: print(f"  [ OK ] {m}")

    def warn(m):
        nonlocal worst
        worst = max(worst, 1)
        print(f"  [WARN] {m}")

    def fail(m):
        nonlocal worst
        worst = 2
        print(f"  [FAIL] {m}")

    print("  Checking setup...")
    if sys.version_info >= (3, 10):
        ok(f"Python {sys.version.split()[0]}")
    else:
        fail("Python 3.10 or newer is needed")
    for mod in ("flask", "waitress", "requests", "numpy", "PIL", "imageio_ffmpeg", "googleapiclient",
                "google_auth_oauthlib"):
        try:
            importlib.import_module(mod)
        except Exception:
            fail(f"Package '{mod}' missing. Delete the .venv folder and run Start Factory.bat again.")
    if worst < 2:
        ok("Python packages")
    try:
        from .config import DATA, ffmpeg_exe, get_secret
        exe = ffmpeg_exe()
        v = subprocess.run([exe, "-version"], capture_output=True, text=True).stdout.split("\n")[0]
        ok(f"FFmpeg ({v[:40]})")
        free = shutil.disk_usage(DATA).free / 1e9
        (ok if free > 5 else warn)(f"Free disk space {free:.0f} GB" + ("" if free > 5 else " - keep at least 5 GB free"))
        if get_secret("GEMINI_API_KEY"):
            ok("Gemini API key found")
        else:
            warn("No Gemini API key yet - add it on the Settings page")
        try:
            import requests
            requests.get("https://generativelanguage.googleapis.com", timeout=8)
            ok("Internet connection to Google")
        except Exception:
            warn("Cannot reach Google's AI service - check your internet connection")
        from .youtube import CLIENT_SECRET, TOKEN
        if TOKEN.exists():
            ok("YouTube connected")
        elif CLIENT_SECRET.exists():
            warn("YouTube not connected yet - click Connect on the YouTube page")
        else:
            print("  [INFO] YouTube not set up yet (optional until you want to upload)")
    except Exception as e:
        fail(f"Setup problem: {e}")
    return worst


if __name__ == "__main__":
    sys.exit(main())
