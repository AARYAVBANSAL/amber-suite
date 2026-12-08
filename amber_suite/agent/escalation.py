"""Calibrated escalation: when to ask a human and what exactly to ask.

An EscalationPolicy holds the numeric thresholds that separate "recommend"
from "conditional" from "human_decision".  It also adjusts those thresholds
based on correction history: if the system has been overridden before for this
package, it becomes more conservative on the next run.

HumanBrief builds a specific, actionable handoff message — not just "needs a
human" but exactly what the human needs to decide and what information would
resolve each uncertainty.

Design rule: code decides, LLM never decides — so the escalation logic is
deterministic.  Only the formatting of the brief may eventually use an LLM.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


# ---------------------------------------------------------------------------
# Trigger: a single reason to escalate (or warn)
# ---------------------------------------------------------------------------

@dataclass
class EscalationTrigger:
    code: str
    description: str
    severity: Literal["warn", "escalate"]
    details: list[str] = field(default_factory=list)
    resolves_if: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Decision: the outcome of running all triggers through the policy
# ---------------------------------------------------------------------------

@dataclass
class EscalationDecision:
    should_escalate: bool
    triggers: list[EscalationTrigger]
    recommended_outcome: Literal["recommend", "conditional", "human_decision"]
    adjusted_confidence: float
    human_brief: str


# ---------------------------------------------------------------------------
# Policy
# ---------------------------------------------------------------------------

@dataclass
class EscalationPolicy:
    """Thresholds and rules for when to escalate a recommendation to a human.

    Attributes
    ----------
    auto_recommend_threshold:
        Minimum confidence for a "recommend" outcome.  Below this the outcome
        is downgraded to "conditional".
    escalate_threshold:
        Below this, the outcome becomes "human_decision".
    p_late_on_time:
        P(late) at or below this → "on_time" schedule class.
    p_late_at_risk:
        P(late) above this → "late" schedule class.
    tighten_per_correction:
        Each prior correction lowers both thresholds by this amount (capped at
        ``max_tighten``).  A system that has been wrong before should be more
        conservative.
    max_tighten:
        Maximum total reduction applied across all corrections.
    """

    auto_recommend_threshold: float = 0.60
    escalate_threshold: float = 0.50
    p_late_on_time: float = 0.20
    p_late_at_risk: float = 0.50
    tighten_per_correction: float = 0.05
    max_tighten: float = 0.20

    def effective_thresholds(self, prior_corrections: int = 0) -> tuple[float, float]:
        """Return (auto_recommend_threshold, escalate_threshold) adjusted for corrections."""
        tighten = min(prior_corrections * self.tighten_per_correction, self.max_tighten)
        return (
            round(self.auto_recommend_threshold + tighten, 4),
            round(self.escalate_threshold + tighten, 4),
        )

    def assess(
        self,
        *,
        confidence: float,
        base_outcome: Literal["recommend", "conditional", "human_decision", "no_viable_bid"],
        prior_corrections: int = 0,
        compliance_unknowns: list[str] | None = None,
        lower_bound_bids: list[str] | None = None,
        p_late_by_vendor: dict[str, float] | None = None,
        price_tie_vendors: list[str] | None = None,
    ) -> EscalationDecision:
        """Assess all escalation signals and return a decision.

        Parameters
        ----------
        confidence:
            Pipeline confidence score for the chosen bid (0–1).
        base_outcome:
            What the pipeline decided before escalation policy is applied.
        prior_corrections:
            Number of human corrections recorded for this package.
        compliance_unknowns:
            Vendor names whose submittal was not checked.
        lower_bound_bids:
            Vendor names whose leveled price is a lower bound (gap unpriced).
        p_late_by_vendor:
            Mapping vendor → P(late forecast).
        price_tie_vendors:
            Two vendors whose prices are within a narrow margin.
        """
        rec_thr, esc_thr = self.effective_thresholds(prior_corrections)
        triggers: list[EscalationTrigger] = []

        # --- Confidence ---
        if confidence < esc_thr:
            triggers.append(EscalationTrigger(
                code="low_confidence",
                description=f"Confidence {confidence:.0%} is below the escalation threshold ({esc_thr:.0%})",
                severity="escalate",
                details=[f"Adjusted threshold: {esc_thr:.0%} (base {self.escalate_threshold:.0%}"
                         + (f", tightened by {prior_corrections} prior correction(s))" if prior_corrections else ")")],
                resolves_if=["Provide more complete documentation (submittals, PO history)",
                             "Resolve open scope items in the bids"],
            ))
        elif confidence < rec_thr:
            triggers.append(EscalationTrigger(
                code="below_recommend_threshold",
                description=f"Confidence {confidence:.0%} is below the auto-recommend threshold ({rec_thr:.0%})",
                severity="warn",
                details=[f"Downgrading recommendation to 'conditional'"],
                resolves_if=["Confirm bid scope coverage and pricing with the vendor"],
            ))

        # --- Prior corrections ---
        if prior_corrections > 0:
            triggers.append(EscalationTrigger(
                code="prior_corrections",
                description=f"This package has {prior_corrections} recorded human correction(s)",
                severity="warn" if prior_corrections == 1 else "escalate",
                details=[f"Thresholds tightened by {min(prior_corrections * self.tighten_per_correction, self.max_tighten):.0%}"],
                resolves_if=["Review the correction history to understand prior override reasons"],
            ))

        # --- Compliance unknowns ---
        if compliance_unknowns:
            for v in compliance_unknowns:
                triggers.append(EscalationTrigger(
                    code=f"compliance_unknown:{v}",
                    description=f"{v}: submittal not provided — spec compliance unknown",
                    severity="warn",
                    details=["Cannot confirm the equipment meets the technical specification"],
                    resolves_if=[f"Obtain and review {v}'s product submittal"],
                ))

        # --- Lower-bound pricing ---
        if lower_bound_bids:
            for v in lower_bound_bids:
                triggers.append(EscalationTrigger(
                    code=f"lower_bound:{v}",
                    description=f"{v}: leveled price is a lower bound — one or more scope items are unpriced",
                    severity="warn",
                    details=["True cost could be higher once gaps are priced"],
                    resolves_if=[f"Request a revised bid from {v} with all scope items explicitly priced"],
                ))

        # --- Schedule / delivery risk ---
        if p_late_by_vendor:
            for v, p in p_late_by_vendor.items():
                if p > self.p_late_at_risk:
                    triggers.append(EscalationTrigger(
                        code=f"late_forecast:{v}",
                        description=f"{v}: forecast P(late) = {p:.0%} exceeds the {self.p_late_at_risk:.0%} at-risk threshold",
                        severity="escalate",
                        resolves_if=[f"Get a committed ship date and expedite plan from {v}",
                                     "Assess whether the project can absorb the schedule slip"],
                    ))
                elif p > self.p_late_on_time:
                    triggers.append(EscalationTrigger(
                        code=f"at_risk:{v}",
                        description=f"{v}: forecast P(late) = {p:.0%} — at risk",
                        severity="warn",
                        resolves_if=[f"Confirm {v}'s factory load and committed ship date"],
                    ))

        # --- Price tie ---
        if price_tie_vendors and len(price_tie_vendors) >= 2:
            a, b = price_tie_vendors[0], price_tie_vendors[1]
            triggers.append(EscalationTrigger(
                code="price_tie",
                description=f"Prices for {a} and {b} are too close to call on cost alone",
                severity="warn",
                resolves_if=["Consider non-price factors: warranty, local service, prior relationship"],
            ))

        # --- Determine final outcome ---
        hard_escalate = any(t.severity == "escalate" for t in triggers)
        soft_warn = any(t.severity == "warn" for t in triggers)

        if base_outcome == "no_viable_bid":
            outcome: Literal["recommend", "conditional", "human_decision"] = "human_decision"
            adj_conf = min(confidence, esc_thr)
        elif base_outcome == "human_decision" or hard_escalate:
            outcome = "human_decision"
            adj_conf = min(confidence, esc_thr)
        elif base_outcome == "conditional" or soft_warn or confidence < rec_thr:
            outcome = "conditional"
            adj_conf = confidence
        else:
            outcome = "recommend"
            adj_conf = confidence

        brief = _build_brief(outcome, triggers, prior_corrections)
        return EscalationDecision(
            should_escalate=outcome in {"human_decision"},
            triggers=triggers,
            recommended_outcome=outcome,
            adjusted_confidence=round(adj_conf, 3),
            human_brief=brief,
        )


# ---------------------------------------------------------------------------
# HumanBrief formatter
# ---------------------------------------------------------------------------

def _build_brief(
    outcome: str,
    triggers: list[EscalationTrigger],
    prior_corrections: int,
) -> str:
    """Format a specific, actionable handoff message for a human reviewer."""
    if not triggers:
        if outcome == "recommend":
            return "No escalation required; the system recommendation is confident."
        return f"Outcome: {outcome}. No specific concerns flagged."

    lines: list[str] = [f"Outcome: {outcome.replace('_', ' ').upper()}"]
    if prior_corrections:
        lines.append(
            f"Note: this package has {prior_corrections} prior human correction(s). "
            "Thresholds have been tightened accordingly."
        )
    lines.append("")

    escalate_triggers = [t for t in triggers if t.severity == "escalate"]
    warn_triggers = [t for t in triggers if t.severity == "warn"]

    if escalate_triggers:
        lines.append("Must resolve before award:")
        for t in escalate_triggers:
            lines.append(f"  [{t.code}] {t.description}")
            for d in t.details:
                lines.append(f"    • {d}")
            if t.resolves_if:
                lines.append(f"    → To resolve: {'; '.join(t.resolves_if)}")

    if warn_triggers:
        lines.append("")
        lines.append("Should review before award:")
        for t in warn_triggers:
            lines.append(f"  [{t.code}] {t.description}")
            if t.resolves_if:
                lines.append(f"    → To resolve: {'; '.join(t.resolves_if)}")

    return "\n".join(lines)
