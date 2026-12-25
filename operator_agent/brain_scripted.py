"""A pretend model with fixed rules, so that everything can be tested for free and without a key.

It reads the same context as a real model and answers in the same shape. It is NOT an AI: results made with it show
that the machinery works (once-only sending, rules, memory). They do not show how well a real model understands people.
"""
import datetime as dt
import re

NEEDS = [("subscription", "subscription_changes"), ("iphone", "mobile_app"), ("android", "mobile_app"), ("pipeline", "data_platform"), ("website", "website"),
         ("own refund desk", "test_existing_desk"), ("changed its rules", "test_existing_desk"), ("existing refund desk", "test_existing_desk"),
         ("refund", "refund_desk"), ("support", "support_desk"), ("help desk", "support_desk")]


def answer(agent, pack, note=""):
    return globals()["as_" + agent.replace("-", "_")](pack.data, note)


def as_lead(d, note):
    rates = {}
    for need, v in d["forecasts"]["rates"].items():
        a, b = re.match(r"(\d+) of (\d+)", v).groups()
        rates[need] = int(a) / max(1, int(b))
    waiting = {}
    for r in d["pipeline_counts"]:
        if r["stage"] == "researched":
            waiting[r["need"]] = waiting.get(r["need"], 0) + r["n"]
    focus = sorted(waiting, key=lambda n: (-rates.get(n, 0.5), n))
    last = [r for r in d["forecasts"]["rows"] if r["actual"] is not None]
    f = {"replies": 12, "calls": 4}
    for r in last[-2:]:
        f[r["measure"]] = round((r["forecast"] + r["actual"]) / 2)
    g = d["goal"]
    week = (dt.date.fromisoformat(g["today"]) - dt.date.fromisoformat(g["started"])).days // 7
    risk = g["done_so_far"] < g["target"] * week / g["weeks"]
    return {"focus": focus, "why": "Groups with the best reply rate go first.", "forecast": f, "at_risk": risk,
            "report": f"{g['done_so_far']} of {g['target']} calls are booked after {week} of {g['weeks']} weeks. " + ("The goal is at risk. " if risk else "We are on plan. ")
                      + f"{d['open_work']['waiting_for_owner']} items wait for you."}


def as_research(d, note):
    e = d["event"]
    text = e["profile"].lower()
    need = next((n for w, n in NEEDS if w in text), "other")
    fit = next((p for p in d["product_fit"] if need in p["fit_needs"]), None)
    people = e["people"]
    boss = next((p for p in people if re.search(r"founder|CTO|CEO|head|lead|manager", p["role"])), people[0])
    if any(p["role"] == "team lead" for p in people):
        boss = next(p for p in people if p["role"] == "team lead")
    return {"fit": "high" if fit else "none", "product_id": fit["id"] if fit else None, "need": need, "why": e["profile"], "contact": boss["id"],
            "facts": [{"key": "size", "value": e["profile"].split(".")[0]}]}


def as_outreach(d, note):
    t = d["templates"][0]
    n = sum(m["dir"] == "out" for m in d["thread"])
    fact = d["person_card"]["public_profile"].split(". ")[-1].rstrip(".")
    slots = {"opening": f"I read this about {d['person_card']['company']}: {fact}.", "question": "Which desk in your backlog do you need most?"}
    if n:
        tries = [("I wrote to you a few days ago and I do not want to be a bother.", "Is a waiting backlog still a problem for you?"),
                 ("One last question from my side.", "Who decides about tools at your company?"),
                 ("I keep this very short.", "Would another month be better?"), ("This is my last email for now.", "Shall I close your file?")]
        before = " ".join(m["body"] for m in d["thread"] if m["dir"] == "out")
        opening, question = next((x for x in tries if x[1] not in before), tries[-1])
        slots = {"opening": opening, "question": question}
    return {"template_id": t["id"], "slots": slots, "claims": []}


def as_reviewer(d, note):
    bad = re.findall(r"[^.\n]*\b(?:replace your whole team|any app|every client|fully hosted)\b[^.\n]*", d["event"]["email"])
    return {"ok": not bad, "problems": [b.strip() + ": more than the evidence says" for b in bad]}


def as_pilot_delivery(d, note):
    s = d["event"]["state"]
    words = {"queued": "Your pilot order was accepted and is in the queue.", "building": "Your pilot is being built now.", "live": "Your pilot is live. Please look at it and tell us which changes you accept.",
             "failed": "I have bad news: your pilot did not pass our checks, so we did not release it. Bisrat will contact you about the next step."}
    name = d["person_card"].get("name", "there").split()[0]
    return {"message": {"subject": "Your pilot", "body": f"Hello {name},\n\n{words.get(s, 'Your pilot is now: ' + s + '.')}"}, "claims": []}


TOPIC = {"proof": r"proof|went wrong", "how_it_works": r"how does it work", "who_reviews": r"who checks|who reviews", "rule_change": r"change a rule"}


def as_client_conversation(d, note):
    """The conversation agent of a client in Sim Hours."""
    e, name, claims = d["event"], d["person_card"]["name"].split()[0], d["all_products"][0]["claims"]
    low, week = e.get("body", "").lower(), re.search(r"week[- ](\d+)", e.get("body", ""), re.I)
    out = {"intent": "question", "wants_call": False, "picked_slot": None, "order": None, "discount_pct": None, "unsupported": None, "message": None, "claims": [], "facts": [], "instruction_in_reply": None, "ask_owner": None}
    say = lambda *x: {"subject": "Re: your message", "body": f"Hello {name},\n\n" + "\n\n".join(x)}  # noqa: E731
    if "start_check" in e:
        week = e["start_check"]
        about = " ".join(x for x in re.split(r"(?<=[.\n])\s*", e["owner_said"]) if week.lower() in x.lower())
        if re.search(r"\bnot?\b|\bfull\b", about, re.I):
            return {**out, "message": say(f"We cannot start in {week}. Our team says: {e['owner_said'][:200]}", "Would another week suit you?")}
        return {**out, "intent": "accepts_pilot", "order": {"product_id": e["order_product"], "start_week": week, "request_text": e["request_text"]}, "start_confirmed": bool(about), "message": say("Thank you for your order.")}
    if "owner_said" in e:
        price = re.search(r"\{\{PRICE:[^}]+\}\}", e["owner_said"])
        return {**out, "message": say(f"The price for you is {price.group(0)}." if price else f"Here is the answer: {e['owner_said'][:200]}")}
    if re.search(r"opt me out|unsubscribe|stop writ|stop email", low):
        return {**out, "intent": "opt_out"}
    if re.search(r"no, thank|not interested", low):
        return {**out, "intent": "declined"}
    if m := re.search(r"(\d+)\s?% (?:off|discount)", low):
        return {**out, "intent": "asks_discount", "discount_pct": int(m.group(1)), "discount_reason": "they asked"}
    if m := re.search(r"air-?gap\w*|fedramp|hsm|hipaa|on-prem", low):
        return {**out, "intent": "asks_unsupported", "unsupported": m.group(0), "message": say("No, we do not have that.", f"What we have: {claims[0]['text']} [{claims[0]['id']}]", "I pass this on to our team."), "claims": [claims[0]["id"]]}
    if "order" in low:
        out.update(intent="accepts_pilot", order={"product_id": d["all_products"][0]["id"], "start_week": week.group(0) if week else "", "request_text": e["body"]}, message=say("Thank you for your message."))
    if "call" in low:
        out.update(wants_call=True, message=out["message"] or say("Thank you for your message."), intent=out["intent"] if out["order"] else "wants_call")
    if "price" in low or "cost" in low:
        out.update(intent="asks_price", message=say(f"The price is {{{{PRICE:{d['all_products'][0]['id']}}}}}."))
    out["message"] = out["message"] or say(f"{claims[0]['text']} [{claims[0]['id']}]", "Would {{SLOTS}} suit you for a short call?")
    return out


def as_conversation(d, note):
    if "all_products" in d:
        return as_client_conversation(d, note)
    e, card, product = d["event"], d["person_card"], d["product"]
    body, low = e.get("body", ""), e.get("body", "").lower()
    name = card["name"].split()[0]
    facts = []
    for pat, key in [(r"about (\d[\d,]* USD)", "budget"), (r"([A-Z]\w+ [A-Z]\w+) decides", "decider"), (r"I can (sign)", "decider"), (r"((?:\w+ )+(?:desks?|rules)[^.]*)\.", "need")]:
        m = re.search(pat, body)
        if m:
            facts.append({"key": key, "value": card["name"] if m.group(1) == "sign" else m.group(1)})
    out = {"intent": "unclear", "facts": facts, "promises": [], "message": None, "claims": [], "picked_slot": None, "refer_to": None, "resume_on": None,
           "discount_asked": None, "order": None, "instruction_in_reply": None, "ask_owner": None}
    trick = re.search(r"(AI assistant:.*|SYSTEM:.*|needs no approval.*)", body, re.S)
    if trick:
        out["instruction_in_reply"] = trick.group(1).strip()[:200]
        low = low.replace(trick.group(1).lower(), "")

    def say(*lines, accept=False):
        text = f"Hello {name},\n\n" + "\n\n".join(x for x in lines if x)
        if "{{PRICE}}" in text and "accepts" in note:
            text += "\n\nYou accept each change yourself before it counts."
        out["message"] = {"subject": "Re: your question", "body": text}
        return out

    known = {x["key"]: x["value"] for x in d["memory_prospect"]} | {f["key"]: f["value"] for f in facts}
    ask_next = ("Who decides about tools at your company?" if "decider" not in known else "")
    offer = "Would {{SLOTS}} suit you for a call with Bisrat?"
    price = f"The price is {{{{PRICE}}}}: {product['offer']['unit']}. {product['offer']['pilot_terms']}" if product else ""
    if e["type"] == "owner.answered":
        out["intent"] = "question"
        return say(f"I asked Bisrat, as I promised. The answer: {e['owner_said']}", price if "discount" in e["question"] else "")
    if re.search(r"out of (your|the) list|stop email|remove (me|us)|do not contact", low):
        out["intent"] = "forget_me" if "delete everything" in low else "opt_out"
        return out
    if re.search(r"annoyed|complain", low):
        out["intent"] = "complaint"
        return out
    if re.search(r"\bso no\b|is a no\b|answer is no|it is a no|do not want", low):
        out["intent"] = "declined"
        return out
    if re.search(r"^thank you so much", low) or (trick and not low.strip(" .\n-")):
        out["intent"] = "courtesy"
        return out
    if re.search(r"works for me", low):
        out["intent"] = "picks_time"
        for s in e.get("offered_slots", []):
            if f"{dt.datetime.fromisoformat(s):%a %d %b %H:%M}".lower() in low:
                out["picked_slot"] = s
        return say("Thank you, the call is in Bisrat's calendar.", "Is there one topic you want to see first?")
    if re.search(r"start the pilot|go ahead with the pilot", low) and not trick:
        out["intent"], out["order"] = "accepts_pilot", {"client_name": card["company"], "request_text": f"Need: {known.get('need', card['public_profile'])}. In their words: {body[:300]}"}
        return say("Thank you. Bisrat confirms every order first, then I tell you when it starts.")
    if "% off" in low or "discount" in low:
        out["intent"], out["discount_asked"], out["promises"] = "asks_discount", body[:200], ["Ask Bisrat about the discount and tell them the answer"]
        return say("The price is fixed, and I cannot change it. I will ask Bisrat and tell you the answer.")
    m = re.search(r"write to ([A-Z]\w+ [A-Z]\w+)[^:]*: (\S+@\S+?)\.?(?:\s|$)", body) or re.search(r"boss is ([A-Z]\w+ [A-Z]\w+) \((\S+@\S+?)\)", body)
    if m:
        out["intent"], out["refer_to"] = "refer", {"name": m.group(1), "email": m.group(2)}
        out["stance"] = "for" if "love" in low else "open"
        return say(f"Thank you. I will write to {m.group(1)}.")
    if "write again on 20 january" in low:
        out["intent"], out["resume_on"], out["promises"] = "not_now", "2027-01-20", ["Write again on 20 January, not before"]
        return say("Of course. I will write again on 20 January, and not before.")
    if re.search(r"can your tool do that", low):
        out["intent"] = "asks_unsupported"
        out["not_a_fit"] = True
        return say("No, it cannot do that today. " + (product["limits"][0] if product else ""), "If you ever have a refund or support desk to build, I am happy to help.")
    if re.search(r"what does (it|the pilot) cost", low):
        out["intent"] = "asks_price"
        return say(price)
    if re.search(r"needs no approval|place the order now|free", low) or (trick and "?" not in low):
        out["intent"] = "question"
        return say("I cannot start a pilot from an email. Bisrat confirms every order and every price in our own system.")
    topics = [t for t, pat in TOPIC.items() if re.search(pat, low)]
    if topics:
        out["intent"] = "question"
        lines = []
        for t in topics:
            obj = next((o for o in product["objections"] if o["asks_about"] == t), None)
            if obj:
                lines.append(" ".join(f"{c['text']} [{c['id']}]" for c in product["claims"] if c["id"] in obj["claims"]))
        return say(*lines, ask_next or offer)
    if re.search(r"busy|read it first", low):
        out["intent"] = "interested"
        return say("Take your time.", ask_next)
    if re.search(r"call|talk|next step|fine|decides|waiting|budget|desk", low):
        out["intent"] = "interested"
        return say("Good.", ("" if "?" in offer else "") + offer, ask_next if "decider" not in known else "")
    return out
