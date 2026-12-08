"""Outcome learner: collects corrections and delivery actuals, feeds them back.

Two feedback signals are tracked:

1. Human corrections — when a human overrides the system's recommendation
   (e.g. "you said Alder, but I picked Brightline because Alder's quote expired").
   These are injected into future LLM prompts so the model knows its previous call
   was wrong and why.

2. Delivery actuals — when equipment actually arrives, the real lead time is
   recorded.  ``delivery_history_csv()`` exports this in the vendor_history CSV
   format that lead_time.run() already knows how to consume, closing the loop
   between prediction and reality without any retraining.

Usage
-----
    learner = OutcomeLearner()
    learner.record_correction("pkg-001",
        original="recommend Alder",
        corrected_to="Brightline",
        reason="Alder's quote expired before we could issue the PO.")
    learner.record_delivery("pkg-001",
        vendor="Brightline",
        order_date="2026-01-15",
        promised_weeks=24.0,
        actual_weeks=22.5,
        equipment_description="15 kV medium-voltage switchgear")

    # Inject corrections into future runs:
    ctx = learner.corrections_context("pkg-001")

    # Feed actuals back into lead_time calibration:
    csv_text = learner.delivery_history_csv("Brightline")
    # → pass as a temporary file to LeadTimeInput.vendor_history
"""
from __future__ import annotations

import csv
import io
import statistics
from collections import defaultdict
from typing import Any

from ..core.session import SessionStore


class OutcomeLearner:
    """Collects feedback on past runs; exports it in formats the specialists consume.

    Parameters
    ----------
    store:
        The SessionStore to read from and write to.  Uses the default store
        (~/.amber_sessions/amber.db) when not supplied.
    """

    def __init__(self, store: SessionStore | None = None) -> None:
        self._store = store or SessionStore()

    # ------------------------------------------------------------------
    # Recording feedback
    # ------------------------------------------------------------------

    def record_correction(
        self,
        session_id: str,
        *,
        original: str,
        corrected_to: str,
        vendor: str | None = None,
        reason: str = "",
    ) -> None:
        """Record a human override of the system's recommendation."""
        self._store.log_correction(
            session_id,
            original_outcome=original,
            corrected_outcome=corrected_to,
            corrected_vendor=vendor,
            reason=reason,
        )

    def record_delivery(
        self,
        session_id: str,
        *,
        vendor: str,
        order_date: str,
        promised_weeks: float,
        actual_weeks: float,
        equipment_description: str = "",
    ) -> None:
        """Record the actual delivery for a completed order."""
        self._store.log_delivery(
            session_id,
            vendor=vendor,
            order_date=order_date,
            promised_weeks=promised_weeks,
            actual_weeks=actual_weeks,
            equipment_description=equipment_description,
        )

    # ------------------------------------------------------------------
    # Context injection
    # ------------------------------------------------------------------

    def corrections_context(self, session_id: str) -> str:
        """Return a compact string listing every human correction for this package.

        Intended for injection into LLM system prompts so the model is aware
        that its prior call was overridden and why.  Returns an empty string
        when no corrections exist.
        """
        corrections = self._corrections_for(session_id)
        if not corrections:
            return ""
        lines = [f"Human corrections recorded for package '{session_id}':"]
        for c in corrections:
            orig = c.get("original_outcome", "?")
            corr = c.get("corrected_outcome", "?")
            vendor = c.get("corrected_vendor") or "—"
            reason = c.get("reason", "")
            line = f"  - System said '{orig}'; human chose '{corr}' (vendor: {vendor})"
            if reason:
                line += f" — reason: {reason}"
            lines.append(line)
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Calibration export
    # ------------------------------------------------------------------

    def delivery_history_csv(self, vendor: str) -> str | None:
        """Export recorded deliveries for ``vendor`` as a vendor_history CSV.

        The returned string is in the same format as the vendor_history.xlsx/csv
        files that lead_time.run() reads, so it can be written to a temporary
        file and passed as LeadTimeInput.vendor_history.

        Returns None when no delivery records exist for this vendor.
        """
        rows = self._delivery_rows_for_vendor(vendor)
        if not rows:
            return None

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Vendor", "Order Date", "Promised Delivery", "Actual Delivery"])
        for row in rows:
            order_date = row.get("order_date", "")
            promised_weeks = row.get("promised_weeks", 0.0)
            actual_weeks = row.get("actual_weeks", 0.0)
            if not order_date:
                continue
            # Convert order_date + weeks → ISO delivery dates
            from datetime import date, timedelta
            try:
                od = date.fromisoformat(order_date)
            except ValueError:
                continue
            promised_date = od + timedelta(days=round(promised_weeks * 7))
            actual_date = od + timedelta(days=round(actual_weeks * 7))
            writer.writerow([
                vendor,
                od.isoformat(),
                promised_date.isoformat(),
                actual_date.isoformat(),
            ])
        return buf.getvalue()

    # ------------------------------------------------------------------
    # Accuracy reporting
    # ------------------------------------------------------------------

    def accuracy_report(self, session_id: str | None = None) -> str:
        """Human-readable prediction-accuracy summary.

        When session_id is supplied, reports on that package only; otherwise
        aggregates across all packages.
        """
        if session_id:
            sessions = [session_id]
        else:
            sessions = self._store.all_session_ids()

        # Collect per-vendor delivery errors
        vendor_errors: dict[str, list[float]] = defaultdict(list)
        total_deliveries = 0
        total_on_time = 0
        corrections_total = 0

        for sid in sessions:
            for ev in self._store.events(sid):
                if ev.event_type == "delivery_recorded":
                    vendor = ev.data.get("vendor", "unknown")
                    err = ev.data.get("error_weeks", 0.0)
                    vendor_errors[vendor].append(err)
                    total_deliveries += 1
                    if ev.data.get("on_time"):
                        total_on_time += 1
                elif ev.event_type == "human_correction":
                    corrections_total += 1

        lines: list[str] = ["Amber Procurement — Accuracy Report", "=" * 44]

        if total_deliveries == 0 and corrections_total == 0:
            scope = f"package '{session_id}'" if session_id else "all packages"
            lines.append(f"No delivery actuals or corrections recorded for {scope}.")
            return "\n".join(lines)

        if total_deliveries > 0:
            on_time_pct = total_on_time / total_deliveries * 100
            lines.append(f"Deliveries recorded: {total_deliveries}  "
                         f"on-time rate: {on_time_pct:.0f}%")
            lines.append("")
            lines.append("Per-vendor prediction error (actual − promised weeks):")
            for vendor, errors in sorted(vendor_errors.items()):
                n = len(errors)
                mean_err = statistics.mean(errors)
                sign = "+" if mean_err >= 0 else ""
                median_err = statistics.median(errors)
                lines.append(
                    f"  {vendor:<30} n={n}  "
                    f"mean={sign}{mean_err:.1f}wk  median={sign if median_err >= 0 else ''}{median_err:.1f}wk"
                )

        if corrections_total > 0:
            lines.append("")
            lines.append(f"Human corrections: {corrections_total}")
            # Summarise per-package
            for sid in sessions:
                cs = self._corrections_for(sid)
                if cs:
                    lines.append(f"  {sid}: {len(cs)} correction(s)")
                    for c in cs:
                        orig = c.get("original_outcome", "?")
                        corr = c.get("corrected_outcome", "?")
                        reason = c.get("reason", "")[:60]
                        lines.append(f"    '{orig}' → '{corr}'" + (f"  ({reason})" if reason else ""))

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _corrections_for(self, session_id: str) -> list[dict[str, Any]]:
        return [
            e.data for e in self._store.events(session_id)
            if e.event_type == "human_correction"
        ]

    def _delivery_rows_for_vendor(self, vendor: str) -> list[dict[str, Any]]:
        vendor_lower = vendor.casefold()
        rows: list[dict] = []
        for sid in self._store.all_session_ids():
            for ev in self._store.events(sid):
                if ev.event_type != "delivery_recorded":
                    continue
                if ev.data.get("vendor", "").casefold() == vendor_lower:
                    rows.append(ev.data)
        return rows
