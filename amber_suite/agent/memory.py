"""Case memory: surfaces prior procurement outcomes to inform new decisions.

The core idea: when evaluating a vendor in a new package, tell the LLM what
happened the last time we bought from that vendor.  This turns isolated one-off
runs into a learning system without any retraining.

Also surfaces human corrections (Stage C): if a human previously overrode the
system's recommendation for this package, that correction is included so the
model doesn't repeat the same mistake.

Usage
-----
    memory = CaseMemory()
    ctx = memory.prior_context(session_id="pkg-001", vendors=["Alder", "Brightline"])
    # ctx is a plain string ready to inject into a bid-leveling system prompt.
"""
from __future__ import annotations

from ..core.session import SessionStore


class CaseMemory:
    """Retrieve and format prior procurement outcomes for LLM context injection.

    Wraps SessionStore (the append-only SQLite event log) and provides a
    higher-level API that returns formatted strings rather than raw event dicts.
    """

    def __init__(self, store: SessionStore | None = None) -> None:
        self._store = store or SessionStore()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def prior_context(
        self,
        session_id: str,
        vendors: list[str] | None = None,
        max_runs: int = 5,
    ) -> str:
        """Return a compact context string describing prior runs for this package.

        Parameters
        ----------
        session_id:
            Package identifier (same one passed to SessionStore).
        vendors:
            If supplied, also include any prior runs for the same vendor names
            from *other* packages (cross-package vendor intelligence).
        max_runs:
            Maximum number of prior runs to surface (most recent first).

        Returns
        -------
        str
            Multi-line string ready for injection into an LLM system prompt, or
            an empty string if there is no prior history.
        """
        lines: list[str] = []

        # 1. Prior runs for THIS package
        pkg_runs = self._runs_for_session(session_id, max_runs)
        if pkg_runs:
            lines.append(f"Prior runs for package '{session_id}':")
            for r in pkg_runs:
                outcome = r.get("outcome", "unknown")
                vendor = r.get("recommended_vendor") or "—"
                summary = (r.get("summary") or "")[:120]
                conf = r.get("confidence")
                conf_str = f", confidence={conf:.0%}" if conf is not None else ""
                lines.append(f"  - {outcome}: recommended {vendor}{conf_str}. {summary}")
            lines.append("")

        # 2. Human corrections for this package
        corrections = self._corrections_for(session_id)
        if corrections:
            lines.append(f"Human corrections for package '{session_id}':")
            for c in corrections:
                orig = c.get("original_outcome", "?")
                corr = c.get("corrected_outcome", "?")
                vendor = c.get("corrected_vendor") or "—"
                reason = c.get("reason", "")
                line = f"  - System said '{orig}'; human chose '{corr}' (vendor: {vendor})"
                if reason:
                    line += f" — reason: {reason}"
                lines.append(line)
            lines.append("")

        # 3. Cross-package vendor history
        if vendors:
            vendor_intel = self._vendor_intel(session_id, vendors)
            if vendor_intel:
                lines.append("Cross-package vendor history:")
                for v, records in vendor_intel.items():
                    for rec in records:
                        outcome = rec.get("outcome", "?")
                        pkg = rec.get("pkg", "?")
                        summary = (rec.get("summary") or "")[:100]
                        lines.append(f"  - {v} in {pkg}: {outcome}. {summary}")
                lines.append("")

        return "\n".join(lines).rstrip()

    # ------------------------------------------------------------------
    # Internals (correction helper)
    # ------------------------------------------------------------------

    def _corrections_for(self, session_id: str) -> list[dict]:
        return [
            e.data for e in self._store.events(session_id)
            if e.event_type == "human_correction"
        ]

    def record_outcome(
        self,
        session_id: str,
        *,
        outcome: str,
        recommended_vendor: str | None = None,
        summary: str = "",
        doc_hashes: dict[str, str] | None = None,
        confidence: float | None = None,
    ) -> None:
        """Persist an outcome to case memory (thin wrapper over SessionStore.log_run)."""
        self._store.log_run(
            session_id,
            outcome=outcome,
            recommended_vendor=recommended_vendor,
            summary=summary,
            doc_hashes=doc_hashes,
            confidence=confidence,
        )

    def latest_outcome(self, session_id: str) -> dict | None:
        """Return the most recent run outcome, or None if no history exists."""
        return self._store.latest_run(session_id)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _runs_for_session(self, session_id: str, max_runs: int) -> list[dict]:
        events = self._store.events(session_id)
        runs = [e.data for e in events if e.event_type == "run_completed"]
        return runs[-max_runs:][::-1]  # most recent first

    def _vendor_intel(
        self,
        exclude_session: str,
        vendors: list[str],
    ) -> dict[str, list[dict]]:
        """Find prior runs in OTHER packages that mention the given vendors."""
        vendor_lower = {v.casefold(): v for v in vendors}
        result: dict[str, list[dict]] = {v: [] for v in vendors}

        for sid in self._store.all_session_ids():
            if sid == exclude_session:
                continue
            latest = self._store.latest_run(sid)
            if not latest:
                continue
            rec_vendor = (latest.get("recommended_vendor") or "").casefold()
            for vl, v_orig in vendor_lower.items():
                if vl in rec_vendor or rec_vendor in vl:
                    result[v_orig].append({
                        "pkg": sid,
                        "outcome": latest.get("outcome", "unknown"),
                        "summary": latest.get("summary", ""),
                    })

        return {k: v for k, v in result.items() if v}
