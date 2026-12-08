from amber_suite.core.schemas import DocRef
from amber_suite.specialists import bid_leveling as bl

from conftest import D


def run(pkg, llm, bids="ABC"):
    return bl.run(bl.BidLevelingInput(package=pkg, bids=[DocRef(path=str(D / f"bid_{x}.pdf")) for x in bids]), llm)


def by_vendor(env):
    return {b.vendor.split()[0]: b for b in env.result.bids}


def test_leveled_prices_match_hand_calculation(pkg, oracle, truth):
    b = by_vendor(run(pkg, oracle()))
    exp = truth["expected"]["leveled_mid"]
    assert b["Alder"].leveled_mid == exp["bid_A.pdf"] == 496250
    assert b["Brightline"].leveled_mid == exp["bid_B.pdf"] == 468500
    assert b["Cobalt"].leveled_mid == exp["bid_C.pdf"] == 456300


def test_headline_cheapest_is_not_cheapest_after_leveling(pkg, oracle):
    b = by_vendor(run(pkg, oracle()))
    assert b["Alder"].headline_rank == 1 and b["Alder"].leveled_rank == 3


def test_hidden_exclusions_are_found_and_priced_from_peers(pkg, oracle):
    a = by_vendor(run(pkg, oracle()))["Alder"]
    assert {g.scope_id for g in a.gaps} == {"S2", "S3", "S4", "S5"}
    assert all(g.basis == "peer_estimate" for g in a.gaps)
    s3 = next(g for g in a.gaps if g.scope_id == "S3")
    assert (s3.adder_low, s3.adder_high) == (22000, 26500)


def test_vendor_adder_beats_peer_and_partial_only_prices_shortfall(pkg, oracle):
    c = by_vendor(run(pkg, oracle()))["Cobalt"]
    warr = next(g for g in c.gaps if g.scope_id == "S7")
    assert warr.basis == "vendor_adder" and warr.adder_mid == 9800
    meter = next(g for g in c.gaps if g.scope_id == "S6")
    assert (meter.adder_low, meter.adder_high) == (8200, 9200)  # 20,000/21,000 less the 11,800 already priced


def test_recommendation_respects_need_by(pkg, oracle):
    env = run(pkg, oracle())
    rec = env.result.recommendation
    assert rec.vendor.startswith("Cobalt")
    b = by_vendor(env)
    assert b["Brightline"].meets_need_by is False and b["Alder"].meets_need_by is True


def test_every_finding_has_sources_and_verified_quotes(pkg, oracle):
    env = run(pkg, oracle())
    assert env.findings
    for f in env.findings:
        assert f.sources, f.id
        assert any(s.verified for s in f.sources), f.id
        assert 0 <= f.confidence <= 1


def test_envelope_is_json_serialisable(pkg, oracle):
    env = run(pkg, oracle())
    import json
    assert json.loads(env.model_dump_json())["specialist"] == "bid_leveling"


# ---------------- hallucination guards ----------------

def test_fabricated_total_is_rejected(pkg, oracle):
    def mutate(kind, d):
        if kind == "bid" and d["vendor_name"].startswith("Alder"):
            d["total_price"], d["total_quote"] = 300000, "TOTAL LUMP SUM PRICE (base scope): USD 300,000"
        return d
    env = run(pkg, oracle(mutate))
    a = by_vendor(env)["Alder"]
    assert a.headline_total is None and a.leveled_mid is None
    assert any("could not be verified" in w for w in env.warnings)


def _fake_inclusion(drop_real_exclusion):
    def mutate(kind, d):
        if kind == "bid" and d["vendor_name"].startswith("Alder"):
            for c in d["coverage"]:
                if c["scope_id"] == "S3":
                    c["status"], c["quote"] = "included", "Seismic certification is included in the price."
            if drop_real_exclusion:
                d["exclusions"] = [e for e in d["exclusions"] if "S3" not in e["scope_ids"]]
        return d
    return mutate


def test_fabricated_inclusion_is_not_trusted(pkg, oracle):
    a = by_vendor(run(pkg, oracle(_fake_inclusion(drop_real_exclusion=True))))["Alder"]
    assert a.coverage["S3"] == "unverified"
    assert "S3" in {g.scope_id for g in a.gaps}  # still treated as a gap, never as included


def test_real_exclusion_overrides_a_fabricated_inclusion(pkg, oracle):
    a = by_vendor(run(pkg, oracle(_fake_inclusion(drop_real_exclusion=False))))["Alder"]
    assert a.coverage["S3"] == "excluded" and a.leveled_mid == 496250


def test_fabricated_vendor_name_is_flagged(pkg, oracle):
    def mutate(kind, d):
        if kind == "bid" and d["vendor_name"].startswith("Cobalt"):
            d["vendor_name"], d["vendor_name_quote"] = "Apex Electric", "Apex Electric offers the following"
        return d
    env = run(pkg, oracle(mutate))
    assert any("unverified" in b.vendor for b in env.result.bids)
    assert any("vendor name not found" in w for w in env.warnings)


def test_internal_contradiction_is_caught(pkg, oracle):
    def mutate(kind, d):
        if kind == "bid" and d["vendor_name"].startswith("Alder"):
            for c in d["coverage"]:
                if c["scope_id"] == "S2":
                    c["status"], c["quote"] = "included", d["line_items"][0]["quote"]
        return d
    env = run(pkg, oracle(mutate))
    assert any(f.kind == "internal_contradiction" and f.needs_human for f in env.findings)


def test_unpriceable_gap_forces_human_and_lower_bound(pkg, oracle):
    # only Alder bids: nobody to price its exclusions from
    env = run(pkg, oracle(), bids="A")
    a = env.result.bids[0]
    assert a.leveled_is_lower_bound and all(g.basis == "unpriced" for g in a.gaps)
    assert env.handoff.required and env.status == "needs_human"
    assert env.result.recommendation.provisional


def test_no_scope_and_no_rfq_is_a_clear_error(oracle):
    import pytest
    from amber_suite.core.schemas import PackageContext
    with pytest.raises(ValueError, match="scope"):
        bl.run(bl.BidLevelingInput(package=PackageContext(), bids=[DocRef(path=str(D / "bid_A.pdf")), DocRef(path=str(D / "bid_B.pdf"))]), oracle())
