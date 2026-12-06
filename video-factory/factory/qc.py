"""Automatic quality control with self-repair.

Checks: resolution/aspect, frame rate, complete render, decode errors, black or
frozen frames, audio present and balanced, narration matches the subtitles,
scenes match the script, assets present, duplicate scenes, licensing, and
unverified factual claims.
"""
from __future__ import annotations

import base64
import difflib
import json
import re
import subprocess
from pathlib import Path

import numpy as np

from . import db
from .audio import read_wav_mono, write_wav
from .config import ffmpeg_exe
from .visuals import dhash, hamming


def probe(path: Path) -> dict:
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    err = p.stderr
    info = {"video": None, "audio": None, "duration": 0.0}
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    v = re.search(r"Stream #\S+.*Video: (\w+).*?, (\d{2,5})x(\d{2,5}).*?, ([\d.]+) fps", err)
    if v:
        info["video"] = {"codec": v.group(1), "w": int(v.group(2)), "h": int(v.group(3)), "fps": float(v.group(4))}
    a = re.search(r"Stream #\S+.*Audio: (\w+).*?(\d+) Hz", err)
    if a:
        info["audio"] = {"codec": a.group(1), "rate": int(a.group(2))}
    return info


def analyse(path: Path) -> dict:
    """One decode pass: errors, black segments, frozen segments, loudness."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path),
                        "-vf", "blackdetect=d=0.5:pix_th=0.08,freezedetect=n=0.001:d=3",
                        "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True)
    err = p.stderr
    blacks = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", err)
    freezes = re.findall(r"freeze_start: ([\d.]+)", err)
    lufs = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    peak = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", err)
    errors = [l for l in err.splitlines() if re.search(r"error|corrupt|invalid", l, re.I)
              and "Error opening" not in l]
    return {"blacks": [(float(a), float(b)) for a, b in blacks], "freezes": [float(x) for x in freezes],
            "lufs": float(lufs[-1]) if lufs else None, "peak": float(peak[-1]) if peak else None,
            "errors": errors[:10], "returncode": p.returncode}


def clip_matches(heard: str, expected: str) -> float:
    e = norm_words(spell_numbers(expected))
    h = norm_words(spell_numbers(heard))
    sm = difflib.SequenceMatcher(None, e, h, autojunk=False)
    return sum(b.size for b in sm.get_matching_blocks()) / max(1, len(e))


def norm_words(text: str) -> list[str]:
    text = text.lower().replace("’", "'")
    return re.findall(r"[a-z0-9']+", text)


def narration_match(producer, scenes: list[dict]) -> tuple[float, dict]:
    """Transcribe the narration clips and compare with the script text (= subtitles)."""
    per_scene = {}
    voice, sr = [], 16000
    for s in scenes:
        a = read_wav_mono(producer.dir / "audio" / f"scene_{s['id']:02d}.wav", sr)
        voice.append(a)
        voice.append(np.zeros(int(0.6 * sr), np.float32))
    allv = np.concatenate(voice)
    tmp = producer.dir / "qc_voice.wav"
    write_wav(tmp, allv, sr)
    heard = producer.g.transcribe(tmp.read_bytes(), label="qc transcript")
    tmp.unlink(missing_ok=True)
    expected = " ".join(s["narration"] for s in scenes)
    e, h = norm_words(expected), norm_words(spell_numbers(heard))
    e2 = norm_words(spell_numbers(expected))
    ratio = difflib.SequenceMatcher(None, e2, h, autojunk=False).ratio()
    # per scene: is every scene's text found in the transcript?
    for s in scenes:
        words = norm_words(spell_numbers(s["narration"]))
        sm = difflib.SequenceMatcher(None, words, h, autojunk=False)
        matched = sum(b.size for b in sm.get_matching_blocks())
        per_scene[s["id"]] = matched / max(1, len(words))
    return ratio, {"transcript": heard, "per_scene": per_scene, "expected_words": len(e)}


_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def _num_words(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    if n < 1000:
        return _ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " and " + _num_words(n % 100))
    for div, word in ((10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand")):
        if n >= div:
            rest = n % div
            return _num_words(n // div) + " " + word + ("" if rest == 0 else (" and " if rest < 100 else " ") + _num_words(rest))
    return str(n)


def spell_numbers(text: str) -> str:
    def rep(m):
        s = m.group(0).replace(",", "")
        try:
            if len(s) == 4 and 1100 <= int(s) <= 2099:  # years: "nineteen eighty"
                return _num_words(int(s[:2])) + " " + _num_words(int(s[2:]))
            return _num_words(int(s))
        except ValueError:
            return s
    text = re.sub(r"(\d+)%", r"\1 percent", text)
    text = text.replace("-", " ")
    return re.sub(r"\d[\d,]*", rep, text)


def licence_manifest(producer, script: dict) -> list[dict]:
    meta = (db.get_episode(producer.eid) or {}).get("meta", {})
    items = []
    for s in script["scenes"]:
        items.append({"asset": f"images/scene_{s['id']:02d}.jpg", "source": "AI generated (Google Gemini image model)",
                      "licence": "Original output created for this channel"})
        items.append({"asset": f"audio/scene_{s['id']:02d}.wav", "source": "AI narration (Google Gemini TTS)",
                      "licence": "Original output created for this channel"})
    m = meta.get("music")
    items.append({"asset": "music", "source": (m or {}).get("source"), "licence": (m or {}).get("licence")})
    items.append({"asset": "sound effects", "source": "Synthesised by the factory", "licence": "Original"})
    items.append({"asset": "fonts (Inter)", "source": "The Inter Project", "licence": "SIL Open Font Licence 1.1"})
    return items


def run_qc(producer, allow_repair: bool = True) -> dict:
    d = producer.dir
    final = d / "final.mp4"
    script = json.loads((d / "script.json").read_text(encoding="utf-8"))
    tl = json.loads((d / "timeline.json").read_text(encoding="utf-8"))
    fc = json.loads((d / "factcheck.json").read_text(encoding="utf-8"))
    fmt = producer.fmt
    checks = []

    def add(name, ok, detail, warn=False):
        checks.append({"name": name, "status": "pass" if ok else ("warn" if warn else "fail"), "detail": detail})

    info = probe(final)
    v = info["video"] or {}
    add("Resolution and aspect ratio", v.get("w") == fmt["width"] and v.get("h") == fmt["height"],
        f"{v.get('w')}x{v.get('h')} (expected {fmt['width']}x{fmt['height']}, {fmt['aspect']})")
    add("Frame rate", abs(v.get("fps", 0) - tl["fps"]) < 0.5, f"{v.get('fps')} fps")
    add("Complete render", abs(info["duration"] - tl["duration"]) < 0.6,
        f"{info['duration']:.1f}s rendered vs {tl['duration']:.1f}s planned")
    in_range = fmt["min_s"] - 5 <= info["duration"] <= fmt["max_s"] + 15
    add("Length within format", in_range, f"{info['duration']:.0f}s (target {fmt['min_s']}-{fmt['max_s']}s)", warn=True)
    a = analyse(final)
    add("No corrupted frames", not a["errors"] and a["returncode"] == 0,
        "clean decode" if not a["errors"] else "; ".join(a["errors"][:3]))
    add("No blank frames", not a["blacks"], "none" if not a["blacks"] else f"black at {a['blacks']}")
    add("No frozen picture", not a["freezes"], "camera moving throughout" if not a["freezes"]
        else f"still picture at {a['freezes']} s", warn=True)
    add("Audio present", info["audio"] is not None and a["lufs"] is not None and a["lufs"] > -30,
        f"{info['audio']}")
    add("Audio balanced (loudness)", a["lufs"] is not None and -16.5 <= a["lufs"] <= -11.5
        and (a["peak"] is None or a["peak"] <= -0.3),
        f"{a['lufs']} LUFS integrated, peak {a['peak']} dBFS (target -14 LUFS)")
    # assets and scene coverage
    missing = [s["id"] for s in script["scenes"]
               if not (d / "images" / f"scene_{s['id']:02d}.jpg").exists()
               or not (d / "audio" / f"scene_{s['id']:02d}.wav").exists()]
    add("No missing visual or audio assets", not missing, "all present" if not missing else f"missing for scenes {missing}")
    covered = {sh.get("scene") for sh in tl["shots"] if sh.get("scene")}
    add("Scenes match the script", covered == {s["id"] for s in script["scenes"]},
        f"{len(covered)} of {len(script['scenes'])} scenes on screen, {len(tl['shots'])} shots")
    # duplicates
    hashes = {s["id"]: dhash(d / "images" / f"scene_{s['id']:02d}.jpg") for s in script["scenes"]
              if (d / "images" / f"scene_{s['id']:02d}.jpg").exists()}
    dups = [(x, y) for i, x in enumerate(hashes) for y in list(hashes)[i + 1:] if hamming(hashes[x], hashes[y]) < 18]
    add("No duplicated scenes", not dups, "all scenes distinct" if not dups else f"similar: {dups}")
    # narration vs subtitles
    ratio, detail = narration_match(producer, script["scenes"])
    bad_scenes = [sid for sid, r in detail["per_scene"].items() if r < 0.8]
    add("Subtitles match narration", ratio >= 0.85 and not bad_scenes,
        f"{ratio * 100:.0f}% word match" + (f"; mismatched scenes {bad_scenes}" if bad_scenes else ""))
    # licensing
    manifest = licence_manifest(producer, script)
    unlicensed = [m["asset"] for m in manifest if not m.get("licence")]
    add("All content licensed", not unlicensed, "all assets original or licensed" if not unlicensed
        else f"no licence for {unlicensed}")
    (d / "licences.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    # facts
    total_claims = len(fc["results"])
    add("Factual claims verified", not fc["unresolved"],
        f"{total_claims - len(fc['unresolved'])}/{total_claims} claims supported by sources"
        + (f"; unverified: {[u['claim'] for u in fc['unresolved']]}" if fc["unresolved"] else ""))

    report = {"checks": checks, "passed": all(c["status"] != "fail" for c in checks),
              "transcript": detail["transcript"], "loudness": a["lufs"], "duration": info["duration"]}

    # ---------------- automatic repair (once)
    if allow_repair and not report["passed"]:
        repaired = repair(producer, checks, bad_scenes, dups)
        if repaired:
            db.log("info", f"QC repaired: {repaired}. Re-checking.", producer.eid)
            report = run_qc(producer, allow_repair=False)
            report["repairs"] = repaired
    return report


def repair(producer, checks, bad_scenes, dups) -> list[str]:
    d = producer.dir
    failed = {c["name"] for c in checks if c["status"] == "fail"}
    done = []
    if bad_scenes:
        for sid in bad_scenes:
            (d / "audio" / f"scene_{sid:02d}.wav").unlink(missing_ok=True)
        done.append(f"re-recorded narration for scenes {bad_scenes}")
    if dups:
        from .visuals import make_image
        script = json.loads((d / "script.json").read_text(encoding="utf-8"))
        for _, sid in dups:
            sc = next(s for s in script["scenes"] if s["id"] == sid)
            make_image(producer.g, producer.series, sc["visual"], producer.fmt["aspect"],
                       d / "images" / f"scene_{sid:02d}.jpg", with_mascot=sc.get("mascot", False), variation=2)
        done.append(f"regenerated duplicate scenes {[y for _, y in dups]}")
    render_fail = failed & {"Resolution and aspect ratio", "Frame rate", "Complete render",
                            "No corrupted frames", "No blank frames", "Audio present",
                            "Audio balanced (loudness)", "No missing visual or audio assets",
                            "Scenes match the script"}
    if not (done or render_fail):
        return []
    if render_fail:
        done.append("re-rendered video")
    (d / "final.mp4").unlink(missing_ok=True)
    producer.stage_visuals()
    producer.stage_voice()
    producer.stage_timeline()
    producer.stage_render()
    return done
