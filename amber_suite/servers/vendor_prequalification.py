"""MCP server: vendor_prequalification specialist."""
from __future__ import annotations

import sys
from typing import Any

from ..specialists import vendor_prequalification as pq
from .common import new_server, safe

INSTRUCTIONS = (
    "Vendor pre-qualification specialist for construction procurement. "
    "Scores a vendor on delivery track record (Monte Carlo on historical POs), "
    "current shop load (active orders), and certifications (from supplied documents). "
    "Returns a recommendation: prequalify / conditionally_qualify / do_not_qualify / insufficient_data. "
    "No LLM is needed when only PO data is supplied — delivery and exposure scoring is entirely deterministic. "
    "Always read handoff.required before acting on the result: when true, a person must review the conditions or disqualifiers."
)


def build():
    mcp = new_server("amber-vendor-prequalification", INSTRUCTIONS)

    @mcp.tool(
        name="prequalify_vendor",
        description=(
            "Score a vendor for bid invitation. Analyses delivery track record from PO history "
            "(same Monte Carlo method as assess_delivery_risk), current shop exposure, and certifications "
            "extracted from any documents you supply. No LLM needed if only PO data is provided. "
            "Returns prequalify / conditionally_qualify / do_not_qualify / insufficient_data "
            "with scored dimensions, conditions, and disqualifiers."
        ),
    )
    def prequalify_vendor(input: pq.VendorPrequalInput) -> dict[str, Any]:
        return safe(pq.SPECIALIST, lambda: pq.run(input))

    return mcp


def main() -> None:
    build().run()


if __name__ == "__main__":
    main()
