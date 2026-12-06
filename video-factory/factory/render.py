"""Frame-accurate animation renderer.

Every frame is drawn in Python (smooth sub-pixel camera moves, transitions,
animated captions, labels, branding) and streamed to FFmpeg for encoding. The
timeline is split across CPU cores; each core renders a segment and the
segments are joined losslessly. No special FFmpeg build is needed.
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:  # OpenCV makes camera moves ~10x faster; PIL is the fallback
    import cv2
    cv2.setNumThreads(1)  # we already use one process per CPU core
except Exception:  # pragma: no cover
    cv2 = None

from .config import FONTS, ffmpeg_exe


def hex_rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def ease(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def ease_out(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return 1 - (1 - u) ** 3


# ====================================================================== moves
MOVES = {
    # name: (z0, z1, centre-mode)
    "push_in": (1.0, 1.16, "centre_to_subject"),
    "pull_out": (1.18, 1.02, "subject_to_centre"),
    "pan_right": (1.14, 1.16, "left_to_right"),
    "pan_left": (1.14, 1.16, "right_to_left"),
    "pan_up": (1.14, 1.16, "bottom_to_top"),
    "pan_down": (1.14, 1.16, "top_to_bottom"),
    "punch": (1.42, 1.52, "detail"),
    "drift": (1.08, 1.13, "drift"),
}


class Renderer:
    def __init__(self, tl: dict):
        self.tl = tl
        self.W, self.H = tl["width"], tl["height"]
        self.fps = tl["fps"]
        self.vertical = self.H > self.W
        c = tl["colors"]
        self.c_paper, self.c_accent = hex_rgb(c["paper"]), hex_rgb(c["accent"])
        self.c_accent2, self.c_hi, self.c_ink = hex_rgb(c["accent2"]), hex_rgb(c["highlight"]), hex_rgb(c["ink"])
        self.font_cap = str(FONTS / tl["fonts"]["caption"])
        self.font_title = str(FONTS / tl["fonts"]["title"])
        self.font_body = str(FONTS / tl["fonts"]["body"])
        self._images = {}
        self._src_arrays = {}
        self._sprites = {}
        self._maps = self._make_maps()
        self._fmap = np.repeat(self._maps[0].astype(np.float32) / 256.0, 3, axis=2)
        self.bug = self._make_bug()

    # ------------------------------------------------------------ assets
    def source(self, path: str) -> Image.Image:
        im = self._images.get(path)
        if im is None:
            im = Image.open(path).convert("RGB")
            # upscale once so the view rectangle at zoom 1 is >= output size * 1.2
            cover = min(im.width / self.W, im.height / self.H)
            scale = max(1.0, 1.2 / cover)
            if scale > 1.01:
                im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
                im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
            if len(self._images) > 6:
                self._images.pop(next(iter(self._images)))
            self._images[path] = im
        return im

    def _make_maps(self):
        """Static paper-grain + vignette map (uint32, 256 = neutral). Static grain looks like
        real paper and keeps files small; overflow-safe maths."""
        rng = np.random.default_rng(5)
        yy, xx = np.mgrid[0:self.H, 0:self.W].astype(np.float32)
        r = np.sqrt(((xx - self.W / 2) / (self.W * 0.75)) ** 2 + ((yy - self.H / 2) / (self.H * 0.75)) ** 2)
        vig = 1.0 - 0.2 * np.clip(r, 0, 1) ** 2.2
        g = rng.normal(0, 1, (self.H // 3 + 1, self.W // 3 + 1)).astype(np.float32)
        g = np.kron(g, np.ones((3, 3), np.float32))[: self.H, : self.W]
        m = vig * (1 + 0.022 * g)
        return [(m * 256).astype(np.uint32)[:, :, None]]

    def font(self, path: str, size: int) -> ImageFont.FreeTypeFont:
        return _font(path, int(size))

    def _make_bug(self) -> Image.Image:
        size = int(min(self.W, self.H) * 0.028)
        f = self.font(self.font_title, size)
        text = self.tl.get("bug_text", "")
        tw = int(f.getlength(text))
        pad = size // 2
        paw = size * 1.4
        im = Image.new("RGBA", (int(tw + paw + pad * 3), int(size * 2.0)), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], radius=im.height // 2,
                            fill=self.c_ink + (150,))
        draw_paw(d, pad + paw / 2, im.height / 2, paw * 0.42, self.c_hi + (255,))
        d.text((pad * 1.6 + paw, im.height / 2), text, font=f, fill=self.c_paper + (255,), anchor="lm")
        return im

    # ------------------------------------------------------------ camera
    def view(self, shot: dict, t: float) -> Image.Image:
        src = self.source(shot["image"])
        sw, sh = src.size
        span = shot["end"] + shot.get("tail", 0) - shot["start"]
        u = ease((t - shot["start"]) / max(span, 1e-3))
        z0, z1, mode = MOVES.get(shot["move"], MOVES["drift"])
        z = z0 + (z1 - z0) * u
        cover = min(sw / self.W, sh / self.H)
        vw, vh = self.W * cover / z, self.H * cover / z
        f = shot.get("focus") or {}
        sx0, sy0, sx1, sy1 = f.get("subject", [0.25, 0.25, 0.75, 0.75])
        scx, scy = (sx0 + sx1) / 2 * sw, (sy0 + sy1) / 2 * sh
        dx, dy = [v * s for v, s in zip(f.get("detail", [0.5, 0.4]), (sw, sh))]
        cx, cy = sw / 2, sh / 2
        minx, maxx, miny, maxy = vw / 2, sw - vw / 2, vh / 2, sh - vh / 2
        rot = 0.0
        if mode == "centre_to_subject":
            cx, cy = sw / 2 + (scx - sw / 2) * 0.6 * u, sh / 2 + (scy - sh / 2) * 0.6 * u
        elif mode == "subject_to_centre":
            cx, cy = scx + (sw / 2 - scx) * u, scy + (sh / 2 - scy) * u
        elif mode == "left_to_right":
            cx, cy = minx + (maxx - minx) * u, scy
        elif mode == "right_to_left":
            cx, cy = maxx - (maxx - minx) * u, scy
        elif mode == "bottom_to_top":
            cx, cy = scx, maxy - (maxy - miny) * u
        elif mode == "top_to_bottom":
            cx, cy = scx, miny + (maxy - miny) * u
        elif mode == "detail":
            cx, cy = dx, dy + vh * 0.06
        elif mode == "drift":
            cx = scx + (u - 0.5) * vw * 0.06
            cy = scy + (0.5 - u) * vh * 0.04
            rot = math.radians(0.9 * math.sin(u * math.pi - math.pi / 2))
        cx = min(max(cx, minx), maxx)
        cy = min(max(cy, miny), maxy)
        a, b = vw / self.W * math.cos(rot), -vh / self.H * math.sin(rot)
        d_, e = vw / self.W * math.sin(rot), vh / self.H * math.cos(rot)
        c = cx - a * self.W / 2 - b * self.H / 2
        f_ = cy - d_ * self.W / 2 - e * self.H / 2
        if cv2 is not None:
            arr = self._src_arrays.get(shot["image"])
            if arr is None:
                arr = np.asarray(src)
                self._src_arrays = {shot["image"]: arr, **{k: v for k, v in list(self._src_arrays.items())[-3:]}}
            M = np.array([[a, b, c], [d_, e, f_]], np.float64)
            out = cv2.warpAffine(arr, M, (self.W, self.H), flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                                 borderMode=cv2.BORDER_REFLECT)
            return Image.fromarray(out)
        return src.transform((self.W, self.H), Image.AFFINE, (a, b, c, d_, e, f_),
                             resample=Image.BICUBIC)

    # ------------------------------------------------------------ shots
    def shot_frame(self, shot: dict, t: float) -> Image.Image:
        kind = shot.get("kind", "image")
        if kind == "card":
            return self.card_frame(shot, t)
        im = self.view(shot, t)
        if kind == "end":
            self.end_overlay(im, shot, t)
        return im

    def card_frame(self, shot: dict, t: float) -> Image.Image:
        im = Image.new("RGB", (self.W, self.H), self.c_paper)
        d = ImageDraw.Draw(im)
        u = (t - shot["start"]) / max(0.01, shot["end"] - shot["start"])
        # paw trail popping in
        n = 6
        for i in range(n):
            appear = i / n * 0.7
            if u > appear:
                k = ease_out((u - appear) / 0.12)
                px = self.W * (0.15 + 0.7 * i / (n - 1))
                py = self.H * (0.72 if i % 2 else 0.66) if not self.vertical else self.H * (0.62 if i % 2 else 0.58)
                draw_paw(d, px, py, min(self.W, self.H) * 0.035 * k, self.c_accent2)
        title = shot.get("text", "")
        size = int(min(self.W, self.H) * (0.11 if not self.vertical else 0.1))
        s = 0.85 + 0.15 * ease_out(u / 0.25)
        spr = self.text_sprite(title, self.font_title, int(size * s), self.c_accent, self.c_ink,
                               max_w=int(self.W * 0.86))
        im.paste(spr, ((self.W - spr.width) // 2, int(self.H * 0.42 - spr.height / 2)), spr)
        sub = shot.get("subtext", "")
        if sub:
            sp2 = self.text_sprite(sub, self.font_body, int(size * 0.32), self.c_ink, None)
            im.paste(sp2, ((self.W - sp2.width) // 2, int(self.H * 0.42 + spr.height / 2 + size * 0.2)), sp2)
        return im

    def end_overlay(self, im: Image.Image, shot: dict, t: float) -> None:
        u = ease_out((t - shot["start"]) / 0.5)
        panel_h = int(self.H * (0.2 if self.vertical else 0.26))
        y = int(self.H - panel_h * u)
        ov = Image.new("RGBA", (self.W, panel_h), self.c_paper + (235,))
        d = ImageDraw.Draw(ov)
        size = int(min(self.W, self.H) * (0.085 if self.vertical else 0.06))
        d.text((self.W / 2, panel_h * 0.38), shot.get("text", ""), font=self.font(self.font_title, size),
               fill=self.c_accent, anchor="mm")
        d.text((self.W / 2, panel_h * 0.72), shot.get("subtext", ""),
               font=self.font(self.font_body, int(size * 0.55)), fill=self.c_ink, anchor="mm")
        im.paste(ov, (0, y), ov)

    # ------------------------------------------------------------ transitions
    def composite(self, prev: Image.Image, cur: Image.Image, kind: str, u: float) -> Image.Image:
        u = ease(u)
        if kind == "dissolve":
            return Image.blend(prev, cur, u)
        if kind in ("slide", "whip"):
            out = prev.copy()
            off = int(self.W * u)
            a = prev.crop((off, 0, self.W, self.H)) if off < self.W else None
            out = Image.new("RGB", (self.W, self.H))
            if a:
                out.paste(a, (0, 0))
            out.paste(cur.crop((0, 0, off, self.H)) if off > 0 else cur.crop((0, 0, 1, self.H)),
                      (self.W - off if off > 0 else self.W - 1, 0))
            if 0.15 < u < 0.85:  # motion blur in the middle of the whip
                out = out.filter(ImageFilter.BoxBlur(int(6 * math.sin(math.pi * u)) + 1))
            return out
        if kind == "wipe":  # soft diagonal page-turn style wipe
            mask = _wipe_mask(self.W, self.H, round(u, 3))
            return Image.composite(cur, prev, mask)
        return cur

    # ------------------------------------------------------------ text sprites
    def text_sprite(self, text: str, font_path: str, size: int, fill, stroke, max_w: int | None = None,
                    stroke_w: float = 0.09):
        key = ("t", text, font_path, size, fill, stroke, max_w)
        if key in self._sprites:
            return self._sprites[key]
        f = self.font(font_path, size)
        lines = wrap(text, f, max_w) if max_w else [text]
        sw = max(2, int(size * stroke_w)) if stroke else 0
        lh = int(size * 1.12)
        w = int(max(f.getlength(l) for l in lines)) + sw * 2 + 4
        h = lh * len(lines) + sw * 2 + int(size * 0.25)
        im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        for i, l in enumerate(lines):
            d.text((w / 2, sw + i * lh), l, font=f, fill=fill, anchor="ma",
                   stroke_width=sw, stroke_fill=stroke)
        self._sprites[key] = im
        return im

    def caption_sprite(self, chunk: dict, active: int, size: int, max_w: int) -> Image.Image:
        key = ("c", chunk["start"], active, size)
        if key in self._sprites:
            return self._sprites[key]
        f = self.font(self.font_cap, size)
        words = [w["w"] for w in chunk["words"]]
        if self.vertical:
            words = [w.upper() for w in words]
        sw = max(3, int(size * 0.11))
        space = f.getlength(" ")
        lines, cur, cur_w = [], [], 0.0
        for i, w in enumerate(words):
            wl = f.getlength(w)
            if cur and cur_w + space + wl > max_w:
                lines.append(cur)
                cur, cur_w = [], 0.0
            cur.append((i, w, wl))
            cur_w += (space if len(cur) > 1 else 0) + wl
        if cur:
            lines.append(cur)
        lh = int(size * 1.18)
        width = int(max(sum(x[2] for x in l) + space * (len(l) - 1) for l in lines)) + sw * 2 + 8
        height = lh * len(lines) + sw * 2 + 6
        im = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        if not self.vertical:
            d.rounded_rectangle([0, 0, width - 1, height - 1], radius=size // 3, fill=self.c_ink + (170,))
        for li, l in enumerate(lines):
            lw = sum(x[2] for x in l) + space * (len(l) - 1)
            x = (width - lw) / 2
            y = sw + 3 + li * lh
            for i, w, wl in l:
                col = self.c_hi if i == active else (255, 255, 255)
                d.text((x, y), w, font=f, fill=col, stroke_width=sw if self.vertical else 0,
                       stroke_fill=self.c_ink)
                x += wl + space
        self._sprites[key] = im
        if len(self._sprites) > 400:
            for k in list(self._sprites)[:200]:
                self._sprites.pop(k)
        return im

    def label_sprite(self, text: str, kind: str) -> Image.Image:
        key = ("l", text, kind)
        if key in self._sprites:
            return self._sprites[key]
        base = min(self.W, self.H)
        if kind == "hook":
            spr = self.text_sprite(text.upper(), self.font_title, int(base * 0.105), self.c_paper,
                                   self.c_ink, max_w=int(self.W * 0.88), stroke_w=0.12)
        elif kind == "chapter":
            f_small = self.font(self.font_body, int(base * 0.028))
            f_big = self.font(self.font_title, int(base * 0.05))
            top, name = text.split("|", 1) if "|" in text else ("", text)
            w = int(max(f_small.getlength(top), f_big.getlength(name)) + base * 0.08)
            h = int(base * 0.14)
            spr = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(spr)
            d.rounded_rectangle([0, 0, w - 1, h - 1], radius=int(base * 0.02), fill=self.c_paper + (245,))
            d.rectangle([0, 0, int(base * 0.012), h], fill=self.c_accent)
            d.text((base * 0.04, h * 0.3), top.upper(), font=f_small, fill=self.c_accent2, anchor="lm")
            d.text((base * 0.04, h * 0.66), name, font=f_big, fill=self.c_ink, anchor="lm")
        else:  # label: paper tag with terracotta text, slightly rotated
            f = self.font(self.font_title, int(base * 0.065))
            tw = f.getlength(text.upper())
            pad = base * 0.035
            spr = Image.new("RGBA", (int(tw + pad * 2), int(base * 0.065 * 1.7)), (0, 0, 0, 0))
            d = ImageDraw.Draw(spr)
            d.rounded_rectangle([0, 0, spr.width - 1, spr.height - 1], radius=int(base * 0.02),
                                fill=self.c_paper + (250,), outline=self.c_ink + (255,), width=max(3, int(base * 0.004)))
            d.text((spr.width / 2, spr.height / 2), text.upper(), font=f, fill=self.c_accent, anchor="mm")
            spr = spr.rotate(2.5, expand=True, resample=Image.BICUBIC)
        self._sprites[key] = spr
        return spr

    # ------------------------------------------------------------ frame
    def frame(self, t: float) -> np.ndarray:
        shots = self.tl["shots"]
        i = self._shot_index(t)
        cur = shots[i]
        im = self.shot_frame(cur, t)
        tr = cur.get("trans")
        if i > 0 and tr and t < cur["start"] + tr["dur"]:
            prev = self.shot_frame(shots[i - 1], t)
            im = self.composite(prev, im, tr["type"], (t - cur["start"]) / tr["dur"])
        # grain/vignette + gentle light breathing
        breath = 1.0 + 0.012 * math.sin(t * 1.7)
        if cv2 is not None:
            arr = cv2.multiply(np.asarray(im), self._fmap, scale=breath, dtype=cv2.CV_8U)
        else:
            arr = np.asarray(im, dtype=np.uint32)
            arr = (arr * self._maps[0]) >> 8
            arr = (arr * int(breath * 256)) >> 8
            arr = np.clip(arr, 0, 255).astype(np.uint8)
        im = Image.fromarray(arr)
        self.overlays(im, t, cur)
        return np.asarray(im)

    def _shot_index(self, t: float) -> int:
        shots = self.tl["shots"]
        lo, hi = 0, len(shots) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if shots[mid]["start"] <= t:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def overlays(self, im: Image.Image, t: float, shot: dict) -> None:
        W, H = self.W, self.H
        base = min(W, H)
        # labels (hook headline, on-screen text, chapter cards)
        for lab in self.tl.get("labels", []):
            if not (lab["start"] <= t < lab["end"]):
                continue
            spr = self.label_sprite(lab["text"], lab["kind"])
            u_in = ease_out((t - lab["start"]) / 0.3)
            u_out = ease((lab["end"] - t) / 0.25)
            alpha = min(u_in, u_out)
            if lab["kind"] == "hook":
                s = 0.7 + 0.3 * u_in
                sp = spr.resize((max(1, int(spr.width * s)), max(1, int(spr.height * s))), Image.BICUBIC)
                x, y = (W - sp.width) // 2, int(H * (0.14 if self.vertical else 0.1))
            elif lab["kind"] == "chapter":
                sp = spr
                x = int(-spr.width + (base * 0.05 + spr.width) * u_in)
                y = int(H * (0.12 if self.vertical else 0.08))
            else:
                sp = spr
                x = (W - spr.width) // 2
                y = int(H * (0.12 if self.vertical else 0.07) - (1 - u_in) * base * 0.08)
            paste_alpha(im, sp, x, y, alpha)
        # captions
        if self.tl.get("captions_on", True):
            ch = self._caption_at(t)
            if ch:
                active = max([k for k, w in enumerate(ch["words"]) if w["s"] <= t] or [0])
                size = int(base * (0.085 if self.vertical else 0.042))
                spr = self.caption_sprite(ch, active, size, int(W * (0.82 if self.vertical else 0.7)))
                pop = ease_out((t - ch["start"]) / 0.1)
                if pop < 1:
                    s = 0.88 + 0.12 * pop
                    spr = spr.resize((max(1, int(spr.width * s)), max(1, int(spr.height * s))), Image.BICUBIC)
                y = int(H * 0.66 - spr.height / 2) if self.vertical else int(H * 0.9 - spr.height)
                paste_alpha(im, spr, (W - spr.width) // 2, y, 1.0)
        # corner bug (not on cards)
        if shot.get("kind", "image") == "image":
            m = int(base * 0.035)
            paste_alpha(im, self.bug, m, int(m * (2.2 if self.vertical else 1)), 0.8)

    def _caption_at(self, t: float):
        caps = self.tl.get("captions", [])
        lo, hi = 0, len(caps) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            c = caps[mid]
            if t < c["start"]:
                hi = mid - 1
            elif t >= c["end"]:
                lo = mid + 1
            else:
                return c
        return None


# ====================================================================== helpers
@lru_cache(maxsize=64)
def _font(path: str, size: int):
    return ImageFont.truetype(path, size)


@lru_cache(maxsize=64)
def _wipe_mask(W: int, H: int, u: float) -> Image.Image:
    x = np.linspace(0, 1, W)[None, :]
    y = np.linspace(0, 1, H)[:, None]
    diag = (x * 0.8 + y * 0.2)
    edge = u * 1.3 - 0.15
    m = np.clip((edge - diag) / 0.12, 0, 1)
    return Image.fromarray((m * 255).astype(np.uint8), "L")


def wrap(text: str, f, max_w: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = (cur + " " + w).strip()
        if cur and f.getlength(trial) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def paste_alpha(im: Image.Image, spr: Image.Image, x: int, y: int, alpha: float) -> None:
    if alpha <= 0.01:
        return
    if alpha < 0.99:
        a = spr.getchannel("A").point(lambda v: int(v * alpha))
        im.paste(spr, (x, y), a)
    else:
        im.paste(spr, (x, y), spr)


def draw_paw(d: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    if r <= 0.5:
        return
    d.ellipse([cx - r * 0.75, cy - r * 0.15, cx + r * 0.75, cy + r * 0.95], fill=fill)
    for ox, oy in ((-0.78, -0.45), (-0.27, -0.85), (0.27, -0.85), (0.78, -0.45)):
        d.ellipse([cx + ox * r - r * 0.27, cy + oy * r - r * 0.33, cx + ox * r + r * 0.27,
                   cy + oy * r + r * 0.33], fill=fill)


# ====================================================================== encoding
def _render_segment(args):
    tl_path, f0, f1, out = args
    tl = json.loads(Path(tl_path).read_text(encoding="utf-8"))
    r = Renderer(tl)
    W, H, fps = r.W, r.H, r.fps
    cmd = [ffmpeg_exe(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(fps), "-i", "pipe:0", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", "-maxrate", "10M", "-bufsize", "20M",
           "-pix_fmt", "yuv420p", "-g", str(fps * 2), out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for fi in range(f0, f1):
            p.stdin.write(r.frame(fi / fps).tobytes())
        p.stdin.close()
        err = p.stderr.read().decode(errors="ignore")
        if p.wait() != 0:
            raise RuntimeError("FFmpeg encode failed: " + err[-500:])
    finally:
        if p.poll() is None:
            p.kill()
    return out


def render_video(tl: dict, work: Path, out: Path, workers: int = 0, progress=None) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    tl_path = work / "timeline.json"
    tl_path.write_text(json.dumps(tl), encoding="utf-8")
    total = int(round(tl["duration"] * tl["fps"]))
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    nseg = max(workers, min(48, total // (tl["fps"] * 6) or 1))
    bounds = [round(total * k / nseg) for k in range(nseg + 1)]
    jobs = [(str(tl_path), bounds[k], bounds[k + 1], str(work / f"seg_{k:03d}.mp4"))
            for k in range(nseg) if bounds[k + 1] > bounds[k]]
    ctx = mp.get_context("spawn")
    done = 0
    with ctx.Pool(workers) as pool:
        for _ in pool.imap_unordered(_render_segment, jobs):
            done += 1
            if progress:
                progress(done / len(jobs))
    lst = work / "segments.txt"
    lst.write_text("".join(f"file '{Path(j[3]).name}'\n" for j in jobs), encoding="utf-8")
    subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(out)], check=True, cwd=str(work))
    return out


def mux(video: Path, audio_path: Path, out: Path) -> Path:
    subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-i", str(video), "-i", str(audio_path),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest", "-movflags", "+faststart", str(out)], check=True)
    return out


def still(tl: dict, t: float, out: Path) -> Path:
    Image.fromarray(Renderer(tl).frame(t)).save(out, quality=92)
    return out
