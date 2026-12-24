"""The site office filing cabinet: one SQLite file that survives a crash.

Everything the system must still know after a restart is a row here: events to handle, actions and whether they
happened, approvals, memory, messages, traces. LangGraph's own checkpoints are in a second file beside it.
"""
import json
import pathlib
import sqlite3
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, type TEXT, person TEXT, company TEXT, payload TEXT,
  due_at TEXT, status TEXT DEFAULT 'new', note TEXT, seq INTEGER);
CREATE TABLE IF NOT EXISTS companies(id TEXT PRIMARY KEY, name TEXT, stage TEXT, reason TEXT, product TEXT, fit TEXT,
  need TEXT, profile TEXT, since TEXT);
CREATE TABLE IF NOT EXISTS people(id TEXT PRIMARY KEY, company TEXT, name TEXT, role TEXT, email TEXT,
  opted_out TEXT, stance TEXT, forgotten INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, person TEXT, company TEXT, dir TEXT, at TEXT, subject TEXT,
  body TEXT, meta TEXT, seq INTEGER);
CREATE TABLE IF NOT EXISTS memory(id INTEGER PRIMARY KEY, scope TEXT, subject TEXT, key TEXT, value TEXT,
  source TEXT, at TEXT, by_agent TEXT, replaced_by INTEGER, closed_at TEXT, forgotten_at TEXT);
CREATE TABLE IF NOT EXISTS actions(key TEXT PRIMARY KEY, kind TEXT, person TEXT, company TEXT, agent TEXT, event TEXT,
  body TEXT, status TEXT, tier TEXT, rules TEXT, versions TEXT, created_at TEXT, done_at TEXT, receipt TEXT, seq INTEGER);
CREATE TABLE IF NOT EXISTS approvals(id TEXT PRIMARY KEY, action_key TEXT, kind TEXT, shown TEXT, fingerprint TEXT,
  why TEXT, rules TEXT, status TEXT, asked_at TEXT, decided_at TEXT, note TEXT, edited TEXT, company TEXT, person TEXT);
CREATE TABLE IF NOT EXISTS traces(seq INTEGER PRIMARY KEY, at TEXT, wall TEXT, event TEXT, trigger TEXT, agent TEXT,
  agent_version INTEGER, step TEXT, company TEXT, person TEXT, action TEXT, reason TEXT, model TEXT, tokens_in INTEGER,
  tokens_out INTEGER, usd REAL, seconds REAL, context TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS forecasts(id INTEGER PRIMARY KEY, week INTEGER, measure TEXT, forecast REAL, actual REAL,
  at TEXT, scored_at TEXT, lesson TEXT);
CREATE INDEX IF NOT EXISTS ev_due ON events(status, due_at, seq);
CREATE INDEX IF NOT EXISTS msg_person ON messages(person, seq);
"""


class DB:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.path, isolation_level=None, timeout=30, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA synchronous=FULL")   # a saved note is really on the disk
        self.con.executescript(SCHEMA)
        self._depth = 0

    @contextmanager
    def tx(self):
        """All or nothing: either every line inside is saved, or none."""
        if self._depth:
            self._depth += 1
            try:
                yield
            finally:
                self._depth -= 1
            return
        self.con.execute("BEGIN IMMEDIATE")
        self._depth = 1
        try:
            yield
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        else:
            self.con.execute("COMMIT")
        finally:
            self._depth = 0

    def run(self, sql, *args):
        return self.con.execute(sql, args)

    def all(self, sql, *args):
        return [dict(r) for r in self.con.execute(sql, args)]

    def one(self, sql, *args):
        r = self.con.execute(sql, args).fetchone()
        return dict(r) if r else None

    def val(self, sql, *args):
        r = self.con.execute(sql, args).fetchone()
        return r[0] if r else None

    def get(self, k, default=None):
        v = self.val("SELECT v FROM kv WHERE k=?", k)
        return default if v is None else json.loads(v)

    def put(self, k, v):
        self.run("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, json.dumps(v))

    def next_seq(self):
        n = self.get("seq", 0) + 1
        self.put("seq", n)
        return n

    def add_event(self, id, type, due_at, person=None, company=None, payload=None):
        """The same event id twice is one event: Sim Hours and real mailboxes do deliver things twice."""
        with self.tx():
            cur = self.run("INSERT OR IGNORE INTO events(id,type,person,company,payload,due_at,seq) VALUES(?,?,?,?,?,?,?)",
                           id, type, person, company, json.dumps(payload or {}), due_at, self.next_seq())
        return cur.rowcount == 1
