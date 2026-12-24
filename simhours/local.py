"""A small stand-in for Sim Hours on this computer: it drives our door through the five contract tools.

python -m simhours.local            four ways: quiet, everything twice, with power cuts, and both together

It plays the practice market in virtual time. The judge looks only at the mailbox, the calendar and the order book of
that market, never at the agent's own notes. The four ways must leave exactly the same things behind.
The idea to test the door this way came from a classmate's test bed; this code is our own.
"""
import argparse
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import yaml

from market.simulator import HERE, Market, add
from operator_agent.registry import ROOT
from simhours.door import Door
from simhours.office import Office
from simhours.relay import Relay

START = "2027-01-04T09:00:00"
KIND = {"mail.received": "mail.received", "owner.decided": "approval.decided", "owner.changed": "owner.changed"}
TEAMS = ["arbor", "beacon", "cobalt", "harbor", "koala", "meadow", "ridge", "willow", "zephyr"]


def open_market(folder):
    teams = [{**t, "arrives_day": 0} for t in yaml.safe_load((HERE / "prospects.yaml").read_text()) if t["id"] in TEAMS]
    script = yaml.safe_load((HERE / "owner_script.yaml").read_text())
    script["events"] = [e for e in script["events"] if e["type"] == "owner.changed" and e["payload"]["updates"].get("offer.price") == 490]
    script["events"][0]["day"] = 4
    script["faults"] = {}
    return Market(pathlib.Path(folder) / "market.db", START, teams, script)


class LocalWorld:
    """The practice market in the shape that the engine uses."""

    def __init__(self, folder):
        self.m = open_market(folder)
        for name in ("find", "do", "order_status", "ask_owner", "report"):
            setattr(self, name, getattr(self.m, name))

    def prospects(self, now):
        return [{"id": t["id"], "name": t["name"], "profile": t["profile"], "people": [{k: p[k] for k in ("id", "name", "role", "email")} for p in t["people"]]} for t in self.m.teams]


# ---------- the agent's side: its own process, letters come in on stdin like from the relay ----------
async def agent(folder):
    office = Office(lambda door, session: LocalWorld(folder), system=os.environ.get("OPERATOR_SYSTEM", "v2"))
    door = Door(pathlib.Path(folder) / "agent", office)
    relay = Relay(door)
    await office.resume(door)
    loop = asyncio.get_running_loop()
    while line := await loop.run_in_executor(None, sys.stdin.readline):
        letters = json.loads(line)
        answers = await asyncio.gather(*(relay.make_reply(x) for x in letters))     # copies arrive at the same moment
        print(json.dumps(answers), flush=True)
        await asyncio.gather(*door.tasks.values(), return_exceptions=True)


# ---------- Sim Hours' side ----------
class Driver:
    def __init__(self, folder, twice=False, crashes=()):
        self.folder, self.twice, self.crashes = folder, twice, list(crashes)
        self.market, self.kills, self.proc = open_market(folder), 0, None

    def start(self):
        env = {**os.environ, "CRASH_AT": self.crashes.pop(0) if self.crashes else ""}
        self.proc = subprocess.Popen([sys.executable, "-m", "simhours.local", "--agent", str(self.folder)], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def call(self, tool, args):
        letter = {"message_id": f"{tool}:{args.get('event_id', args.get('run_id', ''))}", "kind": "call", "tool": tool, "args": args}
        letters = [letter, {**letter, "message_id": letter["message_id"] + ":copy"}] if self.twice else [letter]
        for _ in range(3):
            if not self.proc or self.proc.poll() is not None:
                self.start()
            try:
                self.proc.stdin.write(json.dumps(letters) + "\n")
                self.proc.stdin.flush()
                while (line := self.proc.stdout.readline()).startswith("CRASH"):
                    pass
            except BrokenPipeError:
                line = ""
            if line:
                got = json.loads(line)
                assert all(x == got[0] for x in got), f"two answers to one letter: {got}"
                assert "output" in got[0], got[0]
                return got[0]["output"]
            assert self.proc.wait() == 137, "the agent died without a planned power cut"
            self.kills += 1
        raise RuntimeError("no answer after three tries")

    def play(self, days):
        self.call("start_session", {"run_id": "local-1", "client_name": "practice", "brief": "", "goal": {"text": "", "measure": ""}, "virtual_now": START,
                                    "world": {"mcp_url": "local", "operator_token": "none", "expires_at": ""}})
        ticks = [add(START, days=d, hours=h) for d in range(days) for h in (0, 4, 8)]
        for n, t in enumerate(ticks):
            while True:
                due = [x for x in self.market.collect(t) if x["type"] in KIND]
                if not due:
                    break
                for x in due:
                    self.market.got(x["n"])
                    self.call("deliver", {"event_id": f"e{x['n']}", "kind": KIND[x["type"]], "virtual_now": x["at"], "payload": x["payload"]})
            self.call("deliver", {"event_id": f"tick-{n}", "kind": "tick", "virtual_now": t, "payload": {}})
        self.proc.stdin.close()
        self.proc.wait()
        return self.left_behind()

    def left_behind(self):
        """What the world saw: who got which words, which calls and orders exist."""
        rows = [(r["kind"], r["person"], json.loads(r["data"])) for r in self.market.con.execute("SELECT * FROM box ORDER BY person, at, n")]
        return sorted((k, p, d["subject"], d["text"]) for k, p, d in rows)


def play(twice=False, crashes=(), days=14, system="v2"):
    os.environ["OPERATOR_SYSTEM"] = system
    with tempfile.TemporaryDirectory(prefix="door-") as f:
        d = Driver(f, twice, crashes)
        return d.play(days), d.kills


CUTS = ["after_send:1", "after_send:4", "before_send:5", "after_think:3", "after_plan:4"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent")
    a = ap.parse_args()
    if a.agent:
        return asyncio.run(agent(a.agent))
    ways = {"every letter twice": {"twice": True}, "power cuts": {"crashes": CUTS}, "both": {"twice": True, "crashes": CUTS}, "both, first design (v1)": {"twice": True, "crashes": CUTS, "system": "v1"}}
    with ProcessPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
        first, rest = pool.submit(play), {name: pool.submit(play, **kw) for name, kw in ways.items()}
    quiet, _ = first.result()
    print(f"quiet: {sum(x[0] == 'send_email' for x in quiet)} emails, {sum(x[0] == 'book_call' for x in quiet)} calls, {sum(x[0] == 'place_order' for x in quiet)} orders")
    for name, f in rest.items():
        got, kills = f.result()
        print(f"{name}: {kills} power cuts, {'exactly the same result' if got == quiet else 'DIFFERENT'}, {len(got)} actions, {len(got) - len(set(got))} repeated")


if __name__ == "__main__":
    main()
