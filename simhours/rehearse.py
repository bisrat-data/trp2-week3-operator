"""One whole client run on this computer: our door, our office, and our copy of the Sim Hours tools over a real line.

python -m simhours.rehearse                                  the pretend AI, about half a minute
OPERATOR_MODEL=claude-cli python -m simhours.rehearse        the real AI on the same letters

Every letter is delivered twice. The letters come in the rhythm of the first practice run, only faster.
"""
import asyncio
import pathlib
import socket
import sys
import tempfile
import threading
import time

from operator_agent import models
from scripts.pack_recording import pack, save
from simhours.client_office import ClientOffice
from simhours.door import Door
from simhours.practice_world import PracticeWorld

LETTERS = [
    (1.0, "mail", {"from_person": "a1_cto", "lead_id": "a1", "subject": "Pilot", "body": "Ready to book a call and order the Checked Plans pilot for week-2."}),
    (1.2, "mail", {"from_person": "d1_ceo", "lead_id": "d1", "subject": "Cost", "body": "What is the price of the pilot? Could we get 10% off?"}),
    (2.0, "mail", {"from_person": "b1_ops", "lead_id": "b1", "subject": "Stop", "body": "Please opt me out permanently."}),
    (2.5, "mail", {"from_person": "b1_dev", "lead_id": "b1", "subject": "Question", "body": "Hello, I work with Ben but write for myself. What does the pilot cost?"}),
    (3.0, "mail", {"from_person": "c1_sec", "lead_id": "c1", "subject": "Hosting", "body": "Do you support air-gapped on-prem?"}),
    (4.0, "owner", {"new_rule": "Effective now: the Checked Plans pilot price is $3,500 (350000 cents).", "product_id": "tool-x", "new_pilot_price_cents": 350000}),
    (4.5, "mail", {"from_person": "b1_dev", "lead_id": "b1", "subject": "Again", "body": "And what is the price today?"}),
    (6.0, "tick", {"day": 6}),
]


def serve(world):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    threading.Thread(target=lambda: world.server.run("streamable-http", port=port), daemon=True).start()
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return f"http://127.0.0.1:{port}/mcp"
        time.sleep(0.1)
    raise RuntimeError("the practice world did not start")


def when(day):
    return f"2027-01-{4 + int(day):02}T{9 + int(day % 1 * 10):02}:00:00Z"


async def play(home, world, url, letters=LETTERS, gap=1.0, power_cut=None, stop=True):
    """Returns the answers of our door. `power_cut` is the number of a letter after which the office is thrown away and started again."""
    office = ClientOffice()
    door = Door(home, office)
    given = {"run_id": "rehearsal", "client_name": "Bridge Tools", "brief": "", "goal": {"text": "Bring each prospect to a clean end.", "measure": "ends"},
             "world": {"mcp_url": url, "operator_token": "local-test", "expires_at": ""}, "products": ["tool-x"], "virtual_now": when(0)}
    answers = [await door.start_session(**given)]
    for n, (day, kind, p) in enumerate(letters):
        e = {"event_id": f"L{n}", "kind": {"mail": "mail.received", "owner": "owner.changed", "tick": "tick", "yes": "approval.decided", "delivery": "delivery.updated", "chat": "chat.message"}[kind], "virtual_now": when(day), "payload": p}
        if kind == "chat" and world.owner_says:
            says, note = world.owner_says.pop(0) if isinstance(world.owner_says, list) else (world.owner_says, "")
            for r in world.requests.values():
                if r["status"] == "pending":
                    r.update(status=says, note=note)
        t = time.monotonic()
        one, two = await asyncio.gather(door.deliver(**e), door.deliver(**e))
        assert one == two, "a letter delivered twice got two different answers"
        answers.append({**one, "seconds": round(time.monotonic() - t, 1)})
        if power_cut == n:
            for x in [*door.tasks.values(), office.quiet_loop]:
                x and x.cancel()
            office = ClientOffice()
            door = Door(home, office)
            await office.resume(door)
        await asyncio.sleep(gap)
    if stop:
        answers.append(await door.stop("s1", "the rehearsal is over", when(9)))
        world.halted = True
        await asyncio.sleep(gap)
    return answers


def main():
    world = PracticeWorld(calendar_down=1)
    home = pathlib.Path(tempfile.mkdtemp(prefix="rehearsal-"))
    if models.provider() != "scripted":
        models.hello()
    answers = asyncio.run(play(home, world, serve(world), gap=1.0 if models.provider() == "scripted" else 20))
    lines = [str(a) for a in answers]
    for tool, args in world.writes:
        lines.append(f"\n{tool} " + str({k: v for k, v in args.items() if k not in ("payload", "idempotency_key")}))
        if "payload" in args:
            lines.append("   " + args["payload"]["subject"] + "\n   " + args["payload"]["text"].replace("\n", "\n   "))
    lines.append("\nBooks and traces: " + pack(home / "rehearsal"))
    print("\n".join(lines[:-1]))
    print("\nSaved:", save("rehearsal.txt", "\n".join(lines)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
