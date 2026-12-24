"""The site diary: one row for every step, with what started it, who did it, what they saw, the cost and the reason."""
import datetime as dt
import json


def write(db, now, step, event=None, agent=None, action=None, reason=None, usage=None, context=None, detail=None,
          person=None, company=None):
    u, e, a = usage or {}, event or {}, agent or {}
    with db.tx():
        db.run("INSERT INTO traces(at,wall,event,trigger,agent,agent_version,step,company,person,action,reason,model,"
               "tokens_in,tokens_out,usd,seconds,context,detail) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               now, dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds"), e.get("id"), e.get("type"),
               a.get("id", "code"), a.get("version"), step, company or e.get("company"), person or e.get("person"),
               action, reason, u.get("model"), u.get("tokens_in", 0), u.get("tokens_out", 0), u.get("usd", 0.0),
               u.get("seconds", 0.0), json.dumps(context) if context is not None else None,
               json.dumps(detail, ensure_ascii=False) if detail is not None else None)
