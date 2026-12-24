"""The sales week: four simulated weeks with 35 teams, with the plug pulled once in each week.

python -m market.week week-1            start it, or go on with it when it was stopped (Ctrl-C, no internet, model limit)

Each week runs in its own process. At a planned point the process is killed, as if the laptop lost power, and a new
process goes on with the same files. After each week the memory is copied to work/<name>/memory/week-N.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

import yaml

from market.export import snapshot
from operator_agent import models
from operator_agent.registry import ROOT

CRASHES = {1: "after_send:3", 2: "before_send:4", 3: "after_think:3", 4: "after_send:1"}
PREDICTIONS = ROOT / "predictions.yaml"


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True).stdout.strip()


def ready_to_start():
    """A real run needs predictions that were written, and committed, before it."""
    p = yaml.safe_load(PREDICTIONS.read_text())
    empty = [k for k, v in p["sales_week"].items() if v["guess"] is None or v["sure_percent"] is None]
    if empty:
        sys.exit(f"Fill in predictions.yaml first. Still empty: {', '.join(empty)}")
    if git("status", "--porcelain", "--", "predictions.yaml", "operator_agent", "registry", "market"):
        sys.exit("Commit first, so that everybody can see the predictions came before the run.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--rehearsal", action="store_true", help="no predictions needed; the run is marked as a rehearsal")
    a = ap.parse_args()
    folder = ROOT / "work" / a.name
    book = folder / "run.json"
    if book.exists():
        run = json.loads(book.read_text())
        if run["model"] != models.provider():
            sys.exit(f"This run was started with OPERATOR_MODEL={run['model']}. Use the same one.")
        print(f"going on with {a.name}: {run['weeks_done']} of 4 weeks are done")
    else:
        rehearsal = a.rehearsal or models.provider() == "scripted"
        if not rehearsal:
            ready_to_start()
        folder.mkdir(parents=True)
        run = {"name": a.name, "rehearsal": rehearsal, "model": models.provider(), "models": {z: models.name(z) for z in ("small", "large")}, "commit": git("rev-parse", "HEAD"),
               "uncommitted_changes": bool(git("status", "--porcelain", "--", "operator_agent", "registry", "market")), "predictions_sha256": hashlib.sha256(PREDICTIONS.read_bytes()).hexdigest(),
               "started": now(), "finished": None, "weeks_done": 0, "processes": []}
    save(book, run)
    if models.provider() != "scripted":
        models.hello()
    stops = 0
    while run["weeks_done"] < 4:
        week = run["weeks_done"] + 1
        plan = None if any(p["week"] == week and p.get("planned_kill") and p["exit"] == 137 for p in run["processes"]) else CRASHES[week]
        env = {**os.environ, "CRASH_AT": plan or ""}
        print(f"week {week}: working{' (the plug will be pulled at ' + plan + ')' if plan else ''}", flush=True)
        t = now()
        code = subprocess.run([sys.executable, "-m", "operator_agent.worker", str(folder), "--until-day", str(week * 7)], cwd=ROOT, env=env).returncode
        run["processes"].append({"week": week, "planned_kill": plan, "started": t, "ended": now(), "exit": code})
        save(book, run)
        if code == 137:
            print("  power cut. Starting a new process with the same files.", flush=True)
            continue
        if code:
            stops += 1
            if models.provider() == "scripted" or stops > 40:
                sys.exit("Stopped with an error (see above). Nothing is lost: run the same command again to go on.")
            print("  the AI does not answer (model limit or no internet?). Nothing is lost. I try again in 15 minutes.", flush=True)
            time.sleep(900)
            continue
        snapshot(folder, week)
        run["weeks_done"] = week
        save(book, run)
    run["finished"] = now()
    save(book, run)
    print(f"done. Now make the files:  python -m market.export {a.name}")


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def save(path, run):
    tmp = path.with_suffix(".new")
    tmp.write_text(json.dumps(run, indent=1))
    tmp.replace(path)


if __name__ == "__main__":
    main()
