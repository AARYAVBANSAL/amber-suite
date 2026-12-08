"""
Durable run manifest: checkpoint each pipeline phase so a crashed run can resume.

Layout on disk:
  ~/.amber_sessions/runs/{package_id}/{run_id}/
    manifest.json              — status, phases, spans
    phase_bid_leveling.json    — Envelope[BidLevelingResult] serialised
    phase_compliance.json      — {vendor: Envelope[ComplianceResult], ...}
    phase_delivery_risk.json   — Envelope[DeliveryRiskResult]

On re-launch, RunManifest.resume() finds the most recent in_progress run for the
same package (matched by doc_hashes). Completed phases are loaded from their JSON
files; only remaining phases execute. The manifest is marked 'completed' at the end.

Design rule: a failed write never crashes the pipeline. Checkpoint errors are caught
and logged to manifest.json["warnings"]; the run continues without checkpointing.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_RUNS_DIR = Path.home() / ".amber_sessions" / "runs"

# Read from pyproject.toml at import time (not at run time) to avoid I/O on
# every call.  Falls back to "unknown" in editable/non-standard installs.
def _read_code_version() -> str:
    try:
        from importlib.metadata import version
        return version("amber-suite")
    except Exception:
        return "unknown"

CODE_VERSION: str = _read_code_version()


def _now_z() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class RunManifest:
    """Persistent checkpoint for one pipeline execution."""

    def __init__(self, run_dir: Path, package_id: str, run_id: str):
        self.run_dir = run_dir
        self.package_id = package_id
        self.run_id = run_id
        self._manifest_path = run_dir / "manifest.json"
        self._data: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def start(
        cls,
        package_id: str,
        doc_hashes: dict[str, str] | None = None,
        runs_dir: Path | None = None,
        model_name: str = "",
    ) -> "RunManifest":
        """Create a fresh in_progress manifest for a new run."""
        d = Path(runs_dir or os.getenv("AMBER_RUNS_DIR") or DEFAULT_RUNS_DIR)
        rid = _run_id()
        run_dir = d / package_id / rid
        run_dir.mkdir(parents=True, exist_ok=True)
        m = cls(run_dir, package_id, rid)
        m._data = {
            "run_id": rid,
            "package_id": package_id,
            "status": "in_progress",
            "started_at": _now_z(),
            "completed_at": None,
            "doc_hashes": doc_hashes or {},
            "code_version": CODE_VERSION,
            "model_name": model_name or os.getenv("AMBER_MODEL", ""),
            "phases": {},
            "spans": [],
            "warnings": [],
        }
        m._flush()
        return m

    @classmethod
    def resume(
        cls,
        package_id: str,
        doc_hashes: dict[str, str] | None = None,
        runs_dir: Path | None = None,
        model_name: str = "",
    ) -> "RunManifest | None":
        """Find the most recent in_progress run for this package with matching resume key.

        The resume key is: doc_hashes + code_version + model_name.
        A run started with a different code version or model is not resumed
        (it may have produced incompatible checkpoint formats).

        Returns None if no resumable run exists.
        """
        d = Path(runs_dir or os.getenv("AMBER_RUNS_DIR") or DEFAULT_RUNS_DIR)
        pkg_dir = d / package_id
        if not pkg_dir.exists():
            return None
        candidates = sorted(
            [p for p in pkg_dir.iterdir() if p.is_dir()],
            key=lambda p: p.name,
            reverse=True,
        )
        cur_model = model_name or os.getenv("AMBER_MODEL", "")
        for run_dir in candidates:
            mf = run_dir / "manifest.json"
            if not mf.exists():
                continue
            try:
                data = json.loads(mf.read_text())
            except Exception:
                continue
            if data.get("status") != "in_progress":
                continue
            # doc_hashes must match if supplied
            if doc_hashes and data.get("doc_hashes") != doc_hashes:
                continue
            # code_version must match (empty stored value → legacy manifest, allow)
            stored_ver = data.get("code_version", "")
            if stored_ver and stored_ver != CODE_VERSION:
                continue
            # model must match if both sides are non-empty
            stored_model = data.get("model_name", "")
            if stored_model and cur_model and stored_model != cur_model:
                continue
            m = cls(run_dir, package_id, run_dir.name)
            m._data = data
            return m
        return None

    # ------------------------------------------------------------------
    # Phase checkpointing
    # ------------------------------------------------------------------

    def checkpoint_phase(self, phase: str, result: Any) -> None:
        """Serialise a phase result to disk and mark it completed in the manifest."""
        try:
            if hasattr(result, "model_dump_json"):
                payload = result.model_dump_json()
            elif isinstance(result, dict):
                # dict[vendor -> Envelope]: serialise values
                payload = json.dumps({k: json.loads(v.model_dump_json()) for k, v in result.items()})
            else:
                payload = json.dumps(result)
            (self.run_dir / f"phase_{phase}.json").write_text(payload)
            self._data.setdefault("phases", {})[phase] = {
                "status": "completed",
                "completed_at": _now_z(),
            }
            self._flush()
        except Exception as e:  # noqa: BLE001
            self._data.setdefault("warnings", []).append(f"checkpoint {phase} failed: {e}")

    def load_phase_json(self, phase: str) -> Any | None:
        """Return the raw deserialized JSON for a checkpointed phase, or None."""
        p = self.run_dir / f"phase_{phase}.json"
        if not p.exists():
            return None
        if self._data.get("phases", {}).get(phase, {}).get("status") != "completed":
            return None
        try:
            return json.loads(p.read_text())
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Completion
    # ------------------------------------------------------------------

    def complete(self, spans: list[dict] | None = None) -> None:
        """Mark the run as completed and store the final spans."""
        self._data["status"] = "completed"
        self._data["completed_at"] = _now_z()
        if spans:
            self._data["spans"] = spans
        self._flush()

    def fail(self, reason: str) -> None:
        self._data["status"] = "failed"
        self._data["completed_at"] = _now_z()
        self._data.setdefault("warnings", []).append(reason)
        self._flush()

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    @property
    def status(self) -> str:
        return self._data.get("status", "unknown")

    @property
    def completed_phases(self) -> set[str]:
        return {k for k, v in self._data.get("phases", {}).items() if v.get("status") == "completed"}

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _flush(self) -> None:
        try:
            self._manifest_path.write_text(json.dumps(self._data, indent=2))
        except Exception:  # noqa: BLE001
            pass  # non-fatal
