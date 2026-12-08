"""ReAct-style orchestrator: plan → call tool → observe → decide next.

The orchestrator receives a natural-language task and a set of available
document types, then uses the LLM to pick which tools to run in which order.
Unlike the hardcoded pipeline in pipeline.py, the orchestrator adapts:

  - No submittals supplied?  spec_compliance is skipped automatically.
  - Only a lead-time question?  Only lead_time is called.
  - Ambiguous price gap found?  The LLM can decide to call delivery_risk next.

Design
------
Each iteration the orchestrator asks the LLM:
  "Given what you've seen so far, which tool should I call next — or are you done?"

The LLM returns a JSON object: {"action": "call_tool", "tool": "<name>", "rationale": "<why>"}
or {"action": "done", "conclusion": "<summary>"}.

The orchestrator enforces a hard cap (max_steps) so the loop always terminates.
Tool selection is constrained to the registry — the LLM can't invent new tools.

Case memory is injected into the system prompt, not passed to individual tools,
so every tool call is informed by prior outcomes without coupling the tools to
the memory layer.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..core.llm import LLMBackend
from .memory import CaseMemory
from .registry import ToolRegistry

_SCHEMA = {
    "type": "object",
    "required": ["action"],
    "properties": {
        "action": {"type": "string", "enum": ["call_tool", "done"]},
        "tool":   {"type": "string"},
        "rationale": {"type": "string"},
        "conclusion": {"type": "string"},
    },
}

_SYSTEM_TEMPLATE = """\
You are Amber's procurement orchestrator. Your job is to pick the right specialist \
tools to complete a procurement analysis task, one at a time, in a sensible order.

Available tools:
{tools}

{memory_section}Rules:
- Only call tools that are listed above.
- Call each tool at most once.
- Stop when the task is complete or when no further tools would add value.
- Respond ONLY with valid JSON in the specified schema.
"""


class RulePolicy:
    """Deterministic tool ordering for --oracle / offline mode.

    Calls tools in a fixed priority order based on what inputs are available,
    so the agent loop exercises the full pipeline without needing an LLM to
    choose the sequence.  Used by the CLI when --oracle is set.
    """

    _ORDER = [
        "bid_leveling",
        "spec_compliance",
        "delivery_risk",
        "lead_time",
        "vendor_prequalification",
        "photo_inspection",
    ]

    def next_tool(self, available: set[str], called: set[str]) -> str | None:
        """Return the name of the next tool to call, or None if done."""
        for name in self._ORDER:
            if name in available and name not in called:
                return name
        return None


@dataclass
class Step:
    tool: str
    rationale: str
    result_summary: str


@dataclass
class OrchestratorResult:
    task: str
    session_id: str
    steps: list[Step]
    conclusion: str
    prior_context_used: bool
    tools_skipped: list[str] = field(default_factory=list)


class Orchestrator:
    """ReAct-style agent loop over the ToolRegistry.

    Parameters
    ----------
    llm:
        Any LLMBackend; used only to decide the action sequence, not to run
        the tools themselves (specialists call the LLM internally when needed).
    registry:
        The ToolRegistry to draw from.
    memory:
        CaseMemory for injecting prior outcomes into the system prompt.
    max_steps:
        Hard cap on the number of tool calls per run.
    """

    def __init__(
        self,
        llm: LLMBackend,
        registry: ToolRegistry,
        memory: CaseMemory | None = None,
        max_steps: int = 8,
        rule_policy: RulePolicy | None = None,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._memory = memory or CaseMemory()
        self._max_steps = max_steps
        self._rule_policy = rule_policy

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(
        self,
        session_id: str,
        task: str,
        available: set[str],
        tool_kwargs: dict[str, dict[str, Any]] | None = None,
        vendors: list[str] | None = None,
    ) -> OrchestratorResult:
        """Run the orchestrator loop until done or max_steps reached.

        Parameters
        ----------
        session_id:
            Package identifier; used for case-memory lookup.
        task:
            Natural-language description of what the user wants (e.g.
            "Analyze the three bids for the switchgear package and recommend one.").
        available:
            Set of input type names that are present (e.g. {"package", "bids",
            "spec", "submittals"}).  Tools are only offered to the LLM when all
            their required_inputs are in this set.
        tool_kwargs:
            Keyword-argument dicts for each tool, keyed by tool name.  The
            orchestrator passes them through verbatim when calling the tool.
        vendors:
            Vendor names to look up in cross-package memory.
        """
        tool_kwargs = tool_kwargs or {}

        # Build system prompt (with case memory)
        prior_ctx = self._memory.prior_context(session_id, vendors)
        system = _SYSTEM_TEMPLATE.format(
            tools=self._registry.describe(),
            memory_section=f"Case memory:\n{prior_ctx}\n\n" if prior_ctx else "",
        )

        applicable = {t.name for t in self._registry.applicable(available)}
        called: set[str] = set()
        observations: list[str] = []
        steps: list[Step] = []
        decision: dict[str, Any] = {"action": "done"}
        action = "done"

        for _ in range(self._max_steps):
            remaining = applicable - called
            if not remaining:
                break

            if self._rule_policy is not None:
                tool_name = self._rule_policy.next_tool(remaining, called)
                if tool_name is None:
                    break
                action = "call_tool"
                decision = {"action": action, "tool": tool_name, "rationale": "rule_policy"}
            else:
                decision = self._think(system, task, observations, remaining)
                action = decision.get("action", "done")

                if action == "done":
                    break

                tool_name = decision.get("tool", "")
                if tool_name not in remaining:
                    break

            tool = self._registry.get(tool_name)
            if tool is None:
                break

            called.add(tool_name)
            kwargs = tool_kwargs.get(tool_name, {})
            try:
                result = tool.fn(**kwargs)
                summary = _summarize(result)
            except Exception as exc:  # noqa: BLE001
                summary = f"error: {exc}"

            rationale = decision.get("rationale", "")
            steps.append(Step(tool=tool_name, rationale=rationale, result_summary=summary))
            observations.append(f"[{tool_name}] → {summary}")

        conclusion = decision.get("conclusion", "") if action == "done" else ""
        if not conclusion:
            conclusion = self._conclude(task, observations)

        return OrchestratorResult(
            task=task,
            session_id=session_id,
            steps=steps,
            conclusion=conclusion,
            prior_context_used=bool(prior_ctx),
            tools_skipped=sorted(applicable - called),
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _think(
        self,
        system: str,
        task: str,
        observations: list[str],
        remaining_tools: set[str],
    ) -> dict[str, Any]:
        obs_text = "\n".join(observations) if observations else "(no tools called yet)"
        tools_line = ", ".join(sorted(remaining_tools))
        user = (
            f"Task: {task}\n\n"
            f"Observations so far:\n{obs_text}\n\n"
            f"Tools still available: {tools_line}\n\n"
            "What should I do next?"
        )
        try:
            raw = self._llm.complete_json(
                system=system,
                user=user,
                schema=_SCHEMA,
                max_tokens=256,
            )
            return raw if isinstance(raw, dict) else {"action": "done"}
        except Exception:  # noqa: BLE001
            return {"action": "done"}

    def _conclude(self, task: str, observations: list[str]) -> str:
        if not observations:
            return f"No tools were run for task: {task}"
        obs_text = "\n".join(observations)
        return f"Completed: {task}\n\nFindings:\n{obs_text}"


def _summarize(result: Any) -> str:
    """Compact summary of a specialist result for the observation log."""
    if hasattr(result, "model_dump_json"):
        raw = result.model_dump_json()
        return raw[:400] + ("…" if len(raw) > 400 else "")
    return str(result)[:400]
