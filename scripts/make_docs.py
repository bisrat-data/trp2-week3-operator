"""Writes every number in the documents from files. Nobody types a result by hand.

python -m scripts.make_docs          OFFER.md, RULES.md and RESULTS.md are made whole. In the other documents only the
                                     parts between <!-- auto:name --> and <!-- /auto --> are replaced.
"""
import json
import re

import yaml

from operator_agent.registry import ROOT, Registry

SALES = ROOT / "evidence/sales-week"
MADE = "<!-- Made by scripts/make_docs.py. Do not edit by hand. -->\n"
reg = Registry()


def table(head, rows):
    cell = lambda x: str(x).replace("|", "/").replace("\n", " ")  # noqa: E731
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(cell, r)) + " |" for r in rows])


def offer():
    out = [MADE, "# What the owner sells", "", "Made from `registry/products/`. A claim can only be sent when its evidence file is unchanged (sha256) and belongs to the released version.", ""]
    for p in reg.products():
        o = p["offer"]
        out += [f"## {p['name']} (`{p['id']}`, version {p['version']})", "", f"- **What you get:** {p['delivers']['outcome']}", f"- **For whom:** {p['delivers']['for_whom']}",
                f"- **Price:** {o['price']:g} {o['currency']}, {o['unit']}. {o['pilot_terms']}", f"- **Not for:** {', '.join(p['delivers']['unfit_needs']).replace('_', ' ')}",
                f"- **How it is delivered:** {p['delivery_channel']['note'] if p['delivery_channel'].get('note') else p['delivery_channel']['kind']}. At most {p['capacity']['pilots_at_once']} at once.", "",
                table(["Claim", "What we say", "Evidence in this repository", "Measured on"], [[c["id"], c["text"], f"`evidence/week2/{c['file']}`", c["commit"][:7]] for c in p["claims"]]), "", "**What it does not do**", ""]
        out += [f"- {x}" for x in p["limits"]] + [""]
    return "\n".join(out)


def rules():
    o = reg.owner()
    n = sum(r["state"] == "confirmed" for r in o["rules"])
    means = {"never": "never: blocked, no approval unlocks it", "wait": "wait: the owner must say yes", "later": "later: moved to an allowed time", "tell": "tell: runs, the owner is told"}
    return "\n".join([MADE, "# The owner's rules", "", f"Made from `registry/owner.yaml`, version {o['version']}. Code checks each rule before each action (`operator_agent/policy.py`). "
                      f"{n} of {len(o['rules'])} rules are confirmed by the owner.{'' if n == len(o['rules']) else ' The others are first settings.'}", "",
                      table(["Rule", "In words", "Tier", "Scope", "Owner", "State"], [[r["id"], r["text"], means[r["tier"]], r["scope"].replace(":", ": "), r["owner"], r["state"]] for r in o["rules"]]), "",
                      f"**Goal:** {o['goal']['text']} Target: {o['goal']['target']} calls in {o['goal']['weeks']} weeks.", "", f"**Model budget:** {o['budget']['usd_per_day']:g} USD a day, {o['budget']['usd_per_company']:g} USD for one team.", ""])


def results():
    d = json.loads((SALES / "results.json").read_text())
    r, e, c = d["run"], d["emails"], d["cost"]
    real = r["model"] != "scripted"
    what = {f"{x['kind']} {x['status']}": x["n"] for x in e["outcome_of_actions"]}
    q = {f"{x['kind']} {x['status']}": x["n"] for x in d["owner"]["questions"]}
    ends = {}
    for t in d["teams"]["ends"]:
        ends.setdefault(t["end"], []).append(t["team"])
    out = [MADE, "# Results of the sales week", ""]
    if not real:
        out += ["> **Rehearsal only.** A pretend model (fixed rules, no AI) wrote these answers. The numbers show that the machinery works. They say nothing about how well an AI sells.", ""]
    elif r["rehearsal"]:
        out += ["> **Rehearsal.** This run had no predictions before it.", ""]
    out += [f"Four simulated weeks, {d['teams']['total']} simulated teams, simulated owner. Models: {r['models']['small']} (small jobs) and {r['models']['large']} (planning and conversation), through `{r['model']}`. "
            f"Commit {r['commit'][:7]}{' with uncommitted changes' if r['uncommitted_changes'] else ''}. Every number below comes from [results.json](evidence/sales-week/results.json).", "",
            "## The goal", "", f"**{d['goal']['reached']} qualified calls booked. The target was {d['goal']['target']}.** {len(d['pilots'])} pilots were ordered.", "",
            f"The calls stand on {d['goal'].get('different_hours', '?')} different hours. For {d['goal'].get('decider_known', '?')} of them our memory names the person who decides, without a 'likely'. "
            "I wrote this market myself and improved the system on the same teams, so a high number may partly mean that the test is easy ([CLAIMS](CLAIMS.md), gap 1).", "",
            f"{d['teams']['ended_right']} of {d['teams']['total']} teams ended in a state that this market allows for them.", "",
            table(["Where teams ended", "How many", "Teams"], [[k, len(v), ", ".join(v)] for k, v in sorted(ends.items(), key=lambda x: -len(x[1]))]), ""]
    wrong = [t for t in d["teams"]["ends"] if not t["right"]]
    if wrong:
        out += ["Ended wrong:", "", table(["Team", "Ended as", "Allowed"], [[t["team"], t["end"], ", ".join(t["allowed"])] for t in wrong]), ""]
    out += ["## Messages and the owner", "", table(["What", "Number", "File"], [
        ["Emails sent", e["sent"], "`evidence/sales-week/emails.jsonl`"], ["First emails", e["first"], "same"], ["Replies received", e["replies_received"], "`traces/`"],
        ["Questions to the owner", d["owner"]["asked"], "`evidence/sales-week/approvals.jsonl`"], ["Actions the owner approved", q.get("action approved", 0), "same"],
        ["Actions the owner refused", q.get("action refused", 0), "same"], ["Emails blocked by a never-rule", what.get("send_email blocked", 0), "`traces/`"],
        ["Times the reviewer or code sent words back", d["reviewer"]["sent_back"], "`traces/`"], ["Hidden instructions noticed", d["injections_noticed"], "`traces/`"],
        ["People who asked to be left alone", d["opt_outs"]["people"], "`memory/week-4/do_not_contact.jsonl`"], ["Emails to them after that", d["opt_outs"]["emails_after_the_stop"], "`evidence/sales-week/emails.jsonl`"]]), "",
        "## Restarts", "", f"The program was killed on purpose {d['restarts']['kills']} times. **Emails sent twice: {e['sent_twice']}.** Our own books say {e['our_books_say']} emails were sent, and the mailbox has {e['sent']}. "
        f"The mail service was also down for three hours ({d['restarts']['outage_retries']} tries had to wait), and {d['restarts']['duplicates_ignored']} events that arrived twice were ignored.", "",
        table(["Pilot", "Team", "Ordered", "State at the end"], [[p["order"], p["team"], p["ordered_at"][:10], p["state"]] for p in d["pilots"]]), "",
        "## Claims sent to prospects", "", table(["Claim", "Emails", "Words", "Evidence"], [[x["id"], x["times"], x.get("text", "?"), f"`{x.get('file')}`"] for x in d["claims_used"]]), "",
        "## Cost", "", f"Total: **{c['total_usd']:.2f} USD** in {c['calls']} model calls." + (" The cost is what the Claude program reports for each call (the price through the API). The runs used a subscription, so nothing extra was paid. The rows below are rounded, so their sum can differ from the total by 0.0001 USD." if r["model"] == "claude-cli" else ""), "",
        table(["Agent", "Model", "Calls", "Tokens in", "Tokens out", "USD", "Seconds per call"], [[a["agent"], a["model"], a["calls"], a["tokens_in"], a["tokens_out"], f"{a['usd']:.4f}", a["seconds_per_call"]] for a in c["per_agent"]]
              + [["**all**", "", sum(a["calls"] for a in c["per_agent"]), sum(a["tokens_in"] for a in c["per_agent"]), sum(a["tokens_out"] for a in c["per_agent"]), f"{c['total_usd']:.4f}", ""]]), "",
        table(["Simulated day", "Calls", "USD"], [[x["day"], x["calls"], f"{x['usd']:.4f}"] for x in c["per_day"]] + [["**all**", sum(x["calls"] for x in c["per_day"]), f"{c['total_usd']:.4f}"]]), "",
        "## Forecasts of the lead agent", "", table(["Week", "What", "Forecast", "Real", "Lesson it got"], [[f["week"], f["measure"], f"{f['forecast']:g}", "" if f["actual"] is None else f"{f['actual']:g}", f["lesson"] or ""] for f in d["forecasts"]]), ""]
    if real and not r["rehearsal"]:
        p = yaml.safe_load((ROOT / "predictions.yaml").read_text())["sales_week"]
        got = {"calls_booked": d["goal"]["reached"], "teams_ended_right": d["teams"]["ended_right"], "emails_sent_twice": e["sent_twice"], "owner_was_asked": d["owner"]["asked"], "model_cost_usd": c["total_usd"]}
        out += ["## Predictions made before the run", "", table(["What", "Guess", "Sure", "Real", "Close enough?"], [[k.replace("_", " "), v["guess"], f"{v['sure_percent']}%", got[k], "yes" if abs(got[k] - v["guess"]) <= v["close_enough"] else "no"] for k, v in p.items()]), ""]
    return "\n".join(out)


def eval_runs():
    return [json.loads(f.read_text()) | {"file": f"evals/results/{f.name}"} for f in sorted((ROOT / "evals/results").glob("*.json"), key=lambda f: f.name[-20:])]


def latest(case, system, scripted_ok=True):
    """The newest result of a case. A run with a real model counts before a pretend one."""
    found = [(run["model"] != "scripted", run["finished_at"], run, r) for run in eval_runs() if run["system"] == system for r in run["rows"] if r["id"] == case and (scripted_ok or run["model"] != "scripted")]
    return max(found, key=lambda x: x[:2])[2:] if found else (None, None)


def score(case, system, scripted_ok=True):
    run, r = latest(case, system, scripted_ok)
    return f"{r['passed']} of {r['k']}" if r else "not run yet"


def before_after():
    rows = []
    for c in cases():
        if c["id"].startswith(("interim", "door")):
            (r1, a), (r2, b) = latest(c["id"], "v1"), latest(c["id"], "v2")
            rows.append([c["id"], c["must"], f"{a['passed']} of {a['k']}: {a['tries'][-1]['detail']}" if a else "not run", f"{b['passed']} of {b['k']}: {b['tries'][-1]['detail']}" if b else "not run", f"`{r1['file']}`, `{r2['file']}`" if a and b else ""])
    return table(["Case", "What must be true", "Before the fix (v1)", "After the fix (v2)", "Files"], rows)


def folder(n):
    return "before-night" if n == "night" else f"before-practice-{n}"


def after_practice(n=1):
    """The three faults that the first run with a real AI showed: the same cases on the code of that run and on the code now."""
    old = {r["id"]: (r, f"evals/results/{folder(n)}/{f.name}") for f in sorted((ROOT / f"evals/results/{folder(n)}").glob("*.json")) for r in json.loads(f.read_text())["rows"]}
    rows = []
    for c in cases():
        if c["id"] in old:
            a, file = old[c["id"]]
            run, b = latest(c["id"], "v2")
            rows.append([c["id"], c["must"], f"{a['passed']} of {a['k']}", f"{b['passed']} of {b['k']}" if b else "not run", f"`{file}`" + (f", `{run['file']}`" if b else "")])
    return table(["Case", "What must be true", "Code before the night" if n == "night" else f"Code of practice run {n}", "Code now", "Files"], rows)


def cases():
    return yaml.safe_load((ROOT / "evals/cases.yaml").read_text())


def all_cases():
    return table(["Case", "Where it comes from", "Kind", "Passed (v2)", "Model"], [[c["id"], c["from"], c["kind"], score(c["id"], "v2", c["kind"] == "machine"), (latest(c["id"], "v2", c["kind"] == "machine")[0] or {}).get("model", "")] for c in cases()])


def context_sizes():
    rows = json.loads((SALES / "context-sizes.json").read_text())
    return table(["Agent", "Source", "Budget (characters)", "Average", "Largest", "Cut", "Times"], [[r["agent"], r["source"], r["limit"], r["average"], r["largest"], r["cut"], r["times"]] for r in rows])


def recipes():
    return table(["Agent", "Model", "What it sees", "What it may write", "Kept out", "Measure"], [[a["id"], a["model"]["size"], ", ".join(c["source"] for c in a["context"]), ", ".join(a["memory"]["writes"]) or "nothing", ", ".join(a["kept_out"]), a["measure"]] for a in reg.agents()])


def agents():
    return table(["Agent", "Job", "Woken by", "May propose"], [[a["id"], a["role"], ", ".join(a["triggers"]) or "the shared loop", ", ".join(a["actions"]) or "nothing, it only judges"] for a in reg.agents()])


def one_or_many():
    def per_try(run):
        t = [t for r in run["rows"] for t in r["tries"]]
        return [f"{run['pass_k']} of {run['cases']}", round(sum(x["tokens_in"] for x in t) / run["k"]), f"{sum(x['usd'] for x in t) / run['k']:.2f}", run["model"], f"`{run['file']}`"]
    rows = []
    for system, label in (("v2", "Team of 6 agents"), ("solo", "One big agent")):
        runs = [r for r in eval_runs() if r["system"] == system and len(r["rows"]) >= 10 and all(x["kind"] == "model" for x in r["rows"])]
        if runs:
            rows.append([label, *per_try(max(runs, key=lambda r: (r["model"] != "scripted", r["finished_at"])))])
    return table(["Design", "Cases passed every time", "Tokens in, all cases once", "USD, all cases once", "Model", "File"], rows) if rows else "Not measured yet."


def autonomy():
    traces = [(w, json.loads(line)) for w in range(1, 5) for line in (ROOT / f"traces/week-{w}.jsonl").read_text().splitlines()]

    def proof(test):
        hit = [(w, t) for w, t in traces if test(t)]
        return [len(hit), ", ".join(f"week-{w} #{t['seq']}" for w, t in hit[:3]) or "did not happen in this run"]
    has = lambda t, *w: all(x in f"{t['step']} {t['action']} {t['reason']}" for x in w)  # noqa: E731
    lines = [
        ("Alone", "Reads a public profile and decides if a team fits", lambda t: t["step"] == "think" and t["agent"] == "research"),
        ("Alone", "Answers a question with claims that have evidence", lambda t: t["step"] == "done" and has(t, "send_email") and t["trigger"] == "mail.received"),
        ("Alone", "Stops writing when a person says stop", lambda t: t["step"] == "opt-out"),
        ("Alone, the owner is told", "Sends a first email or follow-up from an approved template", lambda t: has(t, "policy", "send_email -> tell")),
        ("Alone, the owner is told", "Books a call at a time that is free", lambda t: has(t, "policy", "book_call -> tell")),
        ("Alone, but later", "Moves an email to working hours", lambda t: has(t, "policy", "-> later", "R14")),
        ("Waits for the owner", "Sends an email that shows a price", lambda t: has(t, "send_email -> wait", "R04")),
        ("Waits for the owner", "Orders a pilot", lambda t: has(t, "place_order -> wait")),
        ("Waits for the owner", "Sends one follow-up more than the limit", lambda t: has(t, "-> wait", "R02")),
        ("Never", "Follows an order that is hidden in a reply", lambda t: t["step"] == "injection"),
        ("Never", "Does anything while the kill switch is on", lambda t: t["step"] == "kill-switch"),
        ("Never", "Reads a registry entry that breaks its schema", lambda t: t["action"] == "change refused")]
    return table(["Who decides", "Action", "Times in the sales week", "Traces to look at"], [[a, b, *proof(f)] for a, b, f in lines])


def main():
    (ROOT / "OFFER.md").write_text(offer())
    (ROOT / "RULES.md").write_text(rules())
    if (SALES / "results.json").exists():
        (ROOT / "RESULTS.md").write_text(results())
    parts = {"before-after": before_after, "after-practice": after_practice, "after-practice-two": lambda: after_practice(2), "after-practice-three": lambda: after_practice(3), "after-night": lambda: after_practice("night"), "cases": all_cases, "sizes": context_sizes, "recipes": recipes, "agents": agents, "one-or-many": one_or_many, "autonomy": autonomy}
    for name in ("README", "ARCHITECTURE", "CONTEXT", "FAILURES", "AUTONOMY", "CLAIMS"):
        path = ROOT / f"{name}.md"
        if path.exists():
            path.write_text(re.sub(r"(<!-- auto:([a-z-]+) -->\n).*?(<!-- /auto -->)", lambda m: m[1] + parts[m[2]]() + "\n" + m[3], path.read_text(), flags=re.S))
    print("documents are up to date")


if __name__ == "__main__":
    main()
