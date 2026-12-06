"""Official YouTube Data API v3 integration.

Sign-in uses Google's OAuth flow in your browser: the factory never sees your
password. You provide an OAuth "client secret" file from Google Cloud (see
docs/INSTALL.md); the sign-in token is stored in data/youtube_token.json on your
PC only. Nothing is hard-coded.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from . import db
from .config import DATA, load_settings

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.force-ssl"]
CLIENT_SECRET = DATA / "client_secret.json"
TOKEN = DATA / "youtube_token.json"


class YouTubeError(RuntimeError):
    pass


def status() -> dict:
    out = {"client_secret": CLIENT_SECRET.exists(), "connected": False, "channel": None}
    if TOKEN.exists():
        try:
            yt = service()
            r = yt.channels().list(part="snippet", mine=True).execute()
            items = r.get("items", [])
            out["connected"] = True
            out["channel"] = items[0]["snippet"]["title"] if items else "(no channel on this account)"
        except Exception as e:
            out["error"] = str(e)[:300]
    return out


def save_client_secret(raw: bytes) -> None:
    data = json.loads(raw.decode("utf-8"))
    if "installed" not in data and "web" not in data:
        raise YouTubeError("That file isn't an OAuth client secret. Choose the JSON you downloaded "
                           "for a 'Desktop app' OAuth client.")
    CLIENT_SECRET.write_bytes(raw)


def connect() -> dict:
    """Opens the Google sign-in page in your browser and waits for you to approve."""
    if not CLIENT_SECRET.exists():
        raise YouTubeError("Upload your client_secret.json first (see the YouTube page).")
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", open_browser=True,
                                  success_message="Connected! You can close this tab and go back to the Factory.")
    TOKEN.write_text(creds.to_json(), encoding="utf-8")
    return status()


def disconnect() -> None:
    TOKEN.unlink(missing_ok=True)


def service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    if not TOKEN.exists():
        raise YouTubeError("YouTube is not connected. Open the YouTube page and click Connect.")
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            TOKEN.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise YouTubeError("YouTube sign-in expired. Click Connect again on the YouTube page.")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def next_publish_slot(publish_time: str) -> str:
    """Next occurrence of HH:MM local time, as an RFC3339 UTC timestamp."""
    hh, mm = [int(x) for x in publish_time.split(":")]
    now = dt.datetime.now().astimezone()
    t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if t <= now + dt.timedelta(minutes=30):
        t += dt.timedelta(days=1)
    taken = {e["publish_at"] for e in db.q("SELECT publish_at FROM episodes WHERE publish_at IS NOT NULL")}
    while t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") in taken:
        t += dt.timedelta(days=1)
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def upload_episode(eid: int, privacy: str | None = None, publish_at: str | None = None) -> dict:
    """privacy: private | unlisted | public | scheduled"""
    from googleapiclient.http import MediaFileUpload
    ep = db.get_episode(eid)
    if not ep or not ep.get("video_path"):
        raise YouTubeError("Episode has no finished video yet.")
    if ep["status"] not in ("ready", "approved"):
        raise YouTubeError("Only episodes that passed checks (Ready) or that you approved can be uploaded.")
    folder = Path(ep["video_path"]).parent
    meta = json.loads((folder / "seo.json").read_text(encoding="utf-8"))
    settings = load_settings()["youtube"]
    privacy = privacy or settings["default_privacy"]
    body = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": settings.get("category_id", "15"), "defaultLanguage": "en-GB",
                    "defaultAudioLanguage": "en-GB"},
        "status": {"privacyStatus": "private" if privacy == "scheduled" else privacy,
                   "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True,
                   "embeddable": True},
    }
    if privacy == "scheduled":
        publish_at = publish_at or next_publish_slot(settings.get("publish_time", "17:00"))
        body["status"]["publishAt"] = publish_at
    yt = service()
    media = MediaFileUpload(ep["video_path"], mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        st, resp = req.next_chunk(num_retries=5)
        if st:
            db.update_episode(eid, message=f"Uploading {int(st.progress() * 100)}%")
    vid = resp["id"]
    url = f"https://www.youtube.com/{'shorts/' if ep['format'] == 'short' else 'watch?v='}{vid}"
    notes = []
    thumb = folder / "thumbnail.jpg"
    if thumb.exists() and ep["format"] != "short":
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
        except Exception as e:  # needs a verified channel
            notes.append(f"Thumbnail not set ({str(e)[:120]}). Verify your channel at youtube.com/verify.")
    srt = folder / "captions.srt"
    if srt.exists():
        try:
            yt.captions().insert(part="snippet", body={"snippet": {"videoId": vid, "language": "en-GB",
                                                                    "name": "English", "isDraft": False}},
                                 media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
        except Exception as e:
            notes.append(f"Subtitles not uploaded ({str(e)[:120]})")
    db.update_episode(eid, youtube_id=vid, youtube_url=url, status="published",
                      publish_at=publish_at, message=f"Uploaded as {privacy}" + (f" for {publish_at}" if publish_at else ""))
    db.merge_meta(eid, upload_notes=notes, uploaded=dt.datetime.now().isoformat(timespec="seconds"),
                  privacy=privacy)
    db.log("info", f"Uploaded to YouTube: {url} ({privacy})", eid)
    return {"url": url, "notes": notes}
