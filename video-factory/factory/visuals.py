"""Illustrations: consistent mascot, per-scene images composed for each format,
plus automatic subject detection so camera moves land on the right spot."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path

from PIL import Image

from .gemini import Gemini, parse_json
from .series import mascot_sheet_path

COMPOSITION = {
    "9:16": ("full-bleed vertical portrait scene filling the entire frame edge to edge; main "
             "subject large and centred in the middle of the frame; the lower part of the picture "
             "continues the scene naturally (floor, grass or ground), never a blank area"),
    "16:9": ("wide cinematic landscape composition; main subject on a rule-of-thirds line; "
             "rich environment that fills the frame edge to edge and extends beyond it for camera pans"),
}


def style_suffix(series: dict, aspect: str) -> str:
    st = series["style"]
    return (f"\n\nArt style: {st['image_style']}. Colour palette: {st['palette']}. "
            f"Composition: {COMPOSITION.get(aspect, '')}. Strictly: {st['avoid']}.")


def mascot_prompt(series: dict) -> str:
    m = series["mascot"]
    return (f"Character reference sheet for an animated series mascot: {m['description']} "
            "Show the same character four times on a plain cream paper background: front view "
            "sitting, side view standing, three-quarter view happy with tongue out, and lying "
            "down curled up. Consistent proportions, colours and markings in every pose. "
            "No text or labels." + style_suffix(series, "16:9"))


def ensure_mascot(series: dict, g: Gemini | None = None, force: bool = False) -> Path | None:
    if not series.get("mascot", {}).get("description"):
        return None
    p = mascot_sheet_path(series["slug"])
    if p.exists() and not force:
        return p
    g = g or Gemini()
    data = g.image(mascot_prompt(series), aspect="16:9", size="2K", label="mascot sheet")
    Image.open(io.BytesIO(data)).convert("RGB").save(p, "PNG")
    return p


def scene_prompt(series: dict, visual: str, aspect: str, with_mascot: bool) -> str:
    p = f"Illustration: {visual}."
    if with_mascot and series.get("mascot"):
        m = series["mascot"]
        p += (f" The dog {m['name']} must look exactly like the character in the reference "
              f"image ({m['description']}).")
    return p + style_suffix(series, aspect)


def make_image(g: Gemini, series: dict, visual: str, aspect: str, out: Path,
               with_mascot: bool = False, variation: int = 0) -> Path:
    refs = []
    if with_mascot:
        ref = ensure_mascot(series, g)
        if ref:
            refs.append(ref)
    prompt = scene_prompt(series, visual, aspect, with_mascot)
    if variation:
        prompt += f"\n(Alternative take #{variation}: different camera angle and framing.)"
    data = g.image(prompt, aspect=aspect, refs=refs, size="1K", label=out.stem)
    Image.open(io.BytesIO(data)).convert("RGB").save(out, "JPEG", quality=95)
    return out


def detect_focus(g: Gemini, img_path: Path) -> dict:
    """Ask Gemini where the main subject and its most expressive detail are.
    Returns normalised coordinates (0..1)."""
    im = Image.open(img_path).convert("RGB")
    im.thumbnail((768, 768))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=85)
    schema = {"type": "OBJECT", "properties": {
        "subject_box": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "detail_point": {"type": "ARRAY", "items": {"type": "INTEGER"}},
        "detail_name": {"type": "STRING"}},
        "required": ["subject_box", "detail_point"]}
    body = {"contents": [{"role": "user", "parts": [
        {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}},
        {"text": "Find the main subject of this illustration. Return subject_box as "
                 "[ymin, xmin, ymax, xmax] and detail_point as [y, x] for its most expressive "
                 "detail (usually a face or eyes), all scaled 0-1000."}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                             "responseSchema": schema}}
    try:
        data = g._post(g.models["text"], body)
        g._record_text_cost(data, "focus " + img_path.stem)
        r = parse_json(g._text_of(data))
        y0, x0, y1, x1 = [max(0, min(1000, v)) / 1000 for v in r["subject_box"][:4]]
        dy, dx = [max(0, min(1000, v)) / 1000 for v in r["detail_point"][:2]]
        if x1 - x0 < 0.05 or y1 - y0 < 0.05:
            raise ValueError("tiny box")
        return {"subject": [x0, y0, x1, y1], "detail": [dx, dy], "detail_name": r.get("detail_name", "")}
    except Exception:
        return {"subject": [0.25, 0.25, 0.75, 0.75], "detail": [0.5, 0.4], "detail_name": ""}


# ------------------------------------------------------------ duplicate detection
def dhash(path: Path, size: int = 16) -> int:
    im = Image.open(path).convert("L").resize((size + 1, size), Image.LANCZOS)
    px = list(im.getdata())
    bits = 0
    for row in range(size):
        for col in range(size):
            a = px[row * (size + 1) + col]
            b = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if a > b else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def prompt_key(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:12]
