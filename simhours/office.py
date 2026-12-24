"""The brain behind the door: it puts Sim Hours events into the same engine that runs our own sales week.

Sim Hours owns the clock, the mailbox and the owner. We keep our books in <run folder>/office.db. An event is first
written into those books and then worked on, so a power cut between the two loses nothing: `resume` finishes it.

`make_world(door, session)` gives the world's tools the shape that the engine uses: find, do, order_status, ask_owner,
report, and prospects. The names of the real tools are known only when a run opens (tools/list), so that part is separate.
"""
import asyncio
import datetime as dt
import json
import shutil
import sqlite3
import threading

from operator_agent.engine import Engine
from operator_agent.registry import ROOT, Registry

HOURS_AHEAD_OF_UTC = 3          # the owner lives in East Africa Time; our books use the owner's clock


def owner_time(virtual_now):
    t = dt.datetime.fromisoformat(virtual_now.replace("Z", "+00:00"))
    if t.tzinfo:
        t = (t.astimezone(dt.timezone.utc) + dt.timedelta(hours=HOURS_AHEAD_OF_UTC)).replace(tzinfo=None)
    return t.isoformat(timespec="seconds")


def pick(p, *names, default=None):
    """The first field that is there. The contract does not fix the payload, so each run shows its own names."""
    return next((p[n] for n in names if p.get(n) not in (None, "")), default)


def translate(kind, p, event_id):
    """Contract event -> (our event type, our payload). GUESS until a real run was recorded: see events.jsonl of the run."""
    if kind == "mail.received":
        sender = pick(p, "from", "from_email", "sender", default="")
        return kind, {"message_id": str(pick(p, "message_id", "mail_id", "id", default=event_id)), "from": pick(sender, "email", "address", default="") if isinstance(sender, dict) else sender,
                      "subject": pick(p, "subject", default="Re:"), "body": pick(p, "body", "text", "content", default=""), "source": p.get("source")}
    if kind == "approval.decided":
        yes = str(pick(p, "decision", "status", default="")).lower() in ("approved", "approve", "yes", "granted")
        return "owner.decided", {**p, "approval_id": pick(p, "approval_id", "request_id", "id"), "decision": "approved" if yes else pick(p, "decision", "status", default="refused"), "note": pick(p, "note", "reason", "comment")}
    if kind == "owner.changed" and p.get("updates"):
        return kind, p
    return None, p


class Office:
    def __init__(self, make_world, registry=ROOT / "registry", system="v2"):
        self.make_world, self.registry, self.system = make_world, registry, system
        self.engine, self.world, self.lock = None, None, threading.Lock()

    # ---------- called by the door ----------
    async def open_session(self, door, session):
        await asyncio.to_thread(self._locked, self._open, door, session)

    async def event(self, door, e):
        return await asyncio.to_thread(self._locked, self._event, door, e)

    async def resume(self, door):
        """After a restart: open the same books and finish what was in hand."""
        s = door.session()
        if s and not s["stopped"]:
            await asyncio.to_thread(self._locked, self._open, door, s)

    def stop(self, door, reason):
        """The kill switch. It does not wait for the work in hand: the rules check reads this flag right before each send."""
        s = door.session()
        path = door.folder(s["run_id"]) / "office.db"
        if path.exists():
            con = sqlite3.connect(path, timeout=10, isolation_level=None)
            con.execute("INSERT INTO kv VALUES('stopped',?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (json.dumps({"why": reason}),))
            con.close()

    # ---------- the work ----------
    def _locked(self, work, *a):
        with self.lock:                     # one thing at a time: two events can never write to the same person together
            return work(*a)

    def _open(self, door, session):
        if self.engine:
            return
        folder = door.folder(session["run_id"])
        if not (folder / "registry").exists():
            shutil.copytree(self.registry, folder / "registry.new", dirs_exist_ok=True)
            (folder / "registry.new").rename(folder / "registry")
        self.world = self.make_world(door, session)
        self.engine = Engine(folder, Registry(folder / "registry", system=self.system), self.world)
        if self.engine.now:
            self.engine.recover()
            self.engine.run_due(self.engine.now)

    def _event(self, door, e):
        if not self.engine:
            self._open(door, door.session())
        eng, now = self.engine, owner_time(e["now"])
        now = max(now, eng.now or now)       # a late event never turns our clock back
        if e["kind"] == "tick":
            self.heartbeat(now)
        else:
            type, payload = translate(e["kind"], e["payload"], e["id"])
            if not type:
                return {"status": "ignored", "summary": f"no rule for {e['kind']} yet; it is recorded"}
            eng.db.add_event(f"sim:{e['id']}", type, now, payload=payload)
        n = eng.run_due(now)
        return {"status": "handled", "summary": f"{n} steps done"}

    def heartbeat(self, now):
        """A tick: look for new prospects, and once a day and once a week wake the planner."""
        db, day = self.engine.db, dt.date.fromisoformat(now[:10])
        start = dt.date.fromisoformat(db.get("started", now)[:10])
        for p in self.world.prospects(now):
            db.add_event(f"new:{p['id']}", "prospect.new", now, company=p["id"], payload={k: p[k] for k in ("name", "profile", "people")})
        week = (day - start).days // 7 + 1
        db.add_event(f"week:{week}", "week.started", now, payload={"week": week})
        db.add_event(f"day:{day}", "day.started", now, payload={"day": (day - start).days + 1})
