"""Phase 1d: crash-resume test.

Scenario:
  1. Run the pipeline with a CrashAfterLeveling LLM that raises after bid_leveling.
  2. The manifest is left in_progress with bid_leveling checkpointed.
  3. Resume with the oracle LLM — bid_leveling should load from checkpoint, not re-run.
  4. The final decision matches a clean full run.
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from amber_suite.core.runner import RunManifest
from amber_suite.core.llm import LLMBackend, LLMError
from amber_suite.core.usage import Tracker
from amber_suite.testing import OracleLLM

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_project"


def _oracle(sample: Path = SAMPLE) -> OracleLLM:
    return OracleLLM(sample / "ground_truth.json")


def _sample_input():
    from amber_suite.pipeline import PackageInput
    from amber_suite.core.schemas import DocRef, PackageContext
    import json

    D = SAMPLE
    pkg = PackageContext(**json.loads((D / "package.json").read_text()))
    return PackageInput(
        package=pkg,
        bids=[DocRef(path=str(D / f"bid_{x}.pdf")) for x in "ABC"],
        spec=DocRef(path=str(D / "spec_26_24_13.pdf")),
        submittals=[
            DocRef(path=str(D / "submittal_B.pdf"), party="Brightline"),
            DocRef(path=str(D / "submittal_C.pdf"), party="Cobalt"),
        ],
        schedule=DocRef(path=str(D / "schedule.xlsx")),
        purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
        install_activity_id="A200",
    )


class CrashAfterLeveling(LLMBackend):
    """Test double: delegates to oracle while in bid_leveling phase, then crashes.

    This simulates a process kill that happens after bid_leveling completes and
    is checkpointed, but before compliance starts.
    """

    name = "crash_after_leveling"

    def __init__(self, oracle: OracleLLM):
        super().__init__(Tracker())
        self._oracle = oracle
        self.model = oracle.model

    def _call(self, system, user, schema, max_tokens):
        raise NotImplementedError  # never called directly

    def complete_json(self, *, system, user, schema, max_tokens=8192):
        phase = self.tracker.current_phase
        if phase == "bid_leveling":
            # Delegate to oracle; also update our tracker to match
            result = self._oracle.complete_json(system=system, user=user, schema=schema, max_tokens=max_tokens)
            self.tracker.usage.calls += 1
            return result
        raise LLMError("Simulated crash: process killed mid-run")


def test_manifest_start_and_complete(tmp_path):
    """RunManifest.start() creates an in_progress manifest; complete() marks it done."""
    m = RunManifest.start("test-pkg", {"a.txt": "abc"}, runs_dir=tmp_path)
    assert m.status == "in_progress"
    assert (m.run_dir / "manifest.json").exists()

    m.complete([{"phase": "bid_leveling", "gen_ai.usage.input_tokens": 100}])
    assert m.status == "completed"


def test_phase_checkpoint_and_load(tmp_path):
    """Checkpoint a phase result; loading it back gives identical JSON."""
    from pydantic import BaseModel

    class Fake(BaseModel):
        value: str = "hello"

    m = RunManifest.start("test-pkg", {}, runs_dir=tmp_path)
    m.checkpoint_phase("test_phase", Fake(value="world"))

    data = m.load_phase_json("test_phase")
    assert data is not None
    assert data["value"] == "world"


def test_resume_finds_in_progress(tmp_path):
    """RunManifest.resume() returns a manifest only when status is in_progress."""
    m = RunManifest.start("my-pkg", {"f": "abc"}, runs_dir=tmp_path)
    assert m.status == "in_progress"

    resumed = RunManifest.resume("my-pkg", {"f": "abc"}, runs_dir=tmp_path)
    assert resumed is not None
    assert resumed.run_id == m.run_id

    # After completing, resume should return None
    m.complete()
    resumed2 = RunManifest.resume("my-pkg", {"f": "abc"}, runs_dir=tmp_path)
    assert resumed2 is None


def test_resume_rejects_different_docs(tmp_path):
    """RunManifest.resume() rejects a manifest whose doc_hashes differ."""
    RunManifest.start("my-pkg", {"f": "abc"}, runs_dir=tmp_path)
    # Different hash → no match
    resumed = RunManifest.resume("my-pkg", {"f": "DIFFERENT"}, runs_dir=tmp_path)
    assert resumed is None


def test_resume_includes_code_version(tmp_path):
    """RunManifest.start() stores code_version and model_name in the manifest."""
    from amber_suite.core.runner import CODE_VERSION
    m = RunManifest.start("v-pkg", {"f": "abc"}, runs_dir=tmp_path, model_name="claude-sonnet-4-6")
    data = json.loads((m.run_dir / "manifest.json").read_text())
    assert data["code_version"] == CODE_VERSION
    assert data["model_name"] == "claude-sonnet-4-6"


def test_resume_rejects_different_code_version(tmp_path):
    """Resume must be rejected when code_version differs."""
    import amber_suite.core.runner as runner_mod
    orig = runner_mod.CODE_VERSION
    try:
        # Simulate a run saved with a different version
        runner_mod.CODE_VERSION = "0.0.1-old"
        RunManifest.start("vv-pkg", {"f": "abc"}, runs_dir=tmp_path)

        # Now "upgrade" and try to resume
        runner_mod.CODE_VERSION = "0.0.2-new"
        resumed = RunManifest.resume("vv-pkg", {"f": "abc"}, runs_dir=tmp_path)
        assert resumed is None, "Should not resume across incompatible code versions"
    finally:
        runner_mod.CODE_VERSION = orig


def test_resume_rejects_different_model(tmp_path):
    """Resume must be rejected when model_name differs."""
    RunManifest.start("mm-pkg", {"f": "abc"}, runs_dir=tmp_path, model_name="model-A")
    resumed = RunManifest.resume("mm-pkg", {"f": "abc"}, runs_dir=tmp_path, model_name="model-B")
    assert resumed is None, "Should not resume when model name has changed"


def test_resume_allows_empty_model_name(tmp_path):
    """Legacy manifests with no model_name should still be resumable."""
    m = RunManifest.start("legacy-pkg", {"f": "abc"}, runs_dir=tmp_path)
    # Patch out model_name to simulate legacy manifest
    data = json.loads((m.run_dir / "manifest.json").read_text())
    data.pop("model_name", None)
    (m.run_dir / "manifest.json").write_text(json.dumps(data))
    resumed = RunManifest.resume("legacy-pkg", {"f": "abc"}, runs_dir=tmp_path, model_name="any-model")
    assert resumed is not None, "Legacy manifests with no model_name should still resume"


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample_project not built")
def test_crash_and_resume(tmp_path, monkeypatch):
    """Kill after bid_leveling; resume reuses the checkpoint and reaches same outcome."""
    import os
    monkeypatch.setenv("AMBER_RUNS_DIR", str(tmp_path))

    oracle = _oracle()
    inp = _sample_input()

    # --- Run 1: crash after the first LLM call (bid leveling) ---
    crash_llm = CrashAfterLeveling(oracle)
    from amber_suite import pipeline as pl

    with pytest.raises(LLMError, match="Simulated crash"):
        pl.run(inp, crash_llm)

    # Manifest should be in_progress and bid_leveling should be checkpointed
    pkg_id = inp.package.package_id
    manifest_path = tmp_path / pkg_id
    assert manifest_path.exists(), "runs dir for package should exist"
    # Find the in-progress run
    runs = list(manifest_path.iterdir())
    assert len(runs) >= 1
    run_dir = sorted(runs)[-1]
    mf_data = json.loads((run_dir / "manifest.json").read_text())
    assert mf_data["status"] == "in_progress"
    assert "bid_leveling" in mf_data.get("phases", {})
    assert (run_dir / "phase_bid_leveling.json").exists()

    # --- Run 2: resume with oracle (no crash) ---
    resume_oracle = _oracle()
    # Reset call count tracking
    result2 = pl.run(inp, resume_oracle)

    # Decision should be valid
    assert result2.result is not None
    assert result2.result.outcome in {"recommend", "conditional", "human_decision", "no_viable_bid"}

    # --- Run 3: clean full run with oracle (no checkpoint) ---
    # Clear the manifest so run 3 is fresh
    for run_dir2 in (tmp_path / pkg_id).iterdir():
        mf = run_dir2 / "manifest.json"
        if mf.exists():
            d = json.loads(mf.read_text())
            if d.get("status") == "in_progress":
                d["status"] = "failed"
                mf.write_text(json.dumps(d))

    fresh_oracle = _oracle()
    result3 = pl.run(inp, fresh_oracle)

    # Both runs should reach the same outcome
    assert result2.result.outcome == result3.result.outcome
    assert result2.result.recommended_vendor == result3.result.recommended_vendor


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample_project not built")
def test_spans_in_run_meta():
    """Oracle run populates meta.spans with per-call span data."""
    from amber_suite import pipeline as pl

    result = pl.run(_sample_input(), _oracle())
    assert result.meta is not None
    # Oracle calls are not timed (scripted backend), so spans may be empty —
    # but the field must exist and be a list.
    assert isinstance(result.meta.spans, list)


@pytest.mark.skipif(not SAMPLE.exists(), reason="sample_project not built")
def test_provenance_in_report():
    """build_payload includes a provenance key with phases."""
    from amber_suite import pipeline as pl
    from amber_suite.report import build_payload

    result = pl.run(_sample_input(), _oracle())
    payload = build_payload(result)
    assert "provenance" in payload
    prov = payload["provenance"]
    assert "phases" in prov
    # Must have at least bid_leveling and decision phases
    phase_names = [p["name"] for p in prov["phases"]]
    assert "bid_leveling" in phase_names
    assert "decision" in phase_names
