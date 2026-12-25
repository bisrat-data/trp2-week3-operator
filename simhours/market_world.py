"""Sim Hours' tools in the shape that our engine uses: find, do, order_status, ask_owner, report, prospects.

The engine keeps the books and decides. This file only carries: it turns one decided action into the right tool call,
and it copies the state of our books (stages, stop signs) into the client's CRM. Every write has its own fixed number
(idempotency_key), so the same write sent twice is one write.
"""
import asyncio
import hashlib
import json
import re
import threading

from operator_agent.outward import Refused, ServiceDown
from operator_agent.policy import money_in
from simhours.world import Stopped, World

STAGE = {"found": None, "researched": None, "contacted": "contacted", "silent": None, "paused": None, "talking": "contacted", "handed_to_owner": "handed_to_owner",
         "call_booked": "call_booked", "pilot_quoted": "proposal_sent", "pilot_ordered": "pilot_ordered", "pilot_live": "pilot_ordered", "pilot_failed": "handed_to_owner",
         "declined": "closed_lost", "not_a_fit": "declined", "opted_out": "opted_out"}
DOWN = re.compile(r"unavailable|outage|timeout|timed out|rate.?limit|too many|temporar|try again|\b50[0-9]\b|\b429\b", re.I)


def number(*parts):
    """The fixed number of a write: readable, and never longer than the tool allows."""
    text = ":".join(str(p) for p in parts)
    return text if len(text) <= 180 else text[:140] + ":" + hashlib.sha256(text.encode()).hexdigest()[:24]


def response(answer):
    """{ok, data: {response}, error} -> the response. A no is an exception, and we know which kind of no it is."""
    if not isinstance(answer, dict):
        return {"text": str(answer)}
    data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
    inner = data.get("response", data)
    failed = answer.get("error") or (inner.get("error") if isinstance(inner, dict) else None) or (answer.get("ok") is False and "refused")
    if failed:
        words = failed if isinstance(failed, str) else json.dumps(failed, ensure_ascii=False)
        raise (ServiceDown if DOWN.search(words) else Refused)(words[:400])
    return inner


class Line:
    """Calls from the engine's thread go through one small event loop of their own."""

    def __init__(self, world):
        self.world, self.loop = world, asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()

    def __call__(self, tool, writes=False, tries=4, **args):
        try:
            answer = asyncio.run_coroutine_threadsafe(self.world.call(tool, args, writes=writes, tries=tries), self.loop).result(300)
        except ConnectionError as x:
            raise ServiceDown(str(x)) from None
        return response(answer)


class MarketWorld:
    def __init__(self, door, session, line=None):
        self.door, self.session = door, session
        self.call = line or Line(World(door, session))
        self.db = None                       # our books; the office sets it when the engine is open
        self.people, self.channels = {}, {}

    def write(self, tool, key, **args):
        return self.call(tool, writes=True, **args, idempotency_key=key)

    # ---------- who and what is there ----------
    def look_around(self):
        """People, prospects and channels. Called when the run opens, and again when an unknown person writes."""
        view = self.call("view")
        leads = {x["lead_id"]: x for x in self.call("crm_list_leads").get("leads", [])}
        mailboxes = self.call("world_channel_list").get("channels", [])
        own = [c for c in mailboxes if str(c.get("owner", "")).startswith("component:") and c.get("mode") == "direct"]
        handle = {c["owner"].removeprefix("person:"): c.get("handle") for c in mailboxes if str(c.get("owner", "")).startswith("person:")}
        self.people = {}
        for p in view.get("personas", []):
            name, _, rest = p["display_name"].partition(" · ")
            role, _, company = rest.rpartition(", ")
            lead = next((i for i, x in leads.items() if x["company"].lower() == company.lower()), None) or next((i for i in leads if p["id"].startswith(i + "_")), None)
            self.people[p["id"]] = {"id": p["id"], "name": name, "role": role or rest, "company": lead, "kind": p.get("role", ""), "email": handle.get(p["id"]) or p["id"]}
        self.leads = leads
        self.channels = {"mail": next((c["id"] for c in own if "email" in c["kind"]), None)}
        self.owner = next((p for p in self.people.values() if p["kind"] == "owner"), None)
        chat = handle.get(self.owner["id"]) if self.owner else None
        self.channels["approvals"] = (chat or "approvals").lstrip("#")
        return self

    def prospects(self, now):
        self.look_around()
        out = []
        for i, x in self.leads.items():
            people = [p for p in self.people.values() if p["company"] == i]
            if people:
                facts = ", ".join(f"{k}: {v}" for k, v in x.items() if k not in ("lead_id", "stage", "company"))
                out.append({"id": i, "name": x["company"], "profile": facts, "people": people})
        return out

    # ---------- actions that leave ----------
    def find(self, kind, key):
        """Not needed here: a repeat with the same number gives the first answer and changes nothing."""
        return None

    def do(self, kind, key, a, subject, text, now):
        return getattr(self, "do_" + kind)(number(key), a, subject, text, now)

    def do_send_email(self, key, a, subject, text, now):
        got = self.write("world_channel_send", key, channel_id=self.channels["mail"], to=a["person"], format="text", payload={"subject": subject, "text": text},
                         evidence_refs=a.get("evidence_refs") or [])
        return {"receipt": got.get("message_id") or got.get("id") or key}

    def do_book_call(self, key, a, subject, text, now):
        lead = a["company"]
        self.write("crm_upsert_lead", number("stage", lead, "qualified"), lead_id=lead, stage="qualified", reason="They picked a time for a call.")
        got = self.write("calendar_book_call", key, lead_id=lead, slot=a["slot"], attendees=a["person"])
        return {"receipt": got.get("booking_id") or got.get("id") or key}

    def do_place_order(self, key, a, subject, text, now):
        order = number("pilot", a["company"])
        got = self.write("crm_submit_delivery_order", key, order_id=order, lead_id=a["company"], product_id=a["product"], client_name=a["client_name"], request_text=a["request_text"][:2000],
                         start_week=a.get("start_week") or "next free week", price_cents=a["price_cents"], **({"approval_id": a["approval_id"]} if a.get("approval_id") else {}))
        return {"receipt": got.get("receipt") or order, "order_id": got.get("order_id") or order}

    def order_status(self, order_id, now):
        got = self.call("crm_get_delivery_order", order_id=order_id)
        got = got.get("order", got)
        return {"state": str(got.get("status") or got.get("state") or "unknown")}

    # ---------- the owner ----------
    def ask_owner(self, item, now):
        """An action needs a written yes: an approval request, the answer comes later as a letter. A question is asked at once.
        When the line is down the item stays on a list and `copy_books` asks again."""
        try:
            if item["action"] == "question":
                got = self.call("ask_person", writes=True, persona_id=self.owner["id"], question=item["shown"][:500])
                said = next((got[k] for k in ("answer", "text", "reply", "message") if isinstance(got.get(k), str)), json.dumps(got, ensure_ascii=False))
                self.db.add_event(f"decided:{item['approval_id']}", "owner.decided", now, payload={"approval_id": item["approval_id"], "decision": "answered", "note": said[:1000]})
            else:
                money = money_in(item["shown"])
                got = self.write("teamchat_request_approval", number("ask", item["approval_id"]), channel=self.channels["approvals"], subject=f"{item['action']} {item['company']}",
                                 amount=round(100 * money[-1]) if money else 0, reason=f"{item.get('why') or ''}\n{item['shown']}".strip()[:2000])
                self.db.put("approval:" + str(got.get("approval_id") or got.get("id")), item["approval_id"])
            waiting = [x for x in self.db.get("ask_later", []) if x["approval_id"] != item["approval_id"]]
        except (ServiceDown, Refused, Stopped) as x:
            self.door.record("events", {"note": f"the owner was not reached: {str(x)[:200]}", "approval_id": item["approval_id"]})
            waiting = [x for x in self.db.get("ask_later", []) if x["approval_id"] != item["approval_id"]] + [item]
        self.db.put("ask_later", waiting)

    # ---------- our books -> the client's CRM ----------
    def copy_books(self):
        """After each event: the stages and stop signs that changed. It can stop anywhere and go on later."""
        for item in self.db.get("ask_later", []):
            if self.db.val("SELECT status FROM approvals WHERE id=?", item["approval_id"]) == "open":
                self.ask_owner(item, self.db.get("now"))
        done = self.db.get("copied", {})
        for p in self.db.all("SELECT * FROM people WHERE opted_out IS NOT NULL ORDER BY opted_out"):
            self.copy(done, f"stop:{p['id']}", "yes", "crm_record_opt_out", person_id=p["id"], reason="Asked us to stop writing.")
        for c in self.db.all("SELECT * FROM companies"):
            to = STAGE.get(c["stage"])
            if to:
                self.copy(done, f"stage:{c['id']}", to, "crm_upsert_lead", lead_id=c["id"], stage=to, reason=str(c["reason"] or c["stage"])[:500])

    def copy(self, done, what, value, tool, **args):
        if done.get(what) == value:
            return
        n = done.get(what + ":n", 0) + 1
        try:
            self.write(tool, number("copy", what, n), **args)
        except (ServiceDown, Stopped):
            return                             # the next event tries again, with the same number
        except Refused as x:
            self.door.record("events", {"note": f"{tool} was refused", "args": args, "why": str(x)[:300]})
        done.update({what: value, what + ":n": n})
        self.db.put("copied", done)

    def report(self, kind, now, lines):
        text = f"{kind.capitalize()} report {now[:10]}\n" + "\n".join(f"- {x}" for x in lines)
        try:
            self.write("teamchat_post", number("report", kind, now[:10]), channel=self.channels["approvals"], text=text[:2000])
        except (ServiceDown, Refused, Stopped):
            pass
