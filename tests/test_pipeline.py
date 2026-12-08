import io
import sys

from amber_suite import pipeline as pl
from amber_suite.core.schemas import DocRef

from conftest import D


def inp(pkg, subs=("B", "C"), bids="ABC"):
    party = {"B": "Brightline", "C": "Cobalt", "A": "Alder"}
    return pl.PackageInput(package=pkg, bids=[DocRef(path=str(D / f"bid_{x}.pdf")) for x in bids], spec=DocRef(path=str(D / "spec_26_24_13.pdf")),
                           submittals=[DocRef(path=str(D / f"submittal_{s}.pdf"), party=party[s]) for s in subs],
                           schedule=DocRef(path=str(D / "schedule.xlsx")), purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
                           vendor_history=DocRef(path=str(D / "vendor_history.xlsx")), install_activity_id="A200")


def test_noncompliant_cheapest_is_not_recommended(pkg, oracle):
    env = pl.run(inp(pkg), oracle())
    d = env.result
    assert d.leveling.result.recommendation.vendor.startswith("Cobalt")  # price alone says Cobalt
    assert not (d.recommended_vendor or "").startswith("Cobalt")        # compliance overrides it
    c = next(c for c in d.candidates if c.vendor.startswith("Cobalt"))
    assert c.compliance == "revise_and_resubmit" and c.compliance_open


def test_forecast_beats_the_promise(pkg, oracle):
    # Alder's quoted 36 weeks meets need-by on paper, but its own delivery history says 93% late.
    env = pl.run(inp(pkg), oracle())
    a = next(c for c in env.result.candidates if c.vendor.startswith("Alder"))
    assert a.meets_need_by is True and a.schedule_class == "late"
    assert any(x.vendor.startswith("Alder") and "delivery_risk" in x.specialists for x in env.result.disagreements)


def test_no_clean_bid_is_a_human_decision_with_options(pkg, oracle):
    env = pl.run(inp(pkg), oracle())
    d = env.result
    assert d.outcome == "human_decision" and d.recommended_vendor is None and env.handoff.required
    labels = {l: o.vendor.split()[0] for o in d.options for l in o.labels}
    assert labels["Cheapest compliant"] == "Brightline" and labels["Most likely on time"] == "Cobalt"
    assert any("one day of project" in q for q in env.handoff.questions)


def test_break_even_delay_cost_is_computed_not_guessed(pkg, oracle):
    d = pl.run(inp(pkg), oracle()).result
    t = next(t for t in d.tradeoffs if t.startswith("Alder") and "Brightline" in t)
    b = next(c for c in d.candidates if c.vendor.startswith("Brightline"))
    a = next(c for c in d.candidates if c.vendor.startswith("Alder"))
    be = (a.leveled_mid - b.leveled_mid) / (b.mean_project_slip_days - a.mean_project_slip_days)
    assert f"${be:,.0f}" in t


def test_delay_cost_flips_the_pick_at_the_break_even(pkg, oracle):
    lo = pl.run(inp(pkg.model_copy(update={"delay_cost_per_day": 2000})), oracle()).result
    hi = pl.run(inp(pkg.model_copy(update={"delay_cost_per_day": 10000})), oracle()).result
    assert lo.recommended_vendor.startswith("Brightline") and lo.outcome == "conditional"
    assert hi.recommended_vendor.startswith("Alder") and hi.outcome == "conditional"
    assert any("submittal" in x.lower() for x in hi.required_actions)  # unchecked submittal still blocks a clean award
    a = next(c for c in hi.candidates if c.vendor.startswith("Alder"))
    assert a.risk_adjusted_mid == round(a.leveled_mid + a.mean_project_slip_days * 10000, 2)


def test_vendor_exposure_and_quote_expiry_are_flagged(pkg, oracle):
    d = pl.run(inp(pkg), oracle()).result
    a = next(c for c in d.candidates if c.vendor.startswith("Alder"))
    c = next(c for c in d.candidates if c.vendor.startswith("Cobalt"))
    assert any("PO-1005" in x for x in a.cautions)
    assert any("lapses" in x for x in c.cautions)


def test_vendor_requests_are_built_from_cited_findings_only(pkg, oracle):
    d = pl.run(inp(pkg), oracle()).result
    reqs = {r.vendor.split()[0]: r for r in d.vendor_requests}
    assert {"Alder", "Brightline", "Cobalt"} <= set(reqs)
    assert any("Seismic" in a for a in reqs["Alder"].asks) and any("submittal" in a for a in reqs["Alder"].asks)
    assert any("2.1.H" in a for a in reqs["Cobalt"].asks)
    for r in d.vendor_requests:  # never leak peer prices or our forecast to a vendor
        assert "$" not in r.body and "P(late)" not in r.body and "%" not in r.body.replace("25%", "")


def test_compliant_but_late_is_never_silently_recommended(pkg, oracle):
    env = pl.run(inp(pkg), oracle())
    b = next(c for c in env.result.candidates if c.vendor.startswith("Brightline"))
    assert b.compliance == "approve_as_noted" and b.meets_need_by is False
    assert env.result.recommended_vendor != b.vendor and env.result.outcome != "recommend"
    assert any("Brightline" in a and "need-by" in a for a in env.result.required_actions)


def test_clean_path_recommends_when_everything_passes(pkg, oracle, sample_data):
    # Brightline compliant; relax need-by so it is on time
    pkg2 = pkg.model_copy(update={"need_by_date": __import__("datetime").date(2027, 12, 31)})
    env = pl.run(inp(pkg2, subs=("B",), bids="B"), oracle())
    # single bid: no peers needed because Brightline has no gaps
    assert env.result.recommended_vendor.startswith("Brightline")
    assert env.result.candidates[0].compliance == "approve_as_noted"


def test_delivery_risk_attached_to_candidates(pkg, oracle):
    env = pl.run(inp(pkg), oracle())
    alder = next(c for c in env.result.candidates if c.vendor.startswith("Alder"))
    assert alder.p_late is not None and alder.arrival_p50 and alder.risk_tier
    assert env.result.delivery_risk is not None


def test_confidence_is_conservative(pkg, oracle):
    env = pl.run(inp(pkg), oracle())
    assert env.confidence <= env.result.leveling.confidence
    assert env.meta.llm_calls > 0


def test_report_renders_and_names_changed_pick(pkg, oracle):
    txt = pl.render_report(pl.run(inp(pkg), oracle()))
    assert "Price alone favoured Cobalt" in txt and "| B1 |" in txt


# ---------------------------------------------------------------------------
# Task 5: amber-suite demo --story runs offline end to end
# ---------------------------------------------------------------------------

def test_story_demo_runs_offline_end_to_end():
    """amber-suite demo --story must complete all 5 steps with no API key."""
    buf = io.StringIO()
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    sys.stdout = buf
    sys.stderr = io.StringIO()  # suppress oracle banners
    try:
        from amber_suite.cli import _run_story
        _run_story()
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr

    out = buf.getvalue()
    # All 5 steps ran
    assert "STEP 1 / 5" in out
    assert "STEP 2 / 5" in out
    assert "STEP 3 / 5" in out
    assert "STEP 4 / 5" in out
    assert "STEP 5 / 5" in out
    # Key outputs
    assert "human_decision" in out or "recommend" in out  # switchgear decision
    assert "Brightline" in out                             # learning loop delivery
    assert "switchgear_mv" in out                          # lead-time category
    assert "do_not_qualify" in out                         # Alder prequalification
    assert "Northgate" in out                              # transformer winner
    assert "Story demo complete" in out
