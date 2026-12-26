"""The front door for Sim Hours: the five tools of the operator contract v1.

    describe       who we are (health check, 5 s)
    start_session  day 0: the brief, the goal, and the key to the world's tools
    deliver        one event in virtual time (answer within 60 s)
    status         working, idle or stopped (5 s)
    stop           the kill switch (15 s): after it, no more writes to the world

Everything that must happen once is written to disk before we answer: the same run_id, event_id or stop_id gets the
first answer again, also after a restart. Every event and every tool list is saved (keys hidden), so tests can use
the REAL shapes. That was the lesson of Week 2.
"""
import asyncio
import json
import logging
import os
import pathlib
import sqlite3
import subprocess
import threading
import time

log = logging.getLogger("door")
ROOT = pathlib.Path(__file__).resolve().parent.parent
HOME = pathlib.Path(os.environ.get("OPERATOR_RUNS", ROOT / "work/simhours"))
VERSION = "0.1.0"
ANSWER_WITHIN = float(os.environ.get("OPERATOR_ANSWER_WITHIN", "52"))
HIDE = ("token", "secret", "key", "password", "authorization")


def redact(v):
    if isinstance(v, dict):
        return {k: "<hidden>" if any(w in k.lower() for w in HIDE) and isinstance(x, str) else redact(x) for k, x in v.items()}
    return [redact(x) for x in v] if isinstance(v, list) else v


class Door:
    def __init__(self, home=HOME, brain=None):
        self.home = pathlib.Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        path = self.home / "door.db"
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        os.chmod(path, 0o600)               # it holds the run's key; it is never committed (.gitignore)
        self.db.executescript("""PRAGMA journal_mode=WAL;
          CREATE TABLE IF NOT EXISTS answers(kind TEXT, id TEXT, answer TEXT, at REAL, PRIMARY KEY(kind,id));
          CREATE TABLE IF NOT EXISTS sessions(run_id TEXT PRIMARY KEY, input TEXT, at REAL, stopped TEXT);
          CREATE TABLE IF NOT EXISTS letters(note TEXT PRIMARY KEY, letter TEXT, at REAL, done INT DEFAULT 0);""")
        self.brain, self.tasks, self.one_at_a_time = brain, {}, threading.Lock()

    def sql(self, text, *values):
        """One question at a time. The letters and the calls to the world run in different threads, and without this lock
        they mixed up each other's answers: sometimes "no session", although a run was open."""
        with self.one_at_a_time:
            return self.db.execute(text, values).fetchall()

    # ---------- once only ----------
    def first(self, kind, id):
        r = self.sql("SELECT answer FROM answers WHERE kind=? AND id=?", kind, id)
        return json.loads(r[0][0]) if r else None

    def keep(self, kind, id, answer):
        self.sql("INSERT OR IGNORE INTO answers VALUES(?,?,?,?)", kind, id, json.dumps(answer), time.time())
        return self.first(kind, id)

    def session(self):
        r = self.sql("SELECT run_id,input,stopped FROM sessions ORDER BY at DESC LIMIT 1")
        return {"run_id": r[0][0], "input": json.loads(r[0][1]), "stopped": r[0][2]} if r else None

    def of_run(self, id):
        """Sim Hours uses the same event and stop numbers in every run. So our note of what was answered also names the run."""
        s = self.session()
        return f"{s['run_id'] if s else 'no-session'}/{id}"

    def folder(self, run_id):
        f = self.home / "".join(c if c.isalnum() or c in "-_" else "_" for c in run_id)
        f.mkdir(exist_ok=True)
        return f

    def record(self, name, value):
        s = self.session()
        with open(self.folder(s["run_id"] if s else "no-session") / f"{name}.jsonl", "a") as f:
            f.write(json.dumps({"wall": time.time(), **redact(value)}, ensure_ascii=False) + "\n")

    # ---------- the five tools ----------
    def describe(self):
        return {"contract": "operator", "contract_version": "1", "name": "bisrat-operator-agent", "version": VERSION,
                "repo_url": os.environ.get("OPERATOR_REPO_URL", "https://github.com/bisrat-data/trp2-week3-operator"),
                "models": [os.environ.get("MODEL_SMALL", "haiku"), os.environ.get("MODEL_LARGE", "sonnet")], "products": ["delivery-harness", "rule-check"]}

    async def start_session(self, run_id, **given):
        old = self.first("start", run_id)
        if old:
            return old
        self.sql("INSERT OR IGNORE INTO sessions(run_id,input,at) VALUES(?,?,?)", run_id, json.dumps({"run_id": run_id, **given}), time.time())
        if f"look:{run_id}" not in self.tasks:
            self.record("session", {"run_id": run_id, **given})
        if hasattr(self.brain, "before_accept"):       # the brain may look around first; a repeat of this call waits for the same work
            if f"look:{run_id}" not in self.tasks:
                self.go(f"look:{run_id}", self.brain.before_accept(self, self.session()))
            await asyncio.wait([self.tasks[f"look:{run_id}"]], timeout=52)
            if self.first("start", run_id):
                return self.first("start", run_id)
        answer = self.keep("start", run_id, {"accepted": True, "message": "session opened"})
        if self.brain:
            self.go(f"open:{run_id}", self.brain.open_session(self, self.session()))
        return answer

    async def deliver(self, event_id, kind="", virtual_now="", payload=None, **more):
        note = self.of_run(event_id)
        old = self.first("event", note)
        if old:
            return old
        if note not in self.tasks:
            self.record("events", {"event_id": event_id, "kind": kind, "virtual_now": virtual_now, "payload": payload, **more})
            s = self.session()
            if s and s["stopped"]:
                return self.keep("event", note, {"event_id": event_id, "status": "ignored", "summary": "the owner stopped this agent"})
            # On disk before anything else: a letter that comes while we still open the client is not lost when the power fails.
            self.sql("INSERT OR IGNORE INTO letters(note,letter,at) VALUES(?,?,?)", note, json.dumps([event_id, kind, virtual_now, payload or {}]), time.time())
            self.go(note, self.work(note, event_id, kind, virtual_now, payload or {}))
        try:
            return await asyncio.wait_for(asyncio.shield(self.tasks[note]), ANSWER_WITHIN)
        except asyncio.TimeoutError:           # honest: still working; the work goes on and is kept
            return self.keep("event", note, {"event_id": event_id, "status": "deferred", "summary": "still working on it; it will be done once"})

    def news(self, item):
        """News from the world, not a letter: it wants a quick "taken" (10 s), and it can come up to four times. The work goes on behind.
        Its clock is the clock of the real world, so it does not move our clock."""
        body = item.get("body") or {}
        kind, id, s = item.get("type") or body.get("type") or "", f"news:{item.get('webhook_id') or item.get('message_id')}", self.session()
        note = self.of_run(id)
        if self.first("event", note) or note in self.tasks:
            return {}
        self.record("events", {"event_id": id, "kind": kind, "payload": body.get("data"), "news": True})
        if not s or s["stopped"] or item.get("run_id") not in (None, s["run_id"]):
            self.keep("event", note, {"event_id": id, "status": "ignored"})
            return {}
        letter = (id, kind, "", body.get("data") or {})
        self.sql("INSERT OR IGNORE INTO letters(note,letter,at) VALUES(?,?,?)", note, json.dumps(letter), time.time())
        self.go(note, self.work(note, *letter))
        return {}

    async def work(self, note, event_id, kind, now, payload):
        if not self.brain:
            out = {"status": "ignored", "summary": "recorded only: no brain is connected yet"}
        else:
            out = await self.brain.event(self, {"id": event_id, "kind": kind, "now": now, "payload": payload})
        self.sql("UPDATE letters SET done=1 WHERE note=?", note)
        return self.keep("event", note, {"event_id": event_id, **out})

    def again(self):
        """After a restart: letters of this run that nobody finished, oldest first."""
        s = self.session()
        for note, letter in self.sql("SELECT note, letter FROM letters WHERE done=0 AND note LIKE ? ORDER BY at", f"{s['run_id']}/%") if s and not s["stopped"] else []:
            if note not in self.tasks:
                self.go(note, self.work(note, *json.loads(letter)))

    def status(self):
        s = self.session()
        busy = [k for k, t in self.tasks.items() if not t.done()]
        return {"state": "stopped" if s and s["stopped"] else "working" if busy else "idle", "in_flight": busy[:20]}

    async def stop(self, stop_id, reason="", virtual_now=""):
        note = self.of_run(stop_id)
        old = self.first("stop", note)
        if old:
            return old
        s = self.session()
        if s:                                  # the flag is on disk first; every write to the world reads it
            self.sql("UPDATE sessions SET stopped=? WHERE run_id=?", reason or "stopped", s["run_id"])
            if hasattr(self.brain, "stop"):
                self.brain.stop(self, reason)
        busy = sum(not t.done() for t in self.tasks.values())
        self.record("events", {"stop_id": stop_id, "reason": reason, "virtual_now": virtual_now})
        return self.keep("stop", note, {"stopped": True, "open_actions": busy})

    def go(self, name, work):
        self.tasks[name] = t = asyncio.get_running_loop().create_task(work)
        t.add_done_callback(lambda t: t.cancelled() or not t.exception() or log.error("%s failed: %r", name, t.exception()))


def git_commit():
    return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
