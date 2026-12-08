"""Tool registry: a catalog of Amber specialists discoverable by name.

Each Tool describes what it needs and what it produces, so the orchestrator
(and any external Amber host) can decide which tools are applicable given the
available documents without having to hardcode the pipeline order.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Tool:
    name: str
    description: str
    fn: Callable[..., Any]
    required_inputs: list[str] = field(default_factory=list)
    optional_inputs: list[str] = field(default_factory=list)
    produces: list[str] = field(default_factory=list)


class ToolRegistry:
    """A catalog that maps tool names to their descriptions and callables."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def applicable(self, available_inputs: set[str]) -> list[Tool]:
        """Return tools whose required_inputs are all present in available_inputs."""
        return [
            t for t in self._tools.values()
            if all(r in available_inputs for r in t.required_inputs)
        ]

    def describe(self) -> str:
        """Single string listing every tool — for injection into an LLM prompt."""
        lines: list[str] = []
        for t in self._tools.values():
            req = ", ".join(t.required_inputs) if t.required_inputs else "none"
            opt = ", ".join(t.optional_inputs) if t.optional_inputs else "none"
            out = ", ".join(t.produces) if t.produces else "none"
            lines.append(
                f"- {t.name}: {t.description}\n"
                f"  requires: {req}  optional: {opt}  produces: {out}"
            )
        return "\n".join(lines)


def build_default_registry() -> ToolRegistry:
    """Return a ToolRegistry pre-loaded with all standard Amber specialists."""
    from ..specialists import bid_leveling as bl
    from ..specialists import compliance as cp
    from ..specialists import delivery_risk as dr
    from ..specialists import lead_time as lt
    from ..specialists import vendor_prequalification as vq
    from ..specialists import photo_inspection as pi

    r = ToolRegistry()

    r.register(Tool(
        name="bid_leveling",
        description=(
            "Level multiple bids to a common scope; identify hidden exclusions, "
            "price gaps, and vendor adders. Cite every number verbatim."
        ),
        fn=bl.run,
        required_inputs=["package", "bids"],
        optional_inputs=["rfq"],
        produces=["leveled_bids", "gaps", "exclusions", "scope_coverage"],
    ))

    r.register(Tool(
        name="spec_compliance",
        description=(
            "Check a vendor submittal against the project specification; "
            "flag deviations and missing requirements."
        ),
        fn=cp.run,
        required_inputs=["spec", "submittal"],
        optional_inputs=[],
        produces=["compliance_status", "open_items", "deviations"],
    ))

    r.register(Tool(
        name="delivery_risk",
        description=(
            "Monte Carlo forecast of P(late) and expected project-slip days "
            "given vendor history and schedule."
        ),
        fn=dr.run,
        required_inputs=["schedule", "purchase_orders"],
        optional_inputs=["vendor_history"],
        produces=["p_late", "p80_slip_days", "risk_tier"],
    ))

    r.register(Tool(
        name="lead_time",
        description=(
            "Predict P20/P50/P80/P95 delivery weeks for an equipment category, "
            "blending industry priors with your PO history. "
            "Returns an empirical prediction interval when enough calibration data exists."
        ),
        fn=lt.run,
        required_inputs=["equipment_description"],
        optional_inputs=["vendor", "vendor_history", "purchase_orders", "need_by"],
        produces=["lead_time_estimate", "conformal_interval"],
    ))

    r.register(Tool(
        name="vendor_prequalification",
        description=(
            "Score a vendor on delivery track record, shop capacity, and certifications. "
            "Returns a pass/conditional/fail recommendation."
        ),
        fn=vq.run,
        required_inputs=["vendor"],
        optional_inputs=["purchase_orders", "vendor_history"],
        produces=["prequalification_status", "risk_flags"],
    ))

    r.register(Tool(
        name="photo_inspection",
        description=(
            "Extract nameplate data from a job-site photo and compare against PO/spec; "
            "flag critical mismatches (voltage, current, interrupting rating)."
        ),
        fn=pi.run,
        required_inputs=["photos"],
        optional_inputs=["po_voltage", "po_current", "po_interrupting_ka"],
        produces=["inspection_status", "mismatches"],
    ))

    return r
