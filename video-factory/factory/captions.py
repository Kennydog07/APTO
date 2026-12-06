"""Word timings, caption chunks and .srt subtitles.

Words are timed from the actual narration audio: the speech/pause pattern of each
clip is measured and sentence breaks are snapped to the real pauses, then words
are spread within each phrase by their length.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

from .audio import read_wav_mono

SR = 16000
PUNCT_END = re.compile(r"[.!?…]$|[,;:—–-]$")


def speech_profile(path: Path):
    a = read_wav_mono(path, SR)
    win = int(0.02 * SR)
    n = max(1, len(a) // win)
    rms = np.sqrt(np.mean(a[: n * win].reshape(n, win) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    thr = max(np.percentile(db, 95) - 32, -60)
    voiced = db > thr
    dur = len(a) / SR
    # gaps >= 0.14 s
    gaps, i = [], 0
    while i < n:
        if not voiced[i]:
            j = i
            while j < n and not voiced[j]:
                j += 1
            if (j - i) * 0.02 >= 0.14:
                gaps.append((i * 0.02, j * 0.02))
            i = j
        else:
            i += 1
    first = next((k for k in range(n) if voiced[k]), 0) * 0.02
    last = (n - next((k for k in range(n) if voiced[n - 1 - k]), 0)) * 0.02
    inner = [g for g in gaps if g[0] > first + 0.05 and g[1] < last - 0.05]
    return dur, first, last, inner


def _weight(w: str) -> float:
    core = re.sub(r"[^A-Za-z0-9]", "", w)
    if core.isdigit():
        return 1.0 + len(core) * 0.9          # numbers are spoken long
    return 0.6 + len(core) * 0.18


def time_words(text: str, audio: Path, offset: float = 0.0) -> list[dict]:
    words = text.replace("*", "").split()
    if not words:
        return []
    dur, first, last, gaps = speech_profile(audio)
    # phrase boundaries after punctuation
    breaks = [i for i, w in enumerate(words[:-1]) if PUNCT_END.search(w)]
    # simple proportional timeline over speech span
    weights = np.array([_weight(w) for w in words])
    pause_w = 0.9
    tot = weights.sum() + pause_w * len(breaks)
    span = max(0.2, last - first)
    t = first
    starts, ends = [], []
    for i, w in enumerate(weights):
        d = span * w / tot
        starts.append(t)
        ends.append(t + d)
        t += d
        if i in breaks:
            t += span * pause_w / tot
    starts, ends = np.array(starts), np.array(ends)
    # snap phrase breaks to detected pauses (closest, within 0.7 s), keep order
    anchors = [(0, first, None)]
    used = set()
    for b in breaks:
        est = ends[b]
        best = None
        for gi, (g0, g1) in enumerate(gaps):
            if gi in used:
                continue
            if abs((g0 + g1) / 2 - est) < 0.7 and (best is None or abs((g0 + g1) / 2 - est) <
                                                    abs(sum(gaps[best]) / 2 - est)):
                best = gi
        if best is not None:
            used.add(best)
            anchors.append((b + 1, gaps[best][1], gaps[best][0]))
    anchors.append((len(words), None, last))
    anchors.sort(key=lambda a: a[0])
    # re-spread words between anchors
    for k in range(len(anchors) - 1):
        i0, s0, _ = anchors[k]
        i1, _, e1 = anchors[k + 1]
        if i1 <= i0:
            continue
        s0 = s0 if s0 is not None else starts[i0]
        e1 = e1 if e1 is not None else ends[i1 - 1]
        if e1 <= s0:
            continue
        ws = weights[i0:i1]
        cs = np.concatenate([[0], np.cumsum(ws)]) / ws.sum()
        starts[i0:i1] = s0 + cs[:-1] * (e1 - s0)
        ends[i0:i1] = s0 + cs[1:] * (e1 - s0)
    return [{"w": w, "s": round(float(s) + offset, 3), "e": round(float(e) + offset, 3)}
            for w, s, e in zip(words, starts, ends)]


def chunk(words: list[dict], max_chars: int, max_words: int) -> list[dict]:
    chunks, cur = [], []
    for w in words:
        trial = " ".join(x["w"] for x in cur + [w])
        if cur and (len(trial) > max_chars or len(cur) >= max_words):
            chunks.append(cur)
            cur = []
        cur.append(w)
        if PUNCT_END.search(w["w"]) and len(cur) >= 2:
            chunks.append(cur)
            cur = []
    if cur:
        if chunks and len(cur) == 1 and len(" ".join(x["w"] for x in chunks[-1] + cur)) <= max_chars + 6:
            chunks[-1] += cur
        else:
            chunks.append(cur)
    out = []
    for c in chunks:
        out.append({"start": c[0]["s"], "end": c[-1]["e"], "words": c,
                    "text": " ".join(x["w"] for x in c)})
    # hold each chunk until the next one starts (no flicker), but not over long pauses
    for a, b in zip(out, out[1:]):
        if b["start"] - a["end"] < 0.6:
            a["end"] = b["start"]
    return out


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(chunks: list[dict], path: Path) -> None:
    lines = []
    for i, c in enumerate(chunks, 1):
        lines += [str(i), f"{srt_time(c['start'])} --> {srt_time(c['end'])}", c["text"], ""]
    path.write_text("\n".join(lines), encoding="utf-8")
