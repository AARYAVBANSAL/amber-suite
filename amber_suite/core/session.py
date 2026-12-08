"""
Persistent session memory for procurement packages.

Procurement decisions unfold over days or weeks:
  Monday:    three bids received → human_decision
  Wednesday: Alder submits revised price → re-run → conditional
  Friday:    clarification sent to Cobalt about spec deviation
  Next week: Cobalt responds → re-run compliance only → recommend

This module tracks that history as an append-only event log backed by
SQLite (stdlib, no extra deps). On re-run, it detects what changed since
the last run and can re-run only the affected specialists.

Design
------
Events are immutable once written (append-only). The current state is
reconstructed by replaying events — the same principle as event sourcing
(Fowler 2005). This means the full audit trail is always available, and
a crash between events never corrupts the state.

Usage
-----
    store = SessionStore()                          # ~/.amber_sessions/amber.db
    sid = "switchgear-2024-pkg-1"
    store.log_run(sid, outcome="human_decision", doc_hashes={"alder.pdf": "abc123"})
    delta = store.detect_delta(sid, {"alder.pdf": "def456", "cobalt.pdf": "abc123"})
    # → {"type": "delta", "changes": [{"type": "modified_doc", "name": "alder.pdf"}]}

CLI
---
    amber-suite status                # all packages
    amber-suite status --package ID   # one package history
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_SESSION_DIR = Path.home() / ".amber_sessions"
DEFAULT_DB_NAME = "amber.db"


@dataclass
class SessionEvent:
    id: int
    session_id: str
    timestamp: str
    event_type: str
    data: dict[str, Any]


class SessionStore:
    """Append-only event log for procurement package history.

    One store (one .db file) holds events for all packages.
    Each package is identified by its session_id string.
    """

    def __init__(self, db_path: str | Path | None = None):
        if db_path is None:
            env = os.getenv("AMBER_SESSION_DIR")
            d = Path(env) if env else DEFAULT_SESSION_DIR
            d.mkdir(parents=True, exist_ok=True)
            db_path = d / DEFAULT_DB_NAME
        self.db_path = Path(db_path)
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS events (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id  TEXT    NOT NULL,
                    timestamp   TEXT    NOT NULL,
                    event_type  TEXT    NOT NULL,
                    data        TEXT    NOT NULL
                )
            """)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_session ON events(session_id, id)"
            )

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def _append(self, session_id: str, event_type: str, data: dict) -> int:
        ts = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        with sqlite3.connect(self.db_path) as conn:
            cur = conn.execute(
                "INSERT INTO events (session_id, timestamp, event_type, data) VALUES (?, ?, ?, ?)",
                (session_id, ts, event_type, json.dumps(data)),
            )
            return cur.lastrowid  # type: ignore[return-value]

    def log_run(
        self,
        session_id: str,
        *,
        outcome: str,
        recommended_vendor: str | None = None,
        summary: str = "",
        doc_hashes: dict[str, str] | None = None,
        confidence: float | None = None,
    ) -> int:
        """Record the completion of a pipeline run."""
        return self._append(session_id, "run_completed", {
            "outcome": outcome,
            "recommended_vendor": recommended_vendor,
            "summary": summary,
            "doc_hashes": doc_hashes or {},
            "confidence": confidence,
        })

    def log_clarification(
        self,
        session_id: str,
        vendor: str,
        subject: str,
        asks: list[str],
    ) -> int:
        """Record that a clarification was sent to a vendor."""
        return self._append(session_id, "clarification_sent", {
            "vendor": vendor,
            "subject": subject,
            "asks": asks,
        })

    def log_document_added(self, session_id: str, doc_name: str, doc_hash: str) -> int:
        """Record that a new document was added to the package."""
        return self._append(session_id, "document_added", {
            "doc_name": doc_name,
            "doc_hash": doc_hash,
        })

    def log_correction(
        self,
        session_id: str,
        *,
        original_outcome: str,
        corrected_outcome: str,
        corrected_vendor: str | None = None,
        reason: str = "",
    ) -> int:
        """Record a human override of the system's recommendation.

        Parameters
        ----------
        original_outcome:
            What the system recommended (e.g. "recommend Brightline").
        corrected_outcome:
            What the human decided instead (e.g. "human_decision: pick Cobalt").
        corrected_vendor:
            The vendor the human chose, if applicable.
        reason:
            Free-text explanation (injected into future LLM context).
        """
        return self._append(session_id, "human_correction", {
            "original_outcome": original_outcome,
            "corrected_outcome": corrected_outcome,
            "corrected_vendor": corrected_vendor,
            "reason": reason,
        })

    def log_decision_diff(
        self,
        session_id: str,
        *,
        field: str,
        old_value: str,
        new_value: str,
        reason: str,
        source: str = "",
    ) -> int:
        """Record a change in a decision field between two runs.

        Parameters
        ----------
        field:
            What changed (e.g. "recommendation", "leveled_price", "risk").
        old_value:
            Previous value (e.g. "recommend Alder").
        new_value:
            New value (e.g. "recommend Brightline").
        reason:
            Why it changed — must cite a fact (e.g. "Alder 93% late per vendor_history.xlsx").
        source:
            Document or data source backing the reason.
        """
        return self._append(session_id, "decision_diff", {
            "field": field,
            "old_value": old_value,
            "new_value": new_value,
            "reason": reason,
            "source": source,
        })

    def get_decision_diffs(self, session_id: str) -> list[dict]:
        """Return all decision_diff events for a session in order."""
        return [e.data for e in self.events(session_id) if e.event_type == "decision_diff"]

    def log_delivery(
        self,
        session_id: str,
        *,
        vendor: str,
        order_date: str,
        promised_weeks: float,
        actual_weeks: float,
        equipment_description: str = "",
    ) -> int:
        """Record the actual delivery for a completed order.

        The error (actual − promised) feeds back into lead-time calibration.
        ``order_date`` is an ISO 8601 string; ``promised_weeks`` and
        ``actual_weeks`` are floats.
        """
        return self._append(session_id, "delivery_recorded", {
            "vendor": vendor,
            "order_date": order_date,
            "promised_weeks": promised_weeks,
            "actual_weeks": actual_weeks,
            "error_weeks": round(actual_weeks - promised_weeks, 2),
            "on_time": actual_weeks <= promised_weeks,
            "equipment_description": equipment_description,
        })

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def events(self, session_id: str) -> list[SessionEvent]:
        """Return all events for a session in order."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT id, session_id, timestamp, event_type, data "
                "FROM events WHERE session_id = ? ORDER BY id",
                (session_id,),
            ).fetchall()
        return [
            SessionEvent(r[0], r[1], r[2], r[3], json.loads(r[4]))
            for r in rows
        ]

    def all_session_ids(self) -> list[str]:
        """Return all known session IDs."""
        with sqlite3.connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT DISTINCT session_id FROM events ORDER BY session_id"
            ).fetchall()
        return [r[0] for r in rows]

    def latest_run(self, session_id: str) -> dict | None:
        """Return the data payload of the most recent run_completed event."""
        runs = [e for e in self.events(session_id) if e.event_type == "run_completed"]
        return runs[-1].data if runs else None

    # ------------------------------------------------------------------
    # Change detection
    # ------------------------------------------------------------------

    def detect_delta(
        self,
        session_id: str,
        new_doc_hashes: dict[str, str],
    ) -> dict[str, Any]:
        """Compare current documents against the last run's document set.

        Returns a dict:
          {"type": "first_run"|"delta"|"no_change", "changes": [...]}

        Each change:
          {"type": "new_doc"|"modified_doc"|"removed_doc", "name": "..."}
        """
        latest = self.latest_run(session_id)
        if not latest:
            return {"type": "first_run", "changes": [], "prev_outcome": None}

        old_hashes = latest.get("doc_hashes", {})
        changes: list[dict] = []
        for name, h in new_doc_hashes.items():
            if name not in old_hashes:
                changes.append({"type": "new_doc", "name": name})
            elif old_hashes[name] != h:
                changes.append({"type": "modified_doc", "name": name})
        for name in old_hashes:
            if name not in new_doc_hashes:
                changes.append({"type": "removed_doc", "name": name})

        return {
            "type": "delta" if changes else "no_change",
            "changes": changes,
            "prev_outcome": latest.get("outcome"),
            "prev_summary": latest.get("summary", ""),
        }

    # ------------------------------------------------------------------
    # Hashing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def hash_file(path: str | Path) -> str:
        """SHA-256 of a file's contents (for change detection)."""
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:16]  # 16 hex chars is plenty for change detection

    @staticmethod
    def hash_text(text: str) -> str:
        return hashlib.sha256(text.encode()).hexdigest()[:16]

    # ------------------------------------------------------------------
    # Display
    # ------------------------------------------------------------------

    def render_history(self, session_id: str) -> str:
        """Human-readable history for a package session."""
        evts = self.events(session_id)
        if not evts:
            return f"No history found for session '{session_id}'."
        lines = [f"Session: {session_id}", "=" * 60]
        for e in evts:
            if e.event_type == "run_completed":
                outcome = e.data.get("outcome", "?")
                vendor = e.data.get("recommended_vendor") or "—"
                summary = e.data.get("summary", "")[:80]
                lines.append(f"  {e.timestamp}  RUN  {outcome:<18}  vendor={vendor}")
                if summary:
                    lines.append(f"    {summary}")
            elif e.event_type == "clarification_sent":
                vendor = e.data.get("vendor", "?")
                n = len(e.data.get("asks", []))
                lines.append(f"  {e.timestamp}  CLARIFICATION → {vendor} ({n} asks)")
            elif e.event_type == "document_added":
                lines.append(f"  {e.timestamp}  DOC ADDED: {e.data.get('doc_name', '?')}")
            elif e.event_type == "document_changed":
                lines.append(f"  {e.timestamp}  DOC CHANGED: {e.data.get('doc_name', '?')}")
            elif e.event_type == "human_correction":
                orig = e.data.get("original_outcome", "?")
                corr = e.data.get("corrected_outcome", "?")
                vendor = e.data.get("corrected_vendor") or "—"
                reason = e.data.get("reason", "")
                lines.append(f"  {e.timestamp}  CORRECTION: {orig!r} → {corr!r}  vendor={vendor}")
                if reason:
                    lines.append(f"    Reason: {reason}")
            elif e.event_type == "decision_diff":
                f_name = e.data.get("field", "?")
                old = e.data.get("old_value", "?")
                new = e.data.get("new_value", "?")
                reason = e.data.get("reason", "")
                source = e.data.get("source", "")
                lines.append(f"  {e.timestamp}  DIFF [{f_name}]: {old!r} → {new!r}")
                if reason:
                    src_part = f" ({source})" if source else ""
                    lines.append(f"    Because: {reason}{src_part}")
            elif e.event_type == "delivery_recorded":
                vendor = e.data.get("vendor", "?")
                promised = e.data.get("promised_weeks", "?")
                actual = e.data.get("actual_weeks", "?")
                on_time = "on time" if e.data.get("on_time") else "LATE"
                err = e.data.get("error_weeks", 0)
                sign = "+" if err >= 0 else ""
                lines.append(
                    f"  {e.timestamp}  DELIVERY: {vendor}  "
                    f"promised={promised}wk  actual={actual}wk  ({sign}{err}wk)  [{on_time}]"
                )
            else:
                lines.append(f"  {e.timestamp}  {e.event_type}")
        return "\n".join(lines)

    def render_all(self) -> str:
        """Summary of all packages in this store."""
        ids = self.all_session_ids()
        if not ids:
            return "No session history found."
        lines = ["All procurement packages", "=" * 60]
        for sid in ids:
            latest = self.latest_run(sid)
            if latest:
                outcome = latest.get("outcome", "?")
                ts = ""
                for e in reversed(self.events(sid)):
                    if e.event_type == "run_completed":
                        ts = e.timestamp
                        break
                lines.append(f"  {sid:<40} {outcome:<18} last={ts}")
            else:
                lines.append(f"  {sid}")
        return "\n".join(lines)
