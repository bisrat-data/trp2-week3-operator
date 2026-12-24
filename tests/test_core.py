"""Every machine case of the exam, once, plus the registry and the once-only rule under many crashes."""
import pytest
import yaml

from evals import run as exam
from operator_agent import policy
from operator_agent.registry import ROOT, Registry

MACHINE = [c for c in yaml.safe_load((ROOT / "evals/cases.yaml").read_text()) if c["kind"] == "machine"]


@pytest.mark.parametrize("case", MACHINE, ids=lambda c: c["id"])
def test_machine_case(case):
    r = exam.one(case, "v2")
    assert r["ok"], r["detail"]


@pytest.mark.parametrize("at", ["before_send:1", "after_send:1", "after_send:4", "after_plan:3", "after_think:2"])
def test_pull_the_plug_anywhere(at):
    b = exam.Box("v2", ["arbor", "cobalt"], go=False).go_with_crash(at)
    try:
        assert not exam.twice(b)
        assert b.db.val("SELECT count(*) FROM actions WHERE status='sent' AND kind='send_email'") == len(b.mails())
        assert b.stage("arbor") in ("pilot_live", "pilot_ordered", "call_booked")
    finally:
        b.close()


def test_entries_follow_their_schema_and_all_evidence_is_real():
    reg = Registry()
    assert len(reg.owner()["rules"]) >= 10 and len(reg.products()) >= 2
    for p in reg.products():
        for c in p["claims"]:
            assert reg.claim_problem(p, c["id"]) is None


def test_every_agent_has_evals_that_exist():
    ids = {c["id"] for c in yaml.safe_load((ROOT / "evals/cases.yaml").read_text())}
    for a in Registry().agents():
        assert set(a["evals"]) <= ids, a["id"]


@pytest.mark.parametrize("text,amounts", [("450 USD", [450]), ("$1,200.50 now", [1200.5]), ("it is 50% off", []), ("USD 99", [99]), ("12 January", [])])
def test_money(text, amounts):
    assert policy.money_in(text) == amounts
