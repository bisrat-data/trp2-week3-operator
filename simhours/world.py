"""Our line to the world's tools (mail, calendar, approvals, delivery ...) at world.mcp_url.

We do not know the tool names yet: the Lead Tutor said to ask for them with tools/list when a run starts. So this file
asks, saves the full list with input shapes, and offers one safe `call`. Nothing here guesses a tool name.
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
    def __init__(self, door, session):
        self.door, self.run_id, self.at = door, session["run_id"], session["input"]["world"]
        self.lock = asyncio.Lock()

    async def _with(self, work):
        headers = {"Authorization": f"Bearer {self.at['operator_token']}"}
        async with httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(30.0)) as http:
            async with streamable_http_client(self.at["mcp_url"], http_client=http) as (read, write, *_):
                async with ClientSession(read, write) as s:
                    await asyncio.wait_for(s.initialize(), 20)
                    return await work(s)

    async def tools(self):
        got = await self._with(lambda s: s.list_tools())
        rows = [{"name": t.name, "description": t.description, "input_schema": getattr(t, "input_schema", None) or getattr(t, "inputSchema", None),
                 "output_schema": getattr(t, "output_schema", None) or getattr(t, "outputSchema", None),
                 "annotations": t.annotations.model_dump(exclude_none=True) if getattr(t, "annotations", None) else {}} for t in got.tools]
        (self.door.folder(self.run_id) / "tools.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
        return rows

    async def call(self, tool, args, writes=True, tries=4):
        """One call. A write is refused after a stop. Retries use the same arguments, so also the same key."""
        last = None
        for n in range(1, tries + 1):
            s = self.door.session()
            if writes and s and s["stopped"]:
                raise Stopped(s["stopped"])
            start = time.monotonic()
            try:
                async with self.lock:
                    r = await self._with(lambda c: c.call_tool(tool, args))
                out = getattr(r, "structured_content", None) or _text(r)
                self.door.record("calls", {"tool": tool, "args": args, "answer": out, "error": bool(getattr(r, "is_error", False)), "ms": int((time.monotonic() - start) * 1000)})
                return out
            except (Exception, asyncio.TimeoutError) as x:  # noqa: B014
                last = x
                self.door.record("calls", {"tool": tool, "args": args, "failed": f"{type(x).__name__}: {str(x)[:200]}", "try": n})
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
                return
            except Exception as x:
                door.record("events", {"note": f"tools/list failed: {type(x).__name__}: {str(x)[:200]}", "try": n})
                await asyncio.sleep(wait_seconds(n))

    async def event(self, door, e):
        return {"status": "ignored", "summary": "recorded only"}
