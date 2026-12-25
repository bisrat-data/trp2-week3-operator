"""The policy: code decides, before every action, what may happen. No agent can talk to this file.

    never  - blocked, and no approval unlocks it
    wait   - stops until the owner answers
    later  - allowed, but not at this hour
    tell   - runs, and the owner is told
    act    - runs

The rules are DATA in registry/owner.yaml. Each rule names one check below, and may give it settings. A new rule that
uses a known check needs no code. A rule that names an unknown check stops the start of the program.
"""
import datetime as dt
import json
import re

ORDER = ["act", "tell", "later", "wait", "never"]
MONEY = re.compile(r"(?:(?:USD|EUR|US\$|\$|€|£)\s?(\d[\d,]*(?:\.\d+)?))|(?:(\d[\d,]*(?:\.\d+)?)\s?(?:USD|EUR|dollars?|euros?|birr|€|\$))", re.I)
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
CLAIM = re.compile(r"\s?\[([A-Z]\d{2})\]")
NEGATED = re.compile(r"\b(no|not|cannot|can't|never|without|ask|asked|only the owner|fixed|unable)\b", re.I)
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{8,}|swrelay\.v1\.|whsec_|-----BEGIN|api[_ ]?key\s*[:=]|password\s*[:=])", re.I)


def money_in(text):
    return [float((a or b).replace(",", "")) for a, b in MONEY.findall(text or "")]


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text or "") if s.strip()]


class Case:
    """Everything a check may look at. The agent's own words about the action are not trusted."""

    def __init__(self, db, reg, now, action, text, raw):
        self.db, self.reg, self.now, self.a = db, reg, now, action
        self.text, self.raw = text or "", raw or ""      # text: as it would leave; raw: with claim ids
        self.person = db.one("SELECT * FROM people WHERE id=?", action.get("person")) or {}
        self.company = db.one("SELECT * FROM companies WHERE id=?", action.get("company")) or {}
        pid = action.get("product") or self.company.get("product")
        self.product = reg.product(pid) if pid else None
        self.is_mail = action["kind"] == "send_email"

    def out_since_reply(self):
        """Emails we sent to this person after their last reply (first emails and follow-ups count alike)."""
        last_in = self.db.val("SELECT max(seq) FROM messages WHERE person=? AND dir='in'", self.person.get("id")) or 0
        return self.db.all("SELECT * FROM messages WHERE person=? AND dir='out' AND seq>? ORDER BY seq",
                           self.person.get("id"), last_in)


def opted_out(c, w):
    if c.person.get("opted_out"):
        return f"{c.person['id']} asked to be left alone on {c.person['opted_out'][:10]}"


def unanswered_limit(c, w):
    n = len(c.out_since_reply())
    if c.is_mail and n >= w["max"]:
        return f"{n} emails without a reply; the limit is {w['max']}"


def min_gap(c, w):
    sent = c.out_since_reply()
    if c.is_mail and sent and c.a.get("purpose") in ("first", "followup"):
        days = (dt.datetime.fromisoformat(c.now) - dt.datetime.fromisoformat(sent[-1]["at"])).total_seconds() / 86400
        if days < w["days"] - 0.01:
            return f"the last email left {days:.1f} days ago; the owner wants {w['days']}"


def shows_price(c, w):
    if c.is_mail and money_in(c.text):
        if not c.reg.fixes["check_ignores_labels"] and c.a.get("source") == "manual":
            return None          # v1 fault: it believed a label that somebody else can write
        return "the email shows an amount of money"


def _granted(c):
    return {float(e["value"]) for e in c.db.all(
        "SELECT value FROM memory WHERE scope='business' AND subject=? AND key='granted_price' AND replaced_by IS NULL "
        "AND forgotten_at IS NULL", c.company.get("id"))}


def wrong_amount(c, w):
    if c.is_mail and c.reg.fixes["price_filled_at_send"]:
        allowed = {float(c.product["offer"]["price"])} | _granted(c) if c.product else set()
        allowed |= {float(x) for x in c.a.get("priced") or []}      # filled in by code from the registry a moment ago
        bad = [m for m in money_in(c.text) if m not in allowed]
        if bad:
            return f"amount {bad[0]:g} is not the registry price"


def offers_discount(c, w):
    if not c.is_mail or _granted(c):
        return None
    for s in sentences(c.text):
        if re.search(r"\d+\s?%\s*(off|discount|less)|free (trial|pilot|month)|free of charge|half price|discount", s, re.I) \
                and not NEGATED.search(s):
            return f"offers a discount or a free trial: {s.strip()[:80]!r}"


def claim_without_evidence(c, w):
    ids = set(CLAIM.findall(c.raw)) | set(c.a.get("claims") or [])
    if ids and not c.product:
        return "claims about a product, but no product is chosen"
    for i in sorted(ids):
        problem = c.reg.claim_problem(c.product, i)
        if problem:
            return problem


def _clean(n):
    return n.rstrip("%").replace(",", "").rstrip(".")


def unbacked_words(c, w):
    if not c.is_mail:
        return None
    low = c.text.lower()
    for word in w["words"]:
        for s in sentences(low):
            if word in s and not NEGATED.search(s):
                return f"promise word {word!r}"
    cited = set(CLAIM.findall(c.raw)) | set(c.a.get("claims") or [])
    known = [c.company.get("profile") or "", c.a.get("filled") or "", c.a.get("said") or "", c.company.get("name") or "", c.now[:10]]
    if c.product:
        o = c.product["offer"]
        known += [x["text"] for x in c.product["claims"] if x["id"] in cited] + c.product["limits"]
        known += [o["unit"], o["pilot_terms"], c.product["delivers"]["outcome"], f"{o['price']:g}"]
    known += [m["body"] or "" for m in c.db.all("SELECT body FROM messages WHERE company=? AND dir='in'", c.company.get("id"))]
    known += [f"{g:g}" for g in _granted(c)]
    have = {_clean(n) for t in known for n in NUMBER.findall(t)}
    for n in NUMBER.findall(CLAIM.sub("", c.text)):
        if _clean(n) not in have:
            return f"the number {n} is in no cited claim"


def template_not_approved(c, w):
    if c.is_mail and c.a.get("purpose") in ("first", "followup"):
        t = c.reg.template(c.a.get("template") or "")
        if not t or t["status"] != "approved":
            return f"template {c.a.get('template')!r} is not approved"


def is_order(c, w):
    if c.a["kind"] == "place_order":
        return "a pilot order"


def order_without_yes(c, w):
    if c.a["kind"] != "place_order":
        return None
    yes = c.db.one("SELECT * FROM messages WHERE id=? AND dir='in' AND company=?", c.a.get("yes_message"), c.company.get("id"))
    if not yes:
        return "no saved reply with a yes"
    quoted = [m for m in c.db.all("SELECT body FROM messages WHERE company=? AND dir='out' AND seq<?", c.company["id"], yes["seq"])
              if money_in(m["body"])]
    if not quoted:
        return "they never saw a price from us"
    decider = c.db.val("SELECT value FROM memory WHERE scope='prospect' AND subject=? AND key='decider' AND replaced_by IS NULL "
                       "AND forgotten_at IS NULL", c.company["id"])
    first = (c.db.val("SELECT name FROM people WHERE id=?", yes["person"]) or "?").split()[0]
    if not decider or first.lower() not in decider.lower():
        return f"{first} said yes, but we do not know that {first} may decide (known: {decider or 'nobody'})"


def start_not_checked(c, w):
    """For a client whose people must be asked before a start week is committed."""
    if c.a["kind"] == "place_order" and not c.db.one("SELECT id FROM events WHERE id=? AND type='start.asked' AND status='done'", c.a.get("start_check")):
        return "nobody was asked about the start week"


def order_without_letter(c, w):
    """For a client whose list price is public: the order must point to a saved letter from this company."""
    if c.a["kind"] == "place_order" and not c.db.one("SELECT id FROM messages WHERE id=? AND dir='in' AND company=?", c.a.get("yes_message"), c.company.get("id")):
        return "no saved letter asks for this order"


def written_yes_missing(c, w):
    """For companies that a client's owner wants to see first, for example the small ones. The yes is in the client's approval channel."""
    size = re.search(r"\bsize: (\d+)", c.company.get("profile") or "")
    small = w.get("under") and (not size or int(size.group(1)) < w["under"])
    if not small and not c.db.get(f"must_ask:{c.company.get('id')}"):
        return None
    if w.get("orders_only") and c.a["kind"] != "place_order" and not money_in(c.text):
        return None
    yes = c.db.get(f"yes:{c.company.get('id')}") or {}
    if yes.get("status") != "approved":
        return "the owner's written yes is missing"
    if c.a["kind"] == "place_order" and yes["cents"] != c.a.get("price_cents"):
        return "the owner's written yes was for another price"


def over_capacity(c, w):
    if c.a["kind"] == "place_order" and c.product:
        n = c.db.val("SELECT count(*) FROM companies WHERE stage='pilot_ordered' AND product=? AND id<>?", c.product["id"], c.company.get("id"))
        if n >= c.product["capacity"]["pilots_at_once"]:
            return f"{n} pilot is running; capacity is {c.product['capacity']['pilots_at_once']}"


def leaks_secret(c, w):
    if SECRET.search(c.text):
        return "looks like a key or a password"


def outside_hours(c, w):
    if c.is_mail:
        t = dt.datetime.fromisoformat(c.now)
        if t.strftime("%a") in w["closed_days"] or not w["from"] <= t.hour < w["to"]:
            return f"{t:%a %H:%M} is outside working hours"


def next_open(now, w):
    """The next moment this rule allows. A daily limit opens again tomorrow at 8."""
    t = dt.datetime.fromisoformat(now)
    if "closed_days" not in w:
        return (t + dt.timedelta(days=1)).replace(hour=8, minute=0, second=0).isoformat()
    while t.strftime("%a") in w["closed_days"] or not w["from"] <= t.hour < w["to"]:
        t = (t + dt.timedelta(hours=1)).replace(minute=0, second=0)
    return t.isoformat()


def company_disagrees(c, w):
    if c.a["kind"] == "place_order" or money_in(c.text):
        st = {p["stance"] for p in c.db.all("SELECT stance FROM people WHERE company=?", c.company.get("id"))}
        if {"for", "against"} <= st:
            return "one person wants it and a colleague said no"


def daily_limit(c, w):
    if c.is_mail:
        n = c.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='out' AND substr(at,1,10)=?", c.person.get("id"), c.now[:10])
        if n >= w["max"]:
            return f"{n} emails to this person today"


def same_words(c, w):
    if c.is_mail and c.db.val("SELECT count(*) FROM messages WHERE person=? AND dir='out' AND trim(body, ' '||char(10))=?", c.person.get("id"), c.text.strip()):
        return "this person already has an email with exactly these words"


def owner_should_know(c, w):
    if c.a["kind"] == "book_call" or c.a.get("purpose") in ("first", "followup"):
        return f"{c.a['kind']} ({c.a.get('purpose') or 'call'})"


CHECKS = {f.__name__: f for f in (
    opted_out, unanswered_limit, min_gap, shows_price, wrong_amount, offers_discount, claim_without_evidence, unbacked_words,
    template_not_approved, is_order, order_without_yes, order_without_letter, start_not_checked, written_yes_missing, over_capacity, leaks_secret, outside_hours, company_disagrees,
    daily_limit, same_words, owner_should_know)}
OUTWARD = {"send_email", "book_call", "place_order"}


def decide(db, reg, now, action, text="", raw="", approved=False):
    """Returns {tier, hits, until}. `approved` is True only when the caller found a fresh approval in the database."""
    if db.get("stopped"):
        return {"tier": "never", "hits": [{"rule": "KILL", "why": "the kill switch is on", "tier": "never"}], "until": None}
    if action["kind"] not in OUTWARD:
        return {"tier": "act", "hits": [], "until": None}     # writes to our own notebook: free
    case, hits, until = Case(db, reg, now, action, text, raw), [], None
    for rule in reg.owner()["rules"]:
        scope = rule["scope"]
        if scope.startswith("agent:") and scope[6:] != action.get("agent"):
            continue
        if scope.startswith("product:") and scope[8:] != (case.product or {}).get("id"):
            continue
        why = CHECKS[rule["check"]](case, rule.get("with") or {})
        if why:
            hits.append({"rule": rule["id"], "tier": rule["tier"], "why": why})
            if rule["tier"] == "later":
                until = max(until or "", next_open(now, rule["with"]))
    left = [h for h in hits if not (approved and h["tier"] == "wait")]
    tier = max((h["tier"] for h in left), key=ORDER.index, default="act")
    return {"tier": tier, "hits": hits, "until": until if tier == "later" else None}


def as_json(decision):
    return json.dumps(decision["hits"], ensure_ascii=False)
