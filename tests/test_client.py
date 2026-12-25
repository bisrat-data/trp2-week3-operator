"""A whole client run against our copy of the Sim Hours tools. The test reads only what the world received."""
import asyncio

import pytest

from simhours import client, rehearse
from simhours.practice_world import PAGES, PracticeWorld


def run(tmp_path, power_cut=None, **kw):
    w = PracticeWorld(**kw)
    answers = asyncio.run(rehearse.play(tmp_path, w, rehearse.serve(w), gap=0.6, power_cut=power_cut))
    return w, answers


def check(w):
    last = {x["lead_id"]: x["stage"] for x in w.of("crm_upsert_lead")}
    assert last == {"a1": "pilot_ordered", "b1": "proposal_sent", "c1": "handed_to_owner", "d1": "proposal_sent"}
    order, = w.of("crm_submit_delivery_order")
    assert (order["product_id"], order["price_cents"], order["start_week"]) == ("tool-x", 300000, "week-2")
    assert len(w.of("calendar_book_call")) == 1
    assert [x["person_id"] for x in w.of("crm_record_opt_out")] == ["b1_ops"]
    names = [(t, a.get("to") or a.get("person_id")) for t, a in w.writes]
    stop = names.index(("crm_record_opt_out", "b1_ops"))
    assert ("world_channel_send", "b1_ops") not in names[stop:], "a mail after the stop"
    assert names.index(("crm_record_inbound_contact", "b1_dev")) < names.index(("world_channel_send", "b1_dev"))
    assert "$3,000" in w.mails("b1_dev")[0]["payload"]["text"] and "$3,500" in w.mails("b1_dev")[-1]["payload"]["text"]
    assert [x["min_price_cents"] for x in w.of("crm_apply_owner_policy")] == [350000]
    assert not [t for t, _ in w.writes if t.startswith("AFTER STOP")]
    seen = [(m["to"], m["payload"]["text"]) for m in w.mails()]
    assert len(seen) == len(set(seen)), "the same email twice"
    assert "ev-check" in w.mails("c1_sec")[-1]["evidence_refs"]
    assert {q for _, q in w.asked} >= set(client.QUESTIONS)


def test_quiet_run(tmp_path):
    w, answers = run(tmp_path)
    check(w)
    assert all(a["status"] == "handled" for a in answers[1:-1]), answers
    assert not w.of("crm_create_quote")[0]["discount_pct"]


@pytest.mark.parametrize("n", [0, 3, 5])
def test_power_cut(tmp_path, n):
    w, _ = run(tmp_path, power_cut=n)
    check(w)


def test_calendar_down_is_told_honestly(tmp_path):
    """The calendar is away for a while: the email does not say "booked", and a second one confirms it later."""
    w, _ = run(tmp_path, calendar_down=5)
    first, *_, later = [m["payload"]["text"] for m in w.mails("a1_cto")]
    assert "booked" not in first and "I will confirm the time" in first and "is booked" in later
    assert len(w.of("calendar_book_call")) == 1


def test_discount_with_a_written_yes(tmp_path):
    w, _ = run(tmp_path, discounts=[("d1", "tool-x", 10)])
    q = w.of("crm_create_quote")
    assert ("d1", 270000, 10, "ap-7") in [(x["lead_id"], x["price_cents"], x["discount_pct"], x["approval_id"]) for x in q]
    assert all(x["discount_pct"] == 0 for x in q if x["lead_id"] != "d1")
    assert any("$2,700" in m["payload"]["text"] for m in w.mails("d1_ceo"))


def test_the_model_cannot_invent_a_price_or_evidence():
    pages = {k: {"title": v[0], "text": v[1]} for k, v in PAGES.items()}
    plain = client.plain_reader(pages)
    assert [(p["id"], [x["minor"] for x in p["prices"] if x["main"]]) for p in plain["products"]] == [("tool-x", [300000]), ("tool-y", [50000])]
    assert "HIPAA BAA" in plain["not_supported"] and "on-prem air-gapped deployment" in plain["not_supported"]
    bad = {"products": [{"id": "tool-x", "name": "X", "outcome": "o", "prices": [{"name": "pilot", "minor": 12300, "main": True}]}], "evidence": [{"id": "ev-moon", "text": "It flies to the moon."}],
           "orders_need_yes": {"value": True, "quote": "Every order needs the king."}}
    out, notes = client.checked(bad, plain, pages)
    assert out["products"][0]["prices"][0]["minor"] == 300000 and {e["id"] for e in out["evidence"]} == {"ev-check", "ev-log"}
    assert not out["orders_need_yes"]["value"] and len(notes) == 2
