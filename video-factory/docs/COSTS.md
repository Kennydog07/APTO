# Running Costs — "Why Dogs Do That" (Balanced production)

Prices are Google Gemini API list prices checked in December 2026. They change; the
dashboard's **Production Costs** page lets you edit every price, and it records the
real cost of each episode as it is made.

## What each episode uses

| Item | Tool | Price used |
|---|---|---|
| Research + script + titles/description/tags | Gemini Flash (text, with Google Search for sources) | Free tier usually covers it; paid ≈ $0.01–0.10 per episode |
| Illustrations (1K, upscaled for video) | Gemini image model ("Nano Banana") | ≈ $0.034–0.067 per image |
| Thumbnail (2K) | Gemini image model | ≈ $0.10 |
| British narration | Gemini Flash TTS | ≈ $0.0045 per 10 seconds of speech (from Jan 2027) |
| Music + sound effects | Generated locally by the factory | Free |
| Captions, editing, rendering, quality checks | FFmpeg + Python on your PC | Free |
| Uploading | YouTube Data API | Free |

Each illustration is used for **two different camera shots** (wide move + detail
punch-in), which halves image costs without looking repetitive.

## Estimates

| | Balanced (your choice) | Budget | Premium |
|---|---|---|---|
| 1 × 60-second Short (≈10 images) | **$0.40 – 0.80** | $0.10 – 0.25 | $2 – 6 (adds AI video clips) |
| 1 × 8-minute episode (≈45 images) | **$1.80 – 3.50** | $0.50 – 1.00 | $10 – 30 |
| 30 Shorts / month | **$12 – 24** | $3 – 8 | $60 – 180 |
| 12 full episodes / month | **$22 – 42** | $6 – 12 | $120 – 360 |

Shorts cut down from a full episode re-use its images and voice, so they cost almost
nothing extra.

## Unavoidable costs

* **Image generation** — the illustrations are the look of the channel. Google's free
  tier does **not** include image generation, so billing must be switched on for your
  Gemini API key (pay-as-you-go; no subscription).
* Your PC's electricity and disk space (about 0.5–1 GB per long episode while
  rendering; finished videos are much smaller).

## Safety limits

* A **monthly spending cap** in Settings (default $30). When the cap would be
  exceeded, automatic production pauses and you are told why.
* In Google AI Studio you can also set a budget alert on your Google Cloud billing account.
* The factory never signs up for, buys or upgrades anything on its own.
