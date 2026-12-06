# Installation Guide (Windows)

You don't need to know any programming. Follow these steps once.

## What you need

* A Windows 10 or 11 PC with at least 8 GB of memory and 10 GB of free disk space.
* An internet connection.
* A Google account (for the Gemini AI key and for YouTube).

## Step 1 — Download the Factory

1. Go to your GitHub repository **kennydog07/apto**.
2. Click the green **Code** button → **Download ZIP**.
3. Open the downloaded ZIP and drag the **video-factory** folder to somewhere easy,
   for example `Documents\video-factory`.
   (Don't run it from inside the ZIP.)

## Step 2 — Start it

1. Open the **video-factory** folder.
2. Double-click **Start Factory.bat**.
   * If Windows shows "Windows protected your PC", click **More info → Run anyway**.
     (This message appears for any downloaded script.)
3. The first start takes 2–5 minutes. It installs Python (if you don't have it) and
   everything else automatically. Later starts take a few seconds.
   * If it says Python was installed and asks you to start again, close the window
     and double-click **Start Factory.bat** again.
4. Your browser opens the dashboard at **http://127.0.0.1:8765**.
   Keep the black window open while the Factory works; closing it stops the Factory.

## Step 3 — Add your Gemini API key

1. Go to **aistudio.google.com** → **Get API key** → copy your key
   (click the copy icon; the key starts with `AIza`).
2. Make sure **billing** is switched on for that key's project (AI Studio shows a
   *Set up billing* button if it isn't). Images can't be generated without it.
   Tip: set a budget alert of about $30 in Google Cloud Billing.
3. In the dashboard open **Settings**, paste the key into the API key box and click
   **Save settings**. It's stored as a private Windows user environment variable.

## Step 4 — Make your first video

1. Click **Generate Episode**.
2. Choose the series **Why Dogs Do That**, type a question (or tick *Let the AI choose*),
   pick **YouTube Short** and click **Generate**.
3. Watch the progress bar. A Short takes about 5–10 minutes.
4. When it says **ready** (or **review**), press play to preview it.

## Step 5 — Connect YouTube (once, about 10 minutes)

YouTube requires every app that uploads to have its own "OAuth client". This is free.

1. Go to **console.cloud.google.com** and sign in with the Google account that owns
   your YouTube channel.
2. Top bar → project picker → **New project** → name it `Series Factory` → **Create**.
3. Search for **YouTube Data API v3** → **Enable**.
4. Menu → **Google Auth Platform** (or *APIs & Services → OAuth consent screen*):
   * App name `Series Factory`, your email as support and developer email.
   * Audience: **External**.
   * Under **Audience → Test users** click **Add users** and add your own Gmail address.
5. **Google Auth Platform → Clients → Create client**:
   * Application type: **Desktop app**, name `Series Factory` → **Create**.
   * Click **Download JSON**.
6. In the dashboard open **YouTube**, choose that JSON file → **Save file**, then click
   **Connect**. A Google page opens: choose your account, click **Continue** past the
   "Google hasn't verified this app" notice (it's your own app), and allow access.
7. Refresh the YouTube page: it shows **Connected** with your channel name.

> While your app is in "Testing" mode Google asks you to sign in again every 7 days.
> To avoid that, on the Google Auth Platform **Audience** page click **Publish app**
> (no review is needed for your own use).

New Google Cloud projects can upload about 6 videos a day with the free quota.
That is enough for the schedules in this app. YouTube may keep uploads from
unverified API projects **private** until the project passes Google's audit; if your
uploads are locked to private, apply at *support.google.com/youtube/contact/yt_api_form*.

## Step 6 — Automate

Open **Publishing Schedule**:

* **Mode**: Manual, Semi-automatic (you approve topic ideas) or Fully automatic.
* **How often**: daily, three times a week, weekly or custom days, and the time.
* **Upload as**: private, unlisted, scheduled public release, or public.
* Tick **upload automatically when every check passes** for hands-off publishing.

Leave the PC on with the Factory window open at the production time.
Tip: to start the Factory automatically when Windows starts, press `Win + R`, type
`shell:startup`, and put a shortcut to **Start Factory.bat** in the folder that opens.

## Where things are stored

| Folder | Contents |
|---|---|
| `data\episodes\00001\` | everything for one episode: `final.mp4`, `thumbnail.jpg`, `captions.srt`, script, sources, fact check, quality report, licences |
| `series\why-dogs-do-that\` | the series template, mascot reference and music library |
| `data\factory.db` | episode tracking database |
| `data\logs` | logs |

Back up the `data` and `series` folders to keep your work.
