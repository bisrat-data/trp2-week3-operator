"""The five tools against the rules of the operator contract v1 (PDF of 24 Dec)."""
import asyncio
import json

import pytest

from simhours import door as d
from simhours.relay import Relay

START = {"run_id": "r1", "client_name": "c", "brief": "b", "goal": {"text": "t", "measure": "m"}, "virtual_now": "2027-01-01T00:00:00Z",
         "world": {"mcp_url": "https://world.example/mcp", "operator_token": "very-secret-token", "expires_at": "x"}}


class Slow:
    calls = 0

    def __init__(self, seconds=0.0):
        self.seconds = seconds

    async def open_session(self, door, s):
        Slow.opened = getattr(Slow, "opened", 0) + 1

    async def event(self, door, e):
        self.calls += 1
        await asyncio.sleep(self.seconds)
        return {"status": "handled", "summary": f"work {self.calls}"}


def test_describe_has_the_exact_words(tmp_path):
    x = d.Door(tmp_path).describe()
    assert x["contract"] == "operator" and x["contract_version"] == "1" and x["name"] and x["version"]


def test_everything_happens_once_also_after_a_restart(tmp_path):
    async def go():
        b = Slow()
        a = d.Door(tmp_path, b)
        one = await a.start_session(**START)
        assert one["accepted"] is True and one == await a.start_session(**START)
        e = dict(event_id="e1", kind="tick", virtual_now="n", payload={})
        r = await asyncio.gather(a.deliver(**e), a.deliver(**e))
        assert r[0] == r[1] and b.calls == 1
        again = d.Door(tmp_path, b)                       # a new process
        assert await again.deliver(**e) == r[0] and b.calls == 1
        assert await again.start_session(**START) == one
    asyncio.run(go())


def test_slow_work_is_deferred_and_then_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(d, "ANSWER_WITHIN", 0.05)

    async def go():
        b = Slow(0.2)
        a = d.Door(tmp_path, b)
        await a.start_session(**START)
        assert (await a.deliver("e1", "tick", "n", {}))["status"] == "deferred"
        assert a.status()["state"] == "working"
        await asyncio.sleep(0.3)
        assert (await a.deliver("e1", "tick", "n", {}))["status"] == "handled" and b.calls == 1
    asyncio.run(go())


def test_after_stop_no_write_reaches_the_world(tmp_path):
    from simhours.world import Stopped, World

    async def go():
        a = d.Door(tmp_path, Slow())
        await a.start_session(**START)
        one = await a.stop("s1", "owner says stop", "n")
        assert one["stopped"] and one == await a.stop("s1", "x", "n") and a.status()["state"] == "stopped"
        assert (await a.deliver("e2", "tick", "n", {}))["status"] == "ignored"
        with pytest.raises(Stopped):
            await World(a, a.session()).call("send_mail", {})
    asyncio.run(go())


def test_no_key_in_any_saved_record(tmp_path):
    async def go():
        a = d.Door(tmp_path, Slow())
        await a.start_session(**START)
        await a.deliver("e1", "tick", "n", {"operator_token": "very-secret-token"})
    asyncio.run(go())
    text = "".join(f.read_text() for f in tmp_path.rglob("*.jsonl"))
    assert "session" in text or "run_id" in text
    assert "very-secret-token" not in text


def test_relay_answers_a_letter_that_comes_twice_once(tmp_path):
    sent = []

    class Line:
        async def call_tool(self, name, args):
            if name == "endpoint_reply":
                sent.append(args)
            return type("R", (), {"structured_content": {"status": "accepted"}, "content": []})()

    async def go():
        b = Slow()
        r = Relay(d.Door(tmp_path, b))
        r.session = Line()
        letter = {"message_id": "m1", "kind": "call", "tool": "deliver", "args": {"event_id": "e1", "kind": "tick", "virtual_now": "n", "payload": {}}}
        await asyncio.gather(r.handle(r.session, letter), r.handle(r.session, letter))
        await r.handle(r.session, {"message_id": "m2", "kind": "health"})
        assert b.calls == 1 and sent[0]["output"] == sent[1]["output"] and sent[2]["output"]["contract"] == "operator"
        json.dumps(sent)
    asyncio.run(go())
