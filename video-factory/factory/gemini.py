"""Small, dependency-free client for the Google Gemini REST API.

Covers: text (optionally JSON-structured), Google-Search-grounded research,
image generation (with reference images for consistent characters) and
text-to-speech. Every call is retried on temporary errors and its cost is
recorded against the episode.
"""
from __future__ import annotations

import base64
import io
import json
import random
import re
import time
import wave
from pathlib import Path

import requests

from . import db
from .config import get_secret, load_settings

BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiError(RuntimeError):
    pass


class BudgetExceeded(GeminiError):
    pass


class Gemini:
    def __init__(self, episode_id: int | None = None):
        self.episode_id = episode_id
        self.settings = load_settings()
        self.models = self.settings["models"]
        self.prices = self.settings["prices"]
        key = get_secret("GEMINI_API_KEY")
        if not key:
            raise GeminiError("No Gemini API key. Add it on the Settings page.")
        self.session = requests.Session()
        self.session.headers.update({"x-goog-api-key": key, "Content-Type": "application/json"})

    # ------------------------------------------------------------ core
    def _check_budget(self, upcoming: float = 0.0) -> None:
        cap = float(self.settings.get("monthly_budget_usd") or 0)
        if cap and db.month_spend() + upcoming > cap:
            raise BudgetExceeded(
                f"Monthly budget of ${cap:.2f} reached. Raise it in Settings to continue.")

    def _post(self, model: str, body: dict, timeout: int = 180) -> dict:
        url = f"{BASE}/models/{model}:generateContent"
        last = None
        for attempt in range(6):
            try:
                r = self.session.post(url, data=json.dumps(body), timeout=timeout)
            except requests.RequestException as e:
                last = f"network error: {e}"
            else:
                if r.status_code == 200:
                    data = r.json()
                    if not data.get("candidates"):
                        fb = data.get("promptFeedback", {})
                        last = f"no output (blocked: {fb.get('blockReason', 'unknown')})"
                    else:
                        return data
                elif r.status_code in (429, 500, 502, 503, 504):
                    last = f"HTTP {r.status_code}: {r.text[:300]}"
                    if r.status_code == 429 and "limit: 0" in r.text:
                        raise GeminiError(
                            "Google says this key's plan doesn't include this model "
                            "(free tier). Switch on billing in Google AI Studio.")
                else:
                    raise GeminiError(f"HTTP {r.status_code}: {r.text[:500]}")
            time.sleep(min(60, (2 ** attempt) * 2 + random.random()))
        raise GeminiError(f"Gemini request failed after retries ({last})")

    def _record_text_cost(self, data: dict, label: str) -> None:
        u = data.get("usageMetadata", {})
        inp = u.get("promptTokenCount", 0)
        out = u.get("candidatesTokenCount", 0) + u.get("thoughtsTokenCount", 0)
        usd = inp / 1e6 * self.prices["text_input_per_m"] + out / 1e6 * self.prices["text_output_per_m"]
        db.add_cost(self.episode_id, "text", f"{label} ({inp}+{out} tokens)", usd)

    @staticmethod
    def _text_of(data: dict) -> str:
        parts = data["candidates"][0].get("content", {}).get("parts", [])
        return "".join(p.get("text", "") for p in parts if not p.get("thought"))

    # ------------------------------------------------------------ text
    def text(self, prompt: str, system: str | None = None, schema: dict | None = None,
             temperature: float = 0.8, label: str = "text", model: str | None = None):
        self._check_budget()
        body: dict = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                      "generationConfig": {"temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if schema:
            body["generationConfig"]["responseMimeType"] = "application/json"
            body["generationConfig"]["responseSchema"] = schema
        data = self._post(model or self.models["text"], body)
        self._record_text_cost(data, label)
        txt = self._text_of(data)
        if schema:
            return parse_json(txt)
        return txt

    def research(self, prompt: str, system: str | None = None, label: str = "research"):
        """Grounded with Google Search. Returns (text, [ {title, url} ])."""
        self._check_budget()
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "tools": [{"google_search": {}}],
                "generationConfig": {"temperature": 0.4}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        data = self._post(self.models["text"], body)
        self._record_text_cost(data, label)
        gm = data["candidates"][0].get("groundingMetadata", {}) or {}
        sources, seen = [], set()
        for ch in gm.get("groundingChunks", []) or []:
            w = ch.get("web") or {}
            url = w.get("uri")
            if url and url not in seen:
                seen.add(url)
                sources.append({"title": w.get("title") or w.get("domain") or url, "url": url})
        return self._text_of(data), sources

    # ------------------------------------------------------------ images
    def image(self, prompt: str, aspect: str = "16:9", refs: list[Path] | None = None,
              size: str = "1K", label: str = "image") -> bytes:
        price = self.prices["image_2k"] if size == "2K" else self.prices["image_1k"]
        self._check_budget(price)
        parts = []
        for ref in refs or []:
            mime = "image/png" if str(ref).lower().endswith(".png") else "image/jpeg"
            parts.append({"inlineData": {"mimeType": mime,
                                         "data": base64.b64encode(Path(ref).read_bytes()).decode()}})
        parts.append({"text": prompt})
        body = {"contents": [{"role": "user", "parts": parts}],
                "generationConfig": {"responseModalities": ["IMAGE"],
                                     "imageConfig": {"aspectRatio": aspect, "imageSize": size}}}
        for attempt in range(3):
            data = self._post(self.models["image"], body, timeout=240)
            for p in data["candidates"][0].get("content", {}).get("parts", []):
                inline = p.get("inlineData") or p.get("inline_data")
                if inline and inline.get("data"):
                    db.add_cost(self.episode_id, "image", f"{label} {size} {aspect}", price)
                    return base64.b64decode(inline["data"])
            time.sleep(3)
        raise GeminiError("Image model returned no image (possibly filtered). Prompt: " + prompt[:200])

    # ------------------------------------------------------------ speech
    def tts(self, text: str, voice: str, style: str, label: str = "voice") -> bytes:
        """Returns WAV bytes (mono, 24 kHz, 16-bit)."""
        self._check_budget(0.05)
        prompt = f"{style}\n\n{text}"
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["AUDIO"],
                                     "speechConfig": {"voiceConfig": {
                                         "prebuiltVoiceConfig": {"voiceName": voice}}}}}
        data = self._post(self.models["tts"], body, timeout=300)
        part = data["candidates"][0]["content"]["parts"][0]
        inline = part.get("inlineData") or part.get("inline_data")
        raw = base64.b64decode(inline["data"])
        mime = inline.get("mimeType", "")
        if not raw.startswith(b"RIFF"):
            rate = 24000
            m = re.search(r"rate=(\d+)", mime)
            if m:
                rate = int(m.group(1))
            buf = io.BytesIO()
            with wave.open(buf, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(raw)
            raw = buf.getvalue()
        seconds = wav_seconds(raw)
        db.add_cost(self.episode_id, "voice", f"{label} {seconds:.1f}s",
                    seconds / 10 * self.prices["tts_per_10s"])
        return raw

    # ------------------------------------------------------------ audio understanding
    def transcribe(self, wav_bytes: bytes, label: str = "transcribe") -> str:
        body = {"contents": [{"role": "user", "parts": [
            {"inlineData": {"mimeType": "audio/wav", "data": base64.b64encode(wav_bytes).decode()}},
            {"text": "Transcribe this narration exactly, as plain text, with no commentary."}]}],
            "generationConfig": {"temperature": 0}}
        data = self._post(self.models["text"], body)
        self._record_text_cost(data, label)
        return self._text_of(data).strip()


def wav_seconds(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.getnframes() / float(w.getframerate())


def parse_json(txt: str):
    txt = txt.strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\n?", "", txt)
        txt = re.sub(r"\n?```$", "", txt)
    try:
        return json.loads(txt)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", txt, re.S)
        if m:
            return json.loads(m.group(1))
        raise GeminiError("Could not read structured answer from Gemini: " + txt[:300])
