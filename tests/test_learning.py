"""Tests for Stage C: OutcomeLearner — corrections, delivery actuals, accuracy report.

All tests are offline (no LLM, no network).
"""
from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest

from amber_suite.agent.learning import OutcomeLearner
from amber_suite.agent.memory import CaseMemory
from amber_suite.core.session import SessionStore


def _store(tmp_path: Path) -> SessionStore:
    return SessionStore(db_path=tmp_path / "amber.db")


def _learner(tmp_path: Path) -> OutcomeLearner:
    return OutcomeLearner(store=_store(tmp_path))


# ---------------------------------------------------------------------------
# SessionStore extensions (log_correction / log_delivery)
# ---------------------------------------------------------------------------

class TestSessionStoreExtensions:
    def test_log_correction_persisted(self, tmp_path):
        store = _store(tmp_path)
        store.log_correction(
            "pkg-01",
            original_outcome="recommend Alder",
            corrected_outcome="Brightline",
            corrected_vendor="Brightline",
            reason="Alder quote expired",
        )
        events = store.events("pkg-01")
        corrections = [e for e in events if e.event_type == "human_correction"]
        assert len(corrections) == 1
        d = corrections[0].data
        assert d["original_outcome"] == "recommend Alder"
        assert d["corrected_vendor"] == "Brightline"
        assert d["reason"] == "Alder quote expired"

    def test_log_delivery_persisted(self, tmp_path):
        store = _store(tmp_path)
        store.log_delivery(
            "pkg-02",
            vendor="Cobalt",
            order_date="2026-01-01",
            promised_weeks=24.0,
            actual_weeks=28.0,
        )
        events = store.events("pkg-02")
        deliveries = [e for e in events if e.event_type == "delivery_recorded"]
        assert len(deliveries) == 1
        d = deliveries[0].data
        assert d["vendor"] == "Cobalt"
        assert d["promised_weeks"] == 24.0
        assert d["actual_weeks"] == 28.0
        assert d["error_weeks"] == 4.0
        assert d["on_time"] is False

    def test_log_delivery_on_time(self, tmp_path):
        store = _store(tmp_path)
        store.log_delivery("pkg-03", vendor="V", order_date="2026-01-01",
                           promised_weeks=20.0, actual_weeks=18.0)
        events = store.events("pkg-03")
        d = [e for e in events if e.event_type == "delivery_recorded"][0].data
        assert d["on_time"] is True
        assert d["error_weeks"] == -2.0

    def test_render_history_includes_correction(self, tmp_path):
        store = _store(tmp_path)
        store.log_correction("pkg-04", original_outcome="recommend X",
                             corrected_outcome="Y", reason="price changed")
        hist = store.render_history("pkg-04")
        assert "CORRECTION" in hist
        assert "price changed" in hist

    def test_render_history_includes_delivery(self, tmp_path):
        store = _store(tmp_path)
        store.log_delivery("pkg-05", vendor="Alder", order_date="2026-02-01",
                           promised_weeks=24.0, actual_weeks=30.0)
        hist = store.render_history("pkg-05")
        assert "DELIVERY" in hist
        assert "Alder" in hist
        assert "LATE" in hist


# ---------------------------------------------------------------------------
# OutcomeLearner.record_* (thin wrappers)
# ---------------------------------------------------------------------------

class TestOutcomeLearnerRecord:
    def test_record_correction_readable(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_correction("p1", original="recommend A", corrected_to="B",
                                  vendor="B", reason="A withdrew")
        ctx = learner.corrections_context("p1")
        assert "recommend A" in ctx
        assert "A withdrew" in ctx

    def test_record_delivery_readable_via_csv(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("p2", vendor="Zeta", order_date="2026-03-01",
                                promised_weeks=20.0, actual_weeks=22.0)
        csv_text = learner.delivery_history_csv("Zeta")
        assert csv_text is not None
        reader = list(csv.reader(io.StringIO(csv_text)))
        # Header + 1 data row
        assert len(reader) == 2
        assert reader[0] == ["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"]
        assert reader[1][0] == "Zeta"
        assert reader[1][1] == "2026-03-01"


# ---------------------------------------------------------------------------
# corrections_context
# ---------------------------------------------------------------------------

class TestCorrectionsContext:
    def test_empty_when_no_corrections(self, tmp_path):
        learner = _learner(tmp_path)
        assert learner.corrections_context("no-history") == ""

    def test_includes_original_and_corrected(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_correction("p3", original="recommend Alder",
                                  corrected_to="human_decision", vendor="Brightline",
                                  reason="Alder's bond capacity was insufficient.")
        ctx = learner.corrections_context("p3")
        assert "recommend Alder" in ctx
        assert "human_decision" in ctx
        assert "Brightline" in ctx
        assert "bond capacity" in ctx

    def test_multiple_corrections_all_shown(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_correction("p4", original="A", corrected_to="B")
        learner.record_correction("p4", original="C", corrected_to="D", reason="reason D")
        ctx = learner.corrections_context("p4")
        assert "A" in ctx and "B" in ctx
        assert "C" in ctx and "D" in ctx


# ---------------------------------------------------------------------------
# delivery_history_csv
# ---------------------------------------------------------------------------

class TestDeliveryHistoryCsv:
    def test_returns_none_with_no_data(self, tmp_path):
        learner = _learner(tmp_path)
        assert learner.delivery_history_csv("NoVendor") is None

    def test_csv_has_correct_headers(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("x", vendor="Meridian", order_date="2026-01-01",
                                promised_weeks=10.0, actual_weeks=11.0)
        csv_text = learner.delivery_history_csv("Meridian")
        rows = list(csv.reader(io.StringIO(csv_text)))
        assert rows[0] == ["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"]

    def test_dates_derived_correctly(self, tmp_path):
        from datetime import date, timedelta
        learner = _learner(tmp_path)
        learner.record_delivery("x2", vendor="Osprey", order_date="2026-04-01",
                                promised_weeks=8.0, actual_weeks=10.0)
        csv_text = learner.delivery_history_csv("Osprey")
        rows = list(csv.reader(io.StringIO(csv_text)))
        order_date = date.fromisoformat("2026-04-01")
        expected_promised = (order_date + timedelta(weeks=8)).isoformat()
        expected_actual = (order_date + timedelta(weeks=10)).isoformat()
        assert rows[1][2] == expected_promised
        assert rows[1][3] == expected_actual

    def test_aggregates_across_sessions(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("s1", vendor="Ridge", order_date="2026-01-01",
                                promised_weeks=12.0, actual_weeks=11.0)
        learner.record_delivery("s2", vendor="Ridge", order_date="2026-04-01",
                                promised_weeks=14.0, actual_weeks=16.0)
        csv_text = learner.delivery_history_csv("Ridge")
        rows = list(csv.reader(io.StringIO(csv_text)))
        assert len(rows) == 3  # header + 2 data rows

    def test_case_insensitive_vendor_match(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("cs", vendor="DELTA", order_date="2026-01-01",
                                promised_weeks=5.0, actual_weeks=5.0)
        csv_text = learner.delivery_history_csv("delta")
        assert csv_text is not None


# ---------------------------------------------------------------------------
# accuracy_report
# ---------------------------------------------------------------------------

class TestAccuracyReport:
    def test_no_data_message(self, tmp_path):
        learner = _learner(tmp_path)
        report = learner.accuracy_report("empty-pkg")
        assert "No delivery actuals" in report

    def test_on_time_rate_computed(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("r1", vendor="V1", order_date="2026-01-01",
                                promised_weeks=20.0, actual_weeks=18.0)  # on time
        learner.record_delivery("r1", vendor="V1", order_date="2026-04-01",
                                promised_weeks=20.0, actual_weeks=24.0)  # late
        report = learner.accuracy_report("r1")
        assert "50%" in report
        assert "V1" in report

    def test_mean_error_in_report(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("r2", vendor="Kestrel", order_date="2026-01-01",
                                promised_weeks=20.0, actual_weeks=24.0)  # +4wk
        learner.record_delivery("r2", vendor="Kestrel", order_date="2026-04-01",
                                promised_weeks=20.0, actual_weeks=26.0)  # +6wk
        report = learner.accuracy_report("r2")
        # Mean error = (4 + 6) / 2 = +5.0 weeks
        assert "5.0wk" in report or "+5.0" in report

    def test_corrections_shown_in_report(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_correction("r3", original="recommend Alder",
                                  corrected_to="Cobalt", reason="price jumped")
        report = learner.accuracy_report("r3")
        assert "Human corrections" in report
        assert "price jumped" in report or "r3" in report

    def test_aggregate_all_sessions(self, tmp_path):
        learner = _learner(tmp_path)
        learner.record_delivery("a1", vendor="V", order_date="2026-01-01",
                                promised_weeks=10.0, actual_weeks=10.0)
        learner.record_delivery("a2", vendor="V", order_date="2026-04-01",
                                promised_weeks=10.0, actual_weeks=12.0)
        report = learner.accuracy_report()  # no session_id → all
        assert "Deliveries recorded: 2" in report


# ---------------------------------------------------------------------------
# CaseMemory integration: corrections appear in prior_context
# ---------------------------------------------------------------------------

class TestCaseMemoryWithCorrections:
    def test_corrections_appear_in_prior_context(self, tmp_path):
        store = _store(tmp_path)
        mem = CaseMemory(store=store)
        store.log_correction("pkg-c1", original_outcome="recommend Alder",
                             corrected_outcome="Brightline", reason="expired bond")
        ctx = mem.prior_context("pkg-c1")
        assert "recommend Alder" in ctx
        assert "expired bond" in ctx

    def test_no_corrections_no_correction_section(self, tmp_path):
        store = _store(tmp_path)
        mem = CaseMemory(store=store)
        store.log_run("pkg-c2", outcome="recommend", recommended_vendor="V")
        ctx = mem.prior_context("pkg-c2")
        assert "Human corrections" not in ctx
        assert "recommend" in ctx  # prior run still there


# ---------------------------------------------------------------------------
# Task 4: Wired learning — recorded deliveries automatically update forecast
# ---------------------------------------------------------------------------

class TestWiredLearning:
    """Verify that recording late deliveries automatically increases the
    next P50 forecast for that vendor when learner_delivery_csv is passed."""

    def test_late_deliveries_increase_p50(self, tmp_path):
        """Record late deliveries via OutcomeLearner → P50 rises when
        learner_delivery_csv is wired into LeadTimeInput."""
        import csv as csv_mod
        from datetime import date, timedelta

        from amber_suite.agent.learning import OutcomeLearner
        from amber_suite.core.session import SessionStore
        from amber_suite.specialists import lead_time as lt
        from amber_suite.core.schemas import DocRef

        store = SessionStore(tmp_path / "amber.db")
        learner = OutcomeLearner(store)

        # 5 on-time deliveries (24 wk) in vendor history file
        hist_path = tmp_path / "hist.csv"
        with open(hist_path, "w", newline="") as f:
            w = csv_mod.writer(f)
            w.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
            for i in range(5):
                od = date(2025, 8 + i, 1)
                w.writerow(["SlowVendor", od.isoformat(),
                            (od + timedelta(weeks=28)).isoformat(),
                            (od + timedelta(weeks=24)).isoformat()])

        # 5 late deliveries (48 wk) recorded via learner
        for i in range(5):
            learner.record_delivery(
                "pkg-lt-1",
                vendor="SlowVendor",
                order_date=date(2025, 8 + i % 5, 15).isoformat(),
                promised_weeks=24.0,
                actual_weeks=48.0,
            )

        # Without learner: P50 based on on-time history → ~24 wk
        env_base = lt.run(lt.LeadTimeInput(
            equipment_description="dry type transformer",
            vendor="SlowVendor",
            vendor_history=DocRef(path=str(hist_path)),
            order_date=date(2027, 1, 1),
        ))

        # With learner: late deliveries merged → P50 should shift higher
        learner_csv = learner.delivery_history_csv("SlowVendor")
        assert learner_csv is not None
        env_learner = lt.run(lt.LeadTimeInput(
            equipment_description="dry type transformer",
            vendor="SlowVendor",
            vendor_history=DocRef(path=str(hist_path)),
            order_date=date(2027, 1, 1),
            learner_delivery_csv=learner_csv,
        ))

        p50_base = env_base.result.estimate.p50_weeks
        p50_learner = env_learner.result.estimate.p50_weeks
        assert p50_learner > p50_base, (
            f"Expected late deliveries to raise P50: base={p50_base}, learner={p50_learner}"
        )

    def test_p_late_increases_with_late_deliveries(self, tmp_path):
        """P(late) = P(actual_weeks > promised) should be higher when learner adds late data."""
        import csv as csv_mod
        from datetime import date, timedelta

        from amber_suite.agent.learning import OutcomeLearner
        from amber_suite.core.session import SessionStore
        from amber_suite.specialists import lead_time as lt
        from amber_suite.core.schemas import DocRef

        store = SessionStore(tmp_path / "amber.db")
        learner = OutcomeLearner(store)

        hist_path = tmp_path / "hist.csv"
        with open(hist_path, "w", newline="") as f:
            w = csv_mod.writer(f)
            w.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
            for i in range(5):
                od = date(2025, 8 + i % 5, 1)
                # on-time: actual = 24 wk
                w.writerow(["V", od.isoformat(),
                            (od + timedelta(weeks=28)).isoformat(),
                            (od + timedelta(weeks=24)).isoformat()])

        # Record 5 late deliveries: actual = 48 wk, promised = 24 wk
        for i in range(5):
            learner.record_delivery(
                "pkg-lt-2", vendor="V",
                order_date=date(2025, 8 + i % 5, 10).isoformat(),
                promised_weeks=24.0, actual_weeks=48.0,
            )

        need_by = date(2027, 1, 1) + timedelta(weeks=26)
        env_base = lt.run(lt.LeadTimeInput(
            equipment_description="variable frequency drive",
            vendor="V",
            vendor_history=DocRef(path=str(hist_path)),
            order_date=date(2027, 1, 1),
            need_by=need_by,
        ))

        env_learner = lt.run(lt.LeadTimeInput(
            equipment_description="variable frequency drive",
            vendor="V",
            vendor_history=DocRef(path=str(hist_path)),
            order_date=date(2027, 1, 1),
            need_by=need_by,
            learner_delivery_csv=learner.delivery_history_csv("V"),
        ))

        # With late deliveries added, P80 should be higher → risk worse or same
        risk_order = {"on_track": 0, "at_risk": 1, "too_late": 2, "insufficient_data": 3}
        base_risk = risk_order.get(env_base.result.need_by_risk, 0)
        learner_risk = risk_order.get(env_learner.result.need_by_risk, 0)
        assert learner_risk >= base_risk, (
            f"Late deliveries should not make risk better: "
            f"base={env_base.result.need_by_risk}, learner={env_learner.result.need_by_risk}"
        )
