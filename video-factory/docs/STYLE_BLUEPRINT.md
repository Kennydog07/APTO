# Style Blueprint — "Why Dogs Do That"

This is the house style every episode of the series follows. The factory reads the
machine version of these rules from `series/why-dogs-do-that/series.json`; this
document explains them in plain English.

> Note: the original Facebook reference reel could not be accessed, so this style
> was designed from scratch for the dog-behaviour niche. Nothing here is copied
> from another channel.

---

## 1. The idea in one sentence

Each episode answers **one real question dog owners search for** ("Why does my dog
spin before lying down?") with a surprising, science-backed explanation, told by a
friendly British narrator over warm, hand-drawn-looking storybook illustrations that
never stop moving.

## 2. Visual style

| Element | Rule |
|---|---|
| Look | 2D storybook illustration: soft gouache/watercolour texture, clean dark-brown ink outlines, gentle shading. Not photographic, not 3D. |
| Palette | Cream paper `#FFF4E0`, terracotta `#E07A5F`, sage/teal `#3D9A8B`, honey `#F2CC8F`, ink `#2B2D42`. Every image prompt includes the palette. |
| Mascot | **Biscuit** — a scruffy, wheaten-coloured terrier-mix with one floppy ear and a teal neckerchief. Appears in the opening, the "here's the tip" scene and the end card. A reference sheet image is passed to every image generation call so Biscuit looks the same in every episode. |
| Other dogs | Breed-accurate dogs drawn in the same style. Wolves for "ancestor" scenes. |
| Composition | Generated separately for each format: vertical images (9:16) for Shorts with the subject in the middle third (captions live in the lower third); wide images (16:9) for long episodes with the subject on a rule-of-thirds line. Nothing is stretched or crudely cropped. |
| Banned | Real photos, logos, celebrities, text inside images (the AI garbles it), anything gory or distressing. |

## 3. Motion — "never a static slideshow"

Every shot has at least one of these moves, chosen so two neighbouring shots never use
the same one:

* **Push-in** (slow zoom towards the subject — used for emotional beats)
* **Pull-out** (reveal — used after a question)
* **Pan left/right or up/down** across a wide image (used for "journeys" and "over time")
* **Detail punch-in**: the same illustration re-used as a tight close-up on a detail
  (eyes, nose, paws), so one generated image yields two different shots
* **Drift + gentle sway** for calm explainer moments

On top of the camera move:

* a subtle animated **paper-grain and light-flicker overlay** so even still moments feel alive;
* **floating dust/particle layer** in warm scenes;
* **transitions**: quick whip-slide (default), soft cross-dissolve (calm moments),
  "page-turn" style wipe between chapters. Hard cuts on punchlines.

Optional **AI video clips** (Balanced tier: off by default; Premium: up to 3 per
episode) can replace the most important shots, e.g. the hook.

## 4. Pacing

| | Shorts (9:16) | Standard (16:9) | Extended (16:9) |
|---|---|---|---|
| Length | 45–90 s (default 60) | 5–8 min | 10–15 min |
| New shot every | 2–3.5 s | 4–6 s | 5–7 s |
| Hook | first 1.5 s, no logo before it | first 10 s, logo sting *after* the hook | same as standard |
| Chapters | none | 4–6, with on-screen chapter cards | 6–10 |

## 5. Script structure (storytelling formula)

1. **Hook (question + surprise)** — "Your dog isn't being weird. That little spin
   is a 15,000-year-old survival trick."
2. **Relatable picture** — what the owner sees at home.
3. **The real reason(s)** — 1 reason for Shorts, 3–5 for long episodes, each with a
   mini-story (wolves, history, a study) and a cited source.
4. **Myth-buster** — one common belief that is wrong.
5. **Biscuit's tip** — a practical, safe thing the owner can do. Health-related topics
   always end with "if it's sudden or constant, ask your vet". The channel never
   diagnoses illness.
6. **Payoff / loop** — the final line connects back to the opening so Shorts loop smoothly.
7. **Call to action** — "Follow for more *Why Dogs Do That*."

Narration rules: second person ("your dog"), short sentences, one idea per sentence,
no lists read aloud, numbers spoken naturally, pauses written as `…` and emphasis
marked with `*word*` (the voice engine is told to stress these).

## 6. Narration

* One permanent British narrator per series (chosen from voice samples in the
  dashboard; stored in the series template).
* Delivery: warm, curious, gently amused — "nature-documentary presenter talking to a
  friend". Speed about 160 words per minute (Shorts) / 150 (long episodes).
* Each scene is voiced separately, so pictures change exactly when the sentence changes.

## 7. Captions and typography

* Font: **Inter** (bundled, open licence) — Black weight for captions, Bold for titles.
* Shorts: big centred captions, 2–4 words at a time, lower-middle third, white with
  a thick ink outline; the word being spoken is highlighted in honey `#F2CC8F`.
* Long episodes: smaller two-line captions at the bottom (can be switched off,
  since YouTube also gets a separate `.srt` subtitle file).
* Title cards: cream panel, terracotta headline, small "WHY DOGS DO THAT · #012" label.

## 8. Music and sound

* Original background music only (generated by the factory's built-in music
  generator or from tracks you add to the `music/` folder with their licence file).
  No unlicensed music, ever.
* Music sits well under the voice and is automatically "ducked" (lowered) while
  the narrator talks; final loudness normalised to YouTube's target (-14 LUFS).
* Sound effects (generated locally, so they are original): soft whoosh on
  transitions, light "pop" when a title card appears, a gentle chime on Biscuit's tip.

## 9. Branding

* **Opening (long episodes only):** 2-second animated title sting after the hook.
* **Corner bug:** small paw-print + "Why Dogs Do That" in the top corner at 70% opacity.
* **End card:** Biscuit waving, "Follow for more", 5 s on long episodes (room for
  YouTube's end-screen elements), 1.5 s on Shorts.
* **Episode numbering:** automatic, per series (`#001`, `#002` …).
* **Thumbnail template:** big expressive dog on the right, 3–5 word headline on the
  left in terracotta/cream with an ink outline, one honey highlight word, small
  episode number.

## 10. How the video keeps attention

* Question in the very first sentence; the answer is withheld until mid-video ("but
  the real reason is stranger…").
* A visual change every few seconds; camera always moving.
* Captions that are read at the same time as they're heard.
* Open loops between chapters in long episodes ("and the third reason explains why
  your dog steals your socks…").
* The ending connects back to the start (Shorts loop).
