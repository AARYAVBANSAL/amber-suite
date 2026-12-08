"""Agentic layer: tool registry, case memory, orchestrator loop, outcome learning, and escalation.

Usage
-----
    from amber_suite.agent import (
        build_default_registry, CaseMemory, Orchestrator, OutcomeLearner,
        EscalationPolicy, ModelCascade,
    )

    registry = build_default_registry()
    memory   = CaseMemory()
    learner  = OutcomeLearner()
    policy   = EscalationPolicy()
    cascade  = ModelCascade.default(threshold=0.70)
    orch     = Orchestrator(llm, registry, memory)
    result   = orch.run(session_id="pkg-001", task="Analyze bids", available=docs)

    # Feed outcomes back:
    learner.record_correction("pkg-001", original="recommend Alder",
                              corrected_to="Brightline", reason="Quote expired")

    # Assess escalation with correction history:
    n_corrections = len(learner._store.events("pkg-001"))  # noqa
    decision = policy.assess(confidence=0.55, base_outcome="recommend",
                             prior_corrections=n_corrections)
    print(decision.human_brief)
"""
from .cascade import CascadeResult, ModelCascade
from .escalation import EscalationDecision, EscalationPolicy, EscalationTrigger
from .learning import OutcomeLearner
from .mailbox import HumanQuestion, Mailbox, OutboxRequest
from .memory import CaseMemory
from .orchestrator import Orchestrator, OrchestratorResult, RulePolicy, Step
from .registry import Tool, ToolRegistry, build_default_registry

__all__ = [
    "CascadeResult",
    "CaseMemory",
    "EscalationDecision",
    "EscalationPolicy",
    "EscalationTrigger",
    "HumanQuestion",
    "Mailbox",
    "ModelCascade",
    "Orchestrator",
    "OrchestratorResult",
    "OutboxRequest",
    "OutcomeLearner",
    "RulePolicy",
    "Step",
    "Tool",
    "ToolRegistry",
    "build_default_registry",
]
