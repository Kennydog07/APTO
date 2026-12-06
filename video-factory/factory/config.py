"""Paths, settings and secret handling for the AI YouTube Series Factory.

Settings live in data/settings.json (editable from the dashboard).
API keys are NEVER written to settings.json or source code: they are read from
environment variables. On Windows the dashboard saves them as *user* environment
variables (the same thing `setx` does); elsewhere they go to data/.env, which is
git-ignored.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("FACTORY_DATA_DIR", ROOT / "data"))
SERIES_DIR = ROOT / "series"
ASSETS = ROOT / "assets"
FONTS = ASSETS / "fonts"
EPISODES_DIR = DATA / "episodes"
MUSIC_DIR = DATA / "music"
LOG_DIR = DATA / "logs"
SETTINGS_FILE = DATA / "settings.json"
ENV_FILE = DATA / ".env"
DB_FILE = DATA / "factory.db"

for _d in (DATA, EPISODES_DIR, MUSIC_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

SECRET_NAMES = ["GEMINI_API_KEY"]

DEFAULT_SETTINGS = {
    "models": {
        "text": "gemini-3.5-flash",
        "image": "gemini-3.1-flash-image",
        "tts": "gemini-2.5-flash-preview-tts",
    },
    # US$ prices used for cost tracking. Edit on the Production Costs page.
    "prices": {
        "text_input_per_m": 0.50,
        "text_output_per_m": 3.00,
        "search_per_call": 0.0,
        "image_1k": 0.067,
        "image_2k": 0.101,
        "tts_per_10s": 0.0025,
        "video_per_second": 0.40,
    },
    "monthly_budget_usd": 30.0,
    "formats": {
        "short": {"label": "YouTube Short", "width": 1080, "height": 1920, "aspect": "9:16",
                  "min_s": 45, "max_s": 90, "target_s": 60, "shot_s": 2.8},
        "standard": {"label": "Standard episode", "width": 1920, "height": 1080, "aspect": "16:9",
                     "min_s": 300, "max_s": 480, "target_s": 390, "shot_s": 5.0},
        "extended": {"label": "Extended episode", "width": 1920, "height": 1080, "aspect": "16:9",
                     "min_s": 600, "max_s": 900, "target_s": 720, "shot_s": 6.0},
    },
    "fps": 30,
    "render_workers": 0,  # 0 = automatic (number of CPU cores - 1)
    "automation": {
        "mode": "manual",          # manual | semi | full
        "schedule": "off",         # off | daily | three_weekly | weekly | custom
        "custom_days": [0, 2, 4],  # Monday=0
        "time": "09:00",
        "format": "short",
        "series_id": None,
        "make_short_from_long": True,
    },
    "youtube": {
        "default_privacy": "private",      # private | unlisted | public | scheduled
        "auto_publish_after_qc": False,
        "publish_time": "17:00",
        "category_id": "15",               # Pets & Animals
    },
}

_lock = threading.Lock()


def _merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_settings() -> dict:
    with _lock:
        if SETTINGS_FILE.exists():
            try:
                saved = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            except Exception:
                saved = {}
        else:
            saved = {}
        return _merge(DEFAULT_SETTINGS, saved)


def save_settings(settings: dict) -> None:
    with _lock:
        tmp = SETTINGS_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_FILE)


def update_settings(patch: dict) -> dict:
    s = _merge(load_settings(), patch)
    save_settings(s)
    return s


# ---------------------------------------------------------------- secrets
def _load_env_file() -> None:
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def _load_windows_user_env() -> None:
    """A newly saved user variable is not visible to an already-running process,
    so read it straight from the registry."""
    if sys.platform != "win32":
        return
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            for name in SECRET_NAMES:
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    if val and not os.environ.get(name):
                        os.environ[name] = val
                except FileNotFoundError:
                    pass
    except Exception:
        pass


def get_secret(name: str) -> str | None:
    if not os.environ.get(name):
        _load_windows_user_env()
        _load_env_file()
    return os.environ.get(name) or None


def set_secret(name: str, value: str) -> None:
    value = value.strip()
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
    else:
        lines = []
        if ENV_FILE.exists():
            lines = [l for l in ENV_FILE.read_text(encoding="utf-8").splitlines()
                     if not l.startswith(name + "=")]
        lines.append(f"{name}={value}")
        ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            os.chmod(ENV_FILE, 0o600)
        except OSError:
            pass
    os.environ[name] = value


def secret_status() -> dict:
    out = {}
    for n in SECRET_NAMES:
        v = get_secret(n)
        out[n] = (v[:4] + "…" + v[-3:]) if v and len(v) > 10 else ("set" if v else None)
    return out


# ---------------------------------------------------------------- ffmpeg
def ffmpeg_exe() -> str:
    """Prefer the ffmpeg bundled with imageio-ffmpeg (identical on every PC),
    fall back to one on PATH."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError("FFmpeg not found. Run 'Start Factory.bat' again to install it.")
        return exe
