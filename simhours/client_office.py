"""The office for a client in Sim Hours: read the client first, then answer letters, then do the quiet work.

Sim Hours moves its clock on as soon as a letter is answered. So we answer a letter when its work is DONE, or after
50 seconds with "deferred": then the work goes on and is kept. A letter that waits for the owner's written yes is also "deferred". "handled" is said only for finished work.
"""
import asyncio
import json
import logging
import shutil
import threading
import time

from operator_agent import models, trace
from operator_agent.outward import ServiceDown
from operator_agent.registry import Registry
from simhours import client
from simhours.client_engine import ClientEngine
from simhours.market_world import Line, MarketWorld
from simhours.office import Office

log = logging.getLogger("office")
READ_FOR = 48              # seconds for the client's pages and people before we say "session accepted"
QUIET = ("outreach.due", "followup.due", "call.wanted", "action.retry", "day.started")


def utc(virtual_now):
    return virtual_now.replace("Z", "").split("+")[0].split(".")[0]


def letter(kind, p, event_id, db):
    """The payloads of the first practice run, 25 December: a letter names the person, and has no number of its own."""
    if kind == "mail.received":
        who = p.get("from_person") or p.get("person_id") or p.get("from") or ""
        return kind, {"message_id": str(p.get("message_id") or event_id), "from": who, "subject": p.get("subject") or "Re:", "body": p.get("body") or p.get("text") or "", "lead_id": p.get("lead_id")}
    if kind == "approval.decided":
        return "chat.message", p               # it only tells us to look; the status in the channel counts
    if kind == "owner.changed":
        return kind, p
    if kind == "chat.message":
        return kind, p
    if kind == "delivery.updated":
        return "order.status_changed", p
    return None, p


class ClientOffice(Office):
    def __init__(self, make_world=MarketWorld, line=Line, read_for=READ_FOR, system="v2"):
        super().__init__(make_world, system=system)
        self.line_of, self.read_for, self.line = line, read_for, None
        self.ready, self.wanted, self.quiet_loop = threading.Event(), 0, None
        self.run_id = None

    # ---------- the start ----------
    async def before_accept(self, door, session):
        """The client's people are asked BEFORE the first letter. In the first practice run we asked too late and lost half of that mark."""
        self.reset(session["run_id"])
        self.line = await asyncio.to_thread(self.line_of, door, session)
        self.facts = await asyncio.wrap_future(self.line.later(client.discover(door, session, self.line.world, self.read_for, self.is_busy)))

    def is_busy(self):
        """A letter waits, and the client is open: then the questions to the client's people step back."""
        return self.wanted > 0 and self.ready.is_set()

    def hear(self, door, session):
        """What the client's people said after the opening also counts from now on."""
        f = door.folder(session["run_id"]) / "client" / "facts.json"
        if not f.exists():
            return
        rules = self.engine.db.get("client_rules", [])
        new = [x for x in client.said_lines(json.loads(f.read_text())) if x not in rules]
        if new:
            self.engine.db.put("client_rules", rules + new)
            trace.write(self.engine.db, self.engine.now, "onboarding", action="heard more", reason="; ".join(new)[:500])

    def reset(self, run_id):
        if self.run_id != run_id:
            if self.quiet_loop:
                self.quiet_loop.cancel()
            self.run_id, self.engine, self.world, self.quiet_loop = run_id, None, None, None
            self.ready.clear()

    async def open_session(self, door, session):
        for n in range(20):
            try:
                await asyncio.to_thread(self._locked, self._open, door, session)
                break
            except Exception as x:
                door.record("events", {"note": f"opening failed: {type(x).__name__}: {str(x)[:300]}", "try": n + 1})
                log.exception("opening failed")
                await asyncio.sleep(3)
        self.quiet_loop = asyncio.create_task(self.quiet_work(door, session["run_id"]))

    async def resume(self, door):
        s = door.session()
        if s and not s["stopped"]:
            self.reset(s["run_id"])
            door.again()
            if not (door.folder(s["run_id"]) / "registry").exists():
                await self.before_accept(door, s)
            door.go(f"open:{s['run_id']}", self.open_session(door, s))

    def _open(self, door, session):
        if self.engine:
            return
        folder = door.folder(session["run_id"])
        self.line = self.line or self.line_of(door, session)
        facts = self.facts_of(folder, door, session)
        if not (folder / "registry").exists():
            agent = Registry(self.agent_folder(folder), folder).agent("onboarding")
            know, usage = client.understand(facts, agent, door.home / "clients")
            if not know["products"]:
                raise ServiceDown("no product was found in the client's pages yet")
            client.build(folder, facts, know, utc(session["input"]["virtual_now"])[:10])
            (folder / "client" / "know.json").write_text(json.dumps({**know, "usage": usage}, ensure_ascii=False, indent=1))
        world = self.make_world(door, session, self.line)
        eng = ClientEngine(folder, Registry(folder / "registry", folder / "evidence", system=self.system), world)
        world.db = eng.db
        world.look_around(facts)
        if not eng.now:
            know = json.loads((folder / "client" / "know.json").read_text())
            eng.set_now(utc(session["input"]["virtual_now"]))
            eng.db.put("client_rules", client.rule_lines(facts, know))
            u = know.get("usage")
            trace.write(eng.db, eng.now, "onboarding", agent=eng.reg.agent("onboarding"), action="client read", reason="; ".join(know.get("notes") or []) or "every price and evidence id stands in the pages", usage=u or None, detail=know)
            eng.add_prospects(world.prospects())
        self.world, self.engine = world, eng
        eng.look_at_calendar()
        eng.recover()
        self.ready.set()

    def agent_folder(self, folder):
        """The agents of the overlay, checked with the normal registry, before the client's own entries exist."""
        spot = folder / "client" / "agents"
        if not spot.exists():
            shutil.copytree(self.registry, spot, dirs_exist_ok=True)
            shutil.copytree(client.OVERLAY, spot, dirs_exist_ok=True)
        return spot

    def facts_of(self, folder, door, session):
        f = folder / "client" / "facts.json"
        facts = json.loads(f.read_text()) if f.exists() else {}
        if not facts.get("pages") or len(facts["pages"]) < len(facts.get("listed", [])) or not facts.get("personas") or not facts.get("leads"):
            facts = self.line.later(client.discover(door, session, self.line.world, 90, self.is_busy)).result(120)
        return facts

    # ---------- letters ----------
    async def event(self, door, e):
        self.wanted += 1
        try:
            while not self.ready.is_set():
                await asyncio.sleep(0.2)
            return await asyncio.to_thread(self._locked, self._event, door, e)
        finally:
            self.wanted -= 1

    def _event(self, door, e):
        eng = self.engine
        self.hear(door, door.session())
        now = max(utc(e["now"]), eng.now)
        if e["kind"] == "tick":
            type, payload = "day.started", e["payload"]
        else:
            type, payload = letter(e["kind"], e["payload"], e["id"], eng.db)
        if not type:
            eng.set_now(now)
            trace.write(eng.db, now, "event", event={"id": e["id"], "type": e["kind"]}, action="noted", reason="no step for this kind", detail=e["payload"])
            return {"status": "ignored", "summary": f"noted: {e['kind']}"}
        if type == "chat.message" and eng.db.one("SELECT id FROM people WHERE id=?", str(payload.get("from_person"))):
            type, payload = letter("mail.received", payload, e["id"], eng.db)      # a customer who writes in a chat is a customer who writes
        id = f"sim:{e['id']}"
        person = company = None
        if type == "mail.received":
            who = eng.db.one("SELECT id, company FROM people WHERE id=? OR lower(email)=lower(?)", payload["from"], payload["from"]) or self.newcomer(payload)
            if who:
                person, company = who["id"], who["company"]
        eng.db.add_event(id, type, now, person, company, payload)
        if type != "mail.received" or "call" in str(payload.get("body")).lower():
            eng.look_at_calendar()
        eng.set_now(now)
        eng.look_at_requests()
        self.work(now, () if type == "day.started" else QUIET)
        self.world.copy_books()
        row = eng.db.one("SELECT status, note FROM events WHERE id=?", id)
        left = eng.db.val(f"SELECT count(*) FROM events WHERE status='new' AND due_at<=? AND type NOT IN {QUIET}", now)
        if row["status"] != "done" or left or eng.waits_for_yes(company, id):
            return {"status": "deferred", "summary": "it is kept, and I go on with it"}
        return {"status": "handled", "summary": str(row["note"])[:300]}

    def newcomer(self, p):
        """A person we did not know. They count only when the letter names one of the client's prospects."""
        self.world.look_around()
        known = self.world.people.get(p["from"])
        lead = (known or {}).get("company") or (p.get("lead_id") if p.get("lead_id") in self.world.leads else None)
        if not lead:
            return None
        who = known or {"id": p["from"], "name": p["from"], "role": "unknown", "email": p["from"]}
        self.engine.db.run("INSERT OR IGNORE INTO people(id,company,name,role,email) VALUES(?,?,?,?,?)", who["id"], lead, who["name"], who["role"], who["email"])
        return {"id": who["id"], "company": lead}

    def work(self, now, skip):
        """Letters and everything that follows from them. The quiet work waits for `quiet_work`."""
        for _ in range(40):
            try:
                n = self.engine.run_due(now, limit=1, skip=skip)
            except (models.ModelError, ServiceDown) as x:       # the AI or a service is away: the letter stays open and is tried again
                self.engine.aside()
                trace.write(self.engine.db, now, "model", action="not reached", reason=str(x)[:300])
                log.warning("AI or service not reached, the letter stays open and is tried again in a minute: %s", str(x)[:200])
                continue
            if not n:
                return True
        return True

    async def quiet_work(self, door, run_id):
        """Between the letters: first emails, reminders, tries after a failure. A new letter goes first."""
        pause = 1
        while run_id == self.run_id and not (door.session() or {}).get("stopped"):
            await asyncio.sleep(pause)
            if self.wanted or not self.engine:
                continue
            try:
                n = await asyncio.to_thread(self._locked, self._one_quiet_step)
                pause = 0.1 if n else 5
            except Exception as x:
                door.record("events", {"note": f"quiet work: {type(x).__name__}: {str(x)[:200]}"})
                self.engine.aside()
                pause = 1

    looked = 0

    def _one_quiet_step(self):
        n = self.engine.run_due(self.engine.now, limit=1)
        if not n and time.monotonic() - self.looked > 60:       # an answer can also come when no letter tells us
            self.looked = time.monotonic()
            n = self.engine.look_at_requests()
        self.world.copy_books()
        return n
