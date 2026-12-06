"""The production line: research → script → fact check → pictures → voice →
timeline → render → mix → quality control → YouTube metadata → thumbnail.

Every stage saves its result in the episode folder, so a failed or interrupted
episode resumes from where it stopped instead of starting (and paying) again.
"""
from __future__ import annotations

import json
import random
import shutil
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import captions, db, music, qc, render, seo
from .config import EPISODES_DIR, load_settings
from .factcheck import fact_check_script
from .gemini import BudgetExceeded, Gemini, GeminiError, wav_seconds
from .research import research_topic
from .scriptwriter import shots_for, write_script
from .series import get_series
from .visuals import detect_focus, dhash, ensure_mascot, hamming, make_image
from .voice import speak

STAGES = ["research", "script", "factcheck", "visuals", "voice", "timeline", "render", "qc", "seo", "done"]
STAGE_WEIGHT = {"research": 0.05, "script": 0.05, "factcheck": 0.07, "visuals": 0.3, "voice": 0.12,
                "timeline": 0.03, "render": 0.28, "qc": 0.05, "seo": 0.05}


def ep_dir(eid: int) -> Path:
    d = EPISODES_DIR / f"{eid:05d}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def jload(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def jsave(p: Path, data) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def create_episode(series_id: int, topic: str, fmt: str, parent_id: int | None = None,
                   angle: str = "") -> int:
    number = db.next_episode_number(series_id) if not parent_id else (db.get_episode(parent_id) or {}).get("number")
    eid = db.run("INSERT INTO episodes(series_id, number, topic, format, parent_id, status, stage, "
                 "created, updated, meta) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 series_id, number, topic, fmt, parent_id, "queued", "research", time.time(), time.time(),
                 json.dumps({"angle": angle}))
    db.log("info", f"Queued episode #{number}: {topic} ({fmt})", eid)
    return eid


class Producer:
    def __init__(self, eid: int):
        self.eid = eid
        self.ep = db.get_episode(eid)
        self.series = get_series(self.ep["series_id"])
        self.settings = load_settings()
        self.fmt_key = self.ep["format"]
        self.fmt = self.settings["formats"][self.fmt_key]
        self.dir = ep_dir(eid)
        self.g = Gemini(eid)

    # ------------------------------------------------------------ progress
    def progress(self, stage: str, frac: float = 0.0, msg: str | None = None):
        done = sum(STAGE_WEIGHT[s] for s in STAGES[:STAGES.index(stage)] if s in STAGE_WEIGHT)
        p = min(0.999, done + STAGE_WEIGHT.get(stage, 0) * frac)
        db.update_episode(self.eid, stage=stage, progress=round(p, 3),
                          **({"message": msg} if msg else {}))

    # ------------------------------------------------------------ run
    def run(self) -> str:
        db.update_episode(self.eid, status="running", attempts=self.ep["attempts"] + 1)
        for stage in STAGES[:-1]:
            fn = getattr(self, "stage_" + stage)
            self.progress(stage, 0, f"{stage.title()}…")
            for attempt in range(3):
                try:
                    fn()
                    break
                except BudgetExceeded:
                    raise
                except Exception as e:
                    db.log("warning", f"{stage} attempt {attempt + 1} failed: {e}", self.eid)
                    if attempt == 2 or (isinstance(e, GeminiError) and "billing" in str(e).lower()):
                        raise
                    time.sleep(5 * (attempt + 1))
        return self.finish()

    # ------------------------------------------------------------ stages
    def stage_research(self):
        p = self.dir / "research.json"
        if p.exists():
            return
        if self.ep.get("parent_id"):
            parent = ep_dir(self.ep["parent_id"]) / "research.json"
            if parent.exists():
                shutil.copy(parent, p)
                return
        r = research_topic(self.series, self.ep["topic"], self.ep["meta"].get("angle", ""), g=self.g)
        if len(r["sources"]) < 2:
            raise RuntimeError("Research found fewer than 2 sources")
        jsave(p, r)

    def stage_script(self):
        p = self.dir / "script.json"
        if p.exists():
            return
        research = jload(self.dir / "research.json")
        condense = None
        if self.ep.get("parent_id"):
            ps = ep_dir(self.ep["parent_id"]) / "script.json"
            condense = jload(ps) if ps.exists() else None
        s = write_script(self.series, research, self.fmt_key, self.fmt, self.ep["number"], g=self.g,
                         condense_from=condense)
        jsave(p, s)
        db.update_episode(self.eid, title=s["title"])

    def stage_factcheck(self):
        p = self.dir / "factcheck.json"
        if p.exists():
            return
        script = jload(self.dir / "script.json")
        fc = fact_check_script(script, g=self.g)
        jsave(self.dir / "script.json", script)  # may contain repaired scenes
        jsave(p, fc)
        if fc["repaired_scenes"]:
            db.log("info", f"Fact check rewrote scenes {fc['repaired_scenes']}", self.eid)

    def stage_visuals(self):
        script = jload(self.dir / "script.json")
        imgdir = self.dir / "images"
        imgdir.mkdir(exist_ok=True)
        focus_p = self.dir / "focus.json"
        focus = jload(focus_p) if focus_p.exists() else {}
        if any(s.get("mascot") for s in script["scenes"]):
            ensure_mascot(self.series, self.g)
        scenes = script["scenes"]
        aspect = self.fmt["aspect"]

        def one(s):
            g = Gemini(self.eid)
            out = imgdir / f"scene_{s['id']:02d}.jpg"
            if not out.exists():
                make_image(g, self.series, s["visual"], aspect, out, with_mascot=s.get("mascot", False))
            return s["id"], detect_focus(g, out) if str(s["id"]) not in focus else focus[str(s["id"])]

        done = 0
        with ThreadPoolExecutor(max_workers=4) as ex:
            for fut in as_completed([ex.submit(one, s) for s in scenes]):
                sid, f = fut.result()
                focus[str(sid)] = f
                jsave(focus_p, focus)
                done += 1
                self.progress("visuals", done / len(scenes), f"Illustration {done}/{len(scenes)}")
        # duplicate check: regenerate a scene that looks like an earlier one (once)
        hashes = {}
        for s in scenes:
            out = imgdir / f"scene_{s['id']:02d}.jpg"
            h = dhash(out)
            if any(hamming(h, o) < 18 for o in hashes.values()):
                db.log("info", f"Scene {s['id']} looked like another scene; regenerating", self.eid)
                make_image(self.g, self.series, s["visual"], aspect, out,
                           with_mascot=s.get("mascot", False), variation=1)
                h = dhash(out)
                focus[str(s["id"])] = detect_focus(self.g, out)
                jsave(focus_p, focus)
            hashes[s["id"]] = h

    def stage_voice(self):
        script = jload(self.dir / "script.json")
        adir = self.dir / "audio"
        adir.mkdir(exist_ok=True)
        nar = self.series["narrator"]
        todo = [s for s in script["scenes"] if not (adir / f"scene_{s['id']:02d}.wav").exists()]
        total, done = len(script["scenes"]), len(script["scenes"]) - len(todo)

        def one(s):
            # record, then listen back: re-record (max twice) if words were skipped or changed
            g = Gemini(self.eid)
            out = adir / f"scene_{s['id']:02d}.wav"
            for attempt in range(3):
                speak(g, s["narration"], nar["voice"], nar["style"], out)
                try:
                    score = qc.clip_matches(g.transcribe(out.read_bytes(), label="voice check"), s["narration"])
                except Exception:
                    return  # checking is best-effort; final QC checks again
                if score >= 0.85:
                    return
                db.log("info", f"Narration for scene {s['id']} matched {score:.0%}; re-recording", self.eid)

        with ThreadPoolExecutor(max_workers=4) as ex:
            for fut in as_completed([ex.submit(one, s) for s in todo]):
                fut.result()
                done += 1
                self.progress("voice", done / total, f"Narration {done}/{total}")

    def stage_timeline(self):
        tl = build_timeline(self)
        jsave(self.dir / "timeline.json", tl)
        captions.write_srt(tl["captions"], self.dir / "captions.srt")

    def stage_render(self):
        final = self.dir / "final.mp4"
        if final.exists():
            return
        tl = jload(self.dir / "timeline.json")
        silent = self.dir / "video_silent.mp4"
        render.render_video(tl, self.dir / "render", silent,
                            workers=int(self.settings.get("render_workers") or 0),
                            progress=lambda f: self.progress("render", f * 0.9, f"Rendering {int(f * 100)}%"))
        mix = self.dir / "mix.wav"
        seed = self.eid * 7919
        bed, lic = music.music_bed(self.series, tl["duration"], seed)
        from .audio import build_mix
        build_mix(tl["duration"], [(n["start"], Path(n["path"])) for n in tl["narration"]],
                  [tuple(x) for x in tl["sfx"]], bed, float(self.series["music"].get("volume_db", -21)), mix)
        db.merge_meta(self.eid, music=lic)
        render.mux(silent, mix, final)
        silent.unlink(missing_ok=True)
        shutil.rmtree(self.dir / "render", ignore_errors=True)
        db.update_episode(self.eid, video_path=str(final))

    def stage_qc(self):
        report = qc.run_qc(self)
        jsave(self.dir / "qc.json", report)
        db.merge_meta(self.eid, qc=report)

    def stage_seo(self):
        p = self.dir / "seo.json"
        if not p.exists():
            jsave(p, seo.make_metadata(self))
        thumb = self.dir / "thumbnail.jpg"
        if not thumb.exists():
            seo.make_thumbnail(self, thumb)
        db.update_episode(self.eid, thumb_path=str(thumb))

    # ------------------------------------------------------------ finish
    def finish(self) -> str:
        report = jload(self.dir / "qc.json")
        fc = jload(self.dir / "factcheck.json")
        reasons = []
        if not report["passed"]:
            reasons += [f"QC: {c['name']} — {c['detail']}" for c in report["checks"] if c["status"] == "fail"]
        if fc["unresolved"]:
            reasons += [f"Unverified claim: {u['claim']}" for u in fc["unresolved"]]
        status = "review" if reasons else "ready"
        meta = db.merge_meta(self.eid, review_reasons=reasons)
        db.update_episode(self.eid, status=status, stage="done", progress=1.0,
                          message="Needs your review" if reasons else "Ready to publish", meta=meta)
        db.log("info", f"Episode finished with status {status}", self.eid)
        return status


# ======================================================================== timeline
WIDE_MOVES_V = ["push_in", "pan_up", "pull_out", "pan_down", "drift"]
WIDE_MOVES_H = ["push_in", "pan_right", "pull_out", "pan_left", "drift"]


def build_timeline(p: Producer) -> dict:
    script = jload(p.dir / "script.json")
    focus = jload(p.dir / "focus.json")
    fmt, s = p.fmt, p.series
    short = p.fmt_key == "short"
    W, H = fmt["width"], fmt["height"]
    fps = int(p.settings.get("fps", 30))
    shot_s = float(fmt.get("shot_s", 3))
    rnd = random.Random(p.eid)
    wide = WIDE_MOVES_V if H > W else WIDE_MOVES_H
    t = 0.0
    shots, labels, narration, sfx, words_all = [], [], [], [], []
    gap = 0.22 if short else 0.45
    lead = 0.12
    prev_section, prev_chapter, chapter_no = None, None, 0
    last_move = None
    scenes = script["scenes"]
    for idx, sc in enumerate(scenes):
        audio = p.dir / "audio" / f"scene_{sc['id']:02d}.wav"
        dur_a = wav_seconds(audio.read_bytes())
        extra = 0.3 if (prev_section and sc["section"] != prev_section and not short) else 0.0
        scene_start = t
        scene_dur = lead + dur_a + gap + extra
        # transition into this scene
        if idx == 0:
            trans = None
        elif not short and sc.get("chapter") and sc["chapter"] != prev_chapter:
            trans = {"type": "wipe", "dur": 0.6}
        elif sc["section"] in ("myth", "tip") and sc["section"] != prev_section:
            trans = {"type": "dissolve", "dur": 0.5}
        else:
            trans = {"type": "whip", "dur": 0.3}
        if trans and trans["type"] in ("whip", "wipe"):
            sfx.append((scene_start, "whoosh", 0.35))
        if sc["section"] == "tip" and prev_section != "tip":
            sfx.append((scene_start + 0.1, "chime", 0.3))
        img = str(p.dir / "images" / f"scene_{sc['id']:02d}.jpg")
        f = focus.get(str(sc["id"]))
        n = shots_for(scene_dur, shot_s)
        for k in range(n):
            if k == 0:
                choices = [m for m in wide if m != last_move]
                move = rnd.choice(choices)
            elif k == 1:
                move = "punch"
            else:
                move = rnd.choice([m for m in wide + ["drift"] if m != last_move])
            st = scene_start + scene_dur * k / n
            en = scene_start + scene_dur * (k + 1) / n
            shots.append({"kind": "image", "image": img, "start": round(st, 3), "end": round(en, 3),
                          "move": move, "focus": f, "trans": trans if k == 0 else None, "scene": sc["id"]})
            last_move = move
        narration.append({"start": round(scene_start + lead, 3), "path": str(audio), "scene": sc["id"]})
        words_all += captions.time_words(sc["narration"], audio, offset=scene_start + lead)
        # labels
        if idx == 0 and script.get("hook_text"):
            labels.append({"kind": "hook", "text": script["hook_text"], "start": 0.05,
                           "end": round(scene_start + min(scene_dur, 3.5 if short else 4.5) - 0.1, 3)})
            sfx.append((0.08, "pop", 0.35))
        elif sc.get("on_screen_text"):
            st = scene_start + 0.25
            labels.append({"kind": "label", "text": sc["on_screen_text"], "start": round(st, 3),
                           "end": round(st + min(2.8, scene_dur - 0.5), 3)})
            sfx.append((st, "pop", 0.3))
        if not short and sc.get("chapter") and sc["chapter"] != prev_chapter and idx > 0:
            chapter_no += 1
            labels.append({"kind": "chapter", "text": f"Chapter {chapter_no}|{sc['chapter']}",
                           "start": round(scene_start + 0.4, 3), "end": round(scene_start + 3.6, 3),
                           "chapter_start": round(scene_start, 3)})
        prev_section, prev_chapter = sc["section"], sc.get("chapter")
        t = scene_start + scene_dur
        # long formats: title sting after the hook
        if idx == 0 and not short:
            shots.append({"kind": "card", "start": round(t, 3), "end": round(t + 2.6, 3),
                          "text": s["branding"]["intro_text"],
                          "subtext": s["branding"]["episode_label"].format(number=p.ep["number"] or 1),
                          "trans": {"type": "dissolve", "dur": 0.4}})
            sfx.append((t + 0.2, "chime", 0.35))
            t += 2.6
    # end card on the last illustration
    end_d = 1.6 if short else 5.0
    last_img = shots[-1]["image"] if shots[-1].get("image") else shots[0]["image"]
    shots.append({"kind": "end", "image": last_img, "start": round(t, 3), "end": round(t + end_d, 3),
                  "move": "pull_out", "focus": focus.get(str(scenes[-1]["id"])),
                  "text": s["branding"]["end_card_text"] if not short else s["name"],
                  "subtext": "Follow for more" if short else "Subscribe for more",
                  "trans": {"type": "dissolve", "dur": 0.4}})
    t += end_d
    # previous shot keeps moving during the next shot's transition
    for a, b in zip(shots, shots[1:]):
        a["tail"] = (b.get("trans") or {}).get("dur", 0)
    caps = captions.chunk(words_all, 16 if short else 42, 4 if short else 9)
    return {"width": W, "height": H, "fps": fps, "duration": round(t, 3), "shots": shots,
            "labels": labels, "captions": caps, "narration": narration, "sfx": sfx,
            "colors": s["style"]["colors"], "fonts": s["style"]["fonts"],
            "bug_text": s["branding"]["bug_text"], "captions_on": True,
            "chapters": [{"t": l["chapter_start"], "title": l["text"].split("|", 1)[1]}
                         for l in labels if l["kind"] == "chapter"]}


def run_episode(eid: int) -> str:
    try:
        return Producer(eid).run()
    except BudgetExceeded as e:
        db.update_episode(eid, status="failed", message=str(e))
        db.log("error", str(e), eid)
        return "failed"
    except Exception as e:
        db.update_episode(eid, status="failed", message=f"{type(e).__name__}: {e}"[:500])
        db.log("error", f"Episode failed: {e}\n{traceback.format_exc()}", eid)
        return "failed"
