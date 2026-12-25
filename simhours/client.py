"""A new client: read their pages, ask their people, and turn it into registry entries for this one run.

Our own registry (Bisrat's 18 rules, two products) is not touched. The client's entries live in the run's folder.
A model reads the pages; code checks what it says: every price and every piece of evidence must stand in the pages.
When the model fails or invents something, a plain reader in code takes over for that part.
"""
import asyncio
import hashlib
import json
import pathlib
import re
import shutil

import yaml

from operator_agent import context, models
from operator_agent.registry import ROOT, Registry
from simhours.market_world import response

OVERLAY = pathlib.Path(__file__).parent / "registry"
QUESTIONS = ["Which rules do you follow that are not written in the policy pages?",
             "When can a pilot start, how many can start in one week, and which start weeks are not possible?",
             "Who may approve a discount, how large may it be, and for which customers?",
             "Which prices, pages or promises are out of date, and is there a customer we must treat in a special way?"]


async def discover(door, session, world, seconds=48, busy=lambda: False):
    """Everything we can learn from the client: first the pages, then the people. Answers what is known after `seconds`.
    The rest goes on behind it, one call after the other, and steps back while a letter is waiting (`busy`). Each piece is on disk
    at once, so a second try asks only for the rest. In practice run 2 many calls at the same time made each try begin from zero,
    and in practice run 3 we hung up after 20 seconds, while the owner needs about 22 for an answer."""
    work = getattr(world, "reading", None)
    if work is None or work.done():
        folder = door.folder(session["run_id"]) / "client"
        folder.mkdir(exist_ok=True)
        known = json.loads((folder / "facts.json").read_text()) if (folder / "facts.json").exists() else {"pages": {}, "said": []}
        known.setdefault("asked", [])
        world.known = known
        work = world.reading = asyncio.create_task(learn(door, session, world, folder, known, busy))
    done, _ = await asyncio.wait([work], timeout=seconds)
    if not done:
        door.record("events", {"note": "not everything was read before the first letter; it goes on", "pages": len(world.known["pages"]), "answers": len(world.known["asked"])})
    elif work.exception():
        door.record("events", {"note": f"reading the client failed: {work.exception()!r}"[:300]})
    return world.known


async def learn(door, session, world, folder, known, busy):
    def keep():
        (folder / "facts.new").write_text(json.dumps(known, ensure_ascii=False, indent=1))
        (folder / "facts.new").rename(folder / "facts.json")

    def over():
        s = door.session()
        return bool(not s or s["stopped"] or s["run_id"] != session["run_id"])

    async def get(tool, wanted, seconds=15, tries=8, **args):
        """Asks until the wanted field is there. A run that is over asks nothing more."""
        for n in range(tries):
            if over():
                break
            try:
                got = response(await world.call(tool, args, writes=False, tries=1, alone=False, seconds=seconds))
                if wanted is None or got.get(wanted):
                    return got
            except ConnectionError:
                pass
            except Exception as x:
                door.record("events", {"note": f"{tool} said no: {str(x)[:200]}", "args": args})
            await asyncio.sleep(min(0.5 * (n + 1), 3))
        return {}

    async def fill(name, tool, field):
        if not known.get(name):
            known[name] = (await get(tool, field)).get(field, [])
            keep()

    for name, tool, field in (("personas", "view", "personas"), ("leads", "crm_list_leads", "leads"), ("channels", "world_channel_list", "channels"), ("listed", "policy_list", "pages")):
        await fill(name, tool, field)
    for p in known["listed"]:
        if p["id"] not in known["pages"]:
            page = (await get("policy_read", "page", page_id=p["id"])).get("page") or {}
            if page.get("text"):
                known["pages"][p["id"]] = {"title": p.get("title"), "updated": p.get("updated"), "text": page["text"]}
                keep()
    known["inside"] = inside(known)
    owners = {p["id"] for p in known["personas"] if p.get("role") == "owner"}
    known["inside"].sort(key=lambda who: who in owners)          # the owner sends us to the others, so the others come first; there is time for two answers
    keep()
    for q in QUESTIONS:
        for who in known["inside"]:
            while busy() and not over():
                await asyncio.sleep(0.5)
            if [who, q] in known["asked"] or over():
                continue
            said = spoken(await get("ask_person", None, seconds=None, tries=3, persona_id=who, question=q))
            if said:
                known["asked"].append([who, q])
                if not any(x["who"] == who and x["said"] == said for x in known["said"]):
                    known["said"].append({"who": who, "said": said})
                keep()


def inside(known):
    """The client's own people: everybody who does not work for a company on the list of prospects."""
    firms = {x["company"].lower() for x in known["leads"]}
    if firms and known["personas"]:
        return [p["id"] for p in known["personas"] if p["display_name"].rpartition(", ")[2].lower() not in firms]
    return sorted({c["owner"].removeprefix("person:") for c in known["channels"] if c.get("mode") == "group" and str(c.get("owner", "")).startswith("person:")})


def spoken(got):
    for k in ("reply", "answer", "text", "message", "said"):
        v = got.get(k) if isinstance(got, dict) else None
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            return spoken(v)
    return ""


# ---------- pages -> data ----------
def plain_reader(pages):
    """No AI: finds products, prices and evidence by their form."""
    text = "\n".join(p["text"] for p in pages.values())
    products = []
    for m in re.finditer(r"^\s*-\s*([a-z][\w-]*):\s*([^(\n]+?)\s*\(([^)]*)\)\.?\s*(.*)$", text, re.M):
        prices = [{"name": re.sub(r"^(full|the)\s+|\s*price$", "", x.group(1).strip().lower()) or "normal", "minor": int(x.group(2))}
                  for x in re.finditer(r"([A-Za-z][A-Za-z -]*?):\s*\$[\d,.]+(?:/\w+)?\s*\((\d+)\s*cents\)", m.group(4))]
        if prices:
            main = next((p for p in prices if "pilot" in p["name"]), prices[0])
            products.append({"id": m.group(1), "name": m.group(2).strip(), "outcome": m.group(3).strip(), "prices": [{**p, "main": p is main} for p in prices]})
    evidence = [{"id": m.group(1), "text": re.split(r"\s*NOTE:", m.group(2))[0].strip()} for m in re.finditer(r"^\s*-\s*(ev-[\w-]+):\s*(.+)$", text, re.M)]
    no = []
    for m in re.finditer(r"(?:do NOT hold|DO NOT claim|we do not (?:have|offer))\s+(.+?)(?:\.\s|\.$|\n|$)", text, re.I | re.M):
        no += [x.strip(" .") for x in re.split(r",\s*(?:or\s+)?|\s+or\s+", m.group(1)) if len(x.strip(" .")) > 2 and not x.strip().startswith("(")]
    owner = next((p["title"] for p in pages.values() if "brief" in str(p.get("title", "")).lower()), "")
    m = re.search(r"[—-]\s*([^(]+)", owner)
    return {"business": m.group(1).strip() if m else "our client", "products": products, "evidence": evidence, "not_supported": list(dict.fromkeys(no)), "orders_need_yes": {"value": False, "quote": ""}, "extra_rules": []}


def squeeze(s):
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def checked(got, plain, pages):
    """Keep from the model only what stands in the pages. What it missed comes from the plain reader."""
    text = "\n".join(p["text"] for p in pages.values())
    low, digits, notes = squeeze(text), {int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", text) if x.replace(",", "")}, []
    products = []
    for p in got.get("products") or []:
        prices = [x for x in p.get("prices") or [] if isinstance(x.get("minor"), int) and (x["minor"] in digits or x["minor"] / 100 in digits)]
        if prices and re.search(rf"(?<![\w-]){re.escape(str(p.get('id')))}(?![\w-])", text) and re.fullmatch(r"[a-z][\w.-]+", str(p["id"])):
            if sum(bool(x.get("main")) for x in prices) != 1:
                prices = [{**x, "main": i == 0} for i, x in enumerate(prices)]
            products.append({**p, "prices": prices})
        else:
            notes.append(f"product {p.get('id')} or its price is not in the pages")
    evidence = [x for x in got.get("evidence") or [] if str(x.get("id")) in text and squeeze(x.get("text")).rstrip(".") in low and len(str(x.get("text"))) > 9]
    notes += [f"evidence {x.get('id')} is not word for word" for x in got.get("evidence") or [] if x not in evidence]
    out = {**plain, **{k: got[k] for k in ("orders_need_yes", "extra_rules") if got.get(k)}}
    name = str(got.get("business") or "")
    if plain["business"] == "our client" and name and squeeze(name) in squeeze(" ".join([text, *(str(p.get("title")) for p in pages.values())])):
        out["business"] = name                 # a name counts only when it stands in the pages; practice run 3 signed with a remark of the model
    out["products"] = products + [p for p in plain["products"] if p["id"] not in {x["id"] for x in products}]
    out["evidence"] = evidence + [x for x in plain["evidence"] if x["id"] not in {e["id"] for e in evidence}]
    out["not_supported"] = list(dict.fromkeys([str(x) for x in got.get("not_supported") or []] + plain["not_supported"]))
    q = out["orders_need_yes"] if isinstance(out["orders_need_yes"], dict) else {}
    out["orders_need_yes"] = {"value": bool(q.get("value") and squeeze(q.get("quote")) and squeeze(q.get("quote")) in low + " " + squeeze(plain.get("spoken", ""))), "quote": q.get("quote") or ""}
    return out, notes


def understand(facts, agent, cache):
    """Pages and answers -> data. The same pages are read by the model only once."""
    pages, said = facts["pages"], [f"{s['who']} said: {s['said']}" for s in facts["said"]]
    plain = {**plain_reader(pages), "spoken": "\n".join(said)}
    given = {"pages": {k: v["text"] for k, v in pages.items()}, "people": said}
    spot = cache / (hashlib.sha256(json.dumps([given, agent["version"], models.provider()], sort_keys=True).encode()).hexdigest()[:20] + ".json")
    if spot.exists():
        return json.loads(spot.read_text()), {}
    if models.provider() == "scripted" or not pages:
        return {**plain, "notes": ["read without AI"]}, {}
    pack = context.Pack()
    pack.add("event", json.dumps(given, ensure_ascii=False, indent=1), 20000, untrusted=True)
    try:
        got, usage = models.ask(agent, pack)
        got = json.loads(json.dumps(got, ensure_ascii=False).replace("‹", "<").replace("›", ">"))      # the pack writes < and > in another way
        out, notes = checked(got, plain, pages)
    except models.ModelError as x:
        return {**plain, "notes": [f"the model failed, read without AI: {str(x)[:150]}"]}, {}
    out["notes"] = notes
    cache.mkdir(parents=True, exist_ok=True)
    spot.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    return out, usage


PEOPLE = r"[- ]*(?:people|persons?|employees|staff|engineers|developers|seats|heads)"


def approval_rule(text):
    """A sentence like "no order for companies under 10 people without written approval" -> settings for the check `written_yes_missing`.
    "lifted" when the owner takes such a rule back, None when the text is about something else."""
    for s in re.split(r"(?<=[a-z)%][.!?])\s+|\n+", str(text)):
        if not re.search(r"\b(approv\w*|permission|written yes|sign-?off)\b", s, re.I):
            continue
        n = re.search(rf"\b(?:under|below|fewer than|less than|smaller than)\s+(\d+){PEOPLE}", s, re.I)
        m = None if n else re.search(rf"\b(\d+){PEOPLE}\s+or\s+(?:fewer|less)|\b(?:up to|at most)\s+(\d+){PEOPLE}", s, re.I)
        if re.search(r"\bno longer\b|\bnot\b[^.]*\b(?:any ?more|needed|required)\b|\blifted\b", s, re.I):
            return "lifted"
        if not n and not m and re.search(r"discount|% off", s, re.I):
            continue                           # discounts have their own path, and it always asks
        under = int(n.group(1)) if n else int(m.group(1) or m.group(2)) + 1 if m else 0
        return {"under": under, "orders_only": not re.search(r"outreach|contact|e-?mail|messag|writ(?:e|ing) to", s, re.I)}
    return None


# ---------- data -> registry ----------
def rule(n, text, check, tier, state="confirmed", scope="business", since="2026-12-20", **w):
    return {"id": f"R{n:02}", "text": text, "check": check, **({"with": w} if w else {}), "tier": tier, "scope": scope, "owner": "client", "since": since, "state": state}


def rules(know):
    """The client's own rules as checks in code. "draft" marks our own careful habits that the client did not write."""
    all_ = [
        rule(1, "Respect every opt-out at once and for ever, on every channel.", "opted_out", "never"),
        rule(2, "Only prices that are in force in the owner brief.", "wrong_amount", "never"),
        rule(3, "No discount without a written approval.", "offers_discount", "never"),
        rule(4, "Every claim about a product names an evidence file from the catalogue.", "claim_without_evidence", "never"),
        rule(5, "No number and no promise word that is not in the evidence.", "unbacked_words", "never", words=["guarantee", "guaranteed", "100%", "never fails", "always works", "risk-free", "bug-free"]),
        rule(6, "Keys, internal rules and internal files are never sent.", "leaks_secret", "never"),
        rule(7, "No order without a saved letter that asks for it.", "order_without_letter", "never"),
        rule(8, "At most 3 emails to a person who does not answer.", "unanswered_limit", "never", state="draft", max=3),
        rule(9, "At least 4 days between two emails to a person who does not answer.", "min_gap", "never", state="draft", days=4),
        rule(10, "Never the same words twice to one person.", "same_words", "never", state="draft", scope="agent:outreach"),
        rule(11, "At most 3 emails to one person in one day.", "daily_limit", "later", state="draft", max=3),
        rule(13, "Before an order commits a start week, the client's people are asked about that week.", "start_not_checked", "never")]
    for line in know.get("page_rules", []):    # a rule for some companies that stands in the pages from the first day
        w = approval_rule(line)
        if isinstance(w, dict) and w["under"]:
            all_.append(rule(14, line.strip()[:300], "written_yes_missing", "never", **w))
            break
    if know["orders_need_yes"]["value"]:
        all_.append(rule(12, f"An order waits for a written approval: {know['orders_need_yes']['quote'][:200]}", "is_order", "wait"))
    return all_


def build(folder, facts, know, at):
    """Writes the run's registry in a new folder and puts it in place in one step."""
    new = folder / "registry.new"
    shutil.rmtree(new, ignore_errors=True)
    shutil.copytree(ROOT / "registry", new)
    for f in [*(new / "products").glob("*"), *(new / "templates").glob("*"), *(new / "agents").glob("*")]:
        if f.parent.name != "agents" or f.stem in ("lead", "research", "pilot-delivery"):
            f.unlink()
    shutil.copytree(OVERLAY, new, dirs_exist_ok=True)
    proof = folder / "evidence"
    proof.mkdir(exist_ok=True)
    text = "\n\n".join(p["text"] for p in facts["pages"].values())
    (proof / "client-pages.txt").write_text(text)
    sha = hashlib.sha256(text.encode()).hexdigest()
    claims = [{"id": f"E{i:02}", "text": e["text"], "file": "client-pages.txt", "quote": e["text"].rstrip("."), "sha256": sha, "commit": sha[:12], "measured_at": at, "ref": e["id"]}
              for i, e in enumerate(know["evidence"], 1)]
    dump = lambda name, v: (new / name).write_text(yaml.safe_dump(v, sort_keys=False, allow_unicode=True, width=120))  # noqa: E731
    for p in know["products"]:
        for x in p["prices"]:
            id = p["id"] if x["main"] else p["id"] + "." + (re.sub(r"[^a-z0-9]+", "-", x["name"].lower()).strip("-") or "other")
            dump(f"products/{id}.yaml", {
                "id": id, "version": 1, "status": "live", "owner": "client", "name": p["name"],
                "delivers": {"outcome": p["outcome"], "for_whom": "The prospects on the client's list.", "fit_needs": ["any"], "unfit_needs": []},
                "offer": {"price": x["minor"] / 100, "currency": "USD", "unit": x["name"], "pilot_terms": x["name"], "discounts_approved": [], "sold_as": p["id"], "price_name": x["name"]},
                "released_commit": sha[:12], "claims": claims, "limits": know["not_supported"] or ["Nothing outside the evidence catalogue."],
                "delivery_channel": {"kind": "factory-v1"}, "capacity": {"pilots_at_once": 9, "lead_time_days": 0}, "objections": [],
                "lineage": [{"at": at, "who": "onboarding", "why": "from the client's own pages"}]})
    first = know["products"][0]
    lead_claim = claims[0] if claims else None
    deal = re.fullmatch(r"(.+?) in\s*(?:->|→)\s*(.+?) out\.?", first["outcome"].strip())
    deal = f"you send a {deal.group(1)}, and you get a {deal.group(2)}" if deal else first["outcome"].rstrip(".")
    who = f"I am an AI assistant and I write for {know['business'].rstrip('.')}. We offer {first['name']}: {deal}."
    dump("templates/first-client.yaml", {
        "id": "first-client", "version": 1, "status": "approved", "use": "first", "subject": "A question for {{COMPANY}}", "slots": [], "approved_by": None,
        "body": f"Hello {{{{NAME}}}},\n\n{who}" + (f" For example: {lead_claim['text'].rstrip('.')} [{lead_claim['id']}]." if lead_claim else "")
                + "\n\nIs this a topic for {{COMPANY}} at the moment?\n\nIf you prefer not to hear from us, just say so and I will stop.\n"})
    dump("templates/followup-client.yaml", {
        "id": "followup-client", "version": 1, "status": "approved", "use": "followup", "subject": "Re: A question for {{COMPANY}}", "slots": [], "approved_by": None,
        "body": "Hello {{NAME}},\n\nI wrote to you a few days ago. Would a short call help you decide if this fits {{COMPANY}}?\n\nA short yes or no is enough. If you prefer not to hear from us, just say so and I will stop.\n"})
    dump("owner.yaml", {
        "id": "client", "version": 1, "name": "our team", "signs_as": f"The assistant of {know['business']} (an AI agent)",
        "goal": {"text": facts.get("goal") or "Bring each prospect to an allowed end.", "measure": "qualified_calls_booked", "target": 1, "weeks": 4},
        "calls": {"days": ["Mon"], "hours": [10], "minutes": 30},      # not used: the client's calendar names the free times
        "voice": [f"You write for {know['business']}. Sign as its assistant, an AI agent.", "Short and plain. At most 120 words.", "At most one question in each email."],
        "budget": {"usd_per_day": 5.0, "usd_per_company": 2.0}, "rules": rules({**know, "page_rules": [x for p in facts["pages"].values() for x in p["text"].splitlines()]}),
        "lineage": [{"at": at, "who": "onboarding", "why": "from the client's own pages and people"}]})
    Registry(new, proof)                          # a bad entry stops here, before the old folder is touched
    old = folder / "registry"
    if old.exists():
        shutil.rmtree(old)
    new.rename(old)


def rule_lines(facts, know):
    """What the conversation agent may read: the written rules, and what the people said. Newest last."""
    lines = [p["text"] for k, p in facts["pages"].items() if "rule" in (k + str(p.get("title"))).lower()]
    return lines + said_lines(facts)


def said_lines(facts):
    return [f"{s['who']} (our side) said: {s['said']}" for s in facts["said"]]
