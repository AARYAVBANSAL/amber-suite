"""Tests for the lead time prediction specialist.

All tests are offline (no LLM). The specialist is entirely deterministic.

Design note: industry prior numbers were removed (all 18 source URLs were
unreachable or pointed to wrong documents). Every test that checks an absolute
value therefore provides its own empirical PO fixture.

Fixture helper: _write_hist uses Aug-Dec 2025 order dates. These are within the
18-month age cutoff regardless of when tests run, because the cutoff is computed
from date.today() (not from the fictional TODAY constant).
"""
import csv
from datetime import date, timedelta

import pytest

from amber_suite.core.schemas import DocRef
from amber_suite.specialists import lead_time as lt

from conftest import D

TODAY = date(2027, 1, 1)


def _run(item, **kw):
    return lt.run(lt.LeadTimeInput(equipment_description=item, order_date=TODAY, **kw))


def _write_hist(path, vendor, actual_weeks_list):
    """Write a vendor history CSV.

    actual_weeks_list: list of actual lead times in weeks.
    Order dates cycle through Aug-Dec 2025 — always within the 18-month
    age cutoff so the age-decay filter never removes test data.
    """
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
        for i, actual in enumerate(actual_weeks_list):
            od = date(2025, 8 + (i % 5), 1)  # Aug, Sep, Oct, Nov, Dec 2025
            w.writerow([vendor, od.isoformat(),
                        (od + timedelta(weeks=actual + 4)).isoformat(),
                        (od + timedelta(weeks=actual)).isoformat()])


# ---- category classification -------------------------------------------------

def test_mv_switchgear_recognised():
    env = _run("15 kV medium-voltage switchgear 2000 A main breaker")
    assert env.result.category == "switchgear_mv"
    # No PO data → insufficient_data (no unverified prior)
    assert env.result.need_by_risk == "insufficient_data"
    assert env.status == "needs_human"


def test_transformer_power_recognised():
    env = _run("5 MVA power transformer 34.5 kV delta / 480 V wye")
    assert env.result.category == "transformer_power"
    assert env.result.need_by_risk == "insufficient_data"


def test_transformer_distribution_recognised():
    env = _run("dry type distribution transformer 500 kVA")
    assert env.result.category == "transformer_distribution"


def test_vfd_recognised():
    env = _run("variable frequency drive 100 HP 480 V")
    assert env.result.category == "vfd"


def test_ups_recognised():
    env = _run("UPS uninterruptible power supply 100 kVA double conversion")
    assert env.result.category == "ups"


def test_diesel_generator_recognised():
    env = _run("2000 kW emergency diesel generator with enclosure")
    assert env.result.category == "generator_diesel"


def test_mcc_classified_as_lv_switchgear():
    env = _run("motor control center MCC 480V 1200A")
    assert env.result.category == "switchgear_lv"


def test_unknown_category_returns_needs_human():
    env = _run("obscure widget for special purpose XYZ-9999")
    assert env.result.category is None
    assert env.status == "needs_human"
    assert env.handoff.required
    assert env.result.need_by_risk == "insufficient_data"


# ---- no PO data behaviour ----------------------------------------------------

def test_no_po_data_returns_insufficient_data():
    """Recognised category but no PO history → needs_human with insufficient_data."""
    env = _run("15 kV medium-voltage switchgear")
    assert env.status == "needs_human"
    assert env.result.need_by_risk == "insufficient_data"
    assert env.result.category == "switchgear_mv"
    assert env.handoff.required
    assert env.result.estimate.p50_weeks == 0


def test_drivers_present_sources_empty():
    """Drivers are factual domain knowledge; sources are empty (no verified URLs)."""
    env = _run("15 kV medium-voltage switchgear")
    assert len(env.result.drivers) > 0
    assert env.result.sources == []
    assert len(env.result.assumptions) > 0


# ---- ordering of estimates (empirical fixtures) ------------------------------

def test_p20_lt_p50_lt_p80_lt_p95(tmp_path):
    """Percentile ordering holds for empirical data with spread."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [20, 25, 30, 35, 40, 45, 50, 55, 60, 65])
    for desc in [
        "15 kV medium-voltage switchgear",
        "500 kVA dry type transformer",
        "diesel generator",
        "variable frequency drive",
        "UPS 50 kVA",
    ]:
        env = _run(desc, vendor="V", vendor_history=DocRef(path=str(hpath)))
        b = env.result.estimate
        assert b.p20_weeks <= b.p50_weeks <= b.p80_weeks <= b.p95_weeks, desc
        assert b.p20_date <= b.p50_date <= b.p80_date <= b.p95_date, desc


def test_longer_history_gives_longer_estimate(tmp_path):
    """Vendor history with longer actuals → higher P50 than shorter actuals."""
    hlong = tmp_path / "long.csv"
    hshort = tmp_path / "short.csv"
    _write_hist(hlong, "V", [60, 61, 62, 63, 64])
    _write_hist(hshort, "V", [20, 21, 22, 23, 24])
    env_long = _run("5 MVA power transformer", vendor="V", vendor_history=DocRef(path=str(hlong)))
    env_short = _run("5 MVA power transformer", vendor="V", vendor_history=DocRef(path=str(hshort)))
    assert env_long.result.estimate.p50_weeks > env_short.result.estimate.p50_weeks


# ---- adjustment factors ------------------------------------------------------

def test_custom_fab_increases_estimate(tmp_path):
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [32, 33, 34, 35, 36])
    base = _run("15 kV medium-voltage switchgear", vendor="V", vendor_history=DocRef(path=str(hpath)))
    custom = _run("15 kV medium-voltage switchgear", vendor="V", vendor_history=DocRef(path=str(hpath)),
                  custom_fabrication=True)
    assert custom.result.estimate.p50_weeks > base.result.estimate.p50_weeks


def test_tight_market_increases_estimate(tmp_path):
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [24, 25, 26, 27, 28])
    normal = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)))
    tight = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)),
                 market_conditions="tight")
    loose = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)),
                 market_conditions="loose")
    assert tight.result.estimate.p50_weeks > normal.result.estimate.p50_weeks
    assert normal.result.estimate.p50_weeks > loose.result.estimate.p50_weeks


# ---- need-by logic -----------------------------------------------------------

def test_on_track_when_plenty_of_time(tmp_path):
    """VFD history (P80 ~ 9 wk) + 26-week runway → on_track."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [5, 6, 7, 8, 9])
    env = _run("variable frequency drive", vendor="V", vendor_history=DocRef(path=str(hpath)),
               need_by=TODAY + timedelta(weeks=26))
    assert env.result.need_by_risk == "on_track"
    assert env.result.order_by_date is not None


def test_at_risk_when_tight(tmp_path):
    """Power transformer history (P50 ~65 wk) + 65-week runway → at_risk or too_late."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [55, 60, 65, 70, 75])
    env = _run("5 MVA power transformer", vendor="V", vendor_history=DocRef(path=str(hpath)),
               need_by=TODAY + timedelta(weeks=65))
    assert env.result.need_by_risk in {"at_risk", "too_late"}


def test_too_late_when_window_closed(tmp_path):
    """Switchgear history (P80 ~56 wk) + 20-week runway → too_late."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [32, 40, 48, 56, 64])
    env = _run("15 kV medium-voltage switchgear", vendor="V", vendor_history=DocRef(path=str(hpath)),
               need_by=TODAY + timedelta(weeks=20))
    assert env.result.need_by_risk == "too_late"
    assert env.handoff.required


def test_order_by_date_before_need_by(tmp_path):
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [20, 22, 24, 26, 28])
    env = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)),
               need_by=TODAY + timedelta(weeks=52))
    if env.result.order_by_date:
        assert env.result.order_by_date <= TODAY + timedelta(weeks=52)


def test_dates_after_order_date(tmp_path):
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [20, 22, 24, 26, 28])
    env = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)))
    b = env.result.estimate
    for d in [b.p20_date, b.p50_date, b.p80_date, b.p95_date]:
        assert d >= TODAY


# ---- vendor history adjustment -----------------------------------------------

def test_vendor_history_shifts_estimate(tmp_path):
    """Vendor with slow history → higher estimate than vendor with fast history."""
    slow_hist = tmp_path / "slow.csv"
    fast_hist = tmp_path / "fast.csv"
    _write_hist(slow_hist, "SlowVendor", [40, 40, 40, 40, 40])
    _write_hist(fast_hist, "FastVendor", [20, 20, 20, 20, 20])
    slow = _run("15 kV medium-voltage switchgear",
                vendor="SlowVendor", vendor_history=DocRef(path=str(slow_hist)))
    fast = _run("15 kV medium-voltage switchgear",
                vendor="FastVendor", vendor_history=DocRef(path=str(fast_hist)))
    assert slow.result.estimate.p50_weeks > fast.result.estimate.p50_weeks


def test_good_vendor_shortens_estimate(tmp_path):
    """Fast vendor (16 wk actual) → shorter estimate than slow vendor (40 wk)."""
    fast_hist = tmp_path / "fast.csv"
    slow_hist = tmp_path / "slow.csv"
    _write_hist(fast_hist, "FastVendor", [16, 16, 16, 16, 16])
    _write_hist(slow_hist, "SlowVendor", [40, 40, 40, 40, 40])
    fast = _run("dry type transformer", vendor="FastVendor", vendor_history=DocRef(path=str(fast_hist)))
    slow = _run("dry type transformer", vendor="SlowVendor", vendor_history=DocRef(path=str(slow_hist)))
    assert fast.result.estimate.p50_weeks < slow.result.estimate.p50_weeks


# ---- age decay ---------------------------------------------------------------

def test_old_orders_excluded_from_estimate(tmp_path):
    """Orders older than 18 months must not influence the estimate.

    Strategy: provide both recent fast orders AND stale slow orders in one file.
    Then provide ONLY the stale slow orders in another file. The estimate from
    the mixed file should use only recent data (fast), and the stale-only file
    should return insufficient_data because all orders are beyond the cutoff.
    """
    hpath = tmp_path / "hist.csv"
    hstale = tmp_path / "stale.csv"
    ref = TODAY

    with open(hpath, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
        # Recent (12 months ago from TODAY) — fast: 16 weeks
        for i in range(5):
            od = ref - timedelta(weeks=52 - i * 2)
            w.writerow(["TestVendor", od.isoformat(),
                        (od + timedelta(weeks=24)).isoformat(),
                        (od + timedelta(weeks=16)).isoformat()])
        # Stale (25 months ago = >18 month cutoff) — very slow: 60 weeks
        stale_od = ref - timedelta(days=760)
        for i in range(5):
            od = stale_od - timedelta(weeks=i)
            w.writerow(["TestVendor", od.isoformat(),
                        (od + timedelta(weeks=24)).isoformat(),
                        (od + timedelta(weeks=60)).isoformat()])

    with open(hstale, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
        stale_od = ref - timedelta(days=760)
        for i in range(5):
            od = stale_od - timedelta(weeks=i)
            w.writerow(["TestVendor", od.isoformat(),
                        (od + timedelta(weeks=24)).isoformat(),
                        (od + timedelta(weeks=60)).isoformat()])

    with_both = _run("dry type transformer", vendor="TestVendor",
                     vendor_history=DocRef(path=str(hpath)))
    stale_only = _run("dry type transformer", vendor="TestVendor",
                      vendor_history=DocRef(path=str(hstale)))

    # Stale orders excluded → stale_only returns insufficient_data
    assert stale_only.status == "needs_human"
    assert stale_only.result.need_by_risk == "insufficient_data"
    # Mixed file: only recent (fast = 16 wk) orders used → P50 well below 60
    assert with_both.result.estimate.p50_weeks < 25


def test_data_basis_mentions_empirical(tmp_path):
    """data_basis must say 'empirical' and not reference an industry prior."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [22, 23, 24, 25, 26])
    env = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)))
    assert "empirical" in env.result.data_basis.lower()
    assert "prior" not in env.result.data_basis.lower()


def test_sample_project_vendor_history_used():
    """Sample project vendors have enough history to refine the estimate."""
    env = lt.run(lt.LeadTimeInput(
        equipment_description="medium-voltage switchgear 15kV",
        vendor="Alder",
        purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
        order_date=TODAY,
    ))
    assert env.result.data_basis != "no completed orders found"
    assert env.result.estimate.p50_weeks > 0


# ---- single-order behaviour --------------------------------------------------

def test_one_order_returns_estimate_with_low_confidence(tmp_path):
    """1 completed order → estimate returned but confidence < 0.3."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [32])  # 1 order, 32 wk actual
    env = _run("dry type transformer", vendor="V", vendor_history=DocRef(path=str(hpath)))
    assert env.result.estimate.p50_weeks > 0
    assert env.confidence < 0.3
    assert any("1 completed order" in a for a in env.result.assumptions)


# ---- envelope structure ------------------------------------------------------

def test_meta_populated(tmp_path):
    """Meta is populated when there is empirical data (no early-return path)."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [10, 11, 12, 13, 14])
    env = _run("UPS 50 kVA", vendor="V", vendor_history=DocRef(path=str(hpath)))
    assert env.meta is not None
    assert env.meta.latency_s >= 0
    assert env.specialist == "lead_time_prediction"


# ---- conformal prediction ---------------------------------------------------

def test_conformal_absent_without_sufficient_data():
    """With no PO history, conformal interval should be None."""
    env = _run("15 kV medium-voltage switchgear")
    b = env.result.estimate
    assert b.conformal_lo_weeks is None
    assert b.conformal_hi_weeks is None


def test_conformal_present_with_enough_data(tmp_path):
    """With 15+ completed orders, conformal interval should appear (CQR path)."""
    hpath = tmp_path / "hist.csv"
    _write_hist(hpath, "V", [28 + i * 2 for i in range(15)])  # 28–56 wk spread
    env = _run("15 kV medium-voltage switchgear", vendor="V", vendor_history=DocRef(path=str(hpath)))
    b = env.result.estimate
    assert b.conformal_lo_weeks is not None
    assert b.conformal_hi_weeks is not None
    assert b.conformal_lo_weeks <= b.p50_weeks <= b.conformal_hi_weeks
