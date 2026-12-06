"""Local web dashboard. Start with `python -m factory.app` (Start Factory.bat does this)."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import threading
import time
import webbrowser
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request, send_from_directory,
                   url_for)

from . import db, youtube
from .config import (DATA, EPISODES_DIR, load_settings, save_settings, secret_status, set_secret,
                     update_settings)
from .pipeline import create_episode, ep_dir
from .series import create_series_from_template, get_series, list_series, mascot_sheet_path, save_series
from .voice import VOICES

app = Flask(__name__, template_folder="templates", static_folder="static")
app.secret_key = os.urandom(24)
PORT = int(os.environ.get("FACTORY_PORT", "8765"))


@app.context_processor
def inject():
    return {"nav": NAV, "now": dt.datetime.now(), "spend": db.month_spend(),
            "budget": load_settings()["monthly_budget_usd"], "has_key": bool(secret_status()["GEMINI_API_KEY"])}


NAV = [("dashboard", "Dashboard"), ("generate", "Generate Episode"), ("topics", "Topic Generator"),
       ("queue", "Episode Queue"), ("series_page", "Series"), ("schedule", "Publishing Schedule"),
       ("youtube_page", "YouTube"), ("costs", "Production Costs"), ("settings", "Settings"), ("logs", "Error Log")]


def episodes(where: str = "1=1", *args):
    rows = db.q(f"SELECT * FROM episodes WHERE {where} ORDER BY id DESC", *args)
    names = {s["id"]: s["name"] for s in list_series()}
    for r in rows:
        r["meta"] = json.loads(r.get("meta") or "{}")
        r["series_name"] = names.get(r["series_id"], "?")
    return rows


# ------------------------------------------------------------------ pages
@app.route("/")
def dashboard():
    eps = episodes()
    counts = {k: sum(1 for e in eps if e["status"] == k) for k in
              ("queued", "running", "review", "ready", "approved", "published", "failed")}
    return render_template("dashboard.html", eps=eps[:8], counts=counts, series=list_series())


@app.route("/generate", methods=["GET", "POST"])
def generate():
    if request.method == "POST":
        sid = int(request.form["series_id"])
        topic = request.form.get("topic", "").strip()
        fmt = request.form.get("format", "short")
        if request.form.get("auto_topic") or not topic:
            from .research import suggest_topics
            ideas = suggest_topics(get_series(sid), n=3)
            if not ideas:
                flash("Couldn't find a new topic. Try again or type one in.", "error")
                return redirect(url_for("generate"))
            topic = ideas[0]["title"]
            db.run("UPDATE topics SET status='used' WHERE id=?", ideas[0]["id"])
        eid = create_episode(sid, topic, fmt, angle=request.form.get("angle", ""))
        from .worker import wake
        wake()
        flash(f"Episode queued: {topic}", "ok")
        return redirect(url_for("episode_page", eid=eid))
    return render_template("generate.html", series=list_series(), formats=load_settings()["formats"],
                           topic=request.args.get("topic", ""), angle=request.args.get("angle", ""))


@app.route("/topics", methods=["GET", "POST"])
def topics():
    if request.method == "POST":
        from .research import suggest_topics
        try:
            n = len(suggest_topics(get_series(int(request.form["series_id"])), n=8))
            flash(f"{n} new topic ideas added.", "ok")
        except Exception as e:
            flash(f"Topic generation failed: {e}", "error")
        return redirect(url_for("topics"))
    rows = db.q("SELECT * FROM topics ORDER BY CASE status WHEN 'suggested' THEN 0 WHEN 'approved' THEN 1 "
                "ELSE 2 END, id DESC LIMIT 200")
    return render_template("topics.html", topics=rows, series=list_series())


@app.post("/topics/<int:tid>/<action>")
def topic_action(tid, action):
    t = db.one("SELECT * FROM topics WHERE id=?", tid) or abort(404)
    if action == "approve":
        db.run("UPDATE topics SET status='approved' WHERE id=?", tid)
    elif action == "reject":
        db.run("UPDATE topics SET status='rejected' WHERE id=?", tid)
    elif action == "make":
        db.run("UPDATE topics SET status='used' WHERE id=?", tid)
        eid = create_episode(t["series_id"], t["title"], request.form.get("format", "short"), angle=t["angle"] or "")
        from .worker import wake
        wake()
        return redirect(url_for("episode_page", eid=eid))
    return redirect(url_for("topics"))


@app.route("/queue")
def queue():
    return render_template("queue.html", eps=episodes())


@app.route("/episode/<int:eid>")
def episode_page(eid):
    e = db.get_episode(eid) or abort(404)
    d = ep_dir(eid)
    load = lambda n: json.loads((d / n).read_text(encoding="utf-8")) if (d / n).exists() else None
    children = db.q("SELECT id, format, status FROM episodes WHERE parent_id=?", eid)
    costs = db.q("SELECT kind, SUM(usd) AS usd, COUNT(*) AS n FROM costs WHERE episode_id=? GROUP BY kind", eid)
    return render_template("episode.html", e=e, script=load("script.json"), seo=load("seo.json"),
                           fc=load("factcheck.json"), qc=load("qc.json"), research=load("research.json"),
                           children=children, costs=costs, series=get_series(e["series_id"]),
                           has_video=(d / "final.mp4").exists(), has_thumb=(d / "thumbnail.jpg").exists(),
                           yt=youtube.TOKEN.exists(), settings=load_settings())


@app.post("/episode/<int:eid>/<action>")
def episode_action(eid, action):
    e = db.get_episode(eid) or abort(404)
    from .worker import wake
    if action == "approve":
        db.update_episode(eid, status="approved", message="Approved by you")
        db.log("info", "Approved", eid)
    elif action == "reject":
        db.update_episode(eid, status="rejected", message=request.form.get("reason", "Rejected"))
    elif action == "retry":
        db.update_episode(eid, status="queued", message="Retrying")
        wake()
    elif action == "remake":
        # throw away the chosen stage outputs and rebuild from there
        stage = request.form.get("stage", "script")
        d = ep_dir(eid)
        order = ["research", "script", "visuals", "voice", "render"]
        files = {"research": ["research.json"], "script": ["script.json", "factcheck.json"],
                 "visuals": ["images", "focus.json"], "voice": ["audio"], "render": []}
        for st in order[order.index(stage):]:
            for f in files[st]:
                p = d / f
                shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
        redo = ["timeline.json", "final.mp4", "qc.json", "captions.srt"]
        if stage in ("research", "script"):  # new words → new title, description and thumbnail
            redo += ["seo.json", "thumbnail.jpg"]
        for f in redo:
            (d / f).unlink(missing_ok=True)
        db.update_episode(eid, status="queued", progress=0, message=f"Remaking from {stage}")
        wake()
    elif action == "save_meta":
        p = ep_dir(eid) / "seo.json"
        m = json.loads(p.read_text(encoding="utf-8"))
        m["title"] = request.form["title"][:100]
        m["description"] = request.form["description"][:4900]
        m["tags"] = [t.strip() for t in request.form["tags"].split(",") if t.strip()]
        p.write_text(json.dumps(m, indent=2, ensure_ascii=False), encoding="utf-8")
        flash("Saved.", "ok")
    elif action == "upload":
        if e["status"] == "review":
            flash("This episode needs review: approve it first.", "error")
        else:
            privacy = request.form.get("privacy", "private")
            def go():
                try:
                    youtube.upload_episode(eid, privacy)
                except Exception as ex:
                    db.update_episode(eid, message=f"Upload failed: {ex}"[:400])
                    db.log("error", f"Upload failed: {ex}", eid)
            threading.Thread(target=go, daemon=True).start()
            flash("Upload started. Progress shows on this page.", "ok")
    elif action == "delete":
        shutil.rmtree(ep_dir(eid), ignore_errors=True)
        db.run("DELETE FROM episodes WHERE id=?", eid)
        return redirect(url_for("queue"))
    return redirect(url_for("episode_page", eid=eid))


@app.route("/media/<int:eid>/<path:name>")
def media(eid, name):
    return send_from_directory(ep_dir(eid), name)


@app.route("/series-files/<slug>/<path:name>")
def series_file(slug, name):
    from .config import SERIES_DIR
    return send_from_directory(SERIES_DIR / slug, name)


@app.route("/voice-sample/<name>")
def voice_sample(name):
    d = DATA / "voice_samples"
    if not (d / f"{name}.wav").exists():
        from .voice import make_samples
        make_samples(d)
    return send_from_directory(d, f"{name}.wav")


@app.route("/series", methods=["GET", "POST"])
def series_page():
    if request.method == "POST":
        try:
            s = create_series_from_template(request.form["name"].strip(), request.form["subject"].strip(),
                                            request.form["audience"].strip(), request.form["mascot"].strip(),
                                            request.form["voice"], request.form.get("image_style") or None)
            flash(f"Series '{s['name']}' created.", "ok")
            return redirect(url_for("series_edit", slug=s["slug"]))
        except Exception as e:
            flash(f"Could not create series: {e}", "error")
    return render_template("series.html", series=list_series(), voices=VOICES)


@app.route("/series/<slug>", methods=["GET", "POST"])
def series_edit(slug):
    s = get_series(slug)
    if request.method == "POST":
        if request.form.get("action") == "mascot":
            from .visuals import ensure_mascot
            try:
                ensure_mascot(s, force=True)
                flash("New mascot reference sheet created.", "ok")
            except Exception as e:
                flash(str(e), "error")
            return redirect(url_for("series_edit", slug=slug))
        for k in ("name", "tagline", "subject", "audience"):
            s[k] = request.form[k]
        s["narrator"]["voice"] = request.form["voice"]
        s["mascot"]["description"] = request.form["mascot"]
        s["style"]["image_style"] = request.form["image_style"]
        for c in s["style"]["colors"]:
            s["style"]["colors"][c] = request.form.get("color_" + c, s["style"]["colors"][c])
        s["branding"]["outro_line"] = request.form["outro_line"]
        s["branding"]["end_card_text"] = request.form["end_card_text"]
        s["music"]["volume_db"] = float(request.form.get("music_db", -21))
        save_series(s)
        flash("Series saved.", "ok")
        return redirect(url_for("series_edit", slug=slug))
    return render_template("series_edit.html", s=s, voices=VOICES,
                           mascot=mascot_sheet_path(slug).exists())


@app.route("/schedule", methods=["GET", "POST"])
def schedule():
    s = load_settings()
    if request.method == "POST":
        if request.form.get("action") == "run_now":
            from .worker import scheduled_run
            try:
                flash("Run now: " + scheduled_run(force=True), "ok")
            except Exception as e:
                flash(f"Run failed: {e}", "error")
            return redirect(url_for("schedule"))
        a = s["automation"]
        a["mode"] = request.form["mode"]
        a["schedule"] = request.form["schedule"]
        a["custom_days"] = [int(x) for x in request.form.getlist("custom_days")]
        a["time"] = request.form["time"]
        a["format"] = request.form["format"]
        a["series_id"] = int(request.form["series_id"])
        a["make_short_from_long"] = bool(request.form.get("make_short_from_long"))
        y = s["youtube"]
        y["default_privacy"] = request.form["privacy"]
        y["auto_publish_after_qc"] = bool(request.form.get("auto_publish"))
        y["publish_time"] = request.form["publish_time"]
        save_settings(s)
        flash("Schedule saved.", "ok")
        return redirect(url_for("schedule"))
    upcoming = episodes("publish_at IS NOT NULL")
    return render_template("schedule.html", s=s, series=list_series(), upcoming=upcoming)


@app.route("/youtube", methods=["GET", "POST"])
def youtube_page():
    if request.method == "POST":
        act = request.form.get("action")
        try:
            if act == "secret":
                youtube.save_client_secret(request.files["file"].read())
                flash("Client secret saved. Now click Connect.", "ok")
            elif act == "connect":
                threading.Thread(target=youtube.connect, daemon=True).start()
                flash("A Google sign-in page is opening in your browser. Approve it, then refresh this page.", "ok")
            elif act == "disconnect":
                youtube.disconnect()
                flash("Disconnected.", "ok")
        except Exception as e:
            flash(str(e), "error")
        return redirect(url_for("youtube_page"))
    return render_template("youtube.html", st=youtube.status(),
                           published=episodes("youtube_url IS NOT NULL"))


@app.route("/settings", methods=["GET", "POST"])
def settings():
    s = load_settings()
    if request.method == "POST":
        key = request.form.get("gemini_key", "").strip()
        if key:
            set_secret("GEMINI_API_KEY", key)
            flash("API key saved securely as a Windows user environment variable.", "ok")
        s["monthly_budget_usd"] = float(request.form["budget"])
        for k, f in s["formats"].items():
            f["min_s"] = int(request.form[f"{k}_min"])
            f["max_s"] = int(request.form[f"{k}_max"])
            f["target_s"] = int((f["min_s"] + f["max_s"]) / 2)
        for m in ("text", "image", "tts"):
            s["models"][m] = request.form[f"model_{m}"].strip() or s["models"][m]
        s["render_workers"] = int(request.form.get("render_workers", 0))
        save_settings(s)
        flash("Settings saved.", "ok")
        return redirect(url_for("settings"))
    return render_template("settings.html", s=s, secrets=secret_status())


@app.route("/costs", methods=["GET", "POST"])
def costs():
    s = load_settings()
    if request.method == "POST":
        for k in s["prices"]:
            if k in request.form:
                s["prices"][k] = float(request.form[k])
        save_settings(s)
        flash("Prices saved.", "ok")
        return redirect(url_for("costs"))
    months = db.q("SELECT strftime('%Y-%m', ts, 'unixepoch', 'localtime') AS m, kind, SUM(usd) AS usd "
                  "FROM costs GROUP BY m, kind ORDER BY m DESC")
    per_ep = db.q("SELECT e.id, e.title, e.topic, e.format, e.cost FROM episodes e ORDER BY e.id DESC LIMIT 50")
    avg = {f: db.one("SELECT AVG(cost) AS a, COUNT(*) AS n FROM episodes WHERE format=? AND status IN "
                     "('ready','approved','published','review')", f) for f in ("short", "standard", "extended")}
    return render_template("costs.html", s=s, months=months, per_ep=per_ep, avg=avg)


@app.route("/logs")
def logs():
    lvl = request.args.get("level", "")
    rows = db.q("SELECT * FROM logs " + ("WHERE level=? " if lvl else "") + "ORDER BY id DESC LIMIT 300",
                *([lvl] if lvl else []))
    for r in rows:
        r["time"] = dt.datetime.fromtimestamp(r["ts"]).strftime("%d %b %H:%M:%S")
    return render_template("logs.html", rows=rows, level=lvl)


@app.route("/api/episodes")
def api_episodes():
    return jsonify([{k: e[k] for k in ("id", "status", "stage", "progress", "message", "cost", "title", "topic")}
                    for e in episodes()])


def main():
    from .worker import start
    db.conn()
    for s in list_series():
        pass
    start()
    url = f"http://127.0.0.1:{PORT}"
    if not os.environ.get("FACTORY_NO_BROWSER"):
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"\n  AI YouTube Series Factory is running at {url}\n  Keep this window open. Close it to stop.\n")
    from waitress import serve
    serve(app, host="127.0.0.1", port=PORT, threads=8)


if __name__ == "__main__":
    main()
