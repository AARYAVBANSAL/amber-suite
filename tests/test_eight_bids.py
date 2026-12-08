"""The second sample project: eight transformer bids with planted traps. Answer key computed independently in the generator."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from amber_suite import pipeline as pl
from amber_suite.discover import discover
from amber_suite.testing import OracleLLM

ROOT = Path(__file__).resolve().parent.parent
T = ROOT / "data" / "sample_transformers"


@pytest.fixture(scope="module")
def env():
    if not (T / "ground_truth.json").exists():
        subprocess.check_call([sys.executable, str(ROOT / "data" / "make_transformer_project.py")])
    d = discover(T)
    assert d.input is not None and len(d.input.bids) == 8 and len(d.input.submittals) == 4
    return pl.run(d.input, OracleLLM(T / "ground_truth.json"))


@pytest.fixture(scope="module")
def truth():
    return json.loads((T / "ground_truth.json").read_text())


def test_all_eight_bids_level_to_the_answer_key(env, truth):
    got = {b.doc: b for b in env.result.leveling.result.bids}
    for doc, want in truth["expected"]["leveled_mid"].items():
        assert abs(got[doc].leveled_mid - want) < 1, doc
    assert [b.doc for b in sorted(got.values(), key=lambda b: b.leveled_rank)] == truth["expected"]["leveled_rank"]


def test_planted_traps_are_caught(env):
    kinds = {(f.kind, f.summary.split(":")[0]) for f in env.findings}
    assert ("arithmetic_mismatch", "Osprey Grid Solutions") in kinds
    assert ("internal_contradiction", "Ridgeline Power") in kinds
    p = next(b for b in env.result.leveling.result.bids if b.vendor.startswith("Pinecrest"))
    assert p.leveled_is_lower_bound and any(g.basis == "unpriced" for g in p.gaps)
    m = next(b for b in env.result.leveling.result.bids if b.vendor.startswith("Meridian"))
    assert any(g.basis == "vendor_adder" and g.adder_mid == 9000 for g in m.gaps)


def test_unit_conversion_in_submittal(env):
    n = env.result.compliance["Northgate Magnetics"].result
    pv = next(i for i in n.items if i.attribute == "primary_voltage")
    assert pv.status == "compliant" and "34500" in pv.provided.replace(",", "")


def test_decision_is_clean_pick_with_cheaper_alternative_named(env):
    d = env.result
    assert d.recommended_vendor == "Northgate Magnetics"
    assert d.outcome in {"recommend", "conditional"}
    assert "Pinecrest" in d.summary and any(a.startswith("Pinecrest") for a in d.required_actions)
    assert not any(c.compliance_class == "fail" and c.bid_id == d.recommended_bid_id for c in d.candidates)


def test_tradeoffs_follow_the_frontier_not_every_pair(env):
    t = env.result.tradeoffs
    assert len(t) <= 8 and any(x.startswith("Dominated") for x in t)


def test_cautions_on_eight_bid_run(env):
    by = {c.vendor.split()[0]: c for c in env.result.candidates}
    assert any("PO-2001" in x for x in by["Kestrel"].cautions)
    assert any("lapses" in x for x in by["Quarry"].cautions)
    assert by["Kestrel"].meets_need_by and by["Kestrel"].schedule_class == "late"
