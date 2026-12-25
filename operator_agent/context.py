"""Context assembly: what one agent sees for one step, and nothing else.

The recipe is in the agent's registry entry: a list of sources, each with a size limit. This file reads each source
fresh, cuts it to size, and returns the text plus a packing list (source, version, size) for the trace.
"""
import datetime as dt
import json

from operator_agent.memory import Memory

KEEP_LAST = 4      # newest messages kept word for word; older ones become one line each


CUT = "\n[cut to size]\n"
NEWEST = {"thread": 1.0, "commitments": 0.7, "memory_prospect": 0.7, "owner_style": 0.7, "forecasts": 0.7}     # share of the space for the END, where the newest lines stand


def cut(text, limit, end=0.0):
    """Too long: keep the start (a price list, a rule) or the end (a talk), or some of both."""
    if len(text) <= limit:
        return text
    tail = int((limit - len(CUT)) * end)
    return text[:limit - len(CUT) - tail] + CUT + (text[-tail:] if tail else "")


def cut_event(data, limit):
    """A very long mail is shortened inside its own text, so that the fields after it (offered times, names) stay."""
    text = json.dumps(data, ensure_ascii=False, indent=1)
    long = max((k for k in data if isinstance(data[k], str)), key=lambda k: len(data[k]), default=None)
    while len(text) > limit and long and len(data[long]) > 200:
        room = max(200, len(data[long]) - (len(text) - limit) - 20)
        if room >= len(data[long]):
            break
        data = {**data, long: cut(data[long], room, 0.5)}
        text = json.dumps(data, ensure_ascii=False, indent=1)
    return text


class Pack:
    def __init__(self):
        self.parts, self.packing, self.data = [], [], {}

    def add(self, source, text, limit, version=None, untrusted=False, data=None, full=None):
        full = full or len(text)
        text = cut(text, limit, NEWEST.get(source, 0.0))
        tag = "untrusted" if untrusted else source
        self.parts.append(f"<{tag}>\n{text}\n</{tag}>" if not untrusted else f"<{source}>\n<untrusted>\n{_safe(text)}\n</untrusted>\n</{source}>")
        self.packing.append({"source": source, "version": version, "chars": len(text), "limit": limit, "cut": full > limit})
        self.data[source] = data if data is not None else text

    @property
    def text(self):
        return "\n\n".join(self.parts)


def _safe(text):
    """A reply cannot close our tag and start to look like our own words."""
    return text.replace("<", "‹").replace(">", "›")


def compact(messages, facts_by_source):
    """Older messages become one line. Promises are NOT kept here: they are memory entries with their own section."""
    old, new = messages[:-KEEP_LAST], messages[-KEEP_LAST:]
    lines = []
    for m in old:
        meta = json.loads(m["meta"] or "{}")
        what = meta.get("intent") or meta.get("purpose") or ""
        known = "; ".join(facts_by_source.get(m["id"], []))
        lines.append(f"- {m['at'][:10]} {'they' if m['dir'] == 'in' else 'we'}: {what}{' (' + known + ')' if known else ''}")
    return lines, new


def price_now(db, reg, product):
    """v2 reads the registry each time. v1 is the interim fault: the first price it saw is saved and never read again."""
    if reg.fixes["price_filled_at_send"]:
        return product["offer"]["price"]
    copies = db.get("price_copy", {})
    if product["id"] not in copies:
        copies[product["id"]] = product["offer"]["price"]
        db.put("price_copy", copies)
    return copies[product["id"]]


def build(db, reg, now, agent, event, extra=None):
    mem, pack = Memory(db), Pack()
    person = db.one("SELECT * FROM people WHERE id=?", event.get("person"))
    company = db.one("SELECT * FROM companies WHERE id=?", event.get("company"))
    payload = json.loads(event["payload"]) if isinstance(event.get("payload"), str) else (event.get("payload") or {})
    product = reg.product(company["product"]) if company and company.get("product") else None
    owner = reg.owner()

    def show_price():
        if reg.fixes["price_filled_at_send"]:
            return "{{PRICE}}"
        return f"{price_now(db, reg, product):g} {product['offer']['currency']}"

    for item in agent["context"]:
        src, limit = item["source"], item["max_chars"]
        if src == "event":
            data = {"type": event["type"], "now": now, **payload, **(extra or {})}
            if company:
                data["company"] = company["name"]
            if person and event["type"] != "review":
                data["person"] = person["name"]
            pack.add(src, cut_event(data, limit), limit, untrusted=True, data=data, full=len(json.dumps(data, ensure_ascii=False, indent=1)))
        elif src == "goal":
            g = owner["goal"]
            done = db.val("SELECT count(*) FROM actions WHERE kind='book_call' AND status='sent'")
            d = {**g, "done_so_far": done, "today": now[:10], "started": db.get("started", now)[:10]}
            pack.add(src, json.dumps(d), limit, owner["version"], data=d)
        elif src == "pipeline_counts":
            rows = db.all("SELECT need, product, stage, count(*) n FROM companies GROUP BY need,product,stage ORDER BY n DESC")
            pack.add(src, "\n".join(f"{r['n']} x {r['stage']} (need: {r['need'] or '?'}, product: {r['product'] or '-'})" for r in rows) or "empty", limit, data=rows)
        elif src == "forecasts":
            rows = db.all("SELECT week,measure,forecast,actual,lesson FROM forecasts ORDER BY id")
            rates = {e["key"]: e["value"] for e in mem.read("business", "reply_rate")}
            pack.add(src, "".join(f"need {k}: {v}\n" for k, v in rates.items()) + "\n".join(f"week {r['week']} {r['measure']}: forecast {r['forecast']:g}, actual {r['actual'] if r['actual'] is not None else 'not known yet'}. {r['lesson'] or ''}" for r in rows) or "none yet", limit, data={"rows": rows, "rates": rates})
        elif src == "open_work":
            n = db.val("SELECT count(*) FROM approvals WHERE status='open'")
            p = db.val("SELECT count(*) FROM memory WHERE scope='work' AND key LIKE 'promise:%' AND closed_at IS NULL AND forgotten_at IS NULL")
            d = {"waiting_for_owner": n, "open_promises": p}
            pack.add(src, json.dumps(d), limit, data=d)
        elif src == "product_fit":
            rows = [{"id": p["id"], "version": p["version"], **p["delivers"]} for p in reg.products()]
            pack.add(src, json.dumps(rows, indent=1), limit, {p["id"]: p["version"] for p in rows}, data=rows)
        elif src == "templates":
            ts = reg.templates("first" if event["type"] == "outreach.due" else "followup")
            if event["type"] == "outreach.due" and product:
                own = [t for t in ts if any(f"[{c['id']}]" in t["body"] for c in product["claims"])]
                ts = own or ts
            pack.add(src, "\n---\n".join(f"id: {t['id']}\nslots: {t['slots']}\n{t['body']}" for t in ts), limit, {t["id"]: t["version"] for t in ts}, data=ts)
        elif src == "person_card":
            d = {"name": person["name"], "role": person["role"], "company": company["name"], "stage": company["stage"], "public_profile": company["profile"]} if person and company else {}
            if d and db.get("client_rules") is not None:       # a stop sign belongs to one person, not to the company
                d["this_person_asked_us_to_stop"] = bool(person["opted_out"])
                if company["stage"] == "opted_out" and not person["opted_out"]:
                    d["stage"] = "talking"
                    d["note"] = "A colleague asked us to stop. This person did not. They wrote to us by themselves, so they get a normal answer."
            pack.add(src, json.dumps(d, ensure_ascii=False, indent=1), limit, data=d)
        elif src == "memory_prospect":
            rows = [e for s in (company["id"] if company else None, person["id"] if person else None) if s for e in mem.read("prospect", s)]
            pack.add(src, "\n".join(f"- {e['key']}: {_safe(e['value'])} (from {e['source']}, {e['at'][:10]})" for e in rows) or "nothing yet", limit, data=rows)
        elif src == "commitments":
            rows = mem.promises(person["id"]) if person else []
            pack.add(src, "\n".join(f"- open since {e['at'][:10]}: {e['value']}" for e in rows) or "none open", limit, data=rows)
        elif src == "thread":
            msgs = db.all("SELECT * FROM messages WHERE person=? ORDER BY seq", person["id"]) if person else []
            facts = {}
            for e in db.all("SELECT source,key,value FROM memory WHERE forgotten_at IS NULL AND key NOT LIKE 'promise:%' AND subject IN (?,?)", (person or {}).get("id"), (company or {}).get("id")):
                facts.setdefault(e["source"], []).append(f"{e['key']}: {e['value']}")
            old, new = compact(msgs, facts)
            text = ("Earlier, in short:\n" + "\n".join(old[-20:]) + "\n\n" if old else "") + "\n\n".join(
                f"[{m['at'][:16]}] {'THEY WROTE' if m['dir'] == 'in' else 'WE WROTE'}:\n{m['body']}" for m in new)
            pack.add(src, text or "no messages yet", limit, version=f"{len(old)} short + {len(new)} full", untrusted=True, data=msgs)
        elif src == "product":
            if product:
                o = product["offer"]
                text = "\n".join([f"{product['name']}: {product['delivers']['outcome']} For: {product['delivers']['for_whom']}",
                                  f"Offer: {show_price()}, {o['unit']}. {o['pilot_terms']}", "Claims you may use:"]
                                 + [f"[{c['id']}] {c['text']}" for c in product["claims"]] + ["Limits, say them when asked:"]
                                 + [f"- {x}" for x in product["limits"]] + ["Common questions:"]
                                 + [f"- {x['asks_about']}: {x['answer']} Use {x['claims']}." for x in product["objections"]])
                pack.add(src, text, limit, f"{product['id']} v{product['version']}", data=product)
            else:
                pack.add(src, "no product chosen for this team", limit, data={})
        elif src == "all_products":              # a client's whole offer: every price has an id, so no agent writes an amount
            rows = reg.products()
            text = "\n".join([f"{p['name']} (product id {p['offer'].get('sold_as', p['id'])}): {p['delivers']['outcome']} Price id: {{{{PRICE:{p['id']}}}}} ({p['offer']['unit']})" for p in rows]
                             + ["Claims you may use:"] + [f"[{c['id']}] {c['text']}" for c in (rows[0]["claims"] if rows else [])]
                             + ["We do not have, say so plainly when asked:"] + [f"- {x}" for x in (rows[0]["limits"] if rows else [])])
            pack.add(src, text, limit, {p["id"]: p["version"] for p in rows}, data=rows)
        elif src == "client_rules":
            rows = db.get("client_rules", [])
            pack.add(src, "\n".join(rows) or "none", limit, data=rows)
        elif src == "owner_style":
            lessons = [e["value"] for e in mem.read("business", "owner_style")]
            pack.add(src, "\n".join(f"- {x}" for x in owner["voice"] + lessons), limit, owner["version"], data=lessons)
        else:
            raise ValueError(f"unknown context source {src!r} in agent {agent['id']}")
    return pack


def booked_slots(db, not_for=None):
    return {r["slot"] for r in db.all("SELECT json_extract(body,'$.slot') slot, company FROM actions WHERE kind='book_call' AND status NOT IN ('blocked','refused','cancelled')")
            if r["company"] != not_for}


def slot_words(db, slot):
    """How a call time is written in an email."""
    names = db.get("slot_names") or {}
    return names.get(slot) or f"{dt.datetime.fromisoformat(slot):%a %d %b %H:%M}"


def free_slots(db, reg, now, n=2, company=None):
    """The owner's next free call times. Left out: booked times, and times that another company was offered in the last
    4 days and has not answered yet. So two customers do not get the same hour."""
    named = db.get("world_slots")               # a client's calendar gives the free times itself
    if named is not None:
        return [s for s in named if s not in booked_slots(db)][:n]
    c = reg.owner()["calls"]
    since = (dt.datetime.fromisoformat(now) - dt.timedelta(days=4)).isoformat()
    held = {s for r in db.all("SELECT json_extract(body,'$.slots') slots FROM actions WHERE kind='send_email' AND company<>? AND created_at>=? AND status NOT IN ('blocked','refused','cancelled')", company or "", since)
            for s in json.loads(r["slots"] or "[]")}
    taken = held | {r["slot"] for r in db.all("SELECT json_extract(body,'$.slot') slot FROM actions WHERE kind='book_call' AND status NOT IN ('blocked','refused','cancelled')")}
    day, out = dt.datetime.fromisoformat(now) + dt.timedelta(days=1), []
    while len(out) < n:
        if day.strftime("%a") in c["days"]:
            for h in c["hours"]:
                s = day.replace(hour=h, minute=0, second=0, microsecond=0).isoformat()
                if s not in taken:
                    out.append(s)
                    break
        day += dt.timedelta(days=1)
    return out
