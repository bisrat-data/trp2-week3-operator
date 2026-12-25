"""Actions that leave the building: emails, booked calls and pilot orders. Each happens exactly once.

One small LangGraph graph per action, saved after every step under the thread name "action:<key>":

    check ──act/tell──> perform ──> END
      ├──wait──> ask the owner ──> [pause, maybe for days] ──> approval ──> check again
      ├──later─> END (an alarm brings it back)
      └──never─> END (blocked)

How "exactly once" works (the v2 fix for interim scenario 1):
  1. the key is fixed BEFORE anything happens (event id + number of the action);
  2. "sending" is written to the disk before the send;
  3. after a crash we first ask the mailbox "do you already have number X?", and only then send.
"""
import datetime as dt
import hashlib
import json
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from operator_agent import context, policy, trace
from operator_agent.memory import Memory

_counts = {}


def crash_point(name):
    """For tests: CRASH_AT=after_send:3 kills the process the third time it passes this point. Like pulling the plug."""
    plan = os.environ.get("CRASH_AT", "")
    if plan.startswith(name + ":"):
        _counts[name] = _counts.get(name, 0) + 1
        if _counts[name] == int(plan.split(":")[1]):
            print(f"CRASH: process {os.getpid()} killed at {name}", flush=True)
            os._exit(137)


class ServiceDown(Exception):
    """A service failed or gave no clear answer. The action may or may not have happened."""


class Refused(Exception):
    """A service understood us and said no. Asking the same thing again gives the same no."""


class S(TypedDict, total=False):
    key: str
    next: str


class Outward:
    def __init__(self, db, reg, world, saver):
        self.db, self.reg, self.world = db, reg, world
        g = StateGraph(S)
        for name in ("check", "ask", "approval", "perform"):
            g.add_node(name, getattr(self, "_" + name))
        g.add_edge(START, "check")
        go = lambda s: s["next"]  # noqa: E731
        g.add_conditional_edges("check", go, {"perform": "perform", "ask": "ask", "stop": END})
        g.add_edge("ask", "approval")
        g.add_conditional_edges("approval", go, {"check": "check", "stop": END})
        g.add_edge("perform", END)
        self.graph = g.compile(checkpointer=saver)
        self.now = None

    # ---------- entry points ----------
    def plan(self, key, kind, agent, event, body, person=None, company=None):
        """Write the intention down. The same key twice is one action."""
        self.db.run("INSERT OR IGNORE INTO actions(key,kind,person,company,agent,event,body,status,created_at,seq) "
                    "VALUES(?,?,?,?,?,?,?,'planned',?,?)", key, kind, person, company, agent, event,
                    json.dumps(body, ensure_ascii=False), self.now, self.db.next_seq())

    def start(self, key):
        """Begin, or continue after a crash from the last saved step."""
        cfg = {"configurable": {"thread_id": "action:" + key}}
        state = self.graph.get_state(cfg)
        if state.next and state.next != ("approval",):
            self.graph.invoke(None, cfg, durability="sync")
        elif not state.next:
            self.graph.invoke({"key": key}, cfg, durability="sync")

    def wake(self, key):
        """The owner answered. The answer itself is read from the database, not from this call."""
        cfg = {"configurable": {"thread_id": "action:" + key}}
        if self.graph.get_state(cfg).next == ("approval",):
            self.graph.invoke(Command(resume="look in the approvals table"), cfg, durability="sync")
        else:
            self.start(key)

    # ---------- helpers ----------
    def load(self, key):
        row = self.db.one("SELECT * FROM actions WHERE key=?", key)
        return row, {**json.loads(row["body"]), "kind": row["kind"], "person": row["person"], "company": row["company"], "agent": row["agent"]}

    def render(self, a):
        """(subject, text that leaves, text with claim ids, versions). Prices and call times are filled in HERE, now."""
        company = self.db.one("SELECT * FROM companies WHERE id=?", a["company"]) or {}
        pid = a.get("product") or company.get("product")
        product = self.reg.product(pid) if pid else None
        if a["kind"] == "place_order":
            raw = json.dumps({k: a[k] for k in ("client_name", "request_text", "product") if k in a}, ensure_ascii=False)
            raw += f"\nPrice: {product['offer']['price']:g} {product['offer']['currency']}"
        elif a["kind"] == "book_call":
            raw = f"Call with {a.get('name')} ({company.get('name')}) at {a['slot']}"
        else:
            raw = a["body"]
        filled = []
        if product and "{{PRICE}}" in raw:
            granted = self.db.val("SELECT value FROM memory WHERE scope='business' AND subject=? AND key='granted_price' AND "
                                  "replaced_by IS NULL AND forgotten_at IS NULL", a["company"])
            price = f"{float(granted) if granted else context.price_now(self.db, self.reg, product):g} {product['offer']['currency']}"
            raw = raw.replace("{{PRICE}}", price)
            filled.append(price)
        if "{{SLOTS}}" in raw:
            text = " or ".join(context.slot_words(self.db, s) for s in a.get("slots") or [])
            raw = raw.replace("{{SLOTS}}", text + ("" if self.db.get("slot_names") else " (Nairobi time)"))
            filled.append(text)
        a["filled"] = " ".join(filled)
        versions = {"owner": self.reg.owner()["version"], **({product["id"]: product["version"]} if product else {})}
        return a.get("subject", ""), policy.CLAIM.sub("", raw), raw, versions

    @staticmethod
    def fingerprint(subject, text):
        """An approval is for these exact words. One changed letter or price needs a new yes."""
        return hashlib.sha256(f"{subject}\n{text}".encode()).hexdigest()[:16]

    def approval_for(self, key, fp):
        return self.db.one("SELECT * FROM approvals WHERE action_key=? AND fingerprint=? AND status='approved'", key, fp)

    def set(self, key, status, decision=None, **more):
        d = decision or {}
        self.db.run("UPDATE actions SET status=?, tier=coalesce(?,tier), rules=coalesce(?,rules), done_at=? WHERE key=?",
                    status, d.get("tier"), policy.as_json(d) if d else None, self.now, key)
        for k, v in more.items():
            self.db.run(f"UPDATE actions SET {k}=? WHERE key=?", v, key)

    def say(self, row, step, action, reason, detail=None):
        trace.write(self.db, self.now, step, event={"id": row["event"], "type": self.db.val("SELECT type FROM events WHERE id=?", row["event"])}, action=action, reason=reason,
                    detail=detail, person=row["person"], company=row["company"])

    # ---------- the steps ----------
    def _check(self, s):
        row, a = self.load(s["key"])
        if row["status"] in ("sent", "blocked", "refused", "cancelled"):
            return {"next": "stop"}
        if row["status"] == "sending":                   # it may already be out: _perform looks in the mailbox first
            return {"next": "perform"}
        if a.get("only_after"):                          # "the call is in the calendar" may leave only when it is
            first = self.db.val("SELECT status FROM actions WHERE key=?", a["only_after"])
            if first in ("blocked", "refused", "cancelled"):
                self.set(s["key"], "cancelled")
                self.say(row, "policy", "dropped", f"the action it speaks about is {first}")
                return {"next": "stop"}
            if first != "sent":
                due = (dt.datetime.fromisoformat(self.now) + dt.timedelta(hours=1)).isoformat()
                self.set(s["key"], "later")
                self.db.add_event(f"retry:{s['key']}:{due}", "action.retry", due, row["person"], row["company"], {"key": s["key"]})
                return {"next": "stop"}
        if a.get("slots") and self.db.get("world_slots") is None:     # written yesterday, leaves today: is each time still free, and not in the next hours?
            soon = (dt.datetime.fromisoformat(self.now) + dt.timedelta(hours=12)).isoformat()
            if any(x < soon or x in context.booked_slots(self.db, row["company"]) for x in a["slots"]):
                a["slots"] = context.free_slots(self.db, self.reg, self.now, company=row["company"])
                self.db.run("UPDATE actions SET body=json_set(body,'$.slots',json(?)) WHERE key=?", json.dumps(a["slots"]), s["key"])
        subject, text, raw, versions = self.render(a)
        fp = self.fingerprint(subject, text)
        d = policy.decide(self.db, self.reg, self.now, a, text, raw, approved=bool(self.approval_for(s["key"], fp)))
        why = "; ".join(f"{h['rule']}: {h['why']}" for h in d["hits"]) or "no rule objects"
        with self.db.tx():
            self.say(row, "policy", f"{a['kind']} -> {d['tier']}", why, {"key": s["key"], "versions": versions})
            if d["tier"] == "never":
                if d["hits"][0]["rule"] == "KILL":
                    self.set(s["key"], "planned")        # not lost: the owner's resume brings it back
                else:
                    self.set(s["key"], "blocked", d)
                return {"next": "stop"}
            if d["tier"] == "later":
                self.set(s["key"], "later", d)
                self.db.add_event(f"retry:{s['key']}:{d['until']}", "action.retry", d["until"], row["person"], row["company"], {"key": s["key"]})
                return {"next": "stop"}
            self.set(s["key"], "waiting" if d["tier"] == "wait" else "ready", d, versions=json.dumps(versions))
        return {"next": "ask" if d["tier"] == "wait" else "perform"}

    def _ask(self, s):
        """Put it on the owner's desk: the exact words, the rule that stopped it, and what happens on yes and no."""
        row, a = self.load(s["key"])
        subject, text, _, versions = self.render(a)
        fp = self.fingerprint(subject, text)
        waits = [h for h in json.loads(row["rules"] or "[]") if h["tier"] == "wait"]
        with self.db.tx():
            self.db.run("UPDATE approvals SET status='void' WHERE action_key=? AND fingerprint<>? AND status IN ('open','approved')", s["key"], fp)
            self.db.run("INSERT OR IGNORE INTO approvals(id,action_key,kind,shown,fingerprint,why,rules,status,asked_at,company,person) "
                        "VALUES(?,?,'action',?,?,?,?,'open',?,?,?)", f"ok:{s['key']}:{fp}", s["key"], f"{subject}\n\n{text}".strip(), fp,
                        a.get("reason") or "; ".join(h["why"] for h in waits), json.dumps([h["rule"] for h in waits]), self.now, row["company"], row["person"])
        self.world.ask_owner({"approval_id": f"ok:{s['key']}:{fp}", "action": a["kind"], "purpose": a.get("purpose"), "company": row["company"],
                              "person": row["person"], "shown": f"{subject}\n\n{text}".strip(), "rules": [h["rule"] for h in waits],
                              "why": a.get("reason"), "versions": versions, "on_yes": "it runs exactly as shown", "on_no": "it is dropped"}, self.now)
        return {}

    def _approval(self, s):
        interrupt({"waiting_for": "owner", "key": s["key"]})      # nothing before this line: on resume the step starts again
        row, a = self.load(s["key"])
        last = self.db.one("SELECT * FROM approvals WHERE action_key=? ORDER BY asked_at DESC, rowid DESC LIMIT 1", s["key"])
        if last["status"] == "refused":
            self.set(s["key"], "refused")
            self.say(row, "owner", "refused", last["note"])
            return {"next": "stop"}
        if last["status"] == "approved" and last["edited"]:
            subject, _, text = last["edited"].partition("\n\n")
            a.update(subject=subject, body=text)
            keep = {k: v for k, v in a.items() if k not in ("kind", "person", "company", "agent", "filled")}
            self.db.run("UPDATE actions SET body=? WHERE key=?", json.dumps(keep, ensure_ascii=False), s["key"])
            self.db.run("UPDATE approvals SET fingerprint=? WHERE id=?", self.fingerprint(subject, self.render(a)[1]), last["id"])
        return {"next": "check"}       # the world may have changed while we waited: look at every rule again

    def _perform(self, s):
        row, a = self.load(s["key"])
        if row["status"] == "sent":
            return {}
        key, safe, receipt = s["key"], self.reg.fixes["note_before_send"], None
        subject, text, raw, versions = self.render(a)
        try:
            if safe and row["status"] == "sending":              # we were here before a crash or an outage
                receipt = self.world.find(row["kind"], key)
                self.say(row, "recovery", "found it, not sent again" if receipt else "not there, sending now", "an earlier try did not finish")
            if not receipt:
                ok = bool(self.approval_for(key, self.fingerprint(subject, text)))
                d = policy.decide(self.db, self.reg, self.now, a, text, raw, approved=ok)
                if d["tier"] not in ("act", "tell"):             # last look, a moment before the door
                    final = d["tier"] == "never" and d["hits"][0]["rule"] != "KILL"
                    self.set(key, "blocked" if final else "planned", d if final else None)
                    self.say(row, "policy", f"stopped at the door -> {d['tier']}", "; ".join(h["why"] for h in d["hits"]))
                    return {}
                if safe:
                    self.db.run("UPDATE actions SET status='sending' WHERE key=?", key)
                crash_point("before_send")
                use = key if safe else f"{key}:{os.getpid()}"    # v1 fault: a new number after each restart
                receipt = self.world.do(row["kind"], use, a, subject, text, self.now)
        except ServiceDown as x:
            self.down(row, key, x)
            return {}
        except Refused as x:                                     # for example: the slot is taken, or the mail service knows a stop sign that we do not
            with self.db.tx():
                self.set(key, "blocked")
                self.say(row, "policy", "the service refused it", str(x)[:300])
                self.db.put("tell_owner", self.db.get("tell_owner", []) + [f"{self.now[:16]} {row['kind']} for {row['company']} was refused: {str(x)[:150]}"])
            return {}
        crash_point("after_send")
        with self.db.tx():
            self.set(key, "sent", versions=json.dumps(versions), receipt=json.dumps(receipt))
            tier = json.loads(row["rules"] or "[]")
            self.say(row, "done", a["kind"], a.get("reason") or a.get("purpose"), {"key": key, "receipt": receipt, "versions": versions,
                     "claims": sorted(set(policy.CLAIM.findall(raw)) | set(a.get("claims") or [])), "text": f"{subject}\n\n{text}"})
            if any(h["tier"] == "tell" for h in tier):
                self.db.put("tell_owner", self.db.get("tell_owner", []) + [f"{self.now[:16]} {a['kind']} {a.get('purpose', '')} {row['company']}"])
            self._after(row, a, key, subject, text, raw, receipt)
        return {}

    def down(self, row, key, x):
        """The service does not answer. Do not guess: leave the note "sending" and look again in an hour."""
        due = (dt.datetime.fromisoformat(self.now) + dt.timedelta(hours=1)).isoformat()
        with self.db.tx():
            self.db.add_event(f"retry:{key}:{due}", "action.retry", due, row["person"], row["company"], {"key": key})
            self.say(row, "outage", "service is down, will look again in one hour", str(x)[:200])

    def _after(self, row, a, key, subject, text, raw, receipt):
        """What our own books say after it happened. Same transaction as the 'sent' note."""
        db, mem = self.db, Memory(self.db)
        if row["kind"] == "send_email":
            meta = {k: a.get(k) for k in ("purpose", "template", "slots", "claims") if a.get(k)}
            db.run("INSERT OR IGNORE INTO messages(id,person,company,dir,at,subject,body,meta,seq) VALUES(?,?,?,'out',?,?,?,?,?)",
                   "out:" + key, row["person"], row["company"], self.now, subject, text, json.dumps(meta), db.next_seq())
            for p in a.get("promises") or []:
                mem.promise(row["person"], p, "out:" + key, self.now, row["agent"])
            if a.get("closes_promises"):
                mem.close_promises(row["person"], self.now)
            if a.get("stage_after"):
                stage(db, row["company"], a["stage_after"], a.get("reason") or a.get("purpose"), self.now)
            if a.get("follow_up_days"):
                due = (dt.datetime.fromisoformat(self.now) + dt.timedelta(days=a["follow_up_days"])).isoformat()
                db.add_event(f"followup:{key}", "followup.due", due, row["person"], row["company"], {"after": "out:" + key})
        elif row["kind"] == "book_call":
            stage(db, row["company"], "call_booked", f"call at {a['slot']}", self.now)
        elif row["kind"] == "place_order":
            stage(db, row["company"], "pilot_ordered", f"order {receipt.get('order_id')}", self.now)


RANK = {"found": 0, "researched": 1, "contacted": 2, "silent": 2, "paused": 2, "talking": 3, "handed_to_owner": 3, "call_booked": 4,
        "pilot_quoted": 4, "pilot_ordered": 6, "pilot_live": 7, "pilot_failed": 7}
ENDS = {"declined", "opted_out", "not_a_fit"}


def stage(db, company, new, reason, now, force=False):
    """Move a company on the pipeline board. A small step back never hides a bigger result."""
    old = db.val("SELECT stage FROM companies WHERE id=?", company)
    if old == new or (not force and new in RANK and old in RANK and RANK[new] < RANK[old] and old not in ("silent", "paused", "handed_to_owner")):
        return
    if old in ENDS and new in RANK and RANK[new] < 3 and not force:
        return
    db.run("UPDATE companies SET stage=?, reason=?, since=? WHERE id=?", new, reason, now, company)
    trace.write(db, now, "stage", action=f"{old} -> {new}", reason=reason, company=company)
