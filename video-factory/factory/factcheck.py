"""Independent fact check of every claim in the script, using Google Search.

Unsupported claims are rewritten (softened or removed) automatically and checked
again. Anything still unsupported sends the episode to the review queue — it is
never published automatically.
"""
from __future__ import annotations

import json

from .gemini import Gemini, parse_json

CHECK_SYSTEM = (
    "You are a strict fact-checker. For each numbered claim, search the web for reputable "
    "evidence (veterinary schools, kennel clubs, animal-welfare charities, peer-reviewed "
    "research, major science publishers). Verdicts: 'supported' (reputable source clearly "
    "agrees), 'theory' (a recognised hypothesis that the script presents as a theory or with "
    "'scientists think'), 'unsupported' (no good evidence, wrong, or stated as fact when it is "
    "only a theory). Be strict about numbers.")


def check_claims(claims: list[str], g: Gemini):
    if not claims:
        return [], []
    listing = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(claims))
    prompt = (f"Fact-check these claims:\n{listing}\n\nReply ONLY with a JSON array, one object "
              "per claim, in order: {\"n\": number, \"verdict\": \"supported|theory|unsupported\", "
              "\"reason\": short reason, \"evidence\": the source title or site you relied on}.")
    text, sources = g.research(prompt, system=CHECK_SYSTEM, label="fact check")
    try:
        rows = parse_json(text)
    except Exception:
        rows = []
    out = []
    for i, c in enumerate(claims):
        r = next((x for x in rows if isinstance(x, dict) and int(x.get("n", -1)) == i + 1), None)
        if r is None:
            r = {"verdict": "unsupported", "reason": "fact-checker gave no verdict", "evidence": ""}
        out.append({"claim": c, "verdict": str(r.get("verdict", "unsupported")).lower(),
                    "reason": r.get("reason", ""), "evidence": r.get("evidence", "")})
    return out, sources


def fact_check_script(script: dict, g: Gemini | None = None, repair: bool = True) -> dict:
    g = g or Gemini()
    claims, where = [], []
    for s in script["scenes"]:
        for c in s.get("claims", []):
            claims.append(c)
            where.append(s["id"])
    results, sources = check_claims(claims, g) if claims else ([], [])
    for r, sid in zip(results, where):
        r["scene"] = sid
    repaired = []
    bad = [r for r in results if r["verdict"] == "unsupported"]
    if bad and repair:
        repaired = repair_script(script, bad, g)
        # re-check only claims of the repaired scenes
        new_claims, new_where = [], []
        for s in script["scenes"]:
            if s["id"] in {b["scene"] for b in bad}:
                for c in s.get("claims", []):
                    new_claims.append(c)
                    new_where.append(s["id"])
        results = [r for r in results if r["scene"] not in {b["scene"] for b in bad}]
        if new_claims:
            rechecked, more = check_claims(new_claims, g)
            for r, sid in zip(rechecked, new_where):
                r["scene"] = sid
                r["rechecked"] = True
            results += rechecked
            sources += more
    unresolved = [r for r in results if r["verdict"] == "unsupported"]
    return {"results": results, "repaired_scenes": repaired, "unresolved": unresolved,
            "passed": not unresolved, "sources": sources}


def repair_script(script: dict, bad: list[dict], g: Gemini) -> list[int]:
    scene_ids = sorted({b["scene"] for b in bad})
    scenes = [s for s in script["scenes"] if s["id"] in scene_ids]
    problems = "\n".join(f"- scene {b['scene']}: \"{b['claim']}\" — {b['reason']}" for b in bad)
    prompt = (
        "These script scenes contain claims a fact-checker could not support:\n" + problems +
        "\n\nRewrite each listed scene so it only says what is well supported. Soften to "
        "'scientists think…' only if it is a recognised theory; otherwise remove the claim. "
        "Keep the same length, tone and British narrator voice. Return a JSON array of objects "
        "{\"id\": scene id, \"narration\": new narration, \"claims\": [standalone factual claims "
        "now made]}.\n\nSCENES:\n" + json.dumps(
            [{"id": s["id"], "narration": s["narration"], "claims": s["claims"]} for s in scenes],
            ensure_ascii=False))
    fixed = g.text(prompt, temperature=0.4, label="script repair",
                   schema={"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                       "id": {"type": "INTEGER"}, "narration": {"type": "STRING"},
                       "claims": {"type": "ARRAY", "items": {"type": "STRING"}}},
                       "required": ["id", "narration", "claims"]}})
    done = []
    for f in fixed:
        for s in script["scenes"]:
            if s["id"] == f["id"] and f.get("narration"):
                s["narration"] = f["narration"].strip()
                s["claims"] = f.get("claims", [])
                done.append(s["id"])
    return done
