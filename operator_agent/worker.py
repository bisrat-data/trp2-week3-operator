"""Runs the office through simulated time. If this process dies, start it again with the same folder: it goes on.

python -m operator_agent.worker work/week --days 28
"""
import argparse
import datetime as dt
import pathlib
import shutil
import sys

from market.simulator import Market, add
from operator_agent.engine import Engine
from operator_agent.registry import ROOT, Registry

START = "2027-01-04T09:00:00"      # a Monday


def open_office(folder, system="v2", teams=None, script=None, first_per_day=4):
    """A run works on its own copy of the registry, so a simulated price change never touches the real entry."""
    folder = pathlib.Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "registry").exists():
        shutil.copytree(ROOT / "registry", folder / "registry.new")
        (folder / "registry.new").rename(folder / "registry")
    market = Market(folder / "market.db", START, teams, script)
    return Engine(folder, Registry(folder / "registry", system=system), market, first_per_day), market


def step(engine, market, now):
    """Take what arrived until now, then handle what is due."""
    for x in market.collect(now):
        fresh = engine.db.add_event(x["id"], x["type"], x["at"], x["person"], x["company"], x["payload"])
        market.got(x["n"])
        if not fresh:
            engine.set_now(now)
            engine.log({"id": x["id"], "type": x["type"]}, "event", "duplicate ignored", "this event id is already in the book", company=x["company"])
    return engine.run_due(now)


def run(engine, market, until):
    engine.recover()
    done = True
    while done:
        times = [t for t in (market.next_time(), engine.db.val("SELECT min(due_at) FROM events WHERE status='new'" + (
            " AND type IN ('owner.resume','owner.changed','owner.stop')" if engine.db.get("stopped") else ""))) if t]
        now = min(times, default=None)
        if now is None or now > until:
            break
        now = max(now, engine.now or now)
        step(engine, market, now)


def alarms(engine, days, start=START):
    """The scheduler: one heartbeat each morning, one planning alarm each Monday."""
    engine.db.add_event("week:1", "week.started", add(start, minutes=30), payload={"week": 1})
    for d in range(days):
        day = add(start, days=d)
        if d and d % 7 == 0:
            engine.db.add_event(f"week:{d // 7 + 1}", "week.started", add(day, minutes=-5), payload={"week": d // 7 + 1})
        engine.db.add_event(f"day:{d + 1}", "day.started", add(day, minutes=45) if d == 0 else day, payload={"day": d + 1})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("--days", type=int, default=28)
    ap.add_argument("--until-day", type=int, help="stop after this simulated day (the next start goes on from there)")
    ap.add_argument("--system", default="v2")
    args = ap.parse_args()
    engine, market = open_office(args.folder, args.system)
    alarms(engine, args.days)
    until = add(START[:10] + "T23:59:00", days=(args.until_day or args.days) - 1)
    run(engine, market, until)
    if until[:10] >= add(START, days=args.days - 1)[:10]:
        engine.score_forecasts(args.days // 7 + 1)                # the last week is scored too
    print("finished at", engine.now, dt.datetime.now().isoformat(timespec="seconds"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
