"""Series templates: each series is a folder in series/ with a series.json."""
from __future__ import annotations

import json
import re

from . import db
from .config import SERIES_DIR


def list_series() -> list[dict]:
    out = []
    for f in sorted(SERIES_DIR.glob("*/series.json")):
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            s["id"] = db.ensure_series(s["slug"], s["name"])
            out.append(s)
        except Exception as e:  # a broken template shouldn't break the app
            db.log("error", f"Could not read series template {f}: {e}")
    return out


def get_series(slug_or_id) -> dict:
    for s in list_series():
        if str(s["id"]) == str(slug_or_id) or s["slug"] == slug_or_id:
            return s
    raise KeyError(f"Series {slug_or_id} not found")


def series_dir(slug: str):
    d = SERIES_DIR / slug
    d.mkdir(parents=True, exist_ok=True)
    return d


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "series"


def save_series(data: dict) -> dict:
    data = {k: v for k, v in data.items() if k != "id"}
    d = series_dir(data["slug"])
    (d / "series.json").write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return get_series(data["slug"])


def create_series_from_template(name: str, subject: str, audience: str, mascot_desc: str,
                                voice: str, image_style: str | None = None) -> dict:
    """New series starts as a copy of the example template with your details."""
    base = json.loads((SERIES_DIR / "why-dogs-do-that" / "series.json").read_text(encoding="utf-8"))
    slug = slugify(name)
    base.update({"slug": slug, "name": name, "subject": subject, "audience": audience,
                 "tagline": subject[:80]})
    base["narrator"]["voice"] = voice
    mascot_name = mascot_desc.split(",")[0].split(" ")[0] if mascot_desc else "Mascot"
    base["mascot"] = {"name": mascot_name, "description": mascot_desc, "appears_in": ["hook", "tip", "end"]}
    if image_style:
        base["style"]["image_style"] = image_style
    base["branding"].update({"bug_text": name.upper(), "intro_text": name,
                             "outro_line": f"Follow for more {name}.",
                             "episode_label": name.upper() + " · #{number:03d}"})
    base["seo"]["base_tags"] = [w for w in re.findall(r"[a-zA-Z]+", subject.lower()) if len(w) > 3][:8]
    base["seo"]["hashtags"] = []
    return save_series(base)


def mascot_sheet_path(slug: str):
    return series_dir(slug) / "mascot_reference.png"
