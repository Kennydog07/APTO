"""Narration: one WAV per scene so pictures change exactly with the sentences.

AI voices sometimes come back too slow or with long gaps. Every clip is checked:
too-slow takes are regenerated, long silences are shortened and, if still slow,
the clip is gently sped up (max 18%, pitch preserved).
"""
from __future__ import annotations

import io
import re
import subprocess
import wave
from pathlib import Path

import numpy as np

from .config import ffmpeg_exe
from .gemini import Gemini, wav_seconds

# Gemini prebuilt voices that sound good with a British accent instruction.
VOICES = [
    {"name": "Charon", "gender": "male", "feel": "warm, informative"},
    {"name": "Algieba", "gender": "male", "feel": "smooth, friendly"},
    {"name": "Iapetus", "gender": "male", "feel": "clear, steady"},
    {"name": "Sadaltager", "gender": "male", "feel": "knowledgeable"},
    {"name": "Kore", "gender": "female", "feel": "firm, confident"},
    {"name": "Aoede", "gender": "female", "feel": "breezy, light"},
    {"name": "Sulafat", "gender": "female", "feel": "warm"},
    {"name": "Achernar", "gender": "female", "feel": "soft, gentle"},
]

SAMPLE_TEXT = ("Ever wondered why your dog spins in circles before lying down? "
               "It isn't a silly habit. It's a fifteen-thousand-year-old survival trick.")

BRITISH = ("Read aloud in a warm, friendly British RP accent, speaking quickly and energetically like a YouTube presenter:")

TARGET_WPM = 160      # comfortable documentary pace
MIN_WPM = 138         # below this a take is "too slow"
MAX_GAP = 0.45        # longest pause kept inside a clip (seconds)


def clean_for_tts(text: str) -> str:
    text = text.replace("*", "")
    return re.sub(r"\s+", " ", text).strip()


def word_count(text: str) -> int:
    return len(re.findall(r"[A-Za-z0-9'’-]+", text))


def _read(wav_bytes: bytes):
    with wave.open(io.BytesIO(wav_bytes)) as w:
        sr = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
        if w.getnchannels() > 1:
            a = a.reshape(-1, w.getnchannels()).mean(axis=1)
    return a, sr


def _write(a: np.ndarray, sr: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(np.clip(a, -32768, 32767).astype(np.int16).tobytes())
    return buf.getvalue()


def tighten(wav_bytes: bytes, max_gap: float = MAX_GAP, edge: float = 0.08) -> bytes:
    """Trim leading/trailing silence and shorten long internal pauses."""
    a, sr = _read(wav_bytes)
    if len(a) == 0:
        return wav_bytes
    win = int(sr * 0.02)
    n = len(a) // win
    if n == 0:
        return wav_bytes
    rms = np.sqrt(np.mean(a[: n * win].reshape(n, win) ** 2, axis=1) + 1e-9)
    db = 20 * np.log10(rms / 32768 + 1e-12)
    thresh = max(-50.0, np.percentile(db, 95) - 35)
    voiced = db > thresh
    if not voiced.any():
        return wav_bytes
    first, last = np.argmax(voiced), n - 1 - np.argmax(voiced[::-1])
    keep, i = [], first
    max_blocks = int(max_gap / 0.02)
    while i <= last:
        if voiced[i]:
            keep.append(i)
            i += 1
            continue
        j = i
        while j <= last and not voiced[j]:
            j += 1
        gap = j - i
        keep.extend(range(i, i + min(gap, max_blocks)))
        i = j
    pad = int(edge * sr)
    pieces = [np.zeros(pad // 2, np.float32)]
    # join kept blocks with tiny crossfade-free concatenation (20 ms blocks, low level at cuts)
    idx = np.array(keep)
    out = a[: n * win].reshape(n, win)[idx].reshape(-1)
    pieces.append(out)
    pieces.append(np.zeros(pad, np.float32))
    return _write(np.concatenate(pieces), sr)


def speed_up(wav_bytes: bytes, factor: float) -> bytes:
    if factor <= 1.01:
        return wav_bytes
    p = subprocess.run([ffmpeg_exe(), "-v", "error", "-f", "wav", "-i", "pipe:0",
                        "-filter:a", f"atempo={factor:.3f}", "-f", "wav", "pipe:1"],
                       input=wav_bytes, capture_output=True, check=True)
    # ffmpeg writes a streaming header; re-wrap so the length fields are correct
    a, sr = _read_any(p.stdout)
    return _write(a, sr)


def _read_any(data: bytes):
    try:
        return _read(data)
    except Exception:
        # header with unknown length: skip 44 bytes and assume s16 mono 24k
        return np.frombuffer(data[44:], np.int16).astype(np.float32), 24000


def speak(g: Gemini, text: str, voice: str, style: str, out: Path, attempts: int = 3) -> float:
    text = clean_for_tts(text)
    words = max(1, word_count(text))
    best, best_wpm = None, 0.0
    for _ in range(attempts):
        wav = tighten(g.tts(text, voice, style, label=out.stem))
        wpm = words / (wav_seconds(wav) / 60)
        if wpm > best_wpm:
            best, best_wpm = wav, wpm
        if wpm >= MIN_WPM or words < 6:
            break
    if best_wpm < MIN_WPM and words >= 6:
        best = speed_up(best, min(1.18, TARGET_WPM / best_wpm))
    out.write_bytes(best)
    return wav_seconds(best)


def make_samples(out_dir: Path, style: str = BRITISH) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    g = Gemini()
    paths = []
    for v in VOICES:
        p = out_dir / f"{v['name']}.wav"
        if not p.exists():
            speak(g, SAMPLE_TEXT, v["name"], style, p)
        paths.append(p)
    return paths
