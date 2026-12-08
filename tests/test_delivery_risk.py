import csv
from datetime import date

import pytest

from amber_suite.core.schemas import DocRef
from amber_suite.specialists import delivery_risk as dr

from conftest import D

ASOF = date(2026, 12, 1)


def sample(**kw):
    return dr.run(dr.DeliveryRiskInput(schedule=DocRef(path=str(D / "schedule.xlsx")), purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
                                       vendor_history=DocRef(path=str(D / "vendor_history.xlsx")), as_of=ASOF, **kw))


def table(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return DocRef(path=str(path))


def mini(tmp_path, po_rows, sched_rows=None, hist_rows=None, **kw):
    sched = table(tmp_path / "s.csv", ["Activity ID", "Name", "Start", "Finish", "Predecessors"], sched_rows or [
        ["A", "Procure widget", "2027-01-01", "2027-03-01", ""], ["B", "Install widget", "2027-03-01", "2027-03-10", "A"], ["C", "Commission", "2027-03-10", "2027-03-20", "B"],
        ["X", "Install gadget", "2027-03-01", "2027-03-05", ""], ["Y", "Float buffer", "2027-03-05", "2027-03-10", "X"]])
    pos = table(tmp_path / "p.csv", ["PO", "Item", "Vendor", "Promised Delivery", "Status", "Activity ID"], po_rows)
    hist = table(tmp_path / "h.csv", ["Vendor", "Promised Delivery", "Actual Delivery", "Order Date"], hist_rows) if hist_rows else None
    return dr.run(dr.DeliveryRiskInput(schedule=sched, purchase_orders=pos, vendor_history=hist, as_of=date(2026, 12, 1), **kw))


def test_ranked_most_urgent_first_and_projection_matches_schedule_logic():
    env = sample()
    tiers = [f.risk_tier for f in env.result.ranked]
    order = ["critical", "high", "medium", "low", "unknown", "closed"]
    assert tiers == sorted(tiers, key=order.index)
    assert env.result.project_finish_baseline == date(2027, 11, 24)


def test_deterministic_for_same_seed():
    a = sample().result.ranked
    b = sample().result.ranked
    assert [(f.po_id, f.arrival_p50, f.p_late) for f in a] == [(f.po_id, f.arrival_p50, f.p_late) for f in b]


def test_explicit_activity_ids_are_used_and_unmatched_pos_are_flagged_not_guessed():
    r = {f.po_id: f for f in sample().result.ranked}
    assert r["PO-1005"].link_method == "explicit_id" and r["PO-1005"].linked_activity_id == "A210"
    assert r["PO-1001"].linked_activity_id == "A220"
    for po in ("PO-1003", "PO-1006"):  # genset / battery cabinets have no id and no confident name match
        assert r[po].linked_activity_id is None and r[po].risk_tier == "unknown"
    assert set(sample().result.unlinked) == {"PO-1003", "PO-1006"}
    assert sample().handoff.required


def test_use_activity_preferred_over_procurement_activity():
    f = sample(prospective_orders=[dr.ProspectiveOrder(vendor="V", item="480 V switchgear lineup", order_date=date(2026, 12, 15), lead_time_weeks=30)]).result.ranked
    p = next(x for x in f if x.po_id == "PROSPECTIVE-1")
    assert p.linked_activity_id == "A200"  # install, not "Procure and deliver"
    assert p.need_by == date(2027, 9, 1)


def test_delay_on_critical_path_moves_project_one_for_one(tmp_path):
    # promised exactly 10 days after need-by minus buffer -> deterministic with a tiny-variance history
    hist = [["V", "2027-01-01", "2027-01-01", "2026-06-01"]] * 6  # zero slip history
    env = mini(tmp_path, [["P1", "Widget", "V", "2027-03-11", "ordered", "B"]], hist_rows=hist, receiving_buffer_days=0)
    f = env.result.ranked[0]
    # arrives Mar 11, needed Mar 1 -> 10 days late, B is on the critical path to C (no float)
    assert f.p_late == 1.0 and abs(f.mean_project_slip_days - 10) <= 1


def test_float_absorbs_small_delay(tmp_path):
    hist = [["V", "2027-01-01", "2027-01-01", "2026-06-01"]] * 6
    # X has 5 days of float before Y... but Y is not on the path to the project end, so X's delay never moves finish
    env = mini(tmp_path, [["P1", "Gadget", "V", "2027-03-04", "ordered", "X"]], hist_rows=hist, receiving_buffer_days=0)
    f = env.result.ranked[0]
    assert f.p_late == 1.0 and f.p_project_slip == 0.0 and f.risk_tier in {"low", "medium"}


def test_no_history_means_low_confidence_and_human_flag(tmp_path):
    env = mini(tmp_path, [["P1", "Widget", "V", "2027-03-11", "ordered", "B"]])
    f = env.result.ranked[0]
    assert "prior" in f.forecast_basis and f.confidence < 0.5
    assert env.handoff.required
    assert any("generic prior" in w for w in env.warnings)


def test_delivered_po_is_closed(tmp_path):
    env = mini(tmp_path, [["P1", "Widget", "V", "2027-02-01", "delivered", "B"]])
    assert env.result.ranked[0].risk_tier == "closed"


def test_shipped_with_eta_uses_transit_prior(tmp_path):
    sched = table(tmp_path / "s.csv", ["Activity ID", "Name", "Start", "Finish", "Predecessors"], [["B", "Install widget", "2027-03-01", "2027-03-10", ""]])
    pos = table(tmp_path / "p.csv", ["PO", "Item", "Vendor", "Promised Delivery", "ETA", "Status", "Activity ID"], [["P1", "Widget", "V", "2027-02-01", "2027-02-10", "shipped", "B"]])
    env = dr.run(dr.DeliveryRiskInput(schedule=sched, purchase_orders=pos, as_of=date(2026, 12, 1)))
    f = env.result.ranked[0]
    assert "transit" in f.forecast_basis and f.p_late == 0.0 and f.risk_tier == "low"


def test_unrecognised_columns_fail_loudly(tmp_path):
    bad = table(tmp_path / "p.csv", ["foo", "bar"], [["1", "2"]])
    sched = table(tmp_path / "s.csv", ["Activity ID", "Name", "Start", "Finish"], [["A", "x", "2027-01-01", "2027-01-02"]])
    with pytest.raises(ValueError, match="could not identify column"):
        dr.run(dr.DeliveryRiskInput(schedule=sched, purchase_orders=bad, as_of=ASOF))


def test_findings_cite_po_row_and_schedule_row():
    env = sample()
    f = next(f for f in env.findings if f.id == "risk-PO-1005")
    docs = {s.doc for s in f.sources}
    assert docs == {"purchase_orders.xlsx", "schedule.xlsx"}
    assert all(s.verified and s.quote and "!R" in s.locator for s in f.sources)


def test_assumptions_are_declared():
    a = sample().result.assumptions
    assert {"receiving_buffer_days", "schedule_logic", "no_history_prior"} <= set(a)
