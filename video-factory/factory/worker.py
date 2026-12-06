"""Background production worker and the automatic scheduler."""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
import traceback

from . import db
from .config import DATA, load_settings
from .pipeline import create_episode, run_episode

STATE = DATA / "automation_state.json"
_wake = threading.Event()
_started = False


def wake():
    _wake.set()


def recover():
    """Episodes left 'running' by a crash or PC restart go back to the queue."""
    for e in db.q("SELECT id FROM episodes WHERE status='running'"):
        db.update_episode(e["id"], status="queued", message="Resumed after restart")
        db.log("info", "Resuming after the app was closed mid-production", e["id"])


def after_finish(eid: int, status: str):
    s = load_settings()
    ep = db.get_episode(eid)
    auto = s["automation"]
    if status == "ready" and ep["format"] != "short" and auto.get("make_short_from_long") and not ep["parent_id"]:
        if not db.one("SELECT id FROM episodes WHERE parent_id=?", eid):
            create_episode(ep["series_id"], ep["topic"], "short", parent_id=eid)
    if status == "ready" and auto["mode"] == "full" and s["youtube"].get("auto_publish_after_qc"):
        try:
            from .youtube import upload_episode
            upload_episode(eid)
        except Exception as e:
            db.log("error", f"Automatic upload failed: {e}", eid)


def worker_loop():
    recover()
    while True:
        try:
            e = db.one("SELECT id FROM episodes WHERE status='queued' ORDER BY id LIMIT 1")
            if e:
                st = run_episode(e["id"])
                after_finish(e["id"], st)
                ep = db.get_episode(e["id"])
                # automatic retry of failed episodes (max 3 runs) after a pause
                if st == "failed" and ep["attempts"] < 3 and "budget" not in (ep["message"] or "").lower():
                    db.log("info", "Will retry automatically in 10 minutes", e["id"])
                    threading.Timer(600, lambda i=e["id"]: (db.update_episode(i, status="queued"), wake())).start()
                continue
        except Exception:
            db.log("error", "Worker error: " + traceback.format_exc())
        _wake.wait(15)
        _wake.clear()


# ----------------------------------------------------------------- scheduler
def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def due_today(auto: dict, now: dt.datetime) -> bool:
    sched = auto.get("schedule", "off")
    if sched == "off":
        return False
    days = {"daily": list(range(7)), "three_weekly": [0, 2, 4], "weekly": [0],
            "custom": auto.get("custom_days", [])}.get(sched, [])
    if now.weekday() not in days:
        return False
    hh, mm = [int(x) for x in auto.get("time", "09:00").split(":")]
    return (now.hour, now.minute) >= (hh, mm) and _state().get("last") != now.date().isoformat()


def scheduled_run(force: bool = False) -> str:
    s = load_settings()
    auto = s["automation"]
    now = dt.datetime.now()
    if not force and not due_today(auto, now):
        return "not due"
    if auto["mode"] == "manual" and not force:
        return "manual mode"
    from .research import suggest_topics
    from .series import get_series, list_series
    series = get_series(auto["series_id"]) if auto.get("series_id") else list_series()[0]
    STATE.write_text(json.dumps({"last": now.date().isoformat()}))
    approved = db.one("SELECT * FROM topics WHERE series_id=? AND status='approved' ORDER BY id LIMIT 1",
                      series["id"])
    if approved:
        db.run("UPDATE topics SET status='used' WHERE id=?", approved["id"])
        eid = create_episode(series["id"], approved["title"], auto["format"], angle=approved["angle"] or "")
        wake()
        return f"queued approved topic as episode {eid}"
    if auto["mode"] == "semi":
        suggest_topics(series, n=5)
        db.log("info", "Scheduled slot: new topic ideas are waiting for your approval (Topic Generator).")
        return "suggested topics, waiting for approval"
    ideas = suggest_topics(series, n=3)
    if not ideas:
        return "no new topics found"
    pick = ideas[0]
    db.run("UPDATE topics SET status='used' WHERE id=?", pick["id"])
    eid = create_episode(series["id"], pick["title"], auto["format"], angle=pick["angle"])
    wake()
    return f"queued automatic episode {eid}"


def scheduler_loop():
    while True:
        try:
            r = scheduled_run()
            if r not in ("not due", "manual mode"):
                db.log("info", f"Scheduler: {r}")
        except Exception as e:
            db.log("error", f"Scheduler error: {e}")
        time.sleep(60)


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=worker_loop, daemon=True, name="worker").start()
    threading.Thread(target=scheduler_loop, daemon=True, name="scheduler").start()
