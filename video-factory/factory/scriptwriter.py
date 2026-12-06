"""Step 2: turn research into a scene-by-scene narrated script."""
from __future__ import annotations

import math
import re

from .gemini import Gemini

WPM = 160

SCRIPT_SCHEMA = {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"},
    "hook_text": {"type": "STRING"},
    "scenes": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
        "section": {"type": "STRING", "enum": ["hook", "setup", "reason", "myth", "tip", "payoff", "cta"]},
        "chapter": {"type": "STRING"},
        "narration": {"type": "STRING"},
        "visual": {"type": "STRING"},
        "mascot": {"type": "BOOLEAN"},
        "on_screen_text": {"type": "STRING"},
        "claims": {"type": "ARRAY", "items": {"type": "STRING"}}},
        "required": ["section", "narration", "visual", "mascot", "claims"]}}},
    "required": ["title", "hook_text", "scenes"]}

FORMAT_GUIDE = {
    "short": ("a YouTube Short of about {target} seconds (~{words} words). {scenes} scenes. "
              "One main reason only. Each scene's narration is ONE or two short sentences "
              "(8-16 words). No chapters. The last line should loop back to the first line."),
    "standard": ("a YouTube video of about {target} seconds (~{words} words). About {scenes} "
                 "scenes. 3-4 reasons, each its own chapter with a short chapter name. Each scene's "
                 "narration is 2-3 sentences (25-40 words). Add open loops between chapters."),
    "extended": ("a long YouTube video of about {target} seconds (~{words} words). About {scenes} "
                 "scenes. 5-6 reasons/stories, each its own chapter with a short chapter name. Each "
                 "scene's narration is 2-4 sentences (30-50 words). Add open loops between chapters."),
}


def plan_numbers(fmt: dict, fmt_key: str) -> dict:
    target = fmt["target_s"]
    words = int(target / 60 * WPM * 0.93)
    per_scene = {"short": 6.0, "standard": 11.0, "extended": 12.0}[fmt_key]
    return {"target": target, "words": words, "scenes": max(6, round(target / per_scene))}


def write_script(series: dict, research: dict, fmt_key: str, fmt: dict, number: int,
                 g: Gemini | None = None, condense_from: dict | None = None) -> dict:
    g = g or Gemini()
    nums = plan_numbers(fmt, fmt_key)
    sources = "\n".join(f"[{i + 1}] {s['title']}" for i, s in enumerate(research["sources"]))
    m = series.get("mascot", {})
    system = (
        f"You write scripts for the YouTube series '{series['name']}' ({series['tagline']}).\n"
        f"Audience: {series['audience']}\nNarrator: British, warm, curious, gently amused; speaks "
        "to the viewer as 'you' and 'your dog'. British spelling.\n"
        f"Mascot: {m.get('name')} — {m.get('description')}\n"
        "Storytelling formula: hook (question + surprising claim in the first sentence), relatable "
        "picture of what owners see, the real reason(s) told as mini-stories, a myth-buster, "
        f"{m.get('name', 'the mascot')}'s practical tip, payoff that links back to the hook, and a "
        f"one-line call to action: '{series['branding']['outro_line']}'\n"
        "Rules:\n- " + "\n- ".join(series.get("rules", [])) + "\n"
        "- Only use facts from the research notes. Put every factual statement of a scene, "
        "rewritten as a short standalone claim, in that scene's 'claims' list (empty for "
        "pure story/opinion lines).\n"
        "- Short sentences, natural speech, numbers written as words where natural, no lists, "
        "no stage directions, no emojis, no hashtags in narration.\n"
        "- 'visual' describes ONE illustration for the scene: the setting, the dog(s) and what "
        "they're doing, mood and lighting. Never ask for text in the picture. Vary settings, "
        "angles and subjects so no two scenes look alike. Use wolves for ancestor scenes and "
        "breed-accurate dogs when breeds are mentioned.\n"
        f"- Set mascot=true for scenes featuring {m.get('name')} (the hook, the tip and the "
        "ending at least).\n"
        "- on_screen_text: optional 1-4 word punchy label shown on screen (e.g. '15,000 YEARS'), "
        "use it on about a third of scenes.\n"
        "- hook_text: 2-5 word headline for the opening (e.g. 'WHY THE SPIN?').\n"
        "- title: the episode question, max 60 characters.")
    task = (f"Write {FORMAT_GUIDE[fmt_key].format(**nums)}\n\n"
            f"Episode #{number}. Topic: {research['topic']}\n"
            + (f"Angle: {research.get('angle')}\n" if research.get("angle") else "")
            + f"\nRESEARCH NOTES:\n{research['notes']}\n\nSOURCES:\n{sources}\n")
    if condense_from:
        task += ("\nThis Short is a condensed version of the full episode script below. Keep its "
                 "best hook and single most surprising reason:\n"
                 + "\n".join(s["narration"] for s in condense_from["scenes"]))
    script = g.text(task, system=system, schema=SCRIPT_SCHEMA, temperature=0.9, label="script")
    return normalise(script, fmt_key, fmt)


def normalise(script: dict, fmt_key: str, fmt: dict) -> dict:
    scenes = [s for s in script["scenes"] if s.get("narration", "").strip()]
    chapter = None
    for i, s in enumerate(scenes):
        s["id"] = i + 1
        s["narration"] = re.sub(r"\s+", " ", s["narration"]).strip()
        s["on_screen_text"] = (s.get("on_screen_text") or "").strip()[:32]
        s["claims"] = [c for c in s.get("claims", []) if c.strip()]
        if fmt_key == "short":
            s["chapter"] = ""
        else:
            s["chapter"] = (s.get("chapter") or chapter or "Introduction").strip()
            chapter = s["chapter"]
    script["scenes"] = scenes
    script["estimated_seconds"] = estimate_seconds(scenes)
    return script


def estimate_seconds(scenes: list[dict]) -> float:
    words = sum(len(s["narration"].split()) for s in scenes)
    return round(words / WPM * 60 + 0.3 * len(scenes), 1)


def shots_for(duration: float, shot_s: float) -> int:
    return max(1, math.ceil(duration / shot_s - 0.25))
