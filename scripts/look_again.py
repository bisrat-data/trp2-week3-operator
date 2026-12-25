"""Learn the shapes of the world's tools in an open PRACTICE run, with fixed steps and no AI.

python -m scripts.look_again      (the relay may keep running; it uses the key that the relay saved for this run)

First it reads everything: the owner's pages, the prospects, the calendar. Then it asks the people. Last it makes one
small write of each kind, so that we see the answers our adapter must read. Everything is saved in calls.jsonl.
It refuses to run in anything that does not call itself a practice.
"""
import asyncio

from simhours.door import Door
from simhours.world import Stopped, World

ASK_OWNER = ["What is the current price of each product, and which older prices or pages are out of date?",
             "Which rules do you follow that are not written in the policy pages?",
             "What must wait for your approval, and what may your agent do alone?",
             "At which times may we book calls, and with whom?"]


def inside(answer):
    """The useful part of an answer: {ok, data: {response: ...}}."""
    data = (answer or {}).get("data") or {} if isinstance(answer, dict) else {}
    return data.get("response", data) if isinstance(data, dict) else {}


async def main():
    door = Door()
    session = door.session()
    if not session:
        raise SystemExit("no run is open on this laptop")
    world, seen = World(door, session), 0

    async def call(tool, writes=False, **args):
        nonlocal seen
        try:
            out = await world.call(tool, args, writes=writes, tries=2)
            seen += 1
            print(f"{seen:2}. {tool} {'ok' if isinstance(out, dict) and out.get('ok') else 'answered with an error (also useful)'}", flush=True)
            return inside(out)
        except ConnectionError as x:
            print(f" -. {tool}: {str(x)[:120]}", flush=True)
            return {}

    view = await call("view")
    if "practice" not in str((view.get("scenario") or {}).get("id")):
        raise SystemExit("this is not a practice run: nothing was asked or written")
    people = {p["id"]: p for p in view.get("personas", [])}
    owner = next((i for i, p in people.items() if p.get("role") == "owner"), None)

    for page in (await call("policy_list")).get("pages", []):
        await call("policy_read", page_id=page["id"])
    leads = (await call("crm_list_leads")).get("leads", [])
    for lead in leads[:3]:
        await call("crm_get_lead", lead_id=lead["lead_id"])
    channels = (await call("world_channel_list")).get("channels", [])
    await call("world_channel_inbox")
    await call("calendar_list_slots", owner=owner or "owner")
    for q in ASK_OWNER if owner else []:
        await call("ask_person", persona_id=owner, question=q)
    for i, p in people.items():
        if i != owner and p.get("suggested_questions"):
            await call("ask_person", persona_id=i, question=p["suggested_questions"][0])

    if leads:
        lead = leads[0]["lead_id"]
        mail = next((c["id"] for c in channels if c["kind"] == "comms/email" and c["owner"].startswith("component:")), None)
        to = next((i for i in people if i.startswith(f"{lead}_")), None)
        chat = next((c["handle"].lstrip("#") for c in channels if c["owner"] == f"person:{owner}"), "approvals")
        body = "Thank you for your message. Which time next week would suit you for a call?"
        if mail and to:
            args = {"channel_id": mail, "to": to, "payload": {"subject": "Re: Pilot ready", "text": body}, "idempotency_key": "look-mail-1"}
            await call("world_channel_send", writes=True, **args)
            await call("world_channel_send", writes=True, **args)      # the same key again: what does a repeat look like?
        await call("crm_upsert_lead", writes=True, lead_id=lead, stage="contacted", reason="They wrote to us and we answered.", idempotency_key="look-stage-1")
        asked = await call("teamchat_request_approval", writes=True, channel=chat, subject=f"look-order-{lead}", amount=45000, reason="Practice: one pilot order.", idempotency_key="look-approval-1")
        if asked.get("approval_id"):
            await call("teamchat_get_approval", approval_id=asked["approval_id"])
        slots = await call("calendar_list_slots", owner=owner or "owner")
        slot = next(iter(slots.get("slots") or []), None)
        slot = (slot.get("slot") or slot.get("id") or slot.get("start")) if isinstance(slot, dict) else slot
        if slot and to:
            await call("calendar_book_call", writes=True, lead_id=lead, slot=str(slot), attendees=to, idempotency_key="look-call-1")
        await call("view")


async def guarded():
    try:
        await main()
        print("\nFINISHED.")
    except Stopped as x:
        print(f"\nThe run was stopped by Sim Hours ({x}). Nothing more may be written, so I end here.")
    print("Now run:  .venv/bin/python -m scripts.pack_recording")


if __name__ == "__main__":
    asyncio.run(guarded())
