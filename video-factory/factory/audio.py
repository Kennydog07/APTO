"""Original background music, sound effects and the final audio mix.

Everything here is synthesised from scratch by this code, so there is nothing to
license and nothing for Content ID to claim. Each episode gets its own melody
(seeded from the episode) in the series' instrument palette and tempo, so the
series sounds consistent without repeating the same track.
"""
from __future__ import annotations

import io
import random
import subprocess
import wave
from pathlib import Path

import numpy as np

from .config import ffmpeg_exe

SR = 44100

NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11}
# major-key progressions in scale degrees (semitones of chord roots) with chord quality
PROGRESSIONS = [
    [(0, "maj"), (9, "min"), (5, "maj"), (7, "maj")],      # I vi IV V
    [(0, "maj"), (7, "maj"), (9, "min"), (5, "maj")],      # I V vi IV
    [(5, "maj"), (0, "maj"), (7, "maj"), (9, "min")],      # IV I V vi
    [(0, "maj"), (5, "maj"), (2, "min"), (7, "maj")],      # I IV ii V
]
MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11]


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / decay)


_KS_RNG = np.random.default_rng(1234)


def pluck(freq: float, dur: float, bright: float = 1.0) -> np.ndarray:
    """Plucked nylon-string sound (Karplus-Strong), vectorised one period at a time."""
    p = max(2, int(round(SR / freq)))
    n = int(dur * SR)
    y = np.zeros(n + 2 * p)
    burst = _KS_RNG.uniform(-1, 1, p)
    k = max(1, int(6 - 4 * bright))           # duller excitation = warmer tone
    burst = np.convolve(burst, np.ones(k) / k, mode="same")
    y[:p] = burst - burst.mean()
    damp = 0.996 if freq < 200 else 0.993
    for i in range(p, n + p, p):
        seg = y[i - p:i]
        nxt = np.empty(p)
        nxt[:-1] = 0.5 * (seg[:-1] + seg[1:])
        nxt[-1] = 0.5 * (seg[-1] + seg[0])
        y[i:i + p] = damp * nxt
    out = y[:n]
    true_ratio = (SR / freq) / p          # resample so the pitch is exact
    if abs(true_ratio - 1) > 1e-4:
        idx = np.arange(0, n - 1, 1 / true_ratio)
        out = np.interp(idx, np.arange(n), out)
        out = np.pad(out, (0, max(0, n - len(out))))[:n]
    env = np.ones(n)
    rel = min(n, int(0.05 * SR))
    env[-rel:] = np.linspace(1, 0, rel)
    return out * env * 0.8


def pad(freqs: list[float], dur: float) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = np.zeros(n)
    for f in freqs:
        for det in (-0.6, 0.6):
            sig += np.sin(2 * np.pi * (f + det) * t) + 0.25 * np.sin(2 * np.pi * 2 * (f + det) * t)
    sig /= max(1, len(freqs) * 2)
    att = np.clip(t / 0.6, 0, 1)
    rel = np.clip((dur - t) / 0.6, 0, 1)
    k = 60
    sig = np.convolve(sig, np.ones(k) / k, mode="same")  # soften
    return sig * att * rel


def shaker(dur: float, rng: np.random.Generator) -> np.ndarray:
    n = int(dur * SR)
    noise = rng.standard_normal(n)
    noise = noise - np.convolve(noise, np.ones(8) / 8, mode="same")  # high-pass-ish
    return noise * _env(n, 0.003, 0.03) * 0.25


def kick(dur: float = 0.25) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 110 * np.exp(-t * 18) + 45
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 14)


def _add(buf: np.ndarray, sig: np.ndarray, start: float, gain: float = 1.0, ch=None):
    i = int(start * SR)
    if i >= buf.shape[0]:
        return
    j = min(buf.shape[0], i + len(sig))
    if ch is None:
        buf[i:j, 0] += sig[: j - i] * gain
        buf[i:j, 1] += sig[: j - i] * gain
    else:
        buf[i:j, ch] += sig[: j - i] * gain


def compose(duration: float, seed: int, key: str = "C", bpm: int = 96) -> np.ndarray:
    """Returns stereo float32 array (-1..1) of an original piece `duration` seconds long."""
    rng = np.random.default_rng(seed)
    r = random.Random(seed)
    root = 60 + NOTE.get(key, 0) + r.choice([0, 2, -3, 5])  # vary key per episode
    beat = 60.0 / (bpm + r.randint(-6, 6))
    bar = beat * 4
    prog = r.choice(PROGRESSIONS)
    total = duration + 2.0
    buf = np.zeros((int(total * SR) + SR, 2), np.float64)
    motif = [r.choice([0, 2, 4, 4, 7, 9]) for _ in range(8)]
    rhythm = r.choice([[0, 1, 1.5, 2, 3], [0, 0.5, 1, 2, 2.5, 3], [0, 1, 2, 2.5, 3, 3.5]])
    nbars = int(total / bar) + 1
    for b in range(nbars):
        t0 = b * bar
        deg, qual = prog[b % len(prog)]
        third = 3 if qual == "min" else 4
        chord = [root + deg - 12, root + deg + third - 12, root + deg + 7 - 12]
        _add(buf, pad([midi_hz(m) for m in chord], bar + 0.3), t0, 0.16)
        # bass on beats 1 and 3
        for bt in (0, 2):
            _add(buf, pluck(midi_hz(root + deg - 24), beat * 1.6, 0.5), t0 + bt * beat, 0.32)
        # arpeggio
        arp = [chord[0] + 12, chord[1] + 12, chord[2] + 12, chord[1] + 12]
        for k in range(8):
            m = arp[k % 4] + (12 if (b // 4) % 2 and k % 4 == 2 else 0)
            _add(buf, pluck(midi_hz(m - 12), beat * 1.5, 0.6), t0 + k * beat / 2, 0.13,
                 ch=k % 2)
        # melody every other phrase (sparse so it never fights the voice)
        if (b // 2) % 2 == 1:
            for k, pos in enumerate(rhythm):
                step = motif[(k + b) % len(motif)]
                scale_note = root + min(MAJOR_SCALE, key=lambda s: abs(s - ((deg + step) % 12)))
                _add(buf, pluck(midi_hz(scale_note), beat * 1.6, 0.7), t0 + pos * beat, 0.16)
        # light percussion
        if b > 0:
            for k in range(8):
                _add(buf, shaker(0.12, rng), t0 + k * beat / 2, 0.5 if k % 2 else 0.8)
            _add(buf, kick(), t0, 0.22)
            _add(buf, kick(), t0 + 2 * beat, 0.16)
    # simple stereo room: short delays
    for d, g in ((0.031, 0.18), (0.047, 0.14), (0.089, 0.10)):
        k = int(d * SR)
        buf[k:, 0] += buf[:-k, 1] * g
        buf[k:, 1] += buf[:-k, 0] * g
    k = 5
    buf[:, 0] = np.convolve(buf[:, 0], np.ones(k) / k, mode="same")
    buf[:, 1] = np.convolve(buf[:, 1], np.ones(k) / k, mode="same")
    out = buf[: int(duration * SR)]
    # fade in/out
    n = len(out)
    fi, fo = int(1.0 * SR), int(min(3.0, duration / 4) * SR)
    out[:fi] *= np.linspace(0, 1, fi)[:, None]
    out[n - fo:] *= np.linspace(1, 0, fo)[:, None]
    out /= max(1e-6, np.abs(out).max()) / 0.8
    return out.astype(np.float32)


# ---------------------------------------------------------------- sound effects
def sfx_whoosh(dur: float = 0.45, seed: int = 1) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * SR)
    noise = rng.standard_normal(n)
    t = np.linspace(0, 1, n)
    # sweeping band: mix of smoothed noise windows that change over time
    out = np.zeros(n)
    for w, wt in ((40, 1.0), (12, 0.8), (4, 0.5)):
        sm = np.convolve(noise, np.ones(w) / w, mode="same")
        out += sm * wt * np.sin(np.pi * np.clip(t * (1 + w / 40), 0, 1))
    env = np.sin(np.pi * t) ** 2
    return (out * env / np.abs(out).max() * 0.6).astype(np.float32)


def sfx_pop(dur: float = 0.12) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = 900 * np.exp(-t * 30) + 300
    return (np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 40) * 0.6).astype(np.float32)


def sfx_chime(dur: float = 1.2) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    sig = sum(a * np.sin(2 * np.pi * f * t) * np.exp(-t * d)
              for f, a, d in ((1318.5, 0.5, 3), (1975.5, 0.3, 4), (2637, 0.2, 6)))
    sig2 = np.zeros(n)
    k = int(0.09 * SR)
    sig2[k:] = sig[:-k] * 0.7
    return ((sig + sig2) * 0.5).astype(np.float32)


SFX = {"whoosh": sfx_whoosh, "pop": sfx_pop, "chime": sfx_chime}


# ---------------------------------------------------------------- io + mixing
def read_wav_mono(path: Path, sr: int = SR) -> np.ndarray:
    p = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr),
                        "-f", "f32le", "pipe:1"], capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32).copy()


def read_wav_stereo(path: Path, sr: int = SR) -> np.ndarray:
    p = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(path), "-ac", "2", "-ar", str(sr),
                        "-f", "f32le", "pipe:1"], capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32).reshape(-1, 2).copy()


def write_wav(path: Path, data: np.ndarray, sr: int = SR) -> None:
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def build_mix(total: float, narration: list[tuple[float, Path]], sfx_events: list[tuple[float, str, float]],
              music: np.ndarray, music_db: float, out: Path) -> dict:
    """Place narration clips, duck the music under the voice, add SFX, then
    loudness-normalise to YouTube's -14 LUFS with ffmpeg."""
    n = int(total * SR)
    voice = np.zeros(n, np.float32)
    for start, path in narration:
        clip = read_wav_mono(path)
        i = int(start * SR)
        j = min(n, i + len(clip))
        voice[i:j] += clip[: j - i]
    # envelope of the voice for ducking
    win = int(0.05 * SR)
    env = np.sqrt(np.convolve(voice ** 2, np.ones(win) / win, mode="same"))
    env = env / (env.max() + 1e-9)
    gate = (env > 0.04).astype(np.float32)
    k = int(0.35 * SR)
    gate = np.convolve(gate, np.ones(k) / k, mode="same")
    gate = np.clip(gate * 1.5, 0, 1)
    base = 10 ** (music_db / 20)
    duck = base * (1 - 0.55 * gate)   # about -7 dB under speech
    m = np.zeros((n, 2), np.float32)
    L = min(n, len(music))
    m[:L] = music[:L]
    m *= duck[:, None]
    fx = np.zeros(n, np.float32)
    for t, name, gain in sfx_events:
        s = SFX[name]()
        i = int(t * SR)
        j = min(n, i + len(s))
        if i < n:
            fx[i:j] += s[: j - i] * gain
    mix = m + (voice * 0.9 + fx)[:, None]
    tmp = out.with_suffix(".raw.wav")
    write_wav(tmp, mix / max(1.0, float(np.abs(mix).max())))
    subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(tmp), "-af",
                    "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.8:attack=2:release=60:level=false", "-ar", str(SR), str(out)], check=True)
    tmp.unlink(missing_ok=True)
    return {"voice_peak": float(np.abs(voice).max()), "music_db": music_db}
