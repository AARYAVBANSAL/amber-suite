"""MCP server exposing the procurement specialists to Amber (or any MCP client).

    python -m amber_suite.servers.suite                     # all tools, stdio
    python -m amber_suite.servers.suite bid_leveling        # a single specialist

Every tool returns an Envelope: result + findings (each with sources and confidence)
+ handoff (explicit "a human must decide" flag) + meta (tokens, latency, cost).
"""
from __future__ import annotations

import sys
from typing import Any

from ..pipeline import PackageInput, run as run_package
from ..specialists import bid_leveling as bl
from ..specialists import compliance as cp
from ..specialists import delivery_risk as dr
from ..specialists import lead_time as lt
from ..specialists import photo_inspection as pi
from ..specialists import vendor_prequalification as pq
from .common import new_server, safe

INSTRUCTIONS = ("Procurement specialists for construction equipment buying. Pass documents by absolute `path` (pdf, xlsx, csv, txt) or inline `text`. "
                "Always read `handoff.required` before acting on a result: when true, a person must review `handoff.reasons`. "
                "Every finding lists its sources; a source with verified=false could not be found verbatim in the document and must not be relied on.")


def build(only: str | None = None):
    mcp = new_server("amber-procurement-suite" if not only else f"amber-{only}", INSTRUCTIONS)

    def want(n: str) -> bool:
        return only in (None, n)

    if want("bid_leveling"):
        @mcp.tool(name="level_bids", description="Level competing supplier bids onto a common scope: finds hidden exclusions, prices the gaps from vendor adders or peer bids, ranks by leveled price and recommends an award. "
                                                 "Input: package (scope_items, need_by_date, order_by_date, budget_usd) and bids (documents). Output: coverage matrix, gaps with adders, leveled ranges, recommendation, findings with quotes.")
        def level_bids(input: bl.BidLevelingInput) -> dict[str, Any]:
            return safe(bl.SPECIALIST, lambda: bl.run(input))

    if want("compliance"):
        @mcp.tool(name="check_submittal_compliance", description="Check a supplier submittal against a specification, requirement by requirement. Returns compliant / deviates / missing / unclear with severity, "
                                                                 "citing the spec clause and the submittal page for each, and a recommended review action. Numbers and units are compared by code.")
        def check_submittal_compliance(input: cp.ComplianceInput) -> dict[str, Any]:
            return safe(cp.SPECIALIST, lambda: cp.run(input))

    if want("delivery_risk"):
        @mcp.tool(name="assess_delivery_risk", description="Rank purchase orders by how likely they are to delay the project. Links POs to schedule activities, forecasts arrival as P50/P80/P90 from vendor history, "
                                                           "propagates delay through the schedule logic to project finish, and suggests evidence-based actions. No LLM needed. Inputs: schedule, purchase_orders (csv/xlsx), optional vendor_history, as_of.")
        def assess_delivery_risk(input: dr.DeliveryRiskInput) -> dict[str, Any]:
            return safe(dr.SPECIALIST, lambda: dr.run(input))

    if want("package"):
        @mcp.tool(name="decide_package", description="Run the full buying decision for one package: bid leveling, then submittal compliance for each bid with a submittal, then delivery risk for the leading candidates. "
                                                     "Returns a decision (recommend / conditional / human_decision), the candidate table, required actions and every supporting finding.")
        def decide_package(input: PackageInput) -> dict[str, Any]:
            return safe("package_pipeline", lambda: run_package(input))

    if want("lead_time"):
        @mcp.tool(name="predict_lead_time", description=(
            "Estimate realistic delivery ranges (P20/P50/P80/P95 in weeks) for major electrical and mechanical equipment. "
            "Uses industry-calibrated prior distributions for 20 equipment categories, optionally refined from the buyer's own vendor history. "
            "No LLM needed. Returns drivers, assumptions, cited sources, and — if a need-by date is supplied — an order-by date and risk flag. "
            "Categories: MV/LV switchgear, distribution and power transformers, UPS, generators, VFDs, motors, bus duct, ATS, PDU, control panels, cable."
        ))
        def predict_lead_time(input: lt.LeadTimeInput) -> dict[str, Any]:
            return safe(lt.SPECIALIST, lambda: lt.run(input))

    if want("vendor_prequalification"):
        @mcp.tool(name="prequalify_vendor", description="Score a vendor for bid invitation. Analyses delivery track record from PO history (Monte Carlo on slip history, same method as assess_delivery_risk), "
                                                        "current shop exposure (active orders), and certifications from any documents supplied. No LLM needed when only PO data is provided. "
                                                        "Returns prequalify / conditionally_qualify / do_not_qualify / insufficient_data with scored dimensions, conditions, and disqualifiers.")
        def prequalify_vendor(input: pq.VendorPrequalInput) -> dict[str, Any]:
            return safe(pq.SPECIALIST, lambda: pq.run(input))

    if want("photo_inspection"):
        @mcp.tool(name="inspect_equipment_photo", description=(
            "Compare a job-site equipment photo against the PO and spec. "
            "Uses Claude Vision to extract manufacturer, voltage rating, current rating and interrupting capacity "
            "from the nameplate, then compares by code (no LLM judgment). "
            "Pass .jpg/.png for photos; pass .txt for text-mode (pre-extracted text, no API key needed). "
            "Returns critical / minor / informational discrepancies. Critical mismatches require hold-on-delivery."
        ))
        def inspect_equipment_photo(input: pi.PhotoInspectionInput) -> dict[str, Any]:
            return safe(pi.SPECIALIST, lambda: pi.run(input))

    return mcp


def main() -> None:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    build(only).run()


if __name__ == "__main__":
    main()
