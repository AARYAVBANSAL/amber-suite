"""Round-trip through a real MCP stdio server, the way Amber would call it."""
import asyncio
import json
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from conftest import D


def call(tool, args, env_extra=None, specialist=None):
    env = {**os.environ, **(env_extra or {})}
    params = StdioServerParameters(command=sys.executable, args=["-m", "amber_suite.servers.suite"] + ([specialist] if specialist else []), env=env)

    async def go():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = await s.list_tools()
                res = await s.call_tool(tool, args)
                return [t.name for t in tools.tools], res

    return asyncio.run(go())


def payload(res):
    if getattr(res, "structured_content", None):
        return res.structured_content
    return json.loads(res.content[0].text)


def test_delivery_risk_over_mcp():
    names, res = call("assess_delivery_risk", {"input": {"schedule": {"path": str(D / "schedule.xlsx")}, "purchase_orders": {"path": str(D / "purchase_orders.xlsx")},
                                                         "vendor_history": {"path": str(D / "vendor_history.xlsx")}, "as_of": "2026-12-01"}}, specialist="delivery_risk")
    assert names == ["assess_delivery_risk"]
    p = payload(res)
    assert p["specialist"] == "schedule_delivery_risk" and p["result"]["ranked"] and "handoff" in p and p["meta"]["latency_s"] >= 0


def test_errors_are_structured_not_exceptions():
    _, res = call("assess_delivery_risk", {"input": {"schedule": {"path": "/nope.xlsx"}, "purchase_orders": {"path": "/nope2.xlsx"}, "as_of": "2026-12-01"}}, specialist="delivery_risk")
    p = payload(res)
    assert p["status"] == "error" and p["handoff"]["required"] and "not found" in p["handoff"]["reasons"][0].lower()


def test_full_suite_lists_all_tools_and_runs_pipeline_offline():
    env = {"AMBER_LLM_BACKEND": "oracle", "AMBER_ALLOW_TEST_BACKENDS": "1", "AMBER_ORACLE_TRUTH": str(D / "ground_truth.json")}
    names, res = call("decide_package", {"input": {
        "package": json.loads((D / "package.json").read_text()), "bids": [{"path": str(D / f"bid_{x}.pdf")} for x in "ABC"], "spec": {"path": str(D / "spec_26_24_13.pdf")},
        "submittals": [{"path": str(D / "submittal_B.pdf"), "party": "Brightline"}, {"path": str(D / "submittal_C.pdf"), "party": "Cobalt"}],
        "schedule": {"path": str(D / "schedule.xlsx")}, "purchase_orders": {"path": str(D / "purchase_orders.xlsx")}, "vendor_history": {"path": str(D / "vendor_history.xlsx")}, "install_activity_id": "A200"}}, env_extra=env)
    assert {"level_bids", "check_submittal_compliance", "assess_delivery_risk", "decide_package"}.issubset(set(names))
    p = payload(res)
    assert p["status"] == "needs_human" and p["result"]["outcome"] == "human_decision"
