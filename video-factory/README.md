# AI YouTube Series Factory

A Windows app that researches, writes, illustrates, narrates, edits, checks and
uploads YouTube episodes automatically. It comes with the example series
**Why Dogs Do That**, narrated by a British voice (Charon) with the storybook
mascot **Biscuit**.

**Start:** double-click **`Start Factory.bat`**. Full steps: [docs/INSTALL.md](docs/INSTALL.md).

## What it does

| Step | How |
|---|---|
| 1. Research | Gemini with Google Search finds facts and saves every source; topic ideas never repeat earlier episodes |
| 2. Script | Scene-by-scene script with a hook, mini-stories, a myth-buster, the mascot's tip and a loop ending; length estimated automatically |
| Fact check | Every claim is checked again by an independent search. Unsupported claims are rewritten automatically; anything still unverified goes to the review queue |
| 3. Visuals | Original storybook illustrations (Gemini image model) drawn for the exact format (9:16 or 16:9), with a mascot reference sheet so Biscuit always looks the same |
| Motion | Every shot moves: push-ins, pans, detail punch-ins on the subject's face (found automatically), drifts, whip/page-wipe/dissolve transitions, animated labels, paper-grain texture |
| 4. Voice | British narration (8 voices to choose from), one clip per scene, automatic pace control and pause trimming |
| 5. Music & sound | Series music library generated once (Google Lyria, ~$0.08 a track) or composed locally; sound effects synthesised by the app; music ducks under the voice; loudness set to YouTube's −14 LUFS |
| 6. Editing | Python draws every frame and FFmpeg encodes it: word-by-word highlighted captions, title sting, chapter cards, corner branding, end card, `.srt` subtitles |
| 7. YouTube | Titles, description with chapters and sources, tags, hashtags, thumbnail; Shorts made from long episodes; upload private/unlisted/scheduled/public |
| QC | Resolution, frame rate, complete render, corrupted/black/frozen frames, loudness, narration vs subtitles (transcribed), scenes vs script, missing assets, duplicate scenes, licences, unverified facts — with automatic repair |

## Formats

| Format | Size | Default length |
|---|---|---|
| YouTube Short | 1080×1920 (9:16) | 45–90 s |
| Standard episode | 1920×1080 (16:9) | 5–8 min |
| Extended episode | 1920×1080 (16:9) | 10–15 min |

Change the lengths in **Settings**.

## Modes

* **Manual** — type a topic, press Generate.
* **Semi-automatic** — the AI suggests topics; you approve them; the schedule produces them.
* **Fully automatic** — the AI picks topics, produces, checks and (optionally) uploads.
  Schedules: daily, three times weekly, weekly or custom days.

## Folders

```
Start Factory.bat     one-click start (installs everything the first time)
factory/              the application (Python)
series/               series templates (why-dogs-do-that = the example)
assets/fonts/         Inter font (SIL Open Font Licence)
docs/                 style blueprint, costs, install guide, troubleshooting
data/                 your episodes, database, settings (created on first run, private)
run_episode.py        make one episode from the command line
```

## Docs

* [Style blueprint](docs/STYLE_BLUEPRINT.md)
* [Running costs](docs/COSTS.md) — the **Production Costs** page in the app has a live monthly calculator
* [Installation](docs/INSTALL.md)
* [Troubleshooting](docs/TROUBLESHOOTING.md)

## Security

* API keys are read from environment variables (saved as Windows *user* variables by
  the Settings page). They are never written into the code or the repository.
* YouTube uses Google's official OAuth sign-in. The token stays on your PC in `data/`.
* `data/`, tokens and client secrets are excluded from Git.
