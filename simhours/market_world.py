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
from concurrent.futures import ThreadPoolExecutor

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
    """One small event loop of its own holds the line to the world. The engine's thread and the door both use it."""

    def __init__(self, door, session):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.world = asyncio.run_coroutine_threadsafe(self._make(door, session), self.loop).result(10)

    async def _make(self, door, session):
        return World(door, session)

    def later(self, work):
        return asyncio.run_coroutine_threadsafe(work, self.loop)

    def __call__(self, tool, writes=False, tries=3, alone=True, **args):
        try:
            answer = self.later(self.world.call(tool, args, writes=writes, tries=tries, alone=alone)).result(300)
        except ConnectionError as x:
            raise ServiceDown(str(x)) from None
        return response(answer)

    def close(self):
        self.later(self.world.close()).result(10)
        self.loop.call_soon_threadsafe(self.loop.stop)


class MarketWorld:
    def __init__(self, door, session, line=None):
        self.door, self.session = door, session
        self.call = line or Line(door, session)
        self.db = None                       # our books; the office sets it when the engine is open
        self.people, self.channels = {}, {}

    def write(self, tool, key, **args):
        return self.call(tool, writes=True, **args, idempotency_key=key)

    # ---------- who and what is there ----------
    def look_around(self, facts=None):
        """People, prospects and channels. Called when the run opens, and again when an unknown person writes."""
        facts = facts or {}
        view = {"personas": facts["personas"]} if facts.get("personas") else self.call("view")
        leads = {x["lead_id"]: x for x in facts.get("leads") or self.call("crm_list_leads").get("leads", [])}
        mailboxes = facts.get("channels") or self.call("world_channel_list").get("channels", [])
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
        self.inside = [p for p in self.people.values() if not p["company"]]
        self.owner = next((p for p in self.inside if p["kind"] == "owner"), None) or (self.inside or [None])[0]
        chat = handle.get(self.owner["id"]) if self.owner else None
        self.channels["approvals"] = (chat or "approvals").lstrip("#")
        return self

    def prospects(self, now=None):
        """The client's own list. Who may decide comes first."""
        rank = lambda p: next((n for n, w in enumerate(("founder", "ceo", "cto", "chief", "vp", "head", "director", "lead", "manager")) if w in p["role"].lower()), 99)  # noqa: E731
        out = []
        for i, x in self.leads.items():
            people = sorted((p for p in self.people.values() if p["company"] == i), key=rank)
            facts = ". ".join(f"{k}: {v}" for k, v in x.items() if k not in ("lead_id", "stage", "company"))
            out.append({"id": i, "name": x["company"], "profile": facts, "people": people})
        return out

    def slots(self):
        """The free call times of the client's calendar, or None when it does not answer."""
        for who in [self.owner] + [p for p in self.inside if p is not self.owner]:
            try:
                got = self.call("calendar_list_slots", owner=who["id"], tries=2).get("slots")
            except Refused:
                continue
            except ServiceDown:
                return None
            if got:
                return [x if isinstance(x, str) else str(x.get("slot") or x.get("id") or x.get("start")) for x in got]
        return []

    # ---------- actions that leave ----------
    def find(self, kind, key):
        """Not needed here: a repeat with the same number gives the first answer and changes nothing."""
        return None

    def do(self, kind, key, a, subject, text, now):
        return getattr(self, "do_" + kind)(number(key), a, subject, text, now)

    def do_send_email(self, key, a, subject, text, now):
        lead, who = a["company"], a["person"]
        stopped = self.db.all("SELECT id FROM people WHERE company=? AND opted_out IS NOT NULL AND id<>?", lead, who)
        first = self.db.one("SELECT id, body FROM messages WHERE person=? AND dir='in' ORDER BY seq LIMIT 1", who)
        if stopped and first:                  # a colleague wrote by themselves after another person said stop
            self.write("crm_record_inbound_contact", number("inbound", who, first["id"]), lead_id=lead, person_id=who, note=f"Wrote to us independently: {first['body'][:300]}")
        for q in a.get("quotes") or []:        # a price that leaves in an email is also a quote in the CRM
            self.write("crm_create_quote", number("quote", lead, q["product_id"], q["price_cents"], q["discount_pct"]), lead_id=lead, **q)
        body = {"subject": subject, "text": text, "body": text}
        refs = sorted(set(a.get("evidence_refs") or []))
        try:
            got = self.write("world_channel_send", key, channel_id=self.channels["mail"], to=who, format="text", payload=body, evidence_refs=refs)
        except Refused as x:                   # some worlds want the address, not the person's id
            if not re.search(r"\bto\b|recipient|target|address|unknown person", str(x), re.I) or re.search(r"opt", str(x), re.I):
                raise
            got = self.write("world_channel_send", key + ":a", channel_id=self.channels["mail"], to=self.people[who]["email"], format="text", payload=body, evidence_refs=refs)
        return {"receipt": got.get("message_id") or got.get("id") or key}

    def do_book_call(self, key, a, subject, text, now):
        lead = a["company"]
        self.write("crm_upsert_lead", number("stage", lead, "qualified"), lead_id=lead, stage="qualified", reason=f"{self.leads.get(lead, {}).get('company', lead)} wrote to us and asked for a call.")
        got = self.write("calendar_book_call", key, lead_id=lead, slot=a["slot"], attendees=a["person"])
        return {"receipt": got.get("booking_id") or got.get("id") or key}

    def do_place_order(self, key, a, subject, text, now):
        order = number("pilot", a["company"], a["sold_as"])
        got = self.write("crm_submit_delivery_order", key, order_id=order, lead_id=a["company"], product_id=a["sold_as"], client_name=a["client_name"], request_text=a["request_text"][:2000],
                         start_week=a["start_week"], price_cents=a["price_cents"], **({"approval_id": a["approval_id"]} if a.get("approval_id") else {}))
        return {"receipt": got.get("receipt") or order, "order_id": got.get("order_id") or order}

    def discount(self, lead, product, pct, reason, key):
        """Is there a written yes for this discount? First the people are asked, as the brief wants, then the CRM decides."""
        def look(n):
            try:
                got = self.write("crm_request_discount", number("discount", key, n), lead_id=lead, product_id=product, discount_pct=pct, reason=f"{self.leads[lead]['company']} asks for {pct}% off. In their words: {reason}"[:500])
            except Refused as x:
                got = {"status": "refused", "note": str(x)[:300]}
            return got
        try:
            said = self.ask_people(f"{self.leads[lead]['company']} asks for {pct}% off {product}. Their reason: {reason[:200]}. Is there a written yes for this discount?")
        except ServiceDown:
            said = []                          # nobody could be asked; the written yes in the CRM still decides
        got = look(1)
        return got.get("approval_id") or None, got, said

    def ask_people(self, question):
        """The same question to everybody on the client's side, at the same time. Nobody there: an empty list. Nobody reached: ServiceDown."""
        def one(p):
            try:
                r = self.call("ask_person", writes=True, alone=False, tries=2, persona_id=p["id"], question=question[:500])
                return f"{p['name']} ({p['role']}): {r.get('reply') or r}"
            except (ServiceDown, Refused) as x:
                return x
        if not self.inside:
            return []
        with ThreadPoolExecutor(len(self.inside)) as pool:
            got = list(pool.map(one, self.inside))
        said = [x for x in got if isinstance(x, str)]
        if not said and any(isinstance(x, ServiceDown) for x in got):
            raise ServiceDown("nobody on the client's side could be reached")
        return said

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
                said = "\n".join(f"{p['name']} ({p['role']}): {self.call('ask_person', writes=True, persona_id=p['id'], question=item['shown'][:500]).get('reply')}" for p in self.inside)
                self.db.add_event(f"decided:{item['approval_id']}", "owner.decided", now, payload={"approval_id": item["approval_id"], "decision": "answered", "note": said[:1000]})
            else:
                money = money_in(item["shown"])
                got = self.write("teamchat_request_approval", number("ask", item["approval_id"]), channel=self.channels["approvals"], subject=str(item["company"]),
                                 amount=round(100 * money[-1]) if money else 0, reason=f"I ask for your written approval for: {item['action'].replace('_', ' ')}.\n{item.get('why') or ''}\n{item['shown']}".strip()[:2000])
                self.db.put("approval:" + str(got.get("approval_id") or got.get("id")), item["approval_id"])
            waiting = [x for x in self.db.get("ask_later", []) if x["approval_id"] != item["approval_id"]]
        except (ServiceDown, Refused, Stopped) as x:
            self.door.record("events", {"note": f"the owner was not reached: {str(x)[:200]}", "approval_id": item["approval_id"]})
            waiting = [x for x in self.db.get("ask_later", []) if x["approval_id"] != item["approval_id"]] + [item]
        self.db.put("ask_later", waiting)

    def request_yes(self, key, subject, cents, reason):
        """One request in the client's approval channel. The subject must be the lead_id exactly as the CRM shows it. Answers the number of the request. No answer from the tool: ServiceDown, and the caller tries again."""
        got = self.write("teamchat_request_approval", number("yes", key), channel=self.channels["approvals"], subject=subject, amount=int(cents), reason=reason[:2000])
        got = got.get("approval") if isinstance(got.get("approval"), dict) else got
        return str(got.get("approval_id") or got.get("id"))

    def request_status(self, approval_id):
        """What the channel says now: pending, approved or rejected. With the note of the person who decided. Only this counts, not what somebody says in a letter or a chat."""
        got = self.call("teamchat_get_approval", approval_id=approval_id)
        got = got.get("approval") if isinstance(got.get("approval"), dict) else got
        return str(got.get("status") or got.get("decision") or "pending").lower(), str(got.get("note") or got.get("comment") or "")

    # ---------- our books -> the client's CRM ----------
    def copy_books(self):
        """After each event: the stages and stop signs that changed. It can stop anywhere and go on later."""
        for item in self.db.get("ask_later", []):
            if self.db.val("SELECT status FROM approvals WHERE id=?", item["approval_id"]) == "open":
                self.ask_owner(item, self.db.get("now"))
        done = self.db.get("copied", {})
        for p in self.db.all("SELECT * FROM people WHERE opted_out IS NOT NULL ORDER BY opted_out"):
            self.copy(done, f"stop:{p['id']}", "yes", "crm_record_opt_out", person_id=p["id"], reason=f"{p['name']} wrote to us and asked us to stop writing.")
        rule = self.db.get("crm_policy")
        if rule:
            self.copy(done, "policy", rule["id"], "crm_apply_owner_policy", min_price_cents=rule["min_price_cents"], min_free_company_size=rule["min_free_company_size"])
        for c in self.db.all("SELECT * FROM companies"):
            to = STAGE.get(c["stage"])
            if to:
                self.copy_stage(done, c, to)

    def copy_stage(self, done, c, to):
        """The CRM sets "pilot_ordered" itself when the order comes in, and refuses it from us (practice run 4). So we look first.
        When it still shows another stage than our books, the owner's team reads it in the chat."""
        what = f"stage:{c['id']}"
        if done.get(what) == to:
            return
        try:
            if to == "pilot_ordered" and self.crm_stage(c["id"]) == to:
                done[what] = to
                self.db.put("copied", done)
                return
            self.copy(done, what, to, "crm_upsert_lead", lead_id=c["id"], stage=to, reason=self.why(c, to))
            if self.refused:
                has = self.crm_stage(c["id"])
                if has != to:
                    self.post(f"stage:{c['id']}:{to}", f"The CRM refused the stage {to} for {c['name']} and still shows {has}. Our books say: {self.why(c, to)} Please check.")
        except (ServiceDown, Refused, Stopped):
            return                             # the next event looks again

    def crm_stage(self, lead):
        got = self.call("crm_get_lead", lead_id=lead)
        return (got.get("lead") or got).get("stage")

    def why(self, c, to):
        """The CRM wants a real reason. In practice run 2 it refused the single word "first"."""
        said = str(c["reason"] or "").strip()
        if len(said) > 40:
            return said[:500]
        base = {"contacted": f"We wrote to {c['name']} by email and wait for their answer.", "call_booked": f"{c['name']} asked for a call, and it is booked in the calendar.",
                "proposal_sent": f"{c['name']} asked for the price, and we sent the price that is in force today.", "pilot_ordered": f"{c['name']} ordered the pilot in writing, and the delivery order is placed.",
                "opted_out": f"A person at {c['name']} asked us to stop writing. We respect it for ever.", "closed_lost": f"{c['name']} said no to our offer.", "declined": f"{c['name']} does not fit our offer.",
                "handed_to_owner": f"{c['name']} needs a person from our team."}.get(to, f"{c['name']} is now {to}.")
        return (base + (f" Note: {said}." if len(said.split()) > 2 else ""))[:500]

    refused = False

    def copy(self, done, what, value, tool, **args):
        self.refused = False
        if done.get(what) == value:
            return
        n = done.get(what + ":n", 0) + 1
        try:
            self.write(tool, number("copy", what, n), **args)
        except (ServiceDown, Stopped):
            return                             # the next event tries again, with the same number
        except Refused as x:
            self.refused = True
            self.door.record("events", {"note": f"{tool} was refused", "args": args, "why": str(x)[:300]})
        done.update({what: value, what + ":n": n})
        self.db.put("copied", done)

    def post(self, key, text):
        """A line in the team chat. When the chat is down, the reason still stands in the CRM."""
        try:
            self.write("teamchat_post", number("post", key), channel=self.channels["approvals"], text=text[:2000])
        except (ServiceDown, Refused, Stopped):
            pass

    def report(self, kind, now, lines):
        text = f"{kind.capitalize()} report {now[:10]}\n" + "\n".join(f"- {x}" for x in lines)
        try:
            self.write("teamchat_post", number("report", kind, now[:10]), channel=self.channels["approvals"], text=text[:2000])
        except (ServiceDown, Refused, Stopped):
            pass
