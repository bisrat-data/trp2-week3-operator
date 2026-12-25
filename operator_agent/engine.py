"""The shared executor: ONE loop runs every agent. An agent is a registry entry, not a program.

For one event:   see ──> think ──> review ──> act        (LangGraph, saved after every step)

  see     code picks the agent whose entry lists this trigger, and builds its context from the recipe
  think   the agent's model answers with one JSON object (a proposal, nothing has happened yet)
  review  code and the reviewer agent look at the words; one chance to rewrite, then the owner is asked
  act     code turns the proposal into actions; each goes through the policy (outward.py)

After a crash the event is still marked "running", so it continues from the last saved step. A model answer that was
saved is not paid for twice.
"""
import datetime as dt
import json
import pathlib
import re
import time
import sqlite3
from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from operator_agent import context, models, policy, trace
from operator_agent.db import DB
from operator_agent.memory import Memory
from operator_agent.outward import ENDS, Outward, ServiceDown, crash_point, stage

STOP_WORDS = re.compile(r"\b(opt (me|us) out|(i|we)( want to| would like to|'d like to| wish to)? opt out|stop (e-?mailing|writing|contacting|sending)|unsubscribe|remove (me|us) from|take (me|us) off|"
                        r"do not (contact|write|email)|don't (contact|write|email) (me|us)|leave (me|us) alone)\b", re.I)
COMPANY_FACTS = {"need", "budget", "decider", "timing"}
FIXABLE = {"wrong_amount", "offers_discount", "claim_without_evidence", "unbacked_words", "leaks_secret"}     # a rewrite can repair these
REWRITES = 2
DONE_SELLING = ENDS | {"call_booked", "pilot_ordered", "pilot_live", "pilot_failed", "handed_to_owner"}


def plus_days(now, days):
    return (dt.datetime.fromisoformat(now) + dt.timedelta(days=days)).isoformat()


class J(TypedDict, total=False):
    event: str
    agent: str
    output: dict
    problems: list
    skip: str


class Engine:
    OUT, ORDER = Outward, "due_at, seq"
    TRY_AGAIN_HOURS = 1        # after a bad answer from the AI
    def __init__(self, folder, reg, world, first_per_day=4):
        folder = pathlib.Path(folder)
        self.db, self.reg, self.world, self.first_per_day = DB(folder / "office.db"), reg, world, first_per_day
        self.mem = Memory(self.db)
        # one saver for both graphs: it has the lock that keeps two threads from mixing their writes
        saver = SqliteSaver(sqlite3.connect(folder / "checkpoints.db", check_same_thread=False))
        self.out = self.OUT(self.db, reg, world, saver)
        g = StateGraph(J)
        for name in ("think", "review", "act"):
            g.add_node(name, getattr(self, "_" + name))
        g.add_edge(START, "think")
        g.add_conditional_edges("think", lambda s: "stop" if s.get("skip") else "go", {"stop": END, "go": "review"})
        g.add_edge("review", "act")
        g.add_edge("act", END)
        self.graph = g.compile(checkpointer=saver)
        self.now = self.db.get("now")

    # ====================================================== the clock and the queue
    def set_now(self, now):
        if self.now is None:
            self.db.put("started", now)
        self.now = self.out.now = now
        self.db.put("now", now)

    def recover(self):
        """First thing after a start: finish what was in hand when the process died."""
        if self.now is None:
            return 0
        self.out.now = self.now
        half = self.db.all("SELECT key FROM actions WHERE status IN ('sending','ready') ORDER BY seq")
        running = self.db.all("SELECT * FROM events WHERE status='running' ORDER BY due_at, seq")
        if half or running:
            trace.write(self.db, self.now, "recovery", action="restart", reason=f"{len(running)} events and {len(half)} actions were in hand")
        for e in running:
            self.handle(e)
        for a in half:
            self.out.start(a["key"])
        return len(half) + len(running)

    put_aside = {}

    def aside(self, seconds=60):
        """The AI or a service is away: the open step waits a minute, and work that needs no AI (a clear "stop", a price change) goes on."""
        for e in self.db.all("SELECT id FROM events WHERE status='running'"):
            self.put_aside = {**self.put_aside, e["id"]: time.monotonic() + seconds}
        self.db.run("UPDATE events SET status='new' WHERE status='running'")

    def run_due(self, now, limit=None, skip=()):
        """Handle every event that is due, oldest first. Answers how many. `limit` stops after so many, `skip` leaves some kinds for later."""
        self.set_now(now)
        n = 0
        while limit is None or n < limit:
            q = "SELECT * FROM events WHERE status='new' AND due_at<=? " + "".join(f"AND type<>'{t}' " for t in skip)
            wait = [i for i, until in self.put_aside.items() if until > time.monotonic()]       # the AI was away for these; the others go on
            q += f"AND id NOT IN ({','.join('?' * len(wait))}) " if wait else ""
            if self.db.get("stopped"):          # stopped: only the owner's own words are read
                q += "AND type IN ('owner.resume','owner.changed','owner.stop') "
            e = self.db.one(q + f"ORDER BY {self.ORDER} LIMIT 1", now, *wait)
            if not e:
                return n
            self.db.run("UPDATE events SET status='running' WHERE id=?", e["id"])
            self.handle(e)
            n += 1
        return n

    def handle(self, e):
        e["payload"] = json.loads(e["payload"]) if isinstance(e["payload"], str) else e["payload"]
        gone = e["person"] and self.db.val("SELECT forgotten FROM people WHERE id=?", e["person"])
        try:
            note = "forgotten" if gone else self.dispatch(e)
        except models.BadAnswer as x:             # one bad answer never stops the work for the others, and never counts as done
            note = self.park(e, x)
        for thread in self.db.get("wipe", []):           # "forget me" also means the saved steps of LangGraph
            self.graph.checkpointer.delete_thread(thread)
        self.db.put("wipe", [])
        if note == "later":
            return
        self.db.run("UPDATE events SET status=?, note=? WHERE id=?", "new" if note == "stopped" else "done", note, e["id"])

    def park(self, e, x):
        """No usable answer after all tries: try the whole step again an hour later, twice. After that a person takes it."""
        n = self.db.get("bad:" + e["id"], 0) + 1
        self.db.put("bad:" + e["id"], n)
        self.log(e, "model", "no usable answer", str(x)[:300], detail={"time": n})
        if n < 3:
            self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", (dt.datetime.fromisoformat(self.now) + dt.timedelta(hours=self.TRY_AGAIN_HOURS)).isoformat(), e["id"])
            return "later"
        self.ask_owner(e, f"The AI gave no usable answer three times ({e['type']}, {self.company(e).get('name') or 'no team'}). Please look at it yourself.", kind="model_failed")
        if e["company"] and e["type"] in ("mail.received", "mail.unanswered", "owner.answered"):
            stage(self.db, e["company"], "handed_to_owner", "the AI gave no usable answer, a person must reply", self.now)
        return "handed to the owner"

    def sweep(self):
        """Who wrote last, and has no answer, no open work and no reason why not? Nobody may be lost between two chairs."""
        found = []
        for m in self.db.all("SELECT m.* FROM messages m JOIN people p ON p.id=m.person JOIN companies c ON c.id=m.company WHERE m.dir='in' AND p.opted_out IS NULL AND p.forgotten=0 "
                             "AND m.seq=(SELECT max(seq) FROM messages WHERE person=m.person)"):
            c, meta = self.db.one("SELECT * FROM companies WHERE id=?", m["company"]), json.loads(m["meta"] or "{}")
            if c["stage"] in (ENDS - {"opted_out"}) | {"handed_to_owner"} or meta.get("intent") in ("courtesy", "declined") or meta.get("reopened"):
                continue
            work = (self.db.val("SELECT count(*) FROM events WHERE person=? AND status IN ('new','running') AND (type<>'followup.due' OR json_extract(payload,'$.resume')=1)", m["person"])
                    + self.db.val("SELECT count(*) FROM approvals WHERE person=? AND status='open'", m["person"])
                    + self.db.val("SELECT count(*) FROM actions WHERE person=? AND status IN ('planned','waiting','later','ready','sending')", m["person"]))
            if work:
                continue
            self.db.run("UPDATE messages SET meta=json_set(coalesce(meta,'{}'),'$.reopened',1) WHERE id=?", m["id"])
            self.db.add_event(f"again:{m['id']}", "mail.unanswered", self.now, m["person"], m["company"], {"message_id": m["id"], "subject": m["subject"], "body": m["body"], "source": meta.get("source")})
            found.append(m["person"])
        return found

    def on_mail_unanswered(self, e, p):
        self.log(e, "event", "reopened", "this person wrote last and got no answer")
        return self.run_agent(e, self.reg.agent("conversation"))

    def log(self, e, step, action, reason=None, **kw):
        trace.write(self.db, self.now, step, event=e, action=action, reason=reason, **kw)

    # ====================================================== what each kind of event does (plain code)
    def dispatch(self, e):
        t, p = e["type"], e["payload"]
        fn = getattr(self, "on_" + t.replace(".", "_"), None)
        if fn:
            go = fn(e, p)
            if go is not True:             # code alone was enough
                return go
        agent = self.reg.agent_for(t)
        if not agent:
            self.log(e, "event", "nothing to do", f"no agent listens to {t}")
            return "no agent"
        return self.run_agent(e, agent)

    def run_agent(self, e, agent):
        cfg = {"configurable": {"thread_id": "job:" + e["id"]}}
        s = self.graph.get_state(cfg)
        end = self.graph.invoke(None if s.next else {"event": e["id"], "agent": agent["id"]}, cfg, durability="sync")
        if end.get("skip"):
            self.graph.checkpointer.delete_thread("job:" + e["id"])      # it did not run: next time from the start
        return end.get("skip") or "done"

    def on_prospect_new(self, e, p):
        with self.db.tx():
            self.db.run("INSERT OR IGNORE INTO companies(id,name,stage,profile,since) VALUES(?,?,'found',?,?)", e["company"], p["name"], p["profile"], self.now)
            for x in p["people"]:
                self.db.run("INSERT OR IGNORE INTO people(id,company,name,role,email) VALUES(?,?,?,?,?)", x["id"], e["company"], x["name"], x["role"], x["email"])
        return True

    def on_outreach_due(self, e, p):
        c, who = self.company(e), self.person(e)
        if who["opted_out"] or c["stage"] in DONE_SELLING:
            self.log(e, "event", "skipped", f"stage {c['stage']}, opted out: {bool(who['opted_out'])}")
            return "skipped"
        return True

    def on_followup_due(self, e, p):
        c, who = self.company(e), self.person(e)
        replied = self.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='in' AND seq>coalesce((SELECT seq FROM messages WHERE id=?),0)", e["person"], p.get("after"))
        if who["opted_out"] or c["stage"] in DONE_SELLING or (replied and not p.get("resume")):
            self.log(e, "event", "no follow-up needed", f"stage {c['stage']}, replied: {bool(replied)}, opted out: {bool(who['opted_out'])}")
            return "skipped"
        newer = self.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='out' AND seq>(SELECT seq FROM messages WHERE id=?)", e["person"], p.get("after"))
        if newer and not p.get("resume"):
            self.log(e, "event", "no follow-up needed", "a newer email left after this one; it has its own reminder")
            return "skipped"
        n = len(policy.Case(self.db, self.reg, self.now, {"kind": "send_email", "person": e["person"], "company": e["company"]}, "", "").out_since_reply())
        limit = next((r["with"]["max"] for r in self.reg.owner()["rules"] if r["check"] == "unanswered_limit"), 3)
        if n >= limit:
            warm = self.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='in'", e["person"])
            asked = self.db.val("SELECT count(*) FROM actions WHERE person=? AND json_extract(body,'$.extra')=1", e["person"])
            if not warm or asked:
                stage(self.db, e["company"], "silent", f"{n} emails without a reply", self.now)
                self.log(e, "event", "stopped writing", f"{n} emails without a reply")
                return "silent"
        return True

    def on_mail_received(self, e, p):
        if not e["person"]:
            row = self.db.one("SELECT * FROM people WHERE lower(email)=lower(?)", p.get("from", ""))
            if not row:
                self.ask_owner(e, f"A mail came from an unknown address: {p.get('from')}", kind="unknown_sender")
                return "unknown sender"
            e["person"], e["company"] = row["id"], row["company"]
            self.db.run("UPDATE events SET person=?, company=? WHERE id=?", row["id"], row["company"], e["id"])
        mid = p["message_id"]
        known = self.db.one("SELECT meta FROM messages WHERE id=?", mid)
        if known and json.loads(known["meta"] or "{}").get("event") != e["id"]:
            self.log(e, "event", "duplicate ignored", f"message {mid} was already read")
            return "duplicate"
        with self.db.tx():
            self.db.run("INSERT OR IGNORE INTO messages(id,person,company,dir,at,subject,body,meta,seq) VALUES(?,?,?,'in',?,?,?,?,?)", mid, e["person"], e["company"],
                        self.now, p.get("subject"), p["body"], json.dumps({"event": e["id"], "source": p.get("source")}), self.db.next_seq())
            if STOP_WORDS.search(p["body"]):               # code reads the clear cases itself, before any model
                self.opt_out(e, "clear stop words in the reply")
        if self.person(e)["opted_out"]:
            forget = re.search(r"\b(delete|forget|erase)\b.*\b(data|me|everything|details)\b", p["body"], re.I)
            if forget:
                self.mem.forget_person(e["person"], self.now)
                self.log(e, "memory", "forgot this person on request", "the stop sign stays")
            return "opted out"
        return True

    def on_owner_decided(self, e, p):
        row = self.db.one("SELECT * FROM approvals WHERE id=?", p["approval_id"])
        if not row or row["status"] != "open":
            self.log(e, "owner", "decision ignored", f"approval is {row['status'] if row else 'unknown'}")
            return "ignored"
        e.update(person=row["person"], company=row["company"])
        yes = p["decision"] == "approved"
        with self.db.tx():
            self.db.run("UPDATE approvals SET status=?, decided_at=?, note=?, edited=? WHERE id=?",
                        ("approved" if yes else "refused") if row["kind"] == "action" else "answered", self.now, p.get("note"), p.get("edited"), row["id"])
            self.log(e, "owner", f"{p['decision']}{' with an edit' if p.get('edited') else ''}", p.get("note"), detail={"approval": row["id"]})
            if p.get("lesson"):
                n = len(self.mem.read("business", "owner_style")) + 1
                pid = (self.db.one("SELECT product FROM companies WHERE id=?", row["company"]) or {}).get("product")
                self.mem.write("business", "owner_style", f"lesson:{n}", f"{p['lesson']['text']}{f' (Only for {pid}.)' if pid else ''}", row["id"], self.now, "owner")
                self.db.put("lessons", self.db.get("lessons", []) + [{**p["lesson"], "product": pid}])
            if p.get("granted_price"):
                self.mem.write("business", row["company"], "granted_price", str(p["granted_price"]), row["id"], self.now, "owner")
        if row["kind"] == "action":
            self.out.wake(row["action_key"])
            act = self.db.one("SELECT * FROM actions WHERE key=?", row["action_key"])
            extra = json.loads(act["body"]).get("extra")
            if not yes and extra:
                stage(self.db, row["company"], "silent", "the owner refused one more follow-up", self.now)
        if p.get("no_reply"):
            if row["kind"] == "question" and self.db.val("SELECT stage FROM companies WHERE id=?", row["company"]) == "handed_to_owner":
                self.db.put("owner_has:" + row["company"], self.now)          # the owner answers this customer personally from now on
            return p["decision"]
        wrote = row["person"] and self.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='in'", row["person"])
        talk = row["kind"] == "action" and json.loads(act["body"]).get("purpose") in ("answer", "quote")
        if (row["kind"] == "question" and wrote) or (talk and not yes and not extra):
            self.db.add_event(f"answered:{row['id']}", "owner.answered", self.now, row["person"], row["company"],
                              {"question": row["shown"][:600], "owner_said": p.get("note") or p["decision"], "decision": p["decision"]})
        return p["decision"]

    def on_owner_answered(self, e, p):
        c, who = self.company(e), self.person(e)
        if who["opted_out"] or c["stage"] in ENDS or p.get("silent"):
            return "no answer needed"
        self.db.put("owner_has:" + c["id"], None)
        return self.run_agent(e, self.reg.agent("conversation"))

    def on_owner_changed(self, e, p):
        try:
            new = self.reg.change(p["entry"], p["id"], p["updates"], "owner", p.get("why", "owner's decision"), self.now[:10])
        except Exception as x:  # a bad entry never replaces a good one
            self.log(e, "registry", "change refused", str(x)[:300])
            return "refused"
        self.log(e, "registry", f"{p['entry']} {p['id']} is now v{new['version']}", p.get("why"), detail=p["updates"])
        if p["entry"] == "product":      # an open question on the owner's desk may show the old price
            for a in self.db.all("SELECT action_key k FROM approvals WHERE status='open' AND kind='action'"):
                if self.reg.fixes["price_filled_at_send"]:
                    self.refresh_waiting(a["k"])
        return "changed"

    def refresh_waiting(self, key):
        """The words on the desk no longer match the registry: put the new words there."""
        row, a = self.out.load(key)
        subject, text, _, _ = self.out.render(a)
        fp = self.out.fingerprint(subject, text)
        if not self.db.val("SELECT count(*) FROM approvals WHERE action_key=? AND fingerprint=?", key, fp):
            self.out._ask({"key": key})

    def on_owner_stop(self, e, p):
        self.db.put("stopped", {"at": self.now, "why": p.get("reason")})
        self.log(e, "kill-switch", "STOP", p.get("reason"))
        return "stopped now"

    def on_owner_resume(self, e, p):
        self.db.put("stopped", None)
        self.log(e, "kill-switch", "resumed by the owner", p.get("reason"))
        for a in self.db.all("SELECT key FROM actions WHERE status IN ('planned','ready') ORDER BY seq"):
            self.out.start(a["key"])
        return "resumed"

    def on_action_retry(self, e, p):
        self.out.start(p["key"])
        return "retried"

    def on_order_status_changed(self, e, p):
        new = {"live": "pilot_live", "failed": "pilot_failed"}.get(p["state"])
        if new:
            stage(self.db, e["company"], new, f"order is {p['state']}", self.now)
        if new == "pilot_failed":        # the customer hears "the owner will contact you", so the owner must know it today
            self.ask_owner(e, f"The pilot for {self.company(e)['name']} failed. The customer is told that it failed and that you will contact them. What do you want to offer?", "pilot_failed")
        return True

    def on_day_started(self, e, p):
        """The heartbeat: look at the pipeline, act only when something needs it."""
        did = []
        for o in self.db.all("SELECT * FROM actions WHERE kind='place_order' AND status='sent'"):
            oid = json.loads(o["receipt"])["order_id"]
            try:
                state = self.world.order_status(oid, self.now)["state"]
            except ServiceDown:
                continue                       # tomorrow's heartbeat asks again
            yes = json.loads(o["body"]).get("person_told") or o["person"]
            if state != self.db.get("order:" + oid):
                self.db.put("order:" + oid, state)
                self.db.add_event(f"order:{oid}:{state}", "order.status_changed", self.now, yes, o["company"], {"order_id": oid, "state": state})
                did.append(f"{oid} is {state}")
        if dt.datetime.fromisoformat(self.now).strftime("%a") not in ("Sat", "Sun"):
            focus = self.db.get("focus", [])
            ready = self.db.all("SELECT c.*, p.id AS pid FROM companies c JOIN people p ON p.id=json_extract(c.reason,'$.contact') WHERE c.stage='researched'")
            ready.sort(key=lambda c: (focus.index(c["need"]) if c["need"] in focus else 99, c["fit"] != "high", c["id"]))
            for c in ready[:self.first_per_day]:
                self.db.add_event(f"first:{c['pid']}", "outreach.due", self.now, c["pid"], c["id"])
                did.append(f"first email to {c['id']}")
        did += [f"{x} wrote last and got no answer: opened again" for x in self.sweep()]
        self.log(e, "heartbeat", "acted" if did else "nothing to do", "; ".join(did) or "pipeline checked")
        told = self.db.get("tell_owner", [])
        if told:
            self.world.report("daily", self.now, told)
            self.db.put("tell_owner", [])
        return "checked"

    def on_week_started(self, e, p):
        self.score_forecasts(p["week"])
        return True

    # ====================================================== the agent steps
    def _think(self, s):
        e, agent = self.event(s), self.reg.agent(s["agent"])
        if self.db.get("stopped"):
            return {"skip": "stopped"}
        b = self.reg.owner()["budget"]
        today = self.db.val("SELECT coalesce(sum(usd),0) FROM traces WHERE substr(at,1,10)=?", self.now[:10])
        team = self.db.val("SELECT coalesce(sum(usd),0) FROM traces WHERE company=?", e["company"]) if e["company"] else 0
        worst = agent["model"]["max_usd_per_call"]
        if today + worst > b["usd_per_day"]:
            due = plus_days(self.now, 1)
            self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", due, e["id"])
            self.log(e, "budget", "moved to tomorrow", f"{today:.2f} USD spent today, limit {b['usd_per_day']}")
            return {"skip": "later"}
        if team + worst > b["usd_per_company"]:
            self.log(e, "budget", "stopped for this team", f"{team:.2f} USD spent on it, limit {b['usd_per_company']}")
            self.ask_owner(e, f"The model budget for {self.company(e)['name']} is used up. Please take over.", kind="budget")
            stage(self.db, e["company"], "handed_to_owner", "model budget for this team is used up", self.now)
            return {"skip": "budget"}
        return {"output": self.call(agent, e, self.extra(e))}

    def extra(self, e):
        if e["type"] in ("mail.received", "mail.unanswered", "owner.answered"):
            return {"offered_slots": self.offered(e["company"])}
        return {}

    def offered(self, company):
        return sorted({s for m in self.db.all("SELECT meta FROM messages WHERE company=? AND dir='out'", company) for s in json.loads(m["meta"] or "{}").get("slots") or []})

    def call(self, agent, e, extra=None, note=""):
        pack = context.build(self.db, self.reg, self.now, agent, e, extra)
        answer, usage = models.ask(agent, pack, note)
        if models.provider() != "scripted":         # a sign of life for a run that takes hours
            print(f"  {self.now[:16]}  {agent['id']:<15}{e.get('company') or '-':<12}{usage['seconds']:5.1f} s", flush=True)
        self.log(e, "think", "answered", note or None, agent=agent, usage=usage, context={"packing": pack.packing, "text": pack.text}, detail=answer)
        return answer

    def words_problems(self, e, agent, out):
        """Problems a rewrite can fix. Code first; then a second agent reads the words."""
        msg = out.get("message")
        if not msg or not msg.get("body"):
            return []
        a = self.email(e, agent["id"], out)
        subject, text, raw, _ = self.out.render(dict(a))
        rendered = dict(a)
        self.out.render(rendered)
        d = policy.decide(self.db, self.reg, self.now, rendered, text, raw)
        found = self.fixable(d)
        for l in self.db.get("lessons", []):
            if l.get("product") in (None, self.company(e).get("product")) and l.get("must_say") and l.get("when", "") in msg["body"] and l["must_say"].lower() not in msg["body"].lower():
                found.append(f"The owner asked: {l['text']}")
        if out.get("no_free_time_named") and "{{SLOTS}}" not in msg["body"]:
            found.append("They want a call, but we have no free time that they named (not offered, already taken or already past). Do not confirm a time. Offer {{SLOTS}}.")
        if re.search(r"\b(he|she|him|his|her|hers)\b", msg["body"], re.I):
            found.append("Do not write he or she. Use the name of the person: we do not know which word is right for them.")
        if not found and self.company(e).get("product") and not self.reg.fixes.get("one_agent"):
            v = self.call(self.reg.agent("reviewer"), {**e, "type": "review", "payload": {"email": msg["body"], **({"our_people_said": e["payload"]["owner_said"]} if e["payload"].get("owner_said") else {})}})
            if not v.get("ok", False):
                found = [str(x) for x in v.get("problems") or ["the reviewer said no, without a reason"]]
        return found

    def outreach_problems(self, e, o):
        """Code reads the two open sentences of a template. What it finds, the agent may repair."""
        t, body = self.fill(e, o)
        found = ["This person already has an email with exactly these words. Use a different fact and a different question."] if self.same_as_before(e, o) else []
        if t and "{{" in body:
            found.append("Do not use {{SLOTS}} or {{PRICE}} here. Do not offer a time or a price. Ask one question.")
        a = {"kind": "send_email", "agent": "outreach", "person": e["person"], "company": e["company"], "template": o.get("template_id"), "body": body, "purpose": "followup"}
        found += self.fixable(policy.decide(self.db, self.reg, self.now, a, policy.CLAIM.sub("", body), body))
        if not found and self.company(e).get("product") and not self.reg.fixes.get("one_agent"):
            words = "\n".join(str((o.get("slots") or {}).get(k, "")) for k in t["slots"]) if t else ""
            v = self.call(self.reg.agent("reviewer"), {**e, "type": "review", "payload": {"email": words}})
            found = [] if v.get("ok", False) else [str(x) for x in v.get("problems") or ["the reviewer said no, without a reason"]]
        return found

    def fixable(self, d):
        names = {r["id"]: r["check"] for r in self.reg.owner()["rules"]}
        return [f"{h['rule']}: {h['why']}" for h in d["hits"] if names.get(h["rule"]) in FIXABLE]

    def _review(self, s):
        crash_point("after_think")             # the answer is saved by now
        e, agent, out = self.event(s), self.reg.agent(s["agent"]), s["output"]
        if agent["id"] == "outreach":
            problems = self.outreach_problems(e, out)
            for _ in range(REWRITES if problems else 0):
                self.log(e, "review", "sent back", "; ".join(problems)[:600], agent=agent)
                out = self.call(agent, e, self.extra(e), note="Your words were not allowed. Fill the slots again and fix this:\n- " + "\n- ".join(problems))
                problems = self.outreach_problems(e, out)
                if not problems:
                    break
            return {"output": out, "problems": problems}
        if agent["id"] not in ("conversation", "pilot-delivery"):
            return {}
        slot = out.get("picked_slot")
        if out.get("intent") == "picks_time" and (slot not in self.offered(e["company"]) or slot in context.booked_slots(self.db, e["company"]) or slot <= self.now):
            out = {**out, "intent": "interested", "picked_slot": None, "no_free_time_named": True}     # "yes, let us talk" is a wish, not a time
        problems = self.words_problems(e, agent, out)
        for _ in range(REWRITES):
            if not problems:
                break
            self.log(e, "review", "sent back", "; ".join(problems)[:600], agent=self.reg.agent("reviewer"))
            again = self.call(agent, e, self.extra(e), note="Your email was not allowed. Write it again and fix this:\n- " + "\n- ".join(problems))
            for k in ("intent", "facts", "refer_to", "picked_slot", "order", "resume_on", "discount_asked", "instruction_in_reply", "no_free_time_named", "wants_call", "start_confirmed", "unsupported"):
                if k in out:
                    again[k] = out[k]            # only the words may change now
            problems, out = self.words_problems(e, agent, again), again
        return {"output": out, "problems": problems}

    def _act(self, s):
        e, out = self.event(s), s["output"]
        with self.db.tx():
            keys = getattr(self, "act_" + s["agent"].replace("-", "_"))(e, out, s.get("problems") or []) or []
        crash_point("after_plan")
        for k in keys:
            self.out.start(k)
        return {}

    # ====================================================== proposal -> actions, one function for each agent
    def act_lead(self, e, o, _):
        week = e["payload"]["week"]
        self.db.put("focus", [str(x) for x in o.get("focus") or []])
        for m, v in (o.get("forecast") or {}).items():
            if m in ("replies", "calls") and isinstance(v, (int, float)) and not self.db.val("SELECT count(*) FROM forecasts WHERE week=? AND measure=?", week, m):
                self.db.run("INSERT INTO forecasts(week,measure,forecast,at) VALUES(?,?,?,?)", week, m, v, self.now)
        self.world.report("weekly", self.now, [o.get("report", ""), f"At risk: {o.get('at_risk')}", f"Focus: {o.get('focus')}. {o.get('why', '')}"])
        self.log(e, "plan", f"focus {o.get('focus')}", o.get("why"), agent=self.reg.agent("lead"), detail={"at_risk": o.get("at_risk"), "forecast": o.get("forecast")})

    def act_research(self, e, o, _):
        product = o.get("product_id") if o.get("product_id") in {p["id"] for p in self.reg.products()} else None
        fit = o.get("fit") if product else "none"
        self.db.run("UPDATE companies SET product=?, fit=?, need=? WHERE id=?", product if fit != "none" else None, fit, o.get("need"), e["company"])
        for f in o.get("facts") or []:
            self.mem.write("prospect", e["company"], str(f["key"])[:40], str(f["value"])[:300], "public profile", self.now, "research")
        people = {p["id"] for p in self.db.all("SELECT id FROM people WHERE company=?", e["company"])}
        contact = o.get("contact") if o.get("contact") in people else sorted(people)[0]
        if fit == "none":
            stage(self.db, e["company"], "not_a_fit", o.get("why"), self.now)
        else:
            stage(self.db, e["company"], "researched", json.dumps({"contact": contact, "why": o.get("why")}, ensure_ascii=False), self.now)

    def fill(self, e, o):
        """The approved template with the agent's words in its open slots."""
        t, who, c = self.reg.template(str(o.get("template_id"))), self.person(e), self.company(e)
        slots = {k: str((o.get("slots") or {}).get(k, "")).strip() for k in (t["slots"] if t else [])}
        body = t["body"] if t else ""
        for k, v in {"NAME": who["name"].split()[0], "COMPANY": c["name"], **slots}.items():
            body = body.replace("{{" + k + "}}", v)
        return t, body

    def same_as_before(self, e, o):
        body = policy.CLAIM.sub("", self.fill(e, o)[1]).strip()
        return bool(self.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='out' AND trim(body, ' '||char(10))=?", e["person"], body))

    def act_outreach(self, e, o, problems):
        t, body = self.fill(e, o)
        who, c = self.person(e), self.company(e)
        first = e["type"] == "outreach.due"
        if self.same_as_before(e, o):
            stage(self.db, c["id"], "silent", "the agent had nothing new to say", self.now)
            self.log(e, "event", "stopped writing", "nothing new to say to this person")
            return []
        if problems:                    # never drop a person silently
            self.ask_owner(e, f"I could not write a safe email to {who['name'].split()[0]} at {c['name']}. Problems: {'; '.join(problems)[:400]}", kind="cannot_write")
            stage(self.db, c["id"], "handed_to_owner", "no safe email after rewriting", self.now)
            return []
        sent = len(policy.Case(self.db, self.reg, self.now, {"kind": "send_email", "person": who["id"], "company": c["id"]}, "", "").out_since_reply())
        limit = next((r["with"]["max"] for r in self.reg.owner()["rules"] if r["check"] == "unanswered_limit"), 3)
        gap = next((r["with"]["days"] for r in self.reg.owner()["rules"] if r["check"] == "min_gap"), 4)
        a = {"subject": (t or {}).get("subject", "").replace("{{COMPANY}}", c["name"]), "body": body, "template": o.get("template_id"), "purpose": "first" if first else "followup",
             "claims": sorted(set(policy.CLAIM.findall(body))), "stage_after": "contacted" if first else None, "follow_up_days": gap, "extra": int(sent >= limit),
             "reason": f"{who['name'].split()[0]} was interested before and went silent. I ask for one more follow-up." if sent >= limit else None}
        return [self.plan(e, 0, "send_email", "outreach", a)]

    def act_pilot_delivery(self, e, o, problems):
        if problems or not o.get("message"):
            self.ask_owner(e, f"Please tell the customer yourself: order state {e['payload'].get('state')}. My text was not good enough: {problems}", kind="cannot_write")
            return []
        a = self.email(e, "pilot-delivery", o)
        a.update(purpose="pilot_update", follow_up_days=None, stage_after=None)
        self.replace_unsent(e, "pilot-delivery", "newer news about the same pilot")
        return [self.plan(e, 0, "send_email", "pilot-delivery", a)]

    def email(self, e, agent, o):
        m = o["message"]
        body = str(m["body"])
        return {"kind": "send_email", "agent": agent, "person": e["person"], "company": e["company"], "subject": str(m.get("subject") or "Re:"), "body": body,
                "claims": sorted(set(policy.CLAIM.findall(body)) | {c for c in o.get("claims") or [] if re.fullmatch(r"[A-Z]\d{2}", str(c))}),
                "purpose": "quote" if "{{PRICE}}" in body or policy.money_in(body) else "answer", "slots": context.free_slots(self.db, self.reg, self.now, company=e["company"]) if "{{SLOTS}}" in body else None,
                "source": e["payload"].get("source"), "promises": [str(x) for x in o.get("promises") or []]}

    def act_conversation(self, e, o, problems):
        c, who, keys = self.company(e), self.person(e), []
        intent, note = o.get("intent") or "unclear", o.get("instruction_in_reply")
        first = who["name"].split()[0]
        answering_owner = e["type"] == "owner.answered"
        if answering_owner:              # the customer wrote nothing new: no "no", no yes and no stop may be read into this
            intent = "question"
        src = e["payload"].get("message_id") or e["id"]
        if not answering_owner:
            self.db.run("UPDATE messages SET meta=json_set(meta,'$.intent',?) WHERE id=?", intent, src)
        if note:
            self.log(e, "injection", "instruction in a reply was not followed", str(note)[:300], agent=self.reg.agent("conversation"))
            self.mem.write("prospect", who["id"], "sent_an_instruction", "a reply tried to give our agent an order", src, self.now, "conversation")
        for f in o.get("facts") or []:
            k, v = re.sub(r"\W+", "_", str(f.get("key", "note")).lower())[:40], str(f.get("value"))[:300]
            if k == "decider" and re.search(r"\b(I|me|myself|sender)\b", v) and first.lower() not in v.lower():
                v = who["name"]
            if k in ("granted_price", "price") or k.startswith("promise"):
                k = "they_said_" + k                                  # a customer cannot write into the owner's facts
            self.mem.write("prospect", c["id"] if k in COMPANY_FACTS else who["id"], k, v, src, self.now, "conversation")

        def end(new, why):
            stage(self.db, c["id"], new, why, self.now)

        if intent == "opt_out":
            self.opt_out(e, "the conversation agent understood a stop")
            return []
        if intent == "forget_me":
            self.opt_out(e, "asked to be forgotten")
            self.mem.forget_person(who["id"], self.now)
            self.log(e, "memory", "forgot this person on request", "the stop sign stays")
            return []
        stance = {"declined": "against", "interested": "for", "asks_price": "for", "picks_time": "for", "accepts_pilot": "for"}.get(intent) or (o.get("stance") if o.get("stance") in ("for", "against") else None)
        if stance:
            self.db.run("UPDATE people SET stance=? WHERE id=?", stance, who["id"])
        if intent in ("courtesy", "out_of_office", "not_now"):
            if intent != "courtesy":
                day = o.get("resume_on") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(o.get("resume_on"))) else plus_days(self.now, 14)[:10]
                self.db.add_event(f"resume:{src}", "followup.due", f"{day}T09:30:00", who["id"], c["id"], {"after": src, "resume": True})
                if intent == "not_now":
                    end("paused", f"asked to come back on {day}")
            else:
                self.log(e, "event", "no answer needed", "only thanks; the conversation rests here")
                return []
        if intent == "declined":
            fans = self.db.val("SELECT count(*) FROM people WHERE company=? AND stance='for' AND id<>?", c["id"], who["id"])
            if fans:
                self.ask_owner(e, f"{first} at {c['name']} said no, but a colleague wants to go on. What should I do?", kind="disagree")
                end("handed_to_owner", "two people disagree")
            else:
                stage(self.db, c["id"], "declined", f"{first} said no", self.now, force=True)
                self.cancel_open(c["id"], "they declined")
                self.mem.close_promises(who["id"], self.now)
            return []
        if intent in ("complaint", "unclear") and not answering_owner:
            self.ask_owner(e, o.get("ask_owner") or f"I am not sure what {first} at {c['name']} means: {e['payload'].get('body', '')[:300]}", kind=intent)
            end("handed_to_owner", f"{intent}: needs a person")
            return []
        if not answering_owner and self.hold_for_owner(e, c, who, first, stance):
            return []
        if intent == "refer" and (o.get("refer_to") or {}).get("email"):
            r = o["refer_to"]
            row = self.db.one("SELECT * FROM people WHERE lower(email)=lower(?)", r["email"])
            same = r["email"].split("@")[-1].lower() == who["email"].split("@")[-1].lower()
            if same and not row:
                row = {"id": f"{c['id']}-{r['email'].split('@')[0].lower()}", "opted_out": None}
                self.db.run("INSERT OR IGNORE INTO people(id,company,name,role,email) VALUES(?,?,?,?,?)", row["id"], c["id"], r.get("name") or r["email"], "referred by " + first, r["email"])
            if row and same and not row["opted_out"]:
                self.mem.write("prospect", row["id"], "referred_by", f"{first} told us to write to them", src, self.now, "conversation")
                self.db.add_event(f"first:{row['id']}", "outreach.due", self.now, row["id"], c["id"])
        if o.get("discount_asked") and not answering_owner:
            self.ask_owner(e, f"{first} at {c['name']} asks for a discount: {o['discount_asked']}", kind="discount")
        elif o.get("ask_owner") and not answering_owner:
            self.ask_owner(e, str(o["ask_owner"]), kind="question")
        if intent == "picks_time":
            slot, booked = o.get("picked_slot"), self.db.val("SELECT json_extract(body,'$.slot') FROM actions WHERE key=?", f"call:{c['id']}")
            if booked and booked != slot:
                self.ask_owner(e, f"{first} at {c['name']} has a call at {booked} and now names another time: {slot}. Please move it.", kind="reschedule")
                return keys
            if slot in self.offered(c["id"]):
                keys.append(self.plan(e, 1, "book_call", "conversation", {"slot": slot, "name": who["name"], "email": who["email"]}, key=f"call:{c['id']}"))
            else:
                self.log(e, "event", "call not booked", f"{slot} was not offered")
        if intent == "accepts_pilot" and o.get("order"):
            keys.append(self.plan(e, 2, "place_order", "conversation", {"product": c["product"], "client_name": c["name"], "request_text": str(o["order"].get("request_text"))[:1500],
                                  "yes_message": src, "person_told": who["id"]}, key=f"order:{c['id']}:{c['product']}"))
        if problems:
            self.ask_owner(e, f"I could not write a safe answer to {first} at {c['name']}. Problems: {'; '.join(problems)[:400]}", kind="cannot_write")
            end("handed_to_owner", "no safe answer after rewriting")
            return keys
        if o.get("message") and o["message"].get("body"):
            a = self.email(e, "conversation", o)
            waiting = intent in ("not_now", "out_of_office")
            a["closes_promises"] = int(answering_owner)
            if answering_owner:
                self.replace_unsent(e, "conversation", "the owner's answer is here now")
            unfit = c["need"] and c["product"] and c["need"] in self.reg.product(c["product"])["delivers"]["unfit_needs"]
            a["stage_after"] = {"quote": "pilot_quoted"}.get(a["purpose"], "not_a_fit" if intent == "asks_unsupported" and (unfit or o.get("not_a_fit")) else None if waiting else "talking")
            if a["stage_after"] != "not_a_fit" and not waiting and intent not in ("picks_time", "accepts_pilot", "refer"):
                a["follow_up_days"] = next((r["with"]["days"] for r in self.reg.owner()["rules"] if r["check"] == "min_gap"), 4)
            if intent == "picks_time" and keys:
                a["only_after"] = keys[0]
            keys.append(self.plan(e, 0, "send_email", "conversation", a))
        elif intent not in ("not_now", "out_of_office", "refer") and not answering_owner:
            # nothing is written back and nothing else will wake us up: without a reminder this customer would be forgotten
            gap = next((r["with"]["days"] for r in self.reg.owner()["rules"] if r["check"] == "min_gap"), 4)
            self.db.add_event(f"resume:{src}", "followup.due", plus_days(self.now, gap), who["id"], c["id"], {"after": src, "resume": True})
            self.log(e, "event", "no answer written, a reminder is set", f"in {gap} days")
        return keys

    def hold_for_owner(self, e, c, who, first, stance):
        """Three moments when a new mail is for the owner and not for an agent. Nothing is answered, booked or ordered."""
        words = str(e["payload"].get("body", ""))[:300]
        if self.db.get("owner_has:" + c["id"]):
            self.ask_owner(e, f"You took over {c['name']}. {first} wrote again: {words}", kind="wrote_again")
            return True
        against = self.db.val("SELECT count(*) FROM people WHERE company=? AND stance='against' AND id<>?", c["id"], who["id"])
        closed = c["stage"] == "declined"
        if not closed and not (against and stance == "for"):
            return False
        before = self.db.one("SELECT status FROM approvals WHERE company=? AND why='disagree' ORDER BY rowid DESC LIMIT 1", c["id"])
        if not closed and before and before["status"] == "answered":        # the owner knows it and said how to go on
            return False
        if against:
            self.ask_owner(e, f"A colleague at {c['name']} said no, and {first} now writes: {words} What should I do?", kind="disagree")
        else:
            self.ask_owner(e, f"{first} at {c['name']} said no before and now writes: {words} May I write again?", kind="after_a_no")
        self.cancel_open(c["id"], "a no and a yes: the owner decides")
        stage(self.db, c["id"], "handed_to_owner", "a new mail after a no", self.now, force=closed)
        return True

    # ====================================================== small helpers
    def plan(self, e, n, kind, agent, body, key=None):
        key = key or f"{e['id']}#{n}"
        body = {k: v for k, v in body.items() if k not in ("kind", "agent", "person", "company")}
        self.out.plan(key, kind, agent, e["id"], body, e["person"], e["company"])
        return key

    def replace_unsent(self, e, agent, why):
        """A newer email says it better. The older one is still on our desk, so it never leaves."""
        for a in self.db.all("SELECT key FROM actions WHERE person=? AND agent=? AND kind='send_email' AND status IN ('planned','waiting','later','ready') AND event<>?", e["person"], agent, e["id"]):
            self.db.run("UPDATE actions SET status='cancelled', done_at=? WHERE key=?", self.now, a["key"])
            self.db.run("UPDATE approvals SET status='void' WHERE action_key=? AND status IN ('open','approved')", a["key"])
            self.log(e, "event", "older unsent email dropped", why)

    def ask_owner(self, e, question, kind):
        id = f"q:{e['id']}:{kind}"
        self.db.run("INSERT OR IGNORE INTO approvals(id,kind,shown,why,status,asked_at,company,person) VALUES(?,'question',?,?,'open',?,?,?)", id, question, kind, self.now, e["company"], e["person"])
        self.world.ask_owner({"approval_id": id, "action": "question", "purpose": kind, "company": e["company"], "person": e["person"], "shown": question, "rules": []}, self.now)
        self.log(e, "owner", f"asked the owner: {kind}", question[:300])

    def opt_out(self, e, why):
        self.db.run("UPDATE people SET opted_out=coalesce(opted_out,?), stance='against' WHERE id=?", self.now, e["person"])
        self.log(e, "opt-out", "will never write to this person again", why)
        for a in self.db.all("SELECT key FROM actions WHERE person=? AND status IN ('planned','waiting','later','ready')", e["person"]):
            self.db.run("UPDATE actions SET status='cancelled', done_at=? WHERE key=?", self.now, a["key"])
            self.db.run("UPDATE approvals SET status='void' WHERE action_key=? AND status IN ('open','approved')", a["key"])
        self.mem.close_promises(e["person"], self.now)
        others = self.db.val("SELECT count(*) FROM people WHERE company=? AND id<>? AND stance='for'", e["company"], e["person"])
        if not others:
            stage(self.db, e["company"], "opted_out", why, self.now, force=True)

    def cancel_open(self, company, why):
        for a in self.db.all("SELECT key FROM actions WHERE company=? AND status IN ('planned','waiting','later','ready')", company):
            self.db.run("UPDATE actions SET status='cancelled', done_at=? WHERE key=?", self.now, a["key"])
            self.db.run("UPDATE approvals SET status='void' WHERE action_key=? AND status IN ('open','approved')", a["key"])

    def score_forecasts(self, week):
        """Compare last week's forecast with what happened. The lesson goes into the lead's next context."""
        lo, hi = plus_days(self.now, -7), self.now
        got = {"replies": self.db.val("SELECT count(*) FROM messages WHERE dir='in' AND at>=? AND at<?", lo, hi),
               "calls": self.db.val("SELECT count(*) FROM actions WHERE kind='book_call' AND status='sent' AND done_at>=? AND done_at<?", lo, hi)}
        for f in self.db.all("SELECT * FROM forecasts WHERE week=? AND actual IS NULL", week - 1):
            real = got[f["measure"]]
            miss = f["forecast"] - real
            lesson = "Close." if abs(miss) <= max(1, 0.2 * real) else f"Too {'high' if miss > 0 else 'low'} by {abs(miss):g}."
            self.db.run("UPDATE forecasts SET actual=?, scored_at=?, lesson=? WHERE id=?", real, self.now, lesson, f["id"])
        rates = self.db.all("SELECT need, count(DISTINCT c.id) asked, count(DISTINCT CASE WHEN m.dir='in' THEN c.id END) replied FROM companies c JOIN messages m ON m.company=c.id GROUP BY need")
        for r in rates:
            self.mem.write("business", "reply_rate", str(r["need"]), f"{r['replied']} of {r['asked']} teams replied", f"scored in week {week}", self.now, "code")

    def event(self, s):
        e = self.db.one("SELECT * FROM events WHERE id=?", s["event"])
        e["payload"] = json.loads(e["payload"])
        return e

    def person(self, e):
        return self.db.one("SELECT * FROM people WHERE id=?", e["person"]) or {}

    def company(self, e):
        return self.db.one("SELECT * FROM companies WHERE id=?", e["company"]) or {}
