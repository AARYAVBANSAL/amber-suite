"""Tests for Stage D: EscalationPolicy, HumanBrief, ModelCascade.

All tests are deterministic (no LLM, no network).
"""
from __future__ import annotations

import pytest

from amber_suite.agent.cascade import CascadeResult, ModelCascade
from amber_suite.agent.escalation import EscalationPolicy, EscalationTrigger


# ---------------------------------------------------------------------------
# EscalationPolicy — threshold calibration
# ---------------------------------------------------------------------------

class TestEscalationPolicyThresholds:
    def test_defaults_match_pipeline_constants(self):
        """EscalationPolicy defaults must match what pipeline.py exports."""
        from amber_suite.pipeline import ON_TIME_P_LATE, AT_RISK_P_LATE
        p = EscalationPolicy()
        assert p.p_late_on_time == ON_TIME_P_LATE
        assert p.p_late_at_risk == AT_RISK_P_LATE

    def test_no_tighten_without_corrections(self):
        p = EscalationPolicy()
        rec, esc = p.effective_thresholds(prior_corrections=0)
        assert rec == p.auto_recommend_threshold
        assert esc == p.escalate_threshold

    def test_tighten_raises_thresholds(self):
        p = EscalationPolicy(tighten_per_correction=0.05)
        rec1, esc1 = p.effective_thresholds(prior_corrections=1)
        rec2, esc2 = p.effective_thresholds(prior_corrections=2)
        assert rec1 > p.auto_recommend_threshold
        assert esc1 > p.escalate_threshold
        assert rec2 > rec1
        assert esc2 > esc1

    def test_tighten_capped_at_max(self):
        p = EscalationPolicy(tighten_per_correction=0.10, max_tighten=0.15)
        rec10, _ = p.effective_thresholds(prior_corrections=10)
        rec2, _ = p.effective_thresholds(prior_corrections=2)
        # 10 corrections would give 1.0 without cap → should be capped at +0.15
        assert rec10 == round(p.auto_recommend_threshold + 0.15, 4)
        # 2 corrections = 0.20 > max_tighten=0.15 → also capped
        assert rec2 == round(p.auto_recommend_threshold + 0.15, 4)


# ---------------------------------------------------------------------------
# EscalationPolicy.assess — trigger generation
# ---------------------------------------------------------------------------

class TestEscalationAssess:
    def _policy(self):
        return EscalationPolicy()

    def test_recommend_high_confidence_no_issues(self):
        d = self._policy().assess(
            confidence=0.85,
            base_outcome="recommend",
        )
        assert d.recommended_outcome == "recommend"
        assert not d.should_escalate
        assert len(d.triggers) == 0

    def test_low_confidence_downgrades_to_conditional(self):
        # 0.55 < auto_recommend_threshold=0.60 but > escalate_threshold=0.50
        d = self._policy().assess(
            confidence=0.55,
            base_outcome="recommend",
        )
        assert d.recommended_outcome == "conditional"
        assert not d.should_escalate
        assert any(t.code == "below_recommend_threshold" for t in d.triggers)

    def test_very_low_confidence_escalates(self):
        d = self._policy().assess(
            confidence=0.40,
            base_outcome="recommend",
        )
        assert d.recommended_outcome == "human_decision"
        assert d.should_escalate
        assert any(t.code == "low_confidence" for t in d.triggers)

    def test_base_human_decision_stays_human_decision(self):
        d = self._policy().assess(
            confidence=0.75,
            base_outcome="human_decision",
        )
        assert d.recommended_outcome == "human_decision"
        assert d.should_escalate

    def test_prior_corrections_trigger(self):
        d = self._policy().assess(
            confidence=0.75,
            base_outcome="recommend",
            prior_corrections=2,
        )
        assert any(t.code == "prior_corrections" for t in d.triggers)

    def test_prior_corrections_tighten_threshold(self):
        p = EscalationPolicy(auto_recommend_threshold=0.60, tighten_per_correction=0.10)
        # 1 correction → rec_thr becomes 0.70; confidence=0.65 is now below threshold
        d = p.assess(confidence=0.65, base_outcome="recommend", prior_corrections=1)
        assert d.recommended_outcome == "conditional"

    def test_compliance_unknown_adds_warn_trigger(self):
        d = self._policy().assess(
            confidence=0.80,
            base_outcome="recommend",
            compliance_unknowns=["Alder"],
        )
        trigger_codes = [t.code for t in d.triggers]
        assert "compliance_unknown:Alder" in trigger_codes
        alder_t = next(t for t in d.triggers if t.code == "compliance_unknown:Alder")
        assert alder_t.severity == "warn"

    def test_lower_bound_bid_triggers_warn(self):
        d = self._policy().assess(
            confidence=0.80,
            base_outcome="recommend",
            lower_bound_bids=["Cobalt"],
        )
        assert any(t.code == "lower_bound:Cobalt" for t in d.triggers)

    def test_late_forecast_escalates(self):
        d = self._policy().assess(
            confidence=0.80,
            base_outcome="recommend",
            p_late_by_vendor={"Alder": 0.75},
        )
        assert any(t.code == "late_forecast:Alder" for t in d.triggers)
        assert d.should_escalate

    def test_at_risk_forecast_warns_not_escalates(self):
        d = self._policy().assess(
            confidence=0.80,
            base_outcome="recommend",
            p_late_by_vendor={"Brightline": 0.35},  # > 0.20 on_time, < 0.50 at_risk
        )
        at_risk = next((t for t in d.triggers if t.code == "at_risk:Brightline"), None)
        assert at_risk is not None
        assert at_risk.severity == "warn"
        assert not d.should_escalate  # warn alone doesn't escalate

    def test_price_tie_adds_trigger(self):
        d = self._policy().assess(
            confidence=0.80,
            base_outcome="recommend",
            price_tie_vendors=["Alder", "Brightline"],
        )
        assert any(t.code == "price_tie" for t in d.triggers)

    def test_adjusted_confidence_capped_on_escalation(self):
        p = EscalationPolicy(escalate_threshold=0.50)
        d = p.assess(confidence=0.80, base_outcome="human_decision")
        # human_decision caps confidence at escalate_threshold
        assert d.adjusted_confidence <= p.escalate_threshold

    def test_adjusted_confidence_preserved_for_recommend(self):
        d = self._policy().assess(confidence=0.90, base_outcome="recommend")
        assert d.adjusted_confidence == 0.90


# ---------------------------------------------------------------------------
# HumanBrief content
# ---------------------------------------------------------------------------

class TestHumanBrief:
    def test_brief_contains_outcome(self):
        d = EscalationPolicy().assess(
            confidence=0.40, base_outcome="recommend",
        )
        assert "HUMAN DECISION" in d.human_brief.upper()

    def test_brief_mentions_resolve_steps(self):
        d = EscalationPolicy().assess(
            confidence=0.80,
            base_outcome="recommend",
            compliance_unknowns=["Alder"],
        )
        assert "submittal" in d.human_brief.lower()

    def test_brief_mentions_prior_corrections(self):
        d = EscalationPolicy().assess(
            confidence=0.75,
            base_outcome="recommend",
            prior_corrections=3,
        )
        assert "3" in d.human_brief
        assert "correction" in d.human_brief.lower()

    def test_no_issues_gives_clean_brief(self):
        d = EscalationPolicy().assess(confidence=0.90, base_outcome="recommend")
        assert "No escalation required" in d.human_brief


# ---------------------------------------------------------------------------
# ModelCascade
# ---------------------------------------------------------------------------

class _MockLLM:
    def __init__(self, name: str):
        self.name = name
        self.call_count = 0


def _make_fn(fast_conf: float, full_conf: float, raise_fast: bool = False):
    """Return a fake specialist function with scripted confidence scores."""
    calls: list[str] = []

    def fn(llm, inp=None):
        calls.append(llm.name)
        if raise_fast and llm.name == "fast-llm":
            raise RuntimeError("fast model crashed")
        conf = fast_conf if llm.name == "fast-llm" else full_conf
        return {"confidence": conf, "calls": calls[:], "model": llm.name}

    return fn


class TestModelCascade:
    def test_uses_fast_when_confident(self):
        cascade = ModelCascade(threshold=0.70)
        fn = _make_fn(fast_conf=0.90, full_conf=0.95)
        result = cascade.run(
            fn,
            fast_llm=_MockLLM("fast-llm"),
            full_llm=_MockLLM("full-llm"),
            confidence_fn=lambda r: r["confidence"],
        )
        assert result.model_tier == "fast"
        assert not result.upgraded
        assert result.confidence == 0.90

    def test_upgrades_when_confidence_low(self):
        cascade = ModelCascade(threshold=0.70)
        fn = _make_fn(fast_conf=0.55, full_conf=0.88)
        result = cascade.run(
            fn,
            fast_llm=_MockLLM("fast-llm"),
            full_llm=_MockLLM("full-llm"),
            confidence_fn=lambda r: r["confidence"],
        )
        assert result.model_tier == "full"
        assert result.upgraded
        assert result.confidence == 0.88
        assert result.fast_confidence == 0.55

    def test_falls_back_to_full_on_fast_error(self):
        cascade = ModelCascade(threshold=0.70)
        fn = _make_fn(fast_conf=0.0, full_conf=0.80, raise_fast=True)
        result = cascade.run(
            fn,
            fast_llm=_MockLLM("fast-llm"),
            full_llm=_MockLLM("full-llm"),
            confidence_fn=lambda r: r["confidence"],
        )
        assert result.model_tier == "full"
        assert result.upgraded
        assert result.fast_confidence is None

    def test_exactly_at_threshold_uses_fast(self):
        cascade = ModelCascade(threshold=0.70)
        fn = _make_fn(fast_conf=0.70, full_conf=0.90)
        result = cascade.run(
            fn,
            fast_llm=_MockLLM("fast-llm"),
            full_llm=_MockLLM("full-llm"),
            confidence_fn=lambda r: r["confidence"],
        )
        assert result.model_tier == "fast"
        assert not result.upgraded

    def test_default_factory(self):
        cascade = ModelCascade.default(threshold=0.75)
        assert cascade.fast_model == ModelCascade.DEFAULT_FAST
        assert cascade.full_model == ModelCascade.DEFAULT_FULL
        assert cascade.threshold == 0.75

    def test_describe_includes_model_names(self):
        cascade = ModelCascade.default()
        desc = cascade.describe()
        assert "haiku" in desc.lower() or "fast" in desc.lower()
        assert "sonnet" in desc.lower() or "full" in desc.lower()

    def test_kwargs_passed_through(self):
        cascade = ModelCascade(threshold=0.70)
        received: list[dict] = []

        def fn(llm, inp=None, extra="default"):
            received.append({"llm": llm.name, "inp": inp, "extra": extra})
            return {"confidence": 0.90}

        cascade.run(
            fn,
            fast_llm=_MockLLM("fast-llm"),
            full_llm=_MockLLM("full-llm"),
            confidence_fn=lambda r: r["confidence"],
            inp="test-input",
            extra="passed",
        )
        assert received[0]["inp"] == "test-input"
        assert received[0]["extra"] == "passed"
