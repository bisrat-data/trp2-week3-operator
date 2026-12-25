"""Our line to the world's tools (mail, calendar, approvals, delivery ...) at world.mcp_url.

This file only carries: it lists the tools, saves the list, and offers one safe `call`. What each tool means is in
market_world.py.
"""
import asyncio
import json
import time

import httpx2 as httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from simhours.backoff import wait_seconds


class Stopped(Exception):
    """The kill switch is on: no more writes."""


class World:
    """One line to the world that stays open. In the first practice run every call opened a new line, and about half of
    them needed 20 seconds more for it. Now a line that does not open in 5 seconds is tried again."""

    TIMEOUT = 60       # the client's people need about 22 seconds for an answer, and other calls wait in line behind them

    def __init__(self, door, session):
        self.door, self.run_id, self.at = door, session["run_id"], session["input"]["world"]
        self.lock, self.side = asyncio.Lock(), asyncio.Semaphore(2)      # more at once open new connections, and those often hang
        self.line, self.keeper, self.hang_up, self.opening = None, None, None, asyncio.Lock()
        self.using, self.ends = {}, {}         # how many calls use a line, and how to end it
        # A connection that does not open in 3 seconds is tried again. An open one is kept for minutes, also when the line above it is new.
        self.http = httpx.AsyncClient(
            headers={"Authorization": f"Bearer {self.at['operator_token']}"}, timeout=httpx.Timeout(self.TIMEOUT, connect=3.0),
            transport=httpx.AsyncHTTPTransport(retries=6, limits=httpx.Limits(max_connections=8, max_keepalive_connections=8, keepalive_expiry=240)))

    async def _keep(self, ready, hang_up):
        """Holds the line in one task from start to end; the library wants it opened and closed in the same task."""
        try:
            async with streamable_http_client(self.at["mcp_url"], http_client=self.http) as (read, write, *_):
                async with ClientSession(read, write) as s:
                    await asyncio.wait_for(s.initialize(), 25)
                    ready.set_result(s)
                    await hang_up.wait()
        except BaseException as x:
            while isinstance(x, BaseExceptionGroup):
                x = x.exceptions[0]
            if not ready.done():
                ready.set_exception(ConnectionError(f"{type(x).__name__}: {str(x)[:150]}"))
        finally:
            if self.hang_up is hang_up:
                self.line = None

    async def _session(self):
        async with self.opening:
            if self.line is None or self.keeper.done():
                ready, self.hang_up = asyncio.get_running_loop().create_future(), asyncio.Event()
                self.keeper = asyncio.create_task(self._keep(ready, self.hang_up))
                self.line = await ready
                self.ends[id(self.line)] = self.hang_up
            return self.line

    def drop(self, line=None):
        if self.hang_up and (line is None or line is self.line):
            self.hang_up.set()
            self.line = None

    async def close(self):
        self.drop()
        if self.keeper:
            await asyncio.wait([self.keeper], timeout=5)
        await self.http.aclose()

    async def _with(self, work, seconds=None):
        """When one call fails, the next calls get a new line. The old line ends only when nobody speaks on it any more:
        in practice run 2 one slow call ended the line for all the others, and reading the client took minutes."""
        line = await self._session()
        self.using[id(line)] = self.using.get(id(line), 0) + 1
        try:
            return await asyncio.wait_for(work(line), seconds or self.TIMEOUT)
        except (Exception, asyncio.TimeoutError):
            if self.line is line:
                self.line = None
            raise
        finally:
            self.using[id(line)] -= 1
            if not self.using[id(line)] and self.line is not line:
                self.using.pop(id(line))
                self.ends.pop(id(line), asyncio.Event()).set()

    async def tools(self):
        got = await self._with(lambda s: s.list_tools())
        rows = [{"name": t.name, "description": t.description, "input_schema": getattr(t, "input_schema", None) or getattr(t, "inputSchema", None),
                 "output_schema": getattr(t, "output_schema", None) or getattr(t, "outputSchema", None),
                 "annotations": t.annotations.model_dump(exclude_none=True) if getattr(t, "annotations", None) else {}} for t in got.tools]
        (self.door.folder(self.run_id) / "tools.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        return rows

    async def call(self, tool, args, writes=True, tries=4, alone=True, seconds=None):
        """One call. A write is refused after a stop. Retries use the same arguments, so also the same key."""
        last = None
        for n in range(1, tries + 1):
            start = time.monotonic()
            try:
                async with self.lock if alone else self.side:       # writes go one after the other, reading may go side by side
                    s = self.door.session()
                    if writes and s and s["stopped"]:
                        raise Stopped(s["stopped"])
                    r = await self._with(lambda c: c.call_tool(tool, args), seconds)
                out = getattr(r, "structured_content", None) or _text(r)
                self.door.record("calls", {"tool": tool, "args": args, "answer": out, "error": bool(getattr(r, "is_error", False)), "ms": int((time.monotonic() - start) * 1000)})
                return out
            except Stopped:
                raise
            except (Exception, asyncio.TimeoutError) as x:  # noqa: B014
                last = x
                self.door.record("calls", {"tool": tool, "args": args, "failed": f"{type(x).__name__}: {str(x)[:200]}", "try": n, "ms": int((time.monotonic() - start) * 1000)})
                if n < tries:
                    await asyncio.sleep(wait_seconds(n))
        raise ConnectionError(f"{tool}: no answer after {tries} tries: {last}")


def _text(r):
    for part in r.content or []:
        if getattr(part, "text", None):
            try:
                return json.loads(part.text)
            except ValueError:
                return {"text": part.text}
    return {}


LOOKS = ("view", "get", "list", "read", "search", "find", "status", "show")
NOT_A_LOOK = ("send", "ask", "post", "request", "place", "order_create", "book", "cancel", "reset", "mark", "report", "set", "update", "delete", "submit", "start", "stop")


def only_looks(tool):
    """True for a tool that reads, by its own label or by its name, and that needs no input. When in doubt: False."""
    notes, words = tool.get("annotations") or {}, tool["name"].lower().split("_")
    if (tool.get("input_schema") or {}).get("required"):
        return False
    hint = next((notes[k] for k in ("readOnlyHint", "read_only_hint") if k in notes), None)
    if hint is not None:
        return bool(hint)
    return any(w in LOOKS for w in words) and not any(w in NOT_A_LOOK for w in words)


class Recorder:
    """The first brain: it only looks and writes down. It lists the tools, opens the ones that only read, and never writes to the world."""

    async def open_session(self, door, session):
        world = World(door, session)
        for n in range(1, 6):
            try:
                tools = await world.tools()
                door.record("events", {"note": "tools listed", "names": [t["name"] for t in tools]})
                for t in filter(only_looks, tools):
                    try:
                        await world.call(t["name"], {}, writes=False, tries=2)        # the answer is saved in calls.jsonl
                    except ConnectionError as x:
                        door.record("events", {"note": f"looking at {t['name']} failed: {x}"})
                await world.close()
                return
            except Exception as x:
                door.record("events", {"note": f"tools/list failed: {type(x).__name__}: {str(x)[:200]}", "try": n})
                await asyncio.sleep(wait_seconds(n))

    async def event(self, door, e):
        return {"status": "ignored", "summary": "recorded only"}
