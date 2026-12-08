"""Tests for the vendor pre-qualification specialist.

All tests are offline (no LLM): delivery scoring is deterministic Monte Carlo,
exposure scoring is a PO count, certifications with no documents → insufficient_data.
"""
import csv
from datetime import date

import pytest

from amber_suite.core.schemas import DocRef
from amber_suite.specialists import vendor_prequalification as pq

from conftest import D

ASOF = date(2026, 12, 1)

# ---- synthetic history fixtures ----------------------------------------------

# All early / on-time deliveries (slips are negative)
GOOD_HIST = [
    ["GoodCo", "2026-01-01", "2025-12-28", "2025-07-01"],
    ["GoodCo", "2026-02-01", "2026-01-25", "2025-08-01"],
    ["GoodCo", "2026-03-01", "2026-02-20", "2025-09-01"],
    ["GoodCo", "2026-04-01", "2026-03-28", "2025-10-01"],
    ["GoodCo", "2026-05-01", "2026-04-27", "2025-11-01"],
]

# Severely late deliveries (40–50 day slips on ~180-day lead times)
BAD_HIST = [
    ["BadCo", "2026-01-01", "2026-02-15", "2025-07-01"],
    ["BadCo", "2026-02-01", "2026-03-20", "2025-08-01"],
    ["BadCo", "2026-03-01", "2026-04-15", "2025-09-01"],
    ["BadCo", "2026-04-01", "2026-05-20", "2025-10-01"],
    ["BadCo", "2026-05-01", "2026-06-15", "2025-11-01"],
]

HIST_HEADER = ["Vendor", "Promised Delivery", "Actual Delivery", "Order Date"]
PO_HEADER = ["PO", "Item", "Vendor", "Promised Delivery", "Status"]


def _table(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return DocRef(path=str(path))


def _run(tmp_path, vendor_name, po_rows, hist_rows=None, **kw):
    pos = _table(tmp_path / "po.csv", PO_HEADER, po_rows)
    hist = _table(tmp_path / "h.csv", HIST_HEADER, hist_rows) if hist_rows else None
    return pq.run(pq.VendorPrequalInput(
        vendor_name=vendor_name,
        purchase_orders=pos,
        vendor_history=hist,
        simulations=500,
        seed=42,
        **kw,
    ))


# ---- basic delivery scoring --------------------------------------------------

def test_good_vendor_prequalifies(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "delivered"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier == "pass"
    assert env.result.recommendation == "prequalify"
    assert env.status == "ok"
    assert not env.handoff.required


def test_bad_vendor_do_not_qualify(tmp_path):
    po = [["PO-1", "Widget", "BadCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "BadCo", po, BAD_HIST)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier == "fail"
    assert env.result.recommendation == "do_not_qualify"
    assert env.status == "needs_human"
    assert env.handoff.required


def test_bad_vendor_disqualifiers_populated(tmp_path):
    po = [["PO-1", "Widget", "BadCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "BadCo", po, BAD_HIST)
    assert len(env.result.disqualifiers) >= 1
    assert "delivery_performance" in env.result.disqualifiers[0]


# ---- insufficient history ----------------------------------------------------

def test_one_record_is_insufficient(tmp_path):
    hist = [["NewVendor", "2026-01-01", "2026-01-05", "2025-07-01"]]
    po = [["PO-1", "Widget", "NewVendor", "2027-02-01", "open"]]
    env = _run(tmp_path, "NewVendor", po, hist)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier == "insufficient_data"
    assert env.result.recommendation == "insufficient_data"


def test_no_history_at_all(tmp_path):
    po = [["PO-1", "Widget", "BrandNew", "2027-02-01", "open"]]
    env = _run(tmp_path, "BrandNew", po)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier == "insufficient_data"
    assert env.result.recommendation == "insufficient_data"


# ---- certifications ----------------------------------------------------------

def test_no_documents_cert_insufficient(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["certifications"].tier == "insufficient_data"


# ---- exposure ----------------------------------------------------------------

def test_zero_active_exposure_pass(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2026-06-01", "delivered"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["current_exposure"].tier == "pass"
    assert dim["current_exposure"].score >= 0.9


def test_high_exposure_flagged(tmp_path):
    po = [[f"PO-{i}", f"Item{i}", "BusyVendor", "2027-02-01", "open"] for i in range(1, 6)]
    env = _run(tmp_path, "BusyVendor", po)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["current_exposure"].tier == "flag"
    # delivery = insufficient_data (no history) → overall insufficient_data
    assert env.result.recommendation == "insufficient_data"


def test_good_delivery_high_exposure_conditionally_qualifies(tmp_path):
    po = [[f"PO-{i}", f"Item{i}", "GoodCo", "2027-02-01", "open"] for i in range(1, 6)]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier == "pass"
    assert dim["current_exposure"].tier == "flag"
    assert env.result.recommendation == "conditionally_qualify"
    assert len(env.result.conditions) >= 1


# ---- envelope structure ------------------------------------------------------

def test_envelope_always_has_three_dimensions(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    names = {d.name for d in env.result.dimensions}
    assert names == {"delivery_performance", "current_exposure", "certifications"}


def test_overall_score_in_range(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    assert 0.0 <= env.result.overall_score <= 1.0
    for d in env.result.dimensions:
        assert 0.0 <= d.score <= 1.0


def test_specialist_name(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    assert env.specialist == "vendor_prequalification"
    assert env.result.vendor == "GoodCo"


def test_meta_populated(tmp_path):
    po = [["PO-1", "Widget", "GoodCo", "2027-02-01", "open"]]
    env = _run(tmp_path, "GoodCo", po, GOOD_HIST)
    assert env.meta is not None
    assert env.meta.latency_s >= 0


# ---- sample project ----------------------------------------------------------

def test_sample_project_alder_flagged_or_failed():
    """Alder has 93% P(late) in the sample project; must be flagged or failed."""
    env = pq.run(pq.VendorPrequalInput(
        vendor_name="Alder",
        purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
        simulations=500,
        seed=42,
    ))
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier in {"fail", "flag"}
    assert env.result.recommendation in {"do_not_qualify", "conditionally_qualify"}


def test_sample_project_all_vendors_assessed():
    """All three sample vendors have enough history to be scored (not insufficient_data)."""
    for vendor in ("Alder", "Brightline", "Cobalt"):
        env = pq.run(pq.VendorPrequalInput(
            vendor_name=vendor,
            purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
            vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
            simulations=500, seed=42,
        ))
        dim = {d.name: d for d in env.result.dimensions}
        assert dim["delivery_performance"].tier != "insufficient_data", (
            f"{vendor}: expected history to be sufficient for delivery scoring"
        )


# ---- vendor name matching ----------------------------------------------------

def test_fuzzy_vendor_name_match(tmp_path):
    """'Cobalt Electric Co.' in PO log matched when user passes 'Cobalt'."""
    hist = [
        ["cobalt electric co.", "2026-01-01", "2026-01-03", "2025-07-01"],
        ["cobalt electric co.", "2026-02-01", "2026-02-04", "2025-08-01"],
        ["cobalt electric co.", "2026-03-01", "2026-03-02", "2025-09-01"],
        ["cobalt electric co.", "2026-04-01", "2026-04-03", "2025-10-01"],
        ["cobalt electric co.", "2026-05-01", "2026-05-04", "2025-11-01"],
    ]
    po = [["PO-1", "Switchgear", "Cobalt Electric Co.", "2027-01-01", "open"]]
    env = _run(tmp_path, "Cobalt", po, hist)
    dim = {d.name: d for d in env.result.dimensions}
    assert dim["delivery_performance"].tier != "insufficient_data", (
        "Fuzzy match failed: delivery_performance should use Cobalt Electric Co. history"
    )
