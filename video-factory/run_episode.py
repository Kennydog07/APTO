r"""Command-line runner: produce one episode without the dashboard.

Usage:  .venv\Scripts\python run_episode.py "Why do dogs tilt their heads?" short
        .venv\Scripts\python run_episode.py --resume 12
"""
import sys
import time

from factory import db
from factory.pipeline import create_episode, run_episode
from factory.series import list_series

if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "--resume":
        eid = int(sys.argv[2])
        db.update_episode(eid, status="queued")
    else:
        topic = sys.argv[1]
        fmt = sys.argv[2] if len(sys.argv) > 2 else "short"
        eid = create_episode(list_series()[0]["id"], topic, fmt)
    t = time.time()
    status = run_episode(eid)
    e = db.get_episode(eid)
    print(f"Episode {eid}: {status} in {time.time() - t:.0f}s, cost ${e['cost']:.2f} — {e['message']}")
    for l in db.q("SELECT level, message FROM logs WHERE episode_id=? ORDER BY id", eid):
        print(" ", l["level"], l["message"][:300])
