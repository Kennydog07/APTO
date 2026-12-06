"""YouTube titles, descriptions, tags, hashtags, chapters and thumbnails."""
from __future__ import annotations

import io
import json
import re
from urllib.parse import urlparse

from PIL import Image, ImageDraw, ImageFilter

from .config import FONTS
from .render import hex_rgb

TRUSTED = ("akc.org", "vcahospitals.com", "rspca.org.uk", "dogstrust.org.uk", "pdsa.org.uk", "thekennelclub.org.uk",
           "cornell.edu", "nih.gov", "ncbi.nlm.nih.gov", "nature.com", "science.org", "sciencedirect.com",
           "frontiersin.org", "psychologytoday.com", "britannica.com", "livescience.com", "nationalgeographic.com",
           "bbc.co.uk", "aspca.org", "humanesociety.org", "purina", "bluecross.org.uk", ".edu", ".ac.uk", ".gov")

SEO_SCHEMA = {"type": "OBJECT", "properties": {
    "title_options": {"type": "ARRAY", "items": {"type": "STRING"}},
    "best_title": {"type": "STRING"},
    "description_intro": {"type": "STRING"},
    "summary_points": {"type": "ARRAY", "items": {"type": "STRING"}},
    "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
    "hashtags": {"type": "ARRAY", "items": {"type": "STRING"}},
    "thumbnail_headline": {"type": "STRING"},
    "thumbnail_highlight": {"type": "STRING"},
    "thumbnail_visual": {"type": "STRING"}},
    "required": ["title_options", "best_title", "description_intro", "summary_points", "tags", "hashtags",
                 "thumbnail_headline", "thumbnail_highlight", "thumbnail_visual"]}


def ts(t: float) -> str:
    t = int(t)
    return f"{t // 60:02d}:{t % 60:02d}" if t < 3600 else f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


EXCLUDED = ("youtube.com", "youtu.be", "reddit.com", "quora.com", "tiktok.com", "facebook.com", "instagram.com",
            "pinterest.", "x.com", "twitter.com", "wikipedia.org")


def _segmentable(word: str, vocab: set[str]) -> bool:
    """True if `word` can be split entirely into known words (stops garbled AI hashtags)."""
    w = word.lower()
    ok = [True] + [False] * len(w)
    for i in range(1, len(w) + 1):
        for j in range(max(0, i - 20), i):
            if ok[j] and w[j:i] in vocab:
                ok[i] = True
                break
    return ok[-1]


def pick_sources(research: dict, fc: dict, limit: int = 6) -> list[dict]:
    seen, out = set(), []
    pool = research.get("sources", []) + fc.get("sources", [])
    def score(s):
        dom = s.get("title", "") + " " + urlparse(s.get("resolved_url") or s["url"]).netloc
        return 0 if any(t in dom for t in TRUSTED) else 1
    from .research import resolve_redirect
    pool = [s for s in pool if not any(x in (s.get("title", "") + (s.get("resolved_url") or "")).lower()
                                       for x in EXCLUDED)]
    for s in sorted(pool, key=score):
        url = s.get("resolved_url") or s["url"]
        if "grounding-api-redirect" in url:
            url = resolve_redirect(url)
        key = s.get("title")
        if key in seen:
            continue
        seen.add(key)
        out.append({"title": s.get("title"), "url": url})
        if len(out) >= limit:
            break
    return out


def make_metadata(p) -> dict:
    script = json.loads((p.dir / "script.json").read_text(encoding="utf-8"))
    research = json.loads((p.dir / "research.json").read_text(encoding="utf-8"))
    fc = json.loads((p.dir / "factcheck.json").read_text(encoding="utf-8"))
    tl = json.loads((p.dir / "timeline.json").read_text(encoding="utf-8"))
    s = p.series
    short = p.fmt_key == "short"
    narration = " ".join(x["narration"] for x in script["scenes"])
    prompt = (f"Create YouTube metadata for this {'Short' if short else 'video'} in the series "
              f"'{s['name']}'. Narration:\n{narration}\n\n"
              "title_options: 3 curiosity-driven, honest titles (max 60 characters, no clickbait lies, "
              "no ALL CAPS). best_title: the strongest. description_intro: 2 sentences that hook a "
              "searcher (British spelling). summary_points: 3 short bullet facts covered. tags: 15 "
              "search phrases people type (UK + US spellings). hashtags: 3 (with #). "
              "thumbnail_headline: 2-4 punchy words. thumbnail_highlight: one word of the headline to "
              "colour. thumbnail_visual: one illustration idea with a highly expressive dog face on the "
              "RIGHT half, simple uncluttered background on the left half.")
    m = p.g.text(prompt, schema=SEO_SCHEMA, temperature=0.7, label="seo")
    title = m["best_title"][:95]
    if short and "#shorts" not in title.lower():
        title = (title[:88] + " #shorts")
    tags = []
    for t in s["seo"]["base_tags"] + m["tags"]:
        t = t.strip().replace("#", "")
        if t and t.lower() not in {x.lower() for x in tags} and sum(len(x) + 1 for x in tags) + len(t) < 450:
            tags.append(t)
    vocab = set(re.findall(r"[a-z]+", (narration + " " + s["name"] + " " + " ".join(tags) + " "
                                       + m["best_title"] + " dog dogs puppy facts behavior behaviour").lower()))
    vocab -= {w for w in vocab if len(w) == 1 and w not in ("a",)}
    hashtags = []
    for raw in s["seo"].get("hashtags", []) + m["hashtags"]:
        for part in raw.split("#"):
            clean = re.sub(r"[^A-Za-z0-9]", "", part)
            if (2 < len(clean) <= 30 and clean.lower() not in {h[1:].lower() for h in hashtags}
                    and _segmentable(clean, vocab)):
                hashtags.append("#" + clean)
    hashtags = hashtags[:5]
    chapters = []
    if not short and tl.get("chapters"):
        chapters = [{"t": 0, "title": "Intro"}] + tl["chapters"]
        chapters = [c for i, c in enumerate(chapters) if i == 0 or c["t"] - chapters[i - 1]["t"] >= 10]
        if len(chapters) < 3:
            chapters = []
    sources = pick_sources(research, fc)
    lines = [m["description_intro"], ""]
    lines += [f"• {x}" for x in m["summary_points"]]
    if chapters:
        lines += ["", "Chapters:"] + [f"{ts(c['t'])} {c['title']}" for c in chapters]
    lines += ["", "Sources:"] + [f"• {x['title']}" + ("" if "grounding-api-redirect" in x["url"] else f": {x['url']}")
                                  for x in sources]
    lines += ["", f"{s['name']} — {s['tagline']}. New episodes every week.",
              "Illustrations, narration and music were created with AI tools; every fact was checked "
              "against the sources above. This channel shares general information, not veterinary "
              "advice — if you're worried about your dog, talk to your vet.", "", " ".join(hashtags)]
    return {"title": title, "title_options": m["title_options"], "description": "\n".join(lines)[:4900],
            "tags": tags, "hashtags": hashtags, "chapters": chapters, "sources": sources,
            "thumbnail_headline": m["thumbnail_headline"], "thumbnail_highlight": m["thumbnail_highlight"],
            "thumbnail_visual": m["thumbnail_visual"], "made_for_kids": False, "synthetic_media": True}


def _font(name, size):
    from PIL import ImageFont
    return ImageFont.truetype(str(FONTS / name), size)


def make_thumbnail(p, out) -> None:
    meta = json.loads((p.dir / "seo.json").read_text(encoding="utf-8"))
    s = p.series
    c = {k: hex_rgb(v) for k, v in s["style"]["colors"].items()}
    short = p.fmt_key == "short"
    if short:
        # Shorts: cover frame from the first illustration (no extra cost)
        base = Image.open(p.dir / "images" / "scene_01.jpg").convert("RGB").resize((1080, 1920), Image.LANCZOS)
        W, H = base.size
    else:
        from .visuals import scene_prompt
        prompt = scene_prompt(s, meta["thumbnail_visual"] + ". Bold, high-contrast, eye-catching YouTube "
                              "thumbnail composition, big expressive face, strong lighting.", "16:9",
                              with_mascot="biscuit" in meta["thumbnail_visual"].lower())
        refs = []
        from .series import mascot_sheet_path
        if "biscuit" in meta["thumbnail_visual"].lower() and mascot_sheet_path(s["slug"]).exists():
            refs = [mascot_sheet_path(s["slug"])]
        data = p.g.image(prompt, aspect="16:9", refs=refs, size="2K", label="thumbnail")
        base = Image.open(io.BytesIO(data)).convert("RGB").resize((1280, 720), Image.LANCZOS)
        W, H = base.size
    # darken the text side for legibility
    shade = Image.new("L", (W, H), 0)
    sd = ImageDraw.Draw(shade)
    if short:
        sd.rectangle([0, 0, W, int(H * 0.36)], fill=120)
    else:
        sd.rectangle([0, 0, int(W * 0.55), H], fill=110)
    shade = shade.filter(ImageFilter.GaussianBlur(60))
    base = Image.composite(Image.new("RGB", (W, H), c["ink"]), base, shade)
    d = ImageDraw.Draw(base)
    words = meta["thumbnail_headline"].upper().split()
    hi = meta["thumbnail_highlight"].upper().strip()
    size = int(H * (0.075 if short else 0.16))
    f = _font(s["style"]["fonts"]["title"], size)
    max_w = W * (0.86 if short else 0.5)
    lines, cur = [], []
    for w in words:
        if cur and f.getlength(" ".join(cur + [w])) > max_w:
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    y = H * (0.06 if short else 0.12)
    for line in lines:
        x = (W - f.getlength(" ".join(line))) / 2 if short else W * 0.05
        for w in line:
            col = c["highlight"] if w.strip("?!.,") == hi.strip("?!.,") else c["paper"]
            d.text((x, y), w, font=f, fill=col, stroke_width=max(4, size // 11), stroke_fill=c["ink"])
            x += f.getlength(w + " ")
        y += size * 1.08
    lab = s["branding"]["episode_label"].format(number=p.ep["number"] or 1)
    f2 = _font(s["style"]["fonts"]["body"], int(size * 0.28))
    tw = f2.getlength(lab)
    bx, by = (W - tw) / 2 - 18 if short else W * 0.05, y + size * 0.2
    d.rounded_rectangle([bx, by, bx + tw + 36, by + size * 0.45], radius=12, fill=c["accent"])
    d.text((bx + 18, by + size * 0.225), lab, font=f2, fill=c["paper"], anchor="lm")
    base.save(out, "JPEG", quality=90)
