"""Series music library.

Each series gets a small library of instrumental tracks generated with Google's
Lyria music model (about $0.08 per track, created once and reused), stored in
series/<slug>/music/ with a licence record. If generation is unavailable, the
factory composes original music locally (factory/audio.py) instead, so an
episode never uses unlicensed music. You may also drop your own licensed tracks
(mp3/wav) into data/music/ together with a .txt file describing the licence.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import random
from pathlib import Path

import numpy as np

from . import audio, db
from .gemini import Gemini
from .series import series_dir

MOODS = [
    "happy and curious, bright ukulele and fingerpicked acoustic guitar, light glockenspiel, soft upright bass, gentle brushed percussion and handclaps, 105 BPM",
    "gentle and warm, nylon-string guitar, soft piano, light shaker, cosy and tender, 90 BPM",
    "playful and bouncy, pizzicato strings, ukulele, marimba, light woodblock percussion, cheeky, 110 BPM",
    "wonder and discovery, warm acoustic guitar, soft celesta, light strings pad, gentle kick, inquisitive, 96 BPM",
]


def library_dir(series: dict) -> Path:
    d = series_dir(series["slug"]) / "music"
    d.mkdir(exist_ok=True)
    return d


def _licence_file(d: Path) -> Path:
    return d / "LICENCES.json"


def library(series: dict) -> list[dict]:
    d = library_dir(series)
    lic = json.loads(_licence_file(d).read_text()) if _licence_file(d).exists() else {}
    tracks = []
    for f in sorted(d.glob("*.mp3")) + sorted(d.glob("*.wav")):
        if f.name in lic:
            tracks.append({"path": f, **lic[f.name]})
    user = Path(__file__).resolve().parent.parent / "data" / "music"
    for f in sorted(list(user.glob("*.mp3")) + list(user.glob("*.wav"))):
        note = f.with_suffix(".txt")
        if note.exists():  # user tracks are only used when a licence note is present
            tracks.append({"path": f, "source": "user", "licence": note.read_text()[:500]})
    return tracks


def ensure_library(series: dict, g: Gemini | None = None, count: int = 4) -> list[dict]:
    tracks = library(series)
    if len([t for t in tracks if t.get("source") == "lyria"]) >= count:
        return tracks
    g = g or Gemini()
    d = library_dir(series)
    lf = _licence_file(d)
    lic = json.loads(lf.read_text()) if lf.exists() else {}
    for i, mood in enumerate(MOODS[:count]):
        name = f"track_{i + 1}.mp3"
        if name in lic:
            continue
        prompt = (f"Instrumental background music for the YouTube series '{series['name']}' "
                  f"({series['music'].get('mood', '')}): {mood}. No vocals, no singing. Mellow "
                  "mix that leaves room for a narrator's voice.")
        data = g._post("lyria-3-pro-preview",
                       {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}, timeout=300)
        audio_part = next(p for p in data["candidates"][0]["content"]["parts"] if "inlineData" in p)
        (d / name).write_bytes(base64.b64decode(audio_part["inlineData"]["data"]))
        db.add_cost(None, "music", f"Lyria track {name}", 0.08)
        lic[name] = {"source": "lyria", "model": "lyria-3-pro-preview", "prompt": prompt,
                     "created": dt.datetime.now().isoformat(timespec="seconds"),
                     "licence": "Generated for this channel with Google Lyria via the Gemini API "
                                "(SynthID-watermarked AI music). Original output; no third-party "
                                "samples. Use governed by the Gemini API Terms of Service."}
        lf.write_text(json.dumps(lic, indent=2))
    return library(series)


def music_bed(series: dict, duration: float, seed: int) -> tuple[np.ndarray, dict]:
    """Returns (stereo float32 array, licence info) covering `duration` seconds."""
    tracks = library(series)
    if not tracks:
        try:
            tracks = ensure_library(series)
        except Exception as e:
            db.log("warning", f"Music library unavailable ({e}); composing music locally.")
            tracks = []
    if not tracks:
        m = audio.compose(duration, seed, series["music"].get("key", "C"), series["music"].get("bpm", 96))
        return m, {"source": "factory-composer", "licence": "Original music composed by the factory's "
                   "built-in generator. No third-party material."}
    r = random.Random(seed)
    order = tracks[:]
    r.shuffle(order)
    parts, used, total, xf = [], [], 0.0, 2.0
    i = 0
    while total < duration + 1:
        t = order[i % len(order)]
        st = audio.read_wav_stereo(t["path"])
        parts.append(st)
        used.append(t["path"].name)
        total += len(st) / audio.SR - xf
        i += 1
    out = parts[0]
    n = int(xf * audio.SR)
    for p in parts[1:]:
        fade = np.linspace(0, 1, n)[:, None]
        mixed = out[-n:] * (1 - fade) + p[:n] * fade
        out = np.concatenate([out[:-n], mixed, p[n:]])
    need = int(duration * audio.SR)
    out = out[:need]
    fo = int(min(3.0, duration / 4) * audio.SR)
    out[-fo:] *= np.linspace(1, 0, fo)[:, None]
    out /= max(1e-6, float(np.abs(out).max())) / 0.8
    info = {"source": "library", "tracks": used,
            "licence": "; ".join({t.get('licence', '') for t in tracks if t['path'].name in used})}
    return out.astype(np.float32), info
