"""Memory in three scopes: prospect (people and companies), work (what is open, what was promised), business.

Each entry says who wrote it, from which source and when. A new value for the same key REPLACES the old one: the old
row stays, with a pointer to the new one. "Forget me" wipes the words but keeps the stop sign.
Prices are never kept here. They live in the product registry only.
"""


class Memory:
    def __init__(self, db):
        self.db = db

    def write(self, scope, subject, key, value, source, at, by):
        with self.db.tx():
            old = self.db.one("SELECT id,value FROM memory WHERE scope=? AND subject=? AND key=? AND replaced_by IS NULL "
                              "AND forgotten_at IS NULL", scope, subject, key)
            if old and old["value"] == value:
                return old["id"]          # nothing new
            cur = self.db.run("INSERT INTO memory(scope,subject,key,value,source,at,by_agent) VALUES(?,?,?,?,?,?,?)",
                              scope, subject, key, value, source, at, by)
            if old:
                self.db.run("UPDATE memory SET replaced_by=? WHERE id=?", cur.lastrowid, old["id"])
            return cur.lastrowid

    def read(self, scope, subject=None):
        """Only entries that are true now."""
        q = "SELECT * FROM memory WHERE scope=? AND replaced_by IS NULL AND forgotten_at IS NULL AND closed_at IS NULL"
        return self.db.all(q + (" AND subject=?" if subject else "") + " ORDER BY id", *([scope, subject] if subject else [scope]))

    # ---------- promises ----------
    def promise(self, person, text, source, at, by):
        n = self.db.val("SELECT count(*) FROM memory WHERE scope='work' AND subject=? AND key LIKE 'promise:%'", person)
        for e in self.promises(person):
            if e["value"] == text:
                return e["id"]
        return self.write("work", person, f"promise:{n + 1}", text, source, at, by)

    def promises(self, person):
        return [e for e in self.read("work", person) if e["key"].startswith("promise:")]

    def close_promises(self, person, at):
        self.db.run("UPDATE memory SET closed_at=? WHERE scope='work' AND subject=? AND key LIKE 'promise:%' "
                    "AND closed_at IS NULL", at, person)

    # ---------- forgetting ----------
    def forget_person(self, person, at):
        """Remove what we know and what they wrote. Keep one thing: 'do not contact', or we would write again."""
        gone = "[forgotten on request]"
        with self.db.tx():
            p = self.db.one("SELECT * FROM people WHERE id=?", person)
            self.db.run("UPDATE memory SET value=?, forgotten_at=? WHERE subject=? OR source IN "
                        "(SELECT id FROM messages WHERE person=?)", gone, at, person, person)
            self.db.run("UPDATE messages SET subject=?, body=?, meta='{}' WHERE person=?", gone, gone, person)
            self.db.run("UPDATE people SET name=?, role='', opted_out=coalesce(opted_out,?), forgotten=1 WHERE id=?",
                        gone, at, person)
            self.db.run("UPDATE traces SET context=?, detail=? WHERE person=?", gone, gone, person)
            self.db.run("UPDATE actions SET body=json_object('forgotten',1) WHERE person=?", person)
            self.db.run("UPDATE approvals SET shown=?, edited=NULL WHERE person=?", gone, person)
            threads = [f"job:{r['id']}" for r in self.db.all("SELECT id FROM events WHERE person=? OR (company=? AND type='prospect.new')", person, p["company"])]
            threads += [f"action:{r['key']}" for r in self.db.all("SELECT key FROM actions WHERE person=?", person)]
            self.db.put("wipe", self.db.get("wipe", []) + threads)
            self.db.run("UPDATE events SET payload='{}' WHERE person=?", person)
            names = [n for n in ([p["name"], *p["name"].split()] if p["name"] != gone else []) if len(n) > 2]
            for n in names:              # the name can also stand in a colleague's note, or in the research about the team
                for table, cols in (("memory", ["value"]), ("traces", ["context", "detail", "reason"]), ("events", ["payload"]),
                                    ("companies", ["reason", "profile"]), ("approvals", ["shown", "edited"]), ("messages", ["body"])):
                    key = "subject" if table == "memory" else "id" if table == "companies" else "company"
                    for c in cols:
                        self.db.run(f"UPDATE {table} SET {c}=replace({c},?,'[person]') WHERE {key}=?", n, p["company"])
