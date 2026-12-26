"""The relay: our program phones OUT to Sim Hours and collects its letters, so no public address is needed.

Adapted from Week 2 (harness/relay.py), which ran 19 times there. Kept: 4 clerks with short polls, the answer cache,
a reply that survives a lost line, reconnecting. New: the 5 operator tools. Removed by
mistake and back since graded run 3: the news (kind "webhook") that the world sends without a letter.

Run:  python -m simhours.relay            (SIMHOURS_OPERATOR_RELAY_KEY must be set)
      python -m simhours.relay --look-only   (lists the tools, writes nothing)
      python -m simhours.relay --check    (only tests the key)
"""
import asyncio
import fcntl
import json
import logging
import os
import pathlib
import signal
import sys
import time

import httpx2 as httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from operator_agent import models
from simhours.backoff import HttpWatch, wait_seconds
from simhours.door import HOME, Door
from simhours.client_office import ClientOffice
from simhours.world import Recorder

log = logging.getLogger("relay")
URL = os.environ.get("SIMHOURS_RELAY_URL", "https://simhours.10academy.org/api/mcp/relay")
POLLERS, WAIT_SECONDS, IDLE, CALL_TIMEOUT, STALE, REPLY_FOR = 4, 1, 0.25, 20, 45, 60


def as_dict(result):
    if getattr(result, "structured_content", None):
        return result.structured_content
    for part in result.content or []:
        if getattr(part, "text", None):
            try:
                return json.loads(part.text)
            except ValueError:
                return {"text": part.text}
    return {}


def find_call(item):
    """Tool name and arguments of a letter. Real Week 2 letters had: args, deadline_ms, kind, message_id, run_id, tool."""
    body = item.get("call") or item.get("request") or item.get("payload") or item
    args = body.get("arguments") or body.get("args") or body.get("input") or {}
    return body.get("tool") or body.get("name") or "", args


class Relay:
    def __init__(self, door):
        self.door, self.session, self.watch = door, None, HttpWatch()
        self.replies, self.busy, self.tasks, self.last_ok = {}, {}, set(), time.monotonic()

    async def answer(self, item):
        name, args = find_call(item)
        if item.get("kind") == "health" or name == "describe":
            return self.door.describe()
        if name == "status":
            return self.door.status()
        if name in ("start_session", "deliver", "stop"):
            return await getattr(self.door, name)(**args)
        if item.get("kind") == "webhook":            # news that the world sends by itself: an approval was decided, an order is live
            return self.door.news(item)
        if item.get("kind") == "probe":
            return {"ok": True}
        raise KeyError(f"unknown tool {name!r}")

    async def handle(self, session, item):
        mid = item["message_id"]
        ack = asyncio.create_task(self.ack(session, mid))
        if mid not in self.busy:                 # a letter offered twice is worked on once
            self.busy[mid] = asyncio.create_task(self.make_reply(item))
        reply = await self.busy[mid]
        got = await self.send(mid, reply)
        log.info("%s %s -> %s", item.get("kind"), find_call(item)[0], got.get("status"))
        await ack

    async def make_reply(self, item):
        try:
            return {"output": await self.answer(item)}
        except Exception as x:
            log.exception("letter %s failed", item.get("message_id"))
            return {"error": {"code": type(x).__name__}}        # the contract knows only a code

    async def ack(self, session, mid):
        try:
            await asyncio.wait_for(session.call_tool("endpoint_inbox_ack", {"message_id": mid}), CALL_TIMEOUT)
        except Exception as x:
            log.warning("ack failed: %s", type(x).__name__)

    async def send(self, mid, reply):
        end, n = time.monotonic() + REPLY_FOR, 0
        while time.monotonic() < end:
            if self.session is None:
                await asyncio.sleep(0.2)
                continue
            try:
                r = await asyncio.wait_for(self.session.call_tool("endpoint_reply", {"message_id": mid, **reply}), 8)
                return as_dict(r)
            except Exception as x:
                n += 1
                log.warning("reply failed (%s), trying again", type(x).__name__)
                await asyncio.sleep(min(3, wait_seconds(n)))
        return {"status": "not delivered"}

    async def clerk(self, session, n):
        await asyncio.sleep(n * 0.3)
        failures = 0
        while True:
            await self.watch.respect_retry_after()
            try:
                got = as_dict(await asyncio.wait_for(session.call_tool("endpoint_inbox_next", {"wait_s": WAIT_SECONDS}), CALL_TIMEOUT))
            except Exception:
                failures += 1
                if self.watch.refused(5, 120) or time.monotonic() - self.last_ok > 10 or failures > 3:
                    raise
                await asyncio.sleep(wait_seconds(failures))
                continue
            failures, self.last_ok = 0, time.monotonic()
            if got.get("item"):
                t = asyncio.create_task(self.handle(session, got["item"]))
                self.tasks.add(t)
                t.add_done_callback(self.tasks.discard)
            else:
                await asyncio.sleep(IDLE)

    async def watchdog(self):
        said = time.monotonic()
        while True:
            await asyncio.sleep(15)
            if time.monotonic() - self.last_ok > STALE:
                raise TimeoutError("no answer from the relay")
            if time.monotonic() - said > 300:
                log.info("ALIVE")
                said = time.monotonic()

    async def run(self, key):
        failures = 0
        while True:
            started = time.monotonic()
            try:
                async with httpx.AsyncClient(headers={"Authorization": f"Bearer {key}"}, timeout=httpx.Timeout(60.0), event_hooks=self.watch.hooks()) as http:
                    async with streamable_http_client(URL, http_client=http) as (r, w, *_):
                        async with ClientSession(r, w) as s:
                            await asyncio.wait_for(s.initialize(), 30)
                            self.session, self.last_ok = s, time.monotonic()
                            log.info("connected to %s", URL)
                            async with asyncio.TaskGroup() as g:
                                g.create_task(self.watchdog())
                                for n in range(POLLERS):
                                    g.create_task(self.clerk(s, n))
            except Exception as x:
                self.session = None
                if self.watch.refused(5, 60):
                    log.error("the relay does not accept our key (401). Check the endpoint in Sim Hours.")
                    return
                failures = 1 if time.monotonic() - started > 60 else failures + 1
                while isinstance(x, BaseExceptionGroup):
                    x = x.exceptions[0]
                log.error("line lost (%s: %s), calling again", type(x).__name__, str(x)[:150])
                await asyncio.sleep(min(10, wait_seconds(failures)))


async def check(key):
    async with httpx.AsyncClient(timeout=30) as http:
        r = await http.post(URL, headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream", "Content-Type": "application/json"},
                            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "operator", "version": "1"}}})
    print("key accepted" if r.status_code == 200 else f"HTTP {r.status_code}: key NOT accepted")


def other_relays():
    """Numbers of the relay programs that already run on this computer, also older versions of this file."""
    found = []
    for f in pathlib.Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = f.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if int(f.parent.name) != os.getpid() and "simhours.relay" in words and "python" in words[0] and "--check" not in words:
            found.append(int(f.parent.name))
    return sorted(found)


def only_one():
    """Two relays on one key share the letters: an old one could answer in place of the new one. So the second does not start."""
    others = other_relays()
    if others:
        raise SystemExit("Another relay is still running, so this one does not start.\nStop the old one with this command, then start again:\n\n    kill -9 " + " ".join(map(str, others)) + "\n")
    HOME.mkdir(parents=True, exist_ok=True)
    lock = open(HOME / "relay.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)       # for two that start in the same second; the computer frees it when we end
    except OSError:
        raise SystemExit("Another relay is just starting, so this one does not start.") from None
    return lock


def hang_up(name):
    """Ctrl+C. The library turned a normal cancel into a lost line, and we called again. So we end at once: every step is
    in the books before it is done, and after a new start the work goes on from there."""
    print(f"\nRELAY STOPPED ({name}). No letter is answered now. If a run is open, start the relay again soon.", flush=True)
    os._exit(0)


async def main(key):
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, hang_up, sig.name)
    if "--look-only" in sys.argv:
        return await Relay(Door(brain=Recorder())).run(key)
    if models.provider() == "scripted":
        raise SystemExit("OPERATOR_MODEL is not set: with the pretend AI a run would be worthless. Start with OPERATOR_MODEL=claude-cli")
    models.hello()                                    # fail now, not in the middle of a run
    office = ClientOffice()
    door = Door(brain=office)
    await office.resume(door)
    await Relay(door).run(key)


if __name__ == "__main__":
    key = os.environ.get("SIMHOURS_OPERATOR_RELAY_KEY", "")
    if not key:
        raise SystemExit("SIMHOURS_OPERATOR_RELAY_KEY is not set")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    if "--check" in sys.argv:
        asyncio.run(check(key))
    else:
        lock = only_one()
        asyncio.run(main(key))
