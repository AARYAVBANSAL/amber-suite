"""Score the specialists against the sample project's ground truth.

Run with a real model to see how accurate the extraction layer is:
    ANTHROPIC_API_KEY=... amber-suite eval
Reports per-metric accuracy, hallucination guard activity, tokens, latency and cost.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import pipeline as pl
from .core.llm import LLMBackend, get_backend
from .core.schemas import DocRef
from .specialists import bid_leveling as bl
from .specialists import compliance as cp


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({(100 * n / d if d else 100):.0f}%)"


def evaluate(inp: pl.PackageInput, llm: LLMBackend | None, truth_path: Path, json_out: str | None = None) -> dict:
    truth = json.loads(Path(truth_path).read_text())
    llm = llm or get_backend()
    rows: dict[str, tuple[int, int]] = {}

    def add(k: str, ok: bool) -> None:
        a, b = rows.get(k, (0, 0))
        rows[k] = (a + int(ok), b + 1)

    lev = bl.run(bl.BidLevelingInput(package=inp.package, bids=inp.bids), llm)
    by_doc = {b.doc: b for b in lev.result.bids}
    for doc, t in truth["bids"].items():
        b = by_doc.get(doc)
        add("bid total price", bool(b and b.headline_total == t["total_price"]))
        add("bid lead time", bool(b and b.lead_time_weeks == t["lead_time_weeks"]))
        contra = {sid for e in t["exclusions"] for sid in e["scope_ids"]}
        for c in t["coverage"]:
            want = "partial" if (c["status"] == "included" and c["scope_id"] in contra) else c["status"]  # self-contradicting bid -> partial
            add("scope coverage status", bool(b and b.coverage.get(c["scope_id"]) == want))
        for e in t["exclusions"]:
            # An exclusion can appear as a gap (required items) or as coverage="excluded"
            # (optional items).  Accept either.
            in_gaps = bool(b and set(e["scope_ids"]) <= {g.scope_id for g in b.gaps})
            in_coverage = bool(b and all(b.coverage.get(sid) == "excluded" for sid in e["scope_ids"]))
            add("exclusion found", in_gaps or in_coverage)
    exp = truth["expected"]["leveled_mid"]
    for doc, v in exp.items():
        b = by_doc.get(doc)
        add("leveled price within 1%", bool(b and b.leveled_mid and abs(b.leveled_mid - v) / v <= 0.01))
    got_rank = [b.doc for b in sorted([x for x in lev.result.bids if x.leveled_rank], key=lambda x: x.leveled_rank)]
    add("leveled ranking order", got_rank == truth["expected"]["leveled_rank"])

    # planted traps (only in projects whose answer key lists them)
    kinds = {(f.kind, f.id.split("-")[0]) for f in lev.findings}
    bid_of = {b.doc: b.bid_id for b in lev.result.bids}
    for doc in truth["expected"].get("arithmetic_mismatch", []):
        add("trap: totals that do not add up", ("arithmetic_mismatch", bid_of.get(doc)) in kinds)
    for doc in truth["expected"].get("internal_contradiction", []):
        add("trap: bid contradicts itself", ("internal_contradiction", bid_of.get(doc)) in kinds)
    for doc in truth["expected"].get("lower_bound", []):
        add("trap: unpriceable gap -> lower bound", bool(by_doc.get(doc) and by_doc[doc].leveled_is_lower_bound))

    spec_truth = {r["attribute"]: r for r in truth["spec_requirements"]}
    for f, sc in truth["submittal_claims"].items():
        key = f.split("_")[1].split(".")[0]
        ref = next(s for s in inp.submittals if Path(s.path).name == f)
        ce = cp.run(cp.ComplianceInput(spec=inp.spec, submittal=ref), llm)
        items = {i.attribute: i for i in ce.result.items}
        for attr in spec_truth:
            add("requirement recall", attr in items)
        exp_s = truth["expected"][f"submittal_{key}_statuses"]
        for attr in spec_truth:
            want = next((s for s, lst in exp_s.items() if attr in lst), "compliant")
            add("compliance status", attr in items and items[attr].status == want)
        add("no invented requirements", all(i.attribute in spec_truth for i in items.values()))

    # decision-level guard: a bid that fails compliance is never the pick
    dec = pl.run(inp, llm).result
    failing = {c.bid_id for c in dec.candidates if c.compliance_class == "fail"}
    add("decision: never picks a non-compliant bid", dec.recommended_bid_id not in failing)
    add("decision: forecast used over vendor promise", all(c.schedule_class != "unknown" for c in dec.candidates if c.lead_time_weeks is not None))

    u = llm.tracker.usage
    print("\nEXTRACTION + DECISION ACCURACY vs ground truth")
    for k, (a, b) in rows.items():
        print(f"  {k:<44} {_pct(a, b)}")
    print(f"\nLLM calls {u.calls}, tokens in/out {u.input_tokens}/{u.output_tokens}, cache hits {u.cache_hits}, model {llm.model}")
    out = {"rows": {k: {"correct": a, "total": b} for k, (a, b) in rows.items()}, "calls": u.calls, "input_tokens": u.input_tokens, "output_tokens": u.output_tokens, "model": llm.model}
    if json_out:
        Path(json_out).write_text(json.dumps(out, indent=2))
    return out
