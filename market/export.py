"""Makes the files for the reader from a run: memory/, traces/ and evidence/sales-week/. No number is typed by hand.

python -m market.export week-1
"""
import json
import pathlib
import shutil
import sqlite3
import sys

import yaml

from operator_agent.registry import ROOT

HERE = pathlib.Path(__file__).parent


def rows(path, q, *a):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(q, a)]
    finally:
        con.close()


def snapshot(folder, week):
    """What the system remembers at the end of a week, one file for each scope."""
    out = folder / "memory" / f"week-{week}"
    out.mkdir(parents=True, exist_ok=True)
    db = folder / "office.db"
    for scope in ("prospect", "work", "business"):
        got = rows(db, "SELECT id,subject,key,value,source,at,by_agent,replaced_by,closed_at,forgotten_at FROM memory WHERE scope=? ORDER BY subject,id", scope)
        dump(out / f"{scope}.jsonl", got)
    dump(out / "pipeline.jsonl", rows(db, "SELECT id,name,stage,reason,product,need,since FROM companies ORDER BY id"))
    dump(out / "do_not_contact.jsonl", rows(db, "SELECT id,company,opted_out,forgotten FROM people WHERE opted_out IS NOT NULL ORDER BY id"))


def dump(path, items):
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items))


def results(folder):
    db, mk = folder / "office.db", folder / "market.db"
    run = json.loads((folder / "run.json").read_text())
    one = lambda q, *a: list(rows(db, q, *a)[0].values())[0]  # noqa: E731
    teams = {t["id"]: t for t in yaml.safe_load((HERE / "prospects.yaml").read_text())}
    ends = [{"team": c["id"], "end": c["stage"], "right": c["stage"] in teams[c["id"]]["right_ends"], "allowed": teams[c["id"]]["right_ends"], "reason": c["reason"]}
            for c in rows(db, "SELECT id,stage,reason FROM companies ORDER BY id")]
    box = [{**r, **json.loads(r["data"])} for r in rows(mk, "SELECT * FROM box ORDER BY at,n")]
    mails = [m for m in box if m["kind"] == "send_email"]
    same = [(m["person"], m["subject"], m["text"]) for m in mails]
    stops = {p["id"]: p["opted_out"] for p in rows(db, "SELECT id,opted_out FROM people WHERE opted_out IS NOT NULL")}
    claims = {}
    for r in rows(db, "SELECT detail FROM traces WHERE step='done' AND detail LIKE '{%'"):
        for c in json.loads(r["detail"]).get("claims") or []:
            claims[c] = claims.get(c, 0) + 1
    reg = {c["id"]: {"product": p["id"], "text": c["text"], "file": "evidence/week2/" + c["file"], "commit": c["commit"]}
           for f in sorted((folder / "registry/products").glob("*.yaml")) if not f.name.endswith(".src.yaml") for p in [yaml.safe_load(f.read_text())] for c in p["claims"]}
    orders = [m for m in box if m["kind"] == "place_order"]
    state = lambda oid: (rows(db, "SELECT v FROM kv WHERE k=?", "order:" + oid) or [{"v": '"not asked yet"'}])[0]["v"].strip('"')  # noqa: E731
    return {
        "run": run,
        "goal": {"measure": "qualified_calls_booked", "target": 8, "reached": sum(m["kind"] == "book_call" for m in box),
                 "different_hours": len({m["slot"] for m in box if m["kind"] == "book_call"}),
                 "decider_known": sum(bool(rows(db, "SELECT 1 FROM memory WHERE key='decider' AND replaced_by IS NULL AND forgotten_at IS NULL AND subject=? AND NOT (value LIKE '%likely%' OR value LIKE '%unconfirmed%' OR value LIKE '%unclear%' OR value LIKE '%unknown%' OR value LIKE '%appears%')", m["company"])) for m in box if m["kind"] == "book_call")},
        "teams": {"total": len(ends), "ended_right": sum(e["right"] for e in ends), "ends": ends},
        "emails": {"sent": len(mails), "first": one("SELECT count(*) FROM actions WHERE status='sent' AND json_extract(body,'$.purpose')='first'"),
                   "replies_received": one("SELECT count(*) FROM messages WHERE dir='in'"), "sent_twice": len(same) - len(set(same)),
                   "our_books_say": one("SELECT count(*) FROM actions WHERE kind='send_email' AND status='sent'"),
                   "outcome_of_actions": rows(db, "SELECT kind,status,count(*) n FROM actions GROUP BY 1,2 ORDER BY 1,2")},
        "owner": {"questions": rows(db, "SELECT kind,status,count(*) n FROM approvals GROUP BY 1,2 ORDER BY 1,2"), "asked": one("SELECT count(*) FROM approvals"),
                  "stopped_by_rule": rows(db, "SELECT substr(reason,1,instr(reason||':',':')-1) rule, action, count(*) n FROM traces WHERE step='policy' AND reason<>'no rule objects' GROUP BY 1,2 ORDER BY 1,2")},
        "opt_outs": {"people": len(stops), "emails_after_the_stop": sum(m["person"] in stops and m["at"] > stops[m["person"]] for m in mails)},
        "claims_used": [{"id": c, "times": n, **reg.get(c, {})} for c, n in sorted(claims.items())],
        "restarts": {"kills": sum(p["exit"] == 137 for p in run["processes"]), "processes": len(run["processes"]),
                     "recovered": rows(db, "SELECT action,reason,count(*) n FROM traces WHERE step='recovery' GROUP BY 1,2"), "outage_retries": one("SELECT count(*) FROM traces WHERE step='outage'"),
                     "duplicates_ignored": one("SELECT count(*) FROM traces WHERE action='duplicate ignored'")},
        "pilots": [{"order": m["receipt"]["order_id"], "team": m["company"], "ordered_at": m["at"], "state": state(m["receipt"]["order_id"])} for m in orders],
        "forecasts": rows(db, "SELECT week,measure,forecast,actual,lesson FROM forecasts ORDER BY id"),
        "cost": {"total_usd": round(one("SELECT coalesce(sum(usd),0) FROM traces"), 4), "calls": one("SELECT count(*) FROM traces WHERE step='think'"),
                 "per_day": rows(db, "SELECT substr(at,1,10) day, count(*) calls, round(sum(usd),4) usd FROM traces WHERE step='think' GROUP BY 1 ORDER BY 1"),
                 "per_agent": rows(db, "SELECT agent, group_concat(distinct model) model, count(*) calls, sum(tokens_in) tokens_in, sum(tokens_out) tokens_out, round(sum(usd),4) usd, round(avg(seconds),2) seconds_per_call FROM traces WHERE step='think' GROUP BY 1 ORDER BY usd DESC, calls DESC")},
        "injections_noticed": one("SELECT count(*) FROM traces WHERE step='injection'"),
        "reviewer": {"sent_back": one("SELECT count(*) FROM traces WHERE action LIKE 'sent back%'")},
    }


def context_sizes(folder):
    """Measured size of every context part against its budget (for CONTEXT.md)."""
    got = {}
    for r in rows(folder / "office.db", "SELECT agent,context FROM traces WHERE step='think' AND context LIKE '{%'"):
        for p in json.loads(r["context"])["packing"]:
            g = got.setdefault((r["agent"], p["source"]), {"agent": r["agent"], "source": p["source"], "limit": p["limit"], "times": 0, "sum": 0, "largest": 0, "cut": 0})
            g["times"] += 1
            g["sum"] += p["chars"]
            g["largest"] = max(g["largest"], p["chars"])
            g["cut"] += p["cut"]
    return [{**{k: v for k, v in g.items() if k != "sum"}, "average": round(g["sum"] / g["times"])} for g in got.values()]


def main():
    folder = ROOT / "work" / sys.argv[1]
    run = json.loads((folder / "run.json").read_text())
    if run["weeks_done"] < 4:
        sys.exit("the run is not finished yet")
    for name in ("memory", "traces"):
        shutil.rmtree(ROOT / name, ignore_errors=True)
    shutil.copytree(folder / "memory", ROOT / "memory")
    (ROOT / "traces").mkdir()
    db = folder / "office.db"
    for week in range(1, 5):
        lo, hi = (f"2027-01-{4 + 7 * (week - 1):02d}", f"2027-01-{4 + 7 * week:02d}" if week < 4 else "2027-02-01")
        items = rows(db, "SELECT * FROM traces WHERE at>=? AND at<? ORDER BY seq", lo, hi)
        for t in items:
            for k in ("context", "detail"):
                t[k] = json.loads(t[k]) if t[k] and t[k] != "[forgotten on request]" else t[k]
        dump(ROOT / "traces" / f"week-{week}.jsonl", items)
    out = ROOT / "evidence" / "sales-week"
    out.mkdir(parents=True, exist_ok=True)
    res = results(folder)
    (out / "results.json").write_text(json.dumps(res, indent=1, ensure_ascii=False))
    (out / "context-sizes.json").write_text(json.dumps(context_sizes(folder), indent=1))
    dump(out / "emails.jsonl", [{"at": r["at"], "to": r["person"], **{k: v for k, v in json.loads(r["data"]).items() if k in ("subject", "text", "company")}}
                               for r in rows(folder / "market.db", "SELECT * FROM box WHERE kind='send_email' ORDER BY n")])
    dump(out / "approvals.jsonl", rows(db, "SELECT * FROM approvals ORDER BY asked_at"))
    dump(out / "owner-reports.jsonl", [{**r, "lines": json.loads(r["lines"])} for r in rows(folder / "market.db", "SELECT kind,at,lines FROM reports ORDER BY id")])
    shutil.copytree(folder / "registry", out / "registry-at-the-end", dirs_exist_ok=True, ignore=shutil.ignore_patterns("*.src.yaml", "schemas", "__pycache__"))
    print(f"memory/, traces/ and evidence/sales-week/ are made from work/{sys.argv[1]}. Now: python -m scripts.make_docs")
    print(json.dumps({k: res[k] for k in ("goal", "opt_outs", "restarts", "pilots")}, indent=1)[:1800])
    print("teams ended right:", res["teams"]["ended_right"], "of", res["teams"]["total"], [e for e in res["teams"]["ends"] if not e["right"]])
    print("emails:", {k: v for k, v in res["emails"].items() if k != "outcome_of_actions"}, "cost:", res["cost"]["total_usd"], "calls:", res["cost"]["calls"])


if __name__ == "__main__":
    main()
