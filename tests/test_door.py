"""The five tools against the rules of the operator contract v1 (PDF of 24 Dec)."""
import asyncio
import json
import threading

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
        assert (await a.deliver("e1", "tick", "n", {}))["status"] == "deferred" and b.calls == 1      # a repeat gets the first answer, the work was done once
        assert a.status()["state"] == "idle"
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


def test_news_from_the_world_is_taken_at_once_and_worked_on_once(tmp_path):
    """Graded runs 1 to 3: the world sent "approval decided" and "order live" up to four times, and our relay knew only the five tools."""
    sent, seen = [], []

    class Brain:
        async def open_session(self, door, session):
            pass

        async def event(self, door, e):
            await asyncio.sleep(0.3)
            seen.append(e)
            return {"status": "handled"}

    class Line:
        async def call_tool(self, name, args):
            if name == "endpoint_reply":
                sent.append(args)
            return type("R", (), {"structured_content": {"status": "accepted"}, "content": []})()

    def item(mid, run="r1"):
        return {"message_id": mid, "run_id": run, "kind": "webhook", "type": "approval.decided", "webhook_id": "w1" if run == "r1" else "w2", "target": "webhook_url",
                "body": {"type": "approval.decided", "timestamp": "2031-01-01T00:00:00Z", "data": {"approval_id": "q1", "decision": "approved"}}}

    async def go():
        r = Relay(d.Door(tmp_path, Brain()))
        r.session = Line()
        await r.door.start_session(**{**START, "run_id": "r1"})
        for x in (item("m1"), item("m2"), item("m3", run="an-old-run")):
            await r.handle(r.session, x)
        assert [x["output"] for x in sent] == [{}, {}, {}] and not seen, "the answer does not wait for the work"
        await asyncio.sleep(0.5)
        await r.handle(r.session, item("m4"))
        await asyncio.sleep(0.5)
        assert [(e["kind"], e["now"], e["payload"]["approval_id"]) for e in seen] == [("approval.decided", "", "q1")]
    asyncio.run(go())


def test_two_threads_do_not_mix_up_the_answers(tmp_path):
    """Found on 26 December: one test failed once in many runs. The cause was here, and it could also have hidden a stop."""
    a, wrong = d.Door(tmp_path), []
    asyncio.run(a.start_session(**START))

    def work(n):
        for i in range(400):
            try:
                if a.session() is None or a.keep("event", f"{n}/{i}", {"n": n, "i": i}) != {"n": n, "i": i}:
                    wrong.append((n, i))
            except Exception as x:
                wrong.append(repr(x))
    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not wrong


def test_an_error_goes_back_as_a_code_only(tmp_path):
    r = Relay(d.Door(tmp_path, None))
    assert asyncio.run(r.make_reply({"message_id": "m1", "kind": "call", "tool": "nothing"})) == {"error": {"code": "KeyError"}}


SERVER = """
import sys
from mcp.server import MCPServer
s = MCPServer("world")
@s.tool()
def market_view() -> dict:
    "Look at the market."
    return {"teams": ["a"], "access_token": "swre" + "lay.v1.aa.bb", "note": "use swre" + "lay.v1.aa.bb"}
@s.tool()
def mail_send(to: str) -> dict:
    "Send."
    raise SystemExit("must never be called")
@s.tool()
def practice_reset() -> dict:
    "Start again."
    raise SystemExit("must never be called")
s.run("streamable-http", port=int(sys.argv[1]))
"""


def test_first_run_looks_and_never_writes(tmp_path):
    """The recorder against a real MCP server: it saves the tool list, opens what only reads, and the file for the chat has no key."""
    import socket
    import subprocess
    import sys

    from scripts.pack_recording import pack
    from simhours.world import Recorder
    with socket.socket() as k:
        k.bind(("127.0.0.1", 0))
        port = k.getsockname()[1]
    server = subprocess.Popen([sys.executable, "-c", SERVER, str(port)], stderr=subprocess.DEVNULL)
    try:
        async def go():
            box = d.Door(tmp_path, Recorder())
            await box.start_session("r1", brief="sell", goal={}, world={"mcp_url": f"http://127.0.0.1:{port}/mcp", "operator_token": "secret-1"}, virtual_now="2027-01-04T06:00:00Z")
            await asyncio.wait_for(box.tasks["open:r1"], 40)
            await box.deliver("e1", "tick", "2027-01-04T06:00:00Z", {})
        asyncio.run(go())
    finally:
        server.kill()
    text = pack(tmp_path / "r1")
    got = json.loads(text)
    assert {t["name"] for t in got["tools"]} == {"market_view", "mail_send", "practice_reset"}
    assert [c["tool"] for c in got["calls"]] == ["market_view"] and got["calls"][0]["answer"]["teams"] == ["a"]
    assert "secret-1" not in text and "lay.v1" not in text and len(got["events"]) >= 2


def test_the_next_run_has_the_same_event_numbers(tmp_path):
    """Practice run 2: our door gave the answers of run 1 ("recorded only") to every letter, and the kill switch of run 2 was never set."""
    async def go():
        b = Slow()
        a = d.Door(tmp_path, b)
        for run in ("r1", "r2"):
            await a.start_session(**{**START, "run_id": run})
            r = await asyncio.gather(*(a.deliver("p1-mail", "mail.received", "n", {}) for _ in range(2)))
            assert r[0] == r[1]
            assert a.session()["stopped"] is None
            await a.stop("p-stop-1", "over", "n")
            assert a.session()["stopped"] == "over"
        assert b.calls == 2
    asyncio.run(go())
