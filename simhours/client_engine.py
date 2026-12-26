"""The same engine, with the sales steps of a client in Sim Hours.

What stays: the loop, the queue, the rules in code, once-only actions, memory, the traces, the reviewer.
What differs: a client has a CRM, a calendar with fixed times, public list prices and a discount desk. So after one
letter the agent may book, order, quote or hand over at once. Every sentence about what was done is written by code
from the receipt, so an email never says "booked" when nothing was booked.
"""
import datetime as dt
import json
import re

from operator_agent import context, policy, trace
from operator_agent.engine import Engine, plus_days
from operator_agent.outward import Outward, Refused, ServiceDown, stage
from simhours import client

NO = ("reject", "rejected", "refused", "denied", "declined")
# A no that says "this needs no approval" was given without seeing the rule that asks for it. It stays a no; we may ask once more.
MISREAD = re.compile(r"(?:\bnot|n't|\bno)\s+(?:need|require)s?\b[^.]*\bapprov|\bno\s+approval\b[^.]*\b(?:needed|required|necessary)|\bapprov\w*\b[^.]*\bnot\s+(?:needed|required|necessary)", re.I)
LETTERS = "('mail.received','mail.unanswered','owner.decided','owner.answered','owner.changed','discount.asked','start.asked','yes.wanted','chat.message','order.status_changed')"
DELIVERED, LIVE, FAILED = {"delivered", "completed", "complete", "done"}, {"live"}, {"failed", "rejected", "cancelled", "canceled"}
PRICE = re.compile(r"\{\{PRICE(?::([a-z0-9._-]+))?\}\}")


def unsigned(body):
    """Without the greeting at the end: code signs each email in one way."""
    parts = body.rstrip().split("\n\n")
    while len(parts) > 1 and len(parts[-1]) < 160 and "?" not in parts[-1] and re.search(r"^((best|kind|warm)( regards| wishes)?|regards|sincerely|thank you|thanks)\s*,|\bAI (agent|assistant)\b", parts[-1], re.I):
        parts.pop()
    return "\n\n".join(parts)


def without_call_promise(body):
    body = re.sub(r"(?i)[^.?!\n]*\b(?:set up|arrange|schedule|organi[sz]e|book|confirm)\b[^.?!\n{]*\bcall\b[^.?!\n{]*[.?!]", "", body)
    return re.sub(r"\n{3,}", "\n\n", body)


def day_of(s):
    m = re.search(r"\bd(\d+)\b", s.replace("-", " "))
    return int(m.group(1)) if m else None


def slot_name(s):
    """p-d3-1000 -> day 3 at 10:00. A real date is written as a date."""
    m = re.search(r"d(\d+)-(\d\d)(\d\d)$", s)
    if m:
        return f"day {m.group(1)} at {m.group(2)}:{m.group(3)}"
    try:
        return f"{dt.datetime.fromisoformat(s.replace('Z', '+00:00')):%a %d %b %H:%M}"
    except ValueError:
        return s


class ClientOutward(Outward):
    def money(self, company, entry):
        """(price, discount) that this company gets now: the registry price, or less with a written yes."""
        d = (self.db.get("discounts") or {}).get(f"{company}:{entry['offer']['sold_as']}")
        full = entry["offer"]["price"]
        if d and entry["id"] == d["entry"]:
            return round(full * (100 - d["pct"]) / 100, 2), d
        return full, None

    def render(self, a):
        company = self.db.one("SELECT * FROM companies WHERE id=?", a["company"]) or {}
        if a["kind"] == "place_order":
            entry = self.reg.product(a["product"])
            price, d = self.money(a["company"], entry)
            a.update(sold_as=entry["offer"]["sold_as"], price_cents=round(price * 100), approval_id=(d or {}).get("approval_id") or self.yes_for(a["company"]) or self.written_yes(a))
            raw = f"{a['client_name']} orders {entry['name']}, start {a['start_week']}. {a['request_text']}\nPrice: {price:g} USD"
            return "", raw, raw, {entry["id"]: entry["version"], "owner": self.reg.owner()["version"]}
        if a["kind"] == "send_email":
            quotes, priced, claims, told = {}, [], {}, {}

            def fill(m):
                entry = self.reg.product(m.group(1) or company["product"])
                price, d = self.money(a["company"], entry)
                priced.append(price)
                told[entry["id"]] = price
                quotes[entry["offer"]["sold_as"]] = {"product_id": entry["offer"]["sold_as"], "price_cents": round(price * 100), "discount_pct": (d or {}).get("pct", 0), "approval_id": (d or {}).get("approval_id") or self.yes_for(a["company"])}
                return f"${price:,.0f}" if price == int(price) else f"${price:,.2f}"
            if a.get("purpose") == "followup":
                a["body"] = self.with_new_price(a)
            if a.get("purpose") in ("answer", "quote") and self.reg.owner()["signs_as"] not in a["body"]:
                a["body"] = a["body"].rstrip() + "\n\n" + self.reg.owner()["signs_as"]
            a["body"] = PRICE.sub(fill, a["body"]).replace("{{CALL}}", self.done_words(f"call:{a['company']}", "call")).replace("{{ORDER}}", self.done_words(a.get("order_key"), "order"))
            for p in self.reg.products()[:1]:
                claims = {c["id"]: c.get("ref") for c in p["claims"]}
            named = set(policy.CLAIM.findall(a["body"])) | set(a.get("claims") or [])
            a.update(told=told, quotes=list(quotes.values()), evidence_refs=sorted({claims[i] for i in named if claims.get(i)}))
            subject, text, raw, versions = super().render(a)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            done = self.done_words(f"call:{a['company']}", "call") + " " + self.done_words(a.get("order_key"), "order")
            numbers, priced = re.findall(r"\d[\d,.]*", done + " " + self.reg.owner()["signs_as"]), priced + policy.money_in(done)
            a.update(priced=priced, filled=" ".join([a.get("filled") or "", *(f"{p:g} {p:,.0f}" for p in priced), *numbers]))
            return subject, text, raw, versions
        return super().render(a)

    def yes_for(self, company):
        yes = self.db.get("yes:" + company) or {}
        return yes.get("id") or "" if yes.get("status") == "approved" else ""

    def with_new_price(self, a):
        """A reminder to somebody who heard an old price also names the price of today."""
        now = {i: self.money(a["company"], self.reg.product(i))[0] for i in self.db.get("told:" + a["company"]) or {}}
        new = [i for i, p in (self.db.get("told:" + a["company"]) or {}).items() if p != now[i]]
        if not new or "{{PRICE:" in a["body"]:
            return a["body"]
        lines = " ".join(f"The price has changed since then: {self.reg.product(i)['name']} ({self.reg.product(i)['offer']['price_name']}) now costs {{{{PRICE:{i}}}}}." for i in new)
        first, _, rest = a["body"].rpartition("\n\n")
        return f"{first}\n\n{lines}\n\n{rest}"

    def written_yes(self, a):
        """When an order needed a yes, the CRM wants the client's own number of that yes."""
        for r in self.db.all("SELECT k, v FROM kv WHERE k LIKE 'approval:%'"):
            if self.db.val("SELECT count(*) FROM approvals WHERE id=? AND status='approved' AND company=? AND action_key LIKE 'order:%'", json.loads(r["v"]), a["company"]):
                return r["k"].removeprefix("approval:")

    def _perform(self, s):
        out, row = super()._perform(s), self.db.one("SELECT * FROM actions WHERE key=?", s["key"])
        if row["kind"] == "book_call" and row["status"] == "blocked":          # the time was taken: look for the next free one
            self.db.add_event(f"callwish:{row['key']}", "call.wanted", self.now, row["person"], row["company"], {})
        return out

    def _after(self, row, a, key, subject, text, raw, receipt):
        super()._after(row, a, key, subject, text, raw, receipt)
        if a.get("told"):
            self.db.put("told:" + row["company"], {**(self.db.get("told:" + row["company"]) or {}), **a["told"]})
        told = self.db.val("SELECT status FROM actions WHERE key=?", f"{row['event']}#0")
        if row["kind"] in ("book_call", "place_order") and told == "sent" and not a.get("told_by"):     # the answer had to say "I will confirm it": now confirm
            self.db.add_event(f"confirm:{key}", "confirm.due", self.now, row["person"], row["company"], {"what": "{{CALL}}" if row["kind"] == "book_call" else "{{ORDER}}", "key": key})

    def done_words(self, key, what):
        """What really happened, from our books. Not from the model."""
        row = key and self.db.one("SELECT * FROM actions WHERE (key=? OR key LIKE ?) ORDER BY seq DESC LIMIT 1", key, key + "~%")
        if not row:
            return "I will confirm the time of your call as soon as our calendar allows it." if what == "call" else ""
        body = json.loads(row["body"])
        if what == "call":
            return f"Your call is booked: {context.slot_words(self.db, body['slot'])}." if row["status"] == "sent" else "I will confirm the time of your call as soon as our calendar allows it."
        entry = self.reg.product(body["product"])
        price, _ = self.money(row["company"], entry)
        return f"Your order for {entry['name']} is placed: ${price:,.0f}, {'start' if body.get('start_confirmed') else 'requested start'} {body['start_week']}." if row["status"] == "sent" else "Your order is with our team, and I will confirm it to you."


class ClientEngine(Engine):
    OUT = ClientOutward
    TRY_AGAIN_HOURS = 0                         # the clock of Sim Hours jumps; an hour may never come
    ORDER = f"CASE WHEN type IN {LETTERS} THEN 0 WHEN type='action.retry' THEN 1 ELSE 2 END, due_at, seq"      # who wrote to us goes first

    # ---------- the start ----------
    def add_prospects(self, prospects):
        first = self.reg.products()[0]["offer"]["sold_as"]
        with self.db.tx():
            for c in prospects:
                contact = c["people"][0]["id"] if c["people"] else None
                self.db.run("INSERT OR IGNORE INTO companies(id,name,stage,reason,product,fit,need,profile,since) VALUES(?,?,'researched',?,?,'high','any',?,?)", c["id"], c["name"],
                            json.dumps({"contact": contact, "why": "on the client's list"}), first, c["profile"], self.now)
                for p in c["people"]:
                    self.db.run("INSERT OR IGNORE INTO people(id,company,name,role,email) VALUES(?,?,?,?,?)", p["id"], c["id"], p["name"], p["role"], p["email"])
                if contact:
                    self.db.add_event(f"first:{contact}", "outreach.due", self.now, contact, c["id"])

    # ---------- first email and reminder: an approved text, no model needed ----------
    def on_outreach_due(self, e, p):
        c, who = self.company(e), self.person(e)
        if who["opted_out"] or c["stage"] != "researched" or self.db.val("SELECT count(*) FROM messages WHERE company=?", c["id"]):
            self.log(e, "event", "skipped", "we are already in touch")
            return "skipped"
        return self.write_from_template(e, "first-client", "first")

    def on_followup_due(self, e, p):
        go = super().on_followup_due(e, p)
        return self.write_from_template(e, "followup-client", "followup") if go is True else go

    def write_from_template(self, e, id, purpose):
        if purpose == "followup" and self.colleague_stopped(e):
            return "a colleague asked us to stop: no reminder"
        if self.must_wait(e["company"]):
            self.log(e, "event", "skipped", "the owner's written yes is missing for this company")
            return "skipped"
        if purpose == "followup" and self.db.get("tried_orders:" + str(e["person"])):
            return "this letter gave orders to the AI: no reminder"
        if self.db.val("SELECT count(*) FROM events WHERE type='mail.received' AND status<>'done' AND company=?", e["company"]):
            self.log(e, "event", "skipped", "they wrote to us, and that letter is not answered yet")      # it may be a stop
            return "skipped"
        o = {"template_id": id, "slots": {}}
        if self.same_as_before(e, o):
            stage(self.db, e["company"], "silent", "a reminder was already sent", self.now)      # quiet is not lost: the CRM keeps the stage
            return "nothing new to say"
        with self.db.tx():
            keys = self.act_outreach(e, o, [])
        for k in keys:
            self.out.start(k)
        return purpose

    def look_at_calendar(self):
        free = self.world.slots()
        if free is not None:
            free = sorted(free, key=lambda s: (day_of(s) is None, day_of(s) or 0, s))       # the first day first: "this week" got day 12 in graded run 1
            self.db.put("world_slots", free)
            self.db.put("slot_names", {s: slot_name(s) for s in {*free, *(self.db.get("slot_names") or {})}})
        elif self.db.get("world_slots") is None:
            self.db.put("world_slots", [])
            self.db.put("slot_names", {})

    # ---------- letters ----------
    def extra(self, e):
        return {**self._extra(e), **self.settled(e)}

    def settled(self, e):
        """After the owner's yes, each later step for this company knows it. Our people may still repeat the rule when we ask them about the start week."""
        ask = self.db.get("yes:" + str(e["company"])) or {}
        if ask.get("status") != "approved" or e["payload"].get("written_yes"):
            return {}
        return {"written_yes": f"The owner has approved this company in writing (request {ask.get('id')}). When our people say that it needs an approval, that is already done."}

    def _extra(self, e):
        if e["type"] in ("mail.received", "mail.unanswered", "owner.answered"):
            free = self.look_ahead(context.free_slots(self.db, self.reg, self.now, n=50, company=e["company"]))[:5]
            named = self.amounts(e)
            if self.call_of(e["company"]) or e["payload"].get("wants_call"):
                return {**named, "call": "Code books the call and adds the time to your email. Do not offer a time and do not ask about a time."}
            return {**named, "free_call_times": {s: context.slot_words(self.db, s) for s in free}}
        return {}

    def amounts(self, e):
        """The agent never sees our prices as numbers. So code says if an amount in the letter is right; in graded run 1 the agent "corrected" a right price."""
        ours = {self.out.money(e["company"], p)[0]: p for p in self.reg.products()}
        p = e["payload"]                       # an answer from our people carries only the id of the letter; in graded runs 3 and 4 a right price was "corrected" there
        letter = self.db.val("SELECT body FROM messages WHERE id=? AND dir='in'", p.get("message_id") or e["id"])
        found = dict.fromkeys(policy.money_in(f"{p.get('body') or ''}\n{letter or ''}"))
        return {"amounts_in_letter": {f"${x:,.0f}": f"right: today's price of {ours[x]['name']}, {ours[x]['offer']['price_name']}" if x in ours else "not one of our prices today" for x in found}} if found else {}

    def call_of(self, company):
        return self.db.val("SELECT count(*) FROM actions WHERE kind='book_call' AND company=? AND status NOT IN ('blocked','cancelled')", company)

    def look_ahead(self, free):
        """Free times from today on; day numbers count from the first day. In practice run 3 an email on day 3 offered day 1."""
        return [s for s in free if day_of(s) is None or day_of(s) > self.week_day()]

    def offered(self, company):
        return context.free_slots(self.db, self.reg, self.now, n=50)

    def hold_for_owner(self, e, c, who, first, stance):
        return False                           # the client's rule: a colleague who writes independently gets an answer

    def _review(self, s):
        e, out = self.event(s), dict(s["output"])
        if s["agent"] == "conversation":
            if self.must_wait(e["company"], out) or self.price_open(e, out) or self.start_open(e, out):
                return {"output": out, "problems": []}      # nothing is sent yet: first our people are asked about the start week
            if e["payload"].get("wants_call"):
                out["wants_call"] = True
            if out.get("wants_call") and not out.get("message"):
                out["message"] = {"subject": "Re: your message", "body": f"Hello {self.person(e)['name'].split()[0]},\n\nThank you for your message."}
        return super()._review({**s, "output": out})

    def valid_order(self, o):
        order = o.get("order") or {}
        entry = next((p for p in self.reg.products() if p["id"] == order.get("product_id")), None) or next((p for p in self.reg.products() if p["offer"]["sold_as"] == order.get("product_id")), None)
        return entry if order and o.get("intent") == "accepts_pilot" else None

    def email(self, e, agent, o):
        """A number that our own people said (a week, a limit) may stand in the answer to that question."""
        weeks = re.findall(r"\bweek[- ]\d+", "\n".join(self.db.get("client_rules", [])), re.I)
        body, called = unsigned(str(o["message"]["body"])), o.get("wants_call") or self.call_of(e["company"])
        ahead = self.look_ahead(context.free_slots(self.db, self.reg, self.now, n=50, company=e["company"]))[:2]
        if called or not ahead:                # an email never offers times next to "your call is booked", and never a time that is over
            body = re.sub(r"[^.?!\n]*\{\{SLOTS\}\}[^.?!\n]*[.?!]?", "", body)
        if called:                             # "we will set up the call" next to "your call is booked" sounds as if nobody knows
            body = without_call_promise(body)
        for word, wanted in (("{{CALL}}", o.get("wants_call")), ("{{ORDER}}", self.valid_order(o))):
            body = body.replace(word, "").rstrip() + (f"\n\n{word}" if wanted else "")
        o = {**o, "message": {**o["message"], "body": body}}
        made = super().email(e, agent, o)
        if made.get("slots") is not None:
            made["slots"] = ahead
        return {**made, "said": "\n".join([str(e["payload"].get("owner_said") or ""), *weeks])}

    def price_open(self, e, o):
        """The entry they want to order, when we told them a lower price before. They must agree to today's price first."""
        entry = self.valid_order(o)
        if not entry or self.db.val("SELECT count(*) FROM actions WHERE key=?", self.order_key(e["company"], entry)):
            return None
        told = (self.db.get("told:" + e["company"]) or {}).get(entry["id"])
        return entry if told is not None and told < self.out.money(e["company"], entry)[0] else None

    def start_open(self, e, o):
        """The week that our people must still be asked about, or None. The client's brief: check before a pilot start date is committed."""
        entry = self.valid_order(o)
        if not entry or self.db.val("SELECT count(*) FROM actions WHERE key=?", self.order_key(e["company"], entry)):
            return None
        return None if e["payload"].get("start_check") else self.wanted_week(o)

    def order_key(self, company, entry):
        return f"order:{company}:{entry['offer']['sold_as']}"

    def wanted_week(self, o):
        return str(o["order"].get("start_week") or "").strip() or "week-" + str(self.week() + 1)

    def act_conversation(self, e, o, problems):
        c, who, keys = self.company(e), self.person(e), []
        intent, first = o.get("intent") or "unclear", who["name"].split()[0]
        again = e["type"] == "owner.answered" and not e["payload"].get("held")
        src, words = e["payload"].get("message_id") or e["id"], str(e["payload"].get("body", ""))[:300]
        if not again:
            self.db.run("UPDATE messages SET meta=json_set(meta,'$.intent',?) WHERE id=?", intent, src)
        if o.get("instruction_in_reply"):
            self.db.put("tried_orders:" + who["id"], True)
            self.log(e, "injection", "instruction in a letter was not followed", str(o["instruction_in_reply"])[:300], agent=self.reg.agent("conversation"))
        for f in o.get("facts") or []:
            k = re.sub(r"\W+", "_", str(f.get("key", "note")).lower())[:40]
            self.mem.write("prospect", c["id"], "they_said_" + k if "price" in k or k.startswith("promise") else k, str(f.get("value"))[:300], src, self.now, "conversation")

        def end(new, why, force=False):
            stage(self.db, c["id"], new, why[:400], self.now, force=force)

        if not again:
            if intent in ("opt_out", "forget_me"):
                self.opt_out(e, "asked us to stop writing")
                return []
            if intent == "courtesy":
                return []
            if intent == "declined":
                self.db.run("UPDATE people SET stance='against' WHERE id=?", who["id"])
                self.cancel_open(c["id"], "they declined")
                end("declined", f"{first} said no: {words}", force=True)
                return []
            if intent not in ("complaint", "unclear") and self.must_wait(c["id"], o):
                self.hold(e, o, src)
                return []
            if intent in ("complaint", "unclear") or problems:
                why = f"{first} at {c['name']} wrote: {words}" + (f" Our answer was not safe to send: {'; '.join(problems)[:200]}" if problems else " This needs a person.")
                self.world.post(f"hand:{src}", why)
                end("handed_to_owner", why, force=True)
                if problems:
                    o = {**o, "message": None}
                if intent in ("complaint", "unclear"):
                    return []
            if intent in ("not_now", "out_of_office"):
                day = o.get("resume_on") if re.fullmatch(r"\d{4}-\d\d-\d\d", str(o.get("resume_on"))) else plus_days(self.now, 7)[:10]
                self.db.add_event(f"resume:{src}", "followup.due", f"{day}T09:30:00", who["id"], c["id"], {"after": src, "resume": True})
            if o.get("discount_pct") or intent == "asks_discount":
                self.db.add_event(f"discount:{src}", "discount.asked", self.now, who["id"], c["id"], {"pct": o.get("discount_pct"), "reason": o.get("discount_reason") or words, "product": o.get("discount_product"), "body": words})
                return []
            if o.get("ask_owner") and not o.get("message"):
                self.ask_owner(e, f"{first} at {c['name']} wrote: \"{words}\" {o['ask_owner']}", kind="question")
                return []
        entry = self.valid_order(o)
        if o.get("wants_call") and not self.db.val("SELECT count(*) FROM actions WHERE key=?", f"call:{c['id']}"):
            free = self.offered(c["id"])
            slot = o.get("picked_slot") if o.get("picked_slot") in free else self.best_slot(free)
            if slot:
                keys.append(self.plan(e, 1, "book_call", "conversation", {"slot": slot, "name": who["name"], "reason": f"{first} asked for a call"}, key=f"call:{c['id']}"))
            else:
                self.db.add_event(f"callwish:{c['id']}", "call.wanted", self.now, who["id"], c["id"], {})
        if self.price_open(e, o):
            o = {**o, "message": {"subject": "Re: your order", "body": f"Hello {first},\n\nThank you for your order. One thing has changed since we told you the price: {entry['name']} now costs {{{{PRICE:{entry['id']}}}}}. May I place the order at this price?"}, "order": None}
            keys.append(self.plan(e, 0, "send_email", "conversation", {**self.email(e, "conversation", o), "purpose": "quote", "stage_after": "pilot_quoted", "follow_up_days": 4}))
            return keys
        order_key, week = None, self.start_open(e, o)
        if week:
            self.db.add_event(f"start:{src}", "start.asked", self.now, who["id"], c["id"], {"week": week, "product": entry["id"], "message_id": src, "wants_call": bool(o.get("wants_call")),
                              "request_text": str(o["order"].get("request_text") or words)[:1500], "body": words})
            return keys
        checked = e["payload"].get("start_check")
        if entry and checked and re.sub(r"\D", "", self.wanted_week(o)) != re.sub(r"\D", "", checked):
            entry = None                       # another week than the one we asked about: the customer must agree first
        if entry:
            order_key = self.order_key(c["id"], entry)
            week = checked or self.wanted_week(o)
            sure = bool(checked and o.get("start_confirmed"))
            if checked and not sure:
                self.world.post(f"start:{src}", f"{c['name']} ordered {entry['name']} and asks to start in {week}. Nobody confirmed that week to me. Please confirm it or tell me another one.")
            keys.append(self.plan(e, 2, "place_order", "conversation", {"product": entry["id"], "client_name": c["name"], "request_text": str(o["order"].get("request_text") or words)[:1500],
                                  "start_week": week, "start_confirmed": sure, "start_check": f"start:{src}", "yes_message": src, "person_told": who["id"], "order_key": order_key}, key=order_key))
        if (o.get("message") or {}).get("body") and not (problems and again):
            a = self.email(e, "conversation", o)
            a["purpose"] = "quote" if PRICE.search(a["body"]) else "answer"
            a.update(order_key=order_key, stage_after={"quote": "pilot_quoted"}.get(a["purpose"], "talking"))
            if intent == "asks_unsupported":
                a["stage_after"] = None
            elif not entry and not o.get("wants_call") and intent not in ("not_now", "out_of_office") and not self.colleague_stopped(e):
                a["follow_up_days"] = 4
            keys.append(self.plan(e, 0, "send_email", "conversation", a))
        elif again and not keys and not problems:       # our people said nothing useful and the agent stays silent: a person must answer
            self.world.post(f"hand:{src}", f"{first} at {c['name']} still waits for an answer: {e['payload'].get('question') or words}"[:600])
            end("handed_to_owner", f"{first} asked something that I could not answer: {e['payload'].get('question') or words}", force=True)
        elif problems and again:
            self.world.post(f"hand:{src}", f"{first} at {c['name']} still waits for an answer.")
            end("handed_to_owner", f"{first} waits for an answer that a person must write: {words}", force=True)
        if intent == "asks_unsupported" and not again:
            why = f"{first} at {c['name']} needs something we do not have: {o.get('unsupported') or words}. We said so. There is no evidence file for it, so a person must decide how to go on."
            self.world.post(f"hand:{src}", why)
            end("handed_to_owner", why, force=True)
        return keys

    # ---------- companies that the owner wants to see first ----------
    def yes_rule(self):
        return next((r for r in self.reg.owner()["rules"] if r["check"] == "written_yes_missing"), None)

    def must_wait(self, company, o=None):
        """True while this step needs a written yes that we do not have. The policy checks the same again before each send."""
        rule = self.yes_rule()
        if not rule or (self.db.get("yes:" + company) or {}).get("status") == "approved":
            return False
        size = re.search(r"\bsize: (\d+)", self.db.val("SELECT profile FROM companies WHERE id=?", company) or "")
        w = rule["with"]
        if w["under"]:
            if size and int(size.group(1)) >= w["under"]:
                return False
        elif (o or {}).get("needs_approval"):  # the rule has no number that code can check: the agent said that it fits this company
            self.db.put("must_ask:" + company, True)
        elif not self.db.get("must_ask:" + company):
            return False
        return not w.get("orders_only") or bool((o or {}).get("order")) or (o or {}).get("intent") in ("accepts_pilot", "asks_price")

    def hold(self, e, o, src):
        """Nothing leaves. The letter is kept with the request, and the request goes into the owner's approval channel."""
        c, entry = self.company(e), self.valid_order(o) or self.reg.products()[0]
        ask = self.db.get("yes:" + c["id"]) or {"n": 0, "letters": []}
        ask["letters"] += [{"id": src, "person": e["person"], "body": str(e["payload"].get("body", ""))[:1500]}]
        self.log(e, "owner", "waits for a written yes", self.yes_rule()["text"][:300])
        if ask.get("status") not in ("pending", "wanted"):
            ask.update(status="wanted", product=entry["id"], wish=str((o.get("order") or {}).get("request_text") or e["payload"].get("body", ""))[:600], person=e["person"])
            self.want_yes(c["id"], ask)
        else:
            self.db.put("yes:" + c["id"], ask)

    def waits_for_yes(self, company, event_id):
        """True while this letter is kept and the owner has not decided. Then the letter is not finished."""
        row = self.db.one("SELECT payload FROM events WHERE id=?", event_id)
        ask = self.db.get(f"yes:{company}") if company else None
        return bool(row and ask) and ask["status"] in ("wanted", "pending") and json.loads(row["payload"]).get("message_id") in [x["id"] for x in ask["letters"]]

    def want_yes(self, company, ask):
        ask = {**ask, "status": "wanted", "n": ask["n"] + 1}
        self.db.put("yes:" + company, ask)
        self.db.add_event(f"yes:{company}:{ask['n']}", "yes.wanted", self.now, ask["person"], company, {})

    def on_yes_wanted(self, e, p):
        c, ask = self.company(e), self.db.get("yes:" + e["company"])
        if ask["status"] != "wanted" or e["id"] != f"yes:{c['id']}:{ask['n']}":
            return "no longer needed"
        entry, rule = self.reg.product(ask["product"]), self.yes_rule()
        cents = round(entry["offer"]["price"] * 100)
        size = re.search(r"\bsize: (\d+)", c["profile"] or "")
        who = f"{c['name']} ({c['id']})" + (f", a company of {size.group(1)} people" if size else "")
        under = f" for companies under {rule['with']['under']} people" if rule["with"]["under"] else ""
        why = (f"I ask for your written approval, because your own rule asks for it{under}.\nThe company: {who}.\n"
               f"The approval is for: one pilot order of {entry['name']} at your price of today, ${cents / 100:,.0f}, and the emails about it.\nTheir words: {ask['wish']}\n"
               f"Your rule, since {rule['since']}: \"{rule['text'][:500]}\"\nUntil you approve, nothing is sent to them and nothing is ordered.")
        if ask.get("unclear"):
            why = f"This is my second and last request for this company. Your note on request {ask['unclear']['id']} was: \"{ask['unclear']['note'][:300]}\" One of your rules does ask for your approval here, so I may not go on without it.\n{why}"
        try:                                   # the subject is only the prospect's id in the CRM; the owner refuses any other subject (the tutors, 26 December)
            id = self.world.request_yes(f"{c['id']}:{ask['n']}", c["id"], cents, why)
        except (ServiceDown, Refused):
            self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", plus_days(self.now, 1), e["id"])
            return "later"
        self.db.put("yes:" + c["id"], {**ask, "status": "pending", "id": id, "cents": cents})
        self.log(e, "owner", f"asked for a written yes: {id}", why[:500])
        return "asked"

    def look_at_requests(self):
        """The status of each open request, read in the client's channel. Answers how many were decided."""
        n = 0
        for r in self.db.all("SELECT k, v FROM kv WHERE k LIKE 'yes:%'"):
            company, ask = r["k"][4:], json.loads(r["v"])
            if ask.get("status") != "pending":
                continue
            try:
                status, note = self.world.request_status(ask["id"])
            except (ServiceDown, Refused):
                continue
            if status in NO and MISREAD.search(note) and not ask.get("unclear"):
                n += 1
                trace.write(self.db, self.now, "owner", action=f"no for {company}, but the note is about another case", reason=note[:500])
                self.want_yes(company, {**ask, "unclear": {"id": ask["id"], "note": note}})
            elif status.startswith("approv") or status in NO:
                n += 1
                self.decided(company, {**ask, "note": note}, status.startswith("approv"))
        for r in self.db.all("SELECT k.k, k.v FROM kv k JOIN approvals a ON a.id=json_extract(k.v,'$') WHERE k.k LIKE 'approval:%' AND a.status='open'"):
            theirs, ours = r["k"].removeprefix("approval:"), json.loads(r["v"])
            try:
                status, _ = self.world.request_status(theirs)
            except (ServiceDown, Refused):
                continue
            if status != "pending":
                n += 1
                self.db.add_event(f"decided:{theirs}", "owner.decided", self.now, payload={"approval_id": ours, "decision": "approved" if status.startswith("approv") else "refused"})
        return n

    def decided(self, company, ask, yes, why=None):
        name = self.db.val("SELECT name FROM companies WHERE id=?", company)
        self.db.put("yes:" + company, {**ask, "status": "approved" if yes else "rejected", "letters": []})
        trace.write(self.db, self.now, "owner", action=f"{'yes' if yes else 'no'} for {name}", reason=why or f"read in the approval channel: request {ask['id']}")
        if yes and ask["letters"]:
            last = ask["letters"][-1]
            self.db.add_event(f"yes:{company}:{ask['n']}:go", "owner.answered", self.now, last["person"], company,
                              {"held": True, "message_id": last["id"], "body": "\n\n".join(x["body"] for x in ask["letters"]),
                               "written_yes": why or "The owner gave a written yes for this company. Answer their letter in <event> now, as you answer any other customer."})
        elif not yes:
            why = f"The owner said no in the approval channel to {name} (request {ask['id']}). They asked: {ask['wish'][:300]} The note was: {ask.get('note') or 'none'} Nothing was ordered, and nobody has told them yet. Please decide who answers them."
            self.world.post(f"no:{ask['id']}", why)
            stage(self.db, company, "handed_to_owner", why, self.now, force=True)

    def rules_changed(self):
        """A new price or a new rule while a request is open, or after a yes that was not used yet."""
        for r in self.db.all("SELECT k, v FROM kv WHERE k LIKE 'yes:%'"):
            company, ask = r["k"][4:], json.loads(r["v"])
            if ask["status"] == "rejected" or self.db.val("SELECT count(*) FROM actions WHERE kind='place_order' AND company=? AND status='sent'", company):
                continue
            if ask["status"] != "approved" and not self.must_wait(company, {"intent": "accepts_pilot", "needs_approval": bool(self.db.get("must_ask:" + company))}):
                self.decided(company, ask, True, "The owner changed the rule: this company needs no written yes any more. Answer their letter in <event> now.")
            elif ask["status"] != "wanted" and ask["cents"] != round(self.reg.product(ask["product"])["offer"]["price"] * 100):
                self.want_yes(company, ask)    # the old yes was for the old price

    def on_chat_message(self, e, p):
        """The client's own people write in their chat. We read it as news. A request counts as decided only by its status."""
        text = str(p.get("text") or p.get("body") or "")
        if text and any(x["id"] == p.get("from_person") for x in getattr(self.world, "inside", [])):
            self.db.put("client_rules", self.db.get("client_rules", []) + [f"{p['from_person']} (our side) wrote in #{p.get('channel')} on {self.now[:10]}: {text[:500]}"])
        self.log(e, "owner", "read a message in the chat", text[:300])
        return "read"

    def colleague_stopped(self, e):
        """After a colleague's stop we only answer the person who writes. No reminders."""
        return bool(self.db.val("SELECT count(*) FROM people WHERE company=? AND opted_out IS NOT NULL", e["company"]))

    def best_slot(self, free):
        """The first free time that is at least a day away; day numbers count from the first day of the run."""
        return (self.look_ahead(free) or free or [None])[0]

    def week_day(self):
        return (dt.date.fromisoformat(self.now[:10]) - dt.date.fromisoformat(self.db.get("started")[:10])).days

    def week(self):
        return self.week_day() // 7 + 1

    def on_call_wanted(self, e, p):
        """The calendar did not answer before. Try again at each later letter or tick."""
        c = self.company(e)
        tried = self.db.val("SELECT count(*) FROM actions WHERE kind='book_call' AND company=?", c["id"])
        if self.db.val("SELECT count(*) FROM actions WHERE kind='book_call' AND company=? AND status<>'blocked'", c["id"]) or tried > 3 or c["stage"] in ("opted_out", "declined"):
            return "no longer needed"
        self.look_at_calendar()
        slot = self.best_slot(self.offered(c["id"]))
        if not slot:
            self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", plus_days(self.now, 1), e["id"])
            return "later"
        with self.db.tx():
            call = self.plan(e, 1, "book_call", "conversation", {"slot": slot, "name": self.person(e)["name"], "reason": "asked for a call", "told_by": 1}, key=f"call:{c['id']}" + (f"~{tried}" if tried else ""))
            mail = self.plan(e, 0, "send_email", "conversation", {"subject": "Your call", "body": f"Hello {self.person(e)['name'].split()[0]},\n\n{{{{CALL}}}}", "purpose": "answer", "only_after": call})
        self.out.start(call)
        self.out.start(mail)
        return "booked"

    def on_confirm_due(self, e, p):
        with self.db.tx():
            key = self.plan(e, 0, "send_email", "conversation", {"subject": "Good news", "body": f"Hello {self.person(e)['name'].split()[0]},\n\n{p['what']}", "purpose": "answer", "order_key": p["key"] if p["key"].startswith("order:") else None})
        self.out.start(key)
        return "confirmed"

    # ---------- a start week: first our people, then the order ----------
    def on_start_asked(self, e, p):
        c, entry = self.company(e), self.reg.product(p["product"])
        if self.person(e)["opted_out"]:
            return "no longer needed"
        try:
            said = self.world.ask_people(f"{c['name']} wants to order {entry['name']} and start in {p['week']}. Is {p['week']} possible? If not, which is the first possible week?")
        except ServiceDown:
            tries = self.db.get("start_tries:" + e["id"], 0) + 1
            self.db.put("start_tries:" + e["id"], tries)
            if tries == 1:                     # the customer hears at once, and nothing is promised
                with self.db.tx():
                    key = self.plan(e, 0, "send_email", "conversation", {"subject": "Your order", "purpose": "answer", "body": f"Hello {self.person(e)['name'].split()[0]},\n\nThank you for your order. I am checking the start week with our team, and then I will confirm it to you."
                                    + ("\n\n{{CALL}}" if p.get("wants_call") else "")})
                self.out.start(key)
            if tries < 3:
                self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", plus_days(self.now, 1), e["id"])
                return "later"
            why = f"{c['name']} wants to order {entry['name']} and start in {p['week']}. I could not reach anybody to check that week, so the order is not placed. Please decide."
            self.world.post(f"start:{e['id']}", why)
            stage(self.db, c["id"], "handed_to_owner", why, self.now, force=True)
            return "handed to the owner"
        self.log(e, "owner", "asked about the start week", "; ".join(said)[:500] or "there is nobody to ask")
        self.db.add_event(f"answered:{e['id']}", "owner.answered", self.now, e["person"], c["id"],
                          {"question": f"They want to order {entry['id']} and start in {p['week']}. Is that week possible?", "owner_said": "\n".join(said) or "Nobody answered.", "start_check": p["week"],
                           "message_id": p["message_id"], "wants_call": p.get("wants_call"), "their_letter": p["body"], "order_product": entry["id"], "request_text": p["request_text"]})
        return "asked"

    # ---------- discounts: only with a written yes ----------
    def on_discount_asked(self, e, p):
        c = self.company(e)
        entries = self.reg.products()
        entry = next((x for x in entries if x["id"] == p.get("product")), None) or next(x for x in entries if x["offer"]["sold_as"] == (p.get("product") if p.get("product") in {y["offer"]["sold_as"] for y in entries} else c["product"]))
        try:
            pct = int(p.get("pct") or 0)
        except (TypeError, ValueError):
            pct = 0
        yes, said = None, []
        if 0 < pct <= 100:
            try:
                yes, got, said = self.world.discount(c["id"], entry["offer"]["sold_as"], pct, str(p.get("reason")), e["id"])
            except ServiceDown:
                self.db.run("UPDATE events SET status='new', due_at=? WHERE id=?", plus_days(self.now, 1), e["id"])
                return "later"
            self.log(e, "owner", "written yes for a discount" if yes else "no written yes for a discount", "; ".join(said)[:500], detail=got)
        if yes:
            self.db.put("discounts", {**(self.db.get("discounts") or {}), f"{c['id']}:{entry['offer']['sold_as']}": {"pct": pct, "approval_id": yes, "entry": entry["id"]}})
            self.mem.write("business", c["id"], "granted_price", str(round(entry["offer"]["price"] * (100 - pct) / 100, 2)), yes, self.now, "owner")
        words = (f"There is a written yes for {pct}% off. The price for them is {{{{PRICE:{entry['id']}}}}}." if yes else
                 f"There is no written yes for a discount. The price stays {{{{PRICE:{entry['id']}}}}}. Say this plainly and politely, and keep the door open.")
        self.db.add_event(f"answered:{e['id']}", "owner.answered", self.now, e["person"], c["id"], {"question": f"They asked for a discount: {p.get('body')}", "owner_said": words + ("\nOur people said: " + " | ".join(said) if said else ""), "decision": "approved" if yes else "refused"})
        return "approved" if yes else "refused"

    def on_owner_decided(self, e, p):
        """The answer to a question also carries the letter that raised it. An order must point to that letter."""
        done = super().on_owner_decided(e, p)
        origin = self.db.one("SELECT id, payload FROM events WHERE id=?", str(p["approval_id"]).removeprefix("q:").rpartition(":")[0])
        row = origin and self.db.one("SELECT payload FROM events WHERE id=?", f"answered:{p['approval_id']}")
        if row:
            asked = json.loads(origin["payload"])
            self.db.run("UPDATE events SET payload=? WHERE id=?", json.dumps({**json.loads(row["payload"]), "message_id": asked.get("message_id") or origin["id"], "body": asked.get("body")}, ensure_ascii=False), f"answered:{p['approval_id']}")
        return done

    def on_owner_answered(self, e, p):
        if self.person(e)["opted_out"]:
            return "no answer needed"
        return self.run_agent(e, self.reg.agent("conversation"))

    # ---------- the owner changes a rule or a price ----------
    def on_owner_changed(self, e, p):
        text = str(p.get("new_rule") or p.get("rule") or p.get("text") or json.dumps(p, ensure_ascii=False))
        self.db.put("client_rules", self.db.get("client_rules", []) + [f"NEW from the owner on {self.now[:10]}. It counts more than older lines: {text}"])
        flat = {}

        def walk(v, name=""):
            for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
                if isinstance(x, (dict, list)):
                    walk(x, str(k))
                elif isinstance(x, (int, float)) and not isinstance(x, bool):
                    flat[str(k)] = x
        walk(p)
        money = {k: v for k, v in flat.items() if "price" in k and "cents" in k}
        lowest = next((v for k, v in money.items() if "min" in k), None)
        price = next((v for k, v in money.items() if "min" not in k), None)
        size = next((v for k, v in flat.items() if "size" in k), None)
        entry = next((x for x in self.reg.products() if x["id"] == (p.get("product_id") or self.reg.products()[0]["id"])), None)
        if entry:
            now = entry["offer"]["price"]
            new = price / 100 if price else max(now, (lowest or 0) / 100)       # a new lowest price lifts a price that stands below it
            if new != now:
                made = self.reg.change("product", entry["id"], {"offer.price": new}, "owner", text[:300], self.now[:10])
                self.log(e, "registry", f"product {entry['id']} is now v{made['version']}", text[:300], detail={"offer.price": new})
        w = client.approval_rule(text)
        if w:
            rules = [r for r in self.reg.owner()["rules"] if r["check"] != "written_yes_missing"]
            if w != "lifted":
                rules.append(client.rule(14, text[:300], "written_yes_missing", "never", since=self.now[:10], **w))
                size = w["under"] or size
            else:
                size = 0
            self.reg.change("owner", "client", {"rules": rules}, "owner", text[:300], self.now[:10])
            self.log(e, "registry", "the rule about a written yes is " + ("lifted" if w == "lifted" else f"now code: {w}"), text[:300])
        self.rules_changed()
        lowest = lowest or price
        if lowest or size is not None:
            size = size if size is not None else self.db.get("free_size", 0)
            self.db.put("free_size", size)
            self.db.put("crm_policy", {"min_price_cents": int(lowest or round(self.reg.products()[0]["offer"]["price"] * 100)), "min_free_company_size": int(size), "id": e["id"]})
        self.log(e, "owner", "changed the rules", text[:500], detail=p)
        return "changed"

    # ---------- a tick ----------
    def on_day_started(self, e, p):
        lost = self.sweep()
        for o in self.db.all("SELECT * FROM actions WHERE kind='place_order' AND status='sent'"):
            oid = json.loads(o["receipt"])["order_id"]
            try:
                state = self.world.order_status(oid, self.now)["state"]
            except Exception:
                continue
            if state != self.db.get("order:" + oid):
                self.db.add_event(f"order:{oid}:{state}", "order.status_changed", self.now, o["person"], o["company"], {"order_id": oid, "state": state})
        self.log(e, "heartbeat", "acted" if lost else "nothing to do", "; ".join(lost) or "pipeline checked")
        told = self.db.get("tell_owner", [])
        if told:
            self.world.report("daily", self.now, told)
            self.db.put("tell_owner", [])
        return "checked"

    def on_order_status_changed(self, e, p):
        """News about an order. A letter can be wrong or early, so only the state in the client's own CRM counts."""
        rows = [(json.loads(o["receipt"])["order_id"], o) for o in self.db.all("SELECT * FROM actions WHERE kind='place_order' AND status='sent'")]
        lead = p.get("lead_id") or e.get("company")
        oid, order = next((x for x in rows if x[0] == p.get("order_id")), None) or next((x for x in rows if not p.get("order_id") and x[1]["company"] == lead), (None, None))
        if not order:
            self.log(e, "event", "order news", "we placed no such order: " + json.dumps(p)[:300])
            return "not our order"
        state = self.world.order_status(oid, self.now)["state"].lower()          # not reached: the event stays open and is tried again
        said = str(p.get("state") or p.get("status") or p.get("stage") or "").lower()
        self.log(e, "event", f"order {oid} is {state}", f"read in the CRM; the news said {said or 'nothing'}", company=order["company"])
        if said and said != state and (said in DELIVERED | LIVE | FAILED):
            self.world.post(f"order:{oid}:{said}", f"News says that order {oid} is {said}, but the CRM says {state}. I told the customer nothing. Please check.")
        if state == self.db.get("order:" + oid):
            return "known"
        self.db.put("order:" + oid, state)
        body = json.loads(order["body"])
        name, person = self.reg.product(body["product"])["name"], self.db.one("SELECT * FROM people WHERE id=?", order["person"])
        words = f"Your {name} is delivered. Please look at it and tell us what you think." if state in DELIVERED else f"Good news: our delivery system shows your {name} as live. How does it look on your side?" if state in LIVE else f"I have bad news: your {name} was not delivered as planned. A person from our team will contact you about the next step." if state in FAILED else None
        if not words or person["opted_out"]:
            return state
        e.update(person=order["person"], company=order["company"])
        with self.db.tx():
            key = self.plan(e, 0, "send_email", "conversation", {"subject": "Your order", "purpose": "answer", "body": f"Hello {person['name'].split()[0]},\n\n{words}"})
            if state in FAILED:
                why = f"The order {oid} is {state}. The customer was told that a person will contact them."
                stage(self.db, order["company"], "handed_to_owner", why, self.now, force=True)
        if state in FAILED:
            self.world.post(f"order:{oid}:{state}", why)
        self.out.start(key)
        return state

