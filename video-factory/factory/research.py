"""Step 1: topic ideas (no repeats) and source-backed research."""
from __future__ import annotations

import re
import time

import requests

from . import db
from .gemini import Gemini

TOPIC_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "title": {"type": "STRING"},
    "angle": {"type": "STRING"},
    "search_query": {"type": "STRING"}},
    "required": ["title", "angle", "search_query"]}}


def _words(s: str) -> set[str]:
    stop = {"why", "does", "do", "my", "your", "dog", "dogs", "the", "a", "an", "and", "of", "to",
            "in", "on", "before", "when", "what", "is", "it", "their", "they", "at", "so"}
    return {w for w in re.findall(r"[a-z]+", s.lower()) if w not in stop and len(w) > 2}


def too_similar(title: str, existing: list[str], threshold: float = 0.6) -> bool:
    a = _words(title)
    if not a:
        return False
    for e in existing:
        b = _words(e)
        if b and len(a & b) / min(len(a), len(b)) >= threshold:
            return True
    return False


def existing_topics(series_id: int) -> list[str]:
    rows = db.q("SELECT topic AS t FROM episodes WHERE series_id=? "
                "UNION SELECT title AS t FROM topics WHERE series_id=? AND status!='rejected'",
                series_id, series_id)
    return [r["t"] for r in rows if r["t"]]


def suggest_topics(series: dict, n: int = 8, g: Gemini | None = None) -> list[dict]:
    g = g or Gemini()
    used = existing_topics(series["id"])
    prompt = (
        f"You plan episodes for the YouTube series '{series['name']}'.\n"
        f"Subject: {series['subject']}\nAudience: {series['audience']}\n"
        f"Suggest {n + 4} episode topics. Each must be a specific question real people search "
        "for, with a surprising, well-documented answer and an unusual angle. Prefer evergreen "
        "behaviours over news. Avoid medical diagnosis topics.\n"
        "Do NOT repeat or closely resemble any of these existing episodes:\n- "
        + ("\n- ".join(used[-200:]) if used else "(none yet)")
        + "\nFor each: title (the question, max 60 characters), angle (one sentence on the "
          "surprising answer/story), search_query (what to research).")
    ideas = g.text(prompt, schema=TOPIC_SCHEMA, temperature=1.0, label="topic ideas")
    out = []
    for idea in ideas:
        if too_similar(idea["title"], used + [o["title"] for o in out]):
            continue
        tid = db.run("INSERT INTO topics(series_id,title,angle,search_query,status,created) "
                     "VALUES (?,?,?,?,?,?)", series["id"], idea["title"].strip(), idea["angle"],
                     idea["search_query"], "suggested", time.time())
        idea["id"] = tid
        out.append(idea)
        if len(out) >= n:
            break
    return out


RESEARCH_SYSTEM = (
    "You are a meticulous researcher for a factual YouTube series about dogs. Use Google Search. "
    "Prefer veterinary schools, kennel clubs, animal-welfare charities, peer-reviewed studies "
    "and established science publishers. Clearly separate established facts from theories. "
    "Never invent studies, numbers or quotes.")


def research_topic(series: dict, topic: str, angle: str = "", g: Gemini | None = None) -> dict:
    g = g or Gemini()
    prompt = (
        f"Research this topic for a '{series['name']}' episode: {topic}\n"
        + (f"Suggested angle: {angle}\n" if angle else "")
        + "Write detailed research notes:\n"
          "1. The main scientific explanation(s), with evolutionary/historical background.\n"
          "2. Surprising facts, numbers, studies or stories (with year and who did them).\n"
          "3. A common myth about it and why it's wrong.\n"
          "4. A safe, practical tip for owners, and when an owner should ask a vet.\n"
          "5. Anything that is uncertain or debated.\n"
          "Keep each point factual and attributable.")
    notes, sources = g.research(prompt, system=RESEARCH_SYSTEM, label="research")
    if len(sources) < 2:
        more, extra = g.research(prompt + "\nSearch more widely and cite at least 4 sources.",
                                 system=RESEARCH_SYSTEM, label="research (more sources)")
        notes += "\n\n" + more
        sources += [s for s in extra if s["url"] not in {x["url"] for x in sources}]
    for s in sources:
        s["resolved_url"] = resolve_redirect(s["url"])
    return {"topic": topic, "angle": angle, "notes": notes, "sources": sources}


def resolve_redirect(url: str) -> str:
    """Google Search grounding returns redirect links; follow them to the real page so
    the sources can be checked later. Falls back to the original link."""
    if "grounding-api-redirect" not in url:
        return url
    try:
        r = requests.head(url, allow_redirects=False, timeout=10)
        loc = r.headers.get("Location")
        if loc:
            return loc
        r = requests.get(url, allow_redirects=True, timeout=10, stream=True)
        return r.url
    except Exception:
        return url
