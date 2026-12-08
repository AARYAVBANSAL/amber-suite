"""Vendor pre-qualification specialist.

Answers: should we invite this vendor to bid?

Scoring (delivery and exposure are deterministic; certifications requires an LLM
only if documents are supplied):

  delivery_performance  Monte Carlo on the vendor's completed PO slip history —
                        same method as delivery_risk, no LLM.
  current_exposure      Count and status of the vendor's live orders: a shop with
                        too many active POs may not have capacity for a new package.
  certifications        LLM extracts ISO/UL/licence claims from any documents
                        supplied; code verifies every quote verbatim.

Overall recommendation:
  prequalify            All scored dimensions pass.
  conditionally_qualify ≥1 flag, no fails; conditions list what must be resolved.
  do_not_qualify        Any hard fail (P(late) > 50%, etc.).
  insufficient_data     Not enough history to score the main dimensions.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from ..core.docs import load_document
from ..core.llm import LLMBackend, get_backend
from ..core.schemas import DocRef, Envelope, Finding, Handoff, Source
from ..core.tables import read_rows
from ..core.usage import Tracker, run_meta
from ..core.verify import verify_source
from .delivery_risk import HIST_FIELDS, PO_FIELDS, _history, _sample_delay

SPECIALIST = "vendor_prequalification"

_GENERIC = frozenset({
    "electric", "electrical", "construction", "systems", "solutions",
    "industries", "industrial", "incorporated", "company", "corporation",
    "group", "tech", "technology", "services", "engineering", "power",
    "energy", "controls", "supply", "ltd", "llc", "inc",
})


# ---- LLM schema for certifications -------------------------------------------

class Certification(BaseModel):
    name: str = Field(description=(
        "Certificate name, e.g. 'ISO 9001:2015', 'UL Listed Enclosure', "
        "'California Electrical Contractor License C-10 #123456'"
    ))
    issuer: str | None = None
    scope: str | None = Field(default=None, description="What the certificate covers, if explicitly stated")
    expiry: str | None = None
    quote: str = Field(description="Exact verbatim sentence or phrase from the document establishing this certification")
    locator: str = Field(description="The [[page-N]] or [[row-N]] marker immediately before the quote")


class CertExtraction(BaseModel):
    certifications: list[Certification]


SYS_CERT = (
    "Extract certifications, licences and registrations from this vendor document.\n"
    "Rules:\n"
    "- Report ONLY what the document literally states. Never assume or infer.\n"
    "- `quote` MUST be copied exactly from the document text. `locator` is the [[...]] marker before it.\n"
    "- Include: ISO standards, UL/CSA/ETL/NRTL listings, state contractor licences, "
    "quality management registrations, insurance certificates, bonding records.\n"
    "- If the document contains no certifications, return an empty list."
)


# ---- public I/O --------------------------------------------------------------

class VendorPrequalInput(BaseModel):
    vendor_name: str = Field(description="Vendor name as it appears (or close to) the PO log")
    purchase_orders: DocRef = Field(description="PO log that includes orders with this vendor")
    vendor_history: DocRef | None = Field(
        default=None,
        description="Explicit slip history table if separate from the PO log",
    )
    documents: list[DocRef] = Field(
        default_factory=list,
        description="Vendor quality certificates, insurance letters, company filings",
    )
    as_of: date | None = None
    simulations: int = Field(default=2000, description="Monte Carlo sample count")
    seed: int = 7


class PrequalDimension(BaseModel):
    name: str
    tier: Literal["pass", "flag", "fail", "insufficient_data"]
    score: float = Field(ge=0.0, le=1.0)
    summary: str
    evidence: list[str] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)


class PrequalResult(BaseModel):
    vendor: str
    recommendation: Literal["prequalify", "conditionally_qualify", "do_not_qualify", "insufficient_data"]
    overall_score: float = Field(ge=0.0, le=1.0)
    dimensions: list[PrequalDimension]
    summary: str
    conditions: list[str] = Field(
        default_factory=list,
        description="What must be resolved before a conditional qualification becomes full",
    )
    disqualifiers: list[str] = Field(
        default_factory=list,
        description="Hard stops preventing qualification",
    )


# ---- internal helpers --------------------------------------------------------

def _find_vendor_key(vendor: str, hist: dict[str, list]) -> str | None:
    """Return the best-matching key in `hist` for the given vendor name, or None."""
    t = vendor.casefold().strip()
    if t in hist:
        return t
    for k in hist:
        if t in k or k in t:
            return k
    ka = [w for w in re.findall(r"[a-z0-9]+", t) if len(w) >= 4 and w not in _GENERIC]
    if ka:
        for k in hist:
            kb = [w for w in re.findall(r"[a-z0-9]+", k) if len(w) >= 4 and w not in _GENERIC]
            if set(ka) & set(kb):
                return k
    return None


def _vendor_rows(vendor: str, rows: list[dict]) -> list[dict]:
    """Filter PO rows to those belonging to the given vendor."""
    t = vendor.casefold().strip()
    out = []
    for r in rows:
        v = str(r.get("vendor") or "").casefold().strip()
        if not v:
            continue
        if v == t or t in v or v in t:
            out.append(r)
            continue
        ka = [w for w in re.findall(r"[a-z0-9]+", t) if len(w) >= 4 and w not in _GENERIC]
        kb = [w for w in re.findall(r"[a-z0-9]+", v) if len(w) >= 4 and w not in _GENERIC]
        if ka and kb and set(ka) & set(kb):
            out.append(r)
    return out


def _delivery_dimension(
    vendor: str, prows: list[dict], hrows: list[dict],
    simulations: int, seed: int,
) -> PrequalDimension:
    """Score delivery performance from completed PO history."""
    all_rows = hrows + prows  # _history ignores rows without actual
    hist = _history(all_rows)
    pooled = [x for vals in hist.values() for x in vals]

    vkey = _find_vendor_key(vendor, hist)
    vh = hist.get(vkey, []) if vkey else []

    vrows = _vendor_rows(vendor, prows)
    n_completed = sum(
        1 for r in vrows
        if r.get("actual") or str(r.get("status") or "").casefold() in {"delivered", "received", "closed"}
    )
    n_live = sum(
        1 for r in vrows
        if not r.get("actual") and str(r.get("status") or "").casefold() not in {"delivered", "received", "closed", "cancelled"}
    )

    if len(vh) < 2 and n_completed < 2:
        return PrequalDimension(
            name="delivery_performance",
            tier="insufficient_data",
            score=0.5,
            summary=(
                f"Only {n_completed} completed order(s) on record — insufficient history for a reliable "
                "delivery assessment. At least 2 completed orders are needed."
            ),
            evidence=[f"{len(vrows)} total PO(s) for this vendor in the log ({n_completed} completed, {n_live} active)"],
        )

    rng = np.random.default_rng(seed)
    leads = [l for _, l, _ in vh if l and l > 0]
    typical_lead = float(np.median(leads)) if leads else 90.0

    lookup = vkey or vendor.casefold()
    delays, basis, _ = _sample_delay(rng, simulations, typical_lead, lookup, hist, pooled)

    p_late = float(np.mean(delays > 0))
    mean_slip = float(np.mean(np.maximum(delays, 0)))
    p80_slip = float(np.percentile(np.maximum(delays, 0), 80))

    if p_late <= 0.20:
        tier, score = "pass", round(1.0 - p_late, 2)
    elif p_late <= 0.50:
        tier, score = "flag", round(0.60 - (p_late - 0.20) * 1.0, 2)
    else:
        tier, score = "fail", round(max(0.0, 0.20 - (p_late - 0.50) * 0.4), 2)

    summary = {
        "pass": f"Strong delivery record: P(slip) {p_late:.0%} from {len(vh)} recorded order(s). Mean positive slip {mean_slip:.0f} day(s).",
        "flag": f"Moderate delivery risk: P(slip) {p_late:.0%} from {len(vh)} record(s). Mean slip {mean_slip:.0f} day(s) (P80 {p80_slip:.0f}).",
        "fail": f"Poor delivery history: P(slip) {p_late:.0%} from {len(vh)} record(s). Mean slip {mean_slip:.0f} day(s) (P80 {p80_slip:.0f}). Do not rely on promises.",
    }[tier]

    return PrequalDimension(
        name="delivery_performance",
        tier=tier,
        score=score,
        summary=summary,
        evidence=[
            f"{len(vh)} slip record(s) used; basis: {basis}",
            f"P(any slip): {p_late:.0%}  mean positive slip {mean_slip:.0f} day(s)  P80 slip {p80_slip:.0f} day(s)",
            f"{n_completed} completed order(s), {n_live} active",
        ],
    )


def _exposure_dimension(vendor: str, prows: list[dict]) -> PrequalDimension:
    """Flag vendors carrying heavy shop load."""
    live = [
        r for r in _vendor_rows(vendor, prows)
        if not r.get("actual") and str(r.get("status") or "").casefold() not in {"delivered", "received", "closed", "cancelled"}
    ]
    n = len(live)
    items = [str(r.get("item") or "") for r in live[:5]]

    if n == 0:
        tier, score = "pass", 1.0
        summary = "No active orders with this vendor in the PO log."
    elif n <= 2:
        tier, score = "pass", 0.9
        summary = f"{n} active order(s) — normal workload."
    elif n <= 4:
        tier, score = "flag", 0.6
        summary = f"{n} active orders. Confirm capacity before adding another package."
    else:
        tier, score = "flag", 0.4
        summary = f"{n} active orders — heavy shop load. Get a written capacity commitment before award."

    evidence = []
    if live:
        label = "; ".join(i for i in items if i) + ("..." if n > 5 else "")
        evidence.append(f"Active items: {label}")
    return PrequalDimension(name="current_exposure", tier=tier, score=score, summary=summary, evidence=evidence)


def _cert_dimension(llm: LLMBackend, documents: list[DocRef]) -> PrequalDimension:
    """Extract and verify certifications from vendor documents."""
    if not documents:
        return PrequalDimension(
            name="certifications",
            tier="insufficient_data",
            score=0.5,
            summary="No vendor documents supplied. Provide quality certificates or company registration documents to assess certifications.",
        )

    verified: list[tuple[Certification, Source]] = []
    for docref in documents:
        try:
            doc = load_document(docref)
        except Exception:
            continue
        ex = llm.complete_json(
            system=SYS_CERT,
            user=f"VENDOR DOCUMENT:\n{doc.render_for_llm()}",
            schema=CertExtraction,
        )
        for c in ex.certifications:
            src = verify_source(doc, doc.name, c.locator, c.quote)
            if src.verified:
                verified.append((c, src))

    if not verified:
        return PrequalDimension(
            name="certifications",
            tier="flag",
            score=0.4,
            summary="No verifiable certifications found in the supplied documents. Request proof of quality management and applicable licences.",
        )

    names = [c.name.casefold() for c, _ in verified]
    has_quality = any(re.search(r"iso\s*9001|as9100|iatf|iso\s*14001", n) for n in names)
    has_safety = any(re.search(r"\bul\b|csa\b|etl\b|nrtl|listed|listing", n) for n in names)
    has_licence = any(re.search(r"licen[cs]e|registration|permit|contractor|bonding|bond", n) for n in names)

    score = round(0.60 + 0.15 * has_quality + 0.15 * has_safety + 0.10 * has_licence, 2)
    tier = "pass" if score >= 0.75 else "flag"

    cert_names = "; ".join(c.name for c, _ in verified[:6])
    summary = f"{len(verified)} verified certification(s): {cert_names}."
    if not has_quality:
        summary += " No quality management certificate (ISO 9001 or equivalent) found."

    return PrequalDimension(
        name="certifications",
        tier=tier,
        score=score,
        summary=summary,
        evidence=[c.name + (f" (expires {c.expiry})" if c.expiry else "") for c, _ in verified],
        sources=[s for _, s in verified],
    )


# ---- main entry point --------------------------------------------------------

def run(inp: VendorPrequalInput, llm: LLMBackend | None = None) -> Envelope[PrequalResult]:
    tracker = Tracker()
    if inp.documents:
        llm = llm or get_backend(tracker)
        tracker = llm.tracker
    warnings: list[str] = []

    with run_meta(
        SPECIALIST,
        llm.name if llm else "none",
        llm.model if llm else "none (deterministic)",
        tracker,
    ) as box:
        _, prows, _ = read_rows(inp.purchase_orders, ("po_id", "item", "promised"), PO_FIELDS)
        hrows: list[dict] = []
        if inp.vendor_history:
            _, hrows, _ = read_rows(inp.vendor_history, ("vendor",), HIST_FIELDS)

        delivery_dim = _delivery_dimension(inp.vendor_name, prows, hrows, inp.simulations, inp.seed)
        exposure_dim = _exposure_dimension(inp.vendor_name, prows)
        cert_dim = (
            _cert_dimension(llm, inp.documents) if llm and inp.documents
            else PrequalDimension(
                name="certifications", tier="insufficient_data", score=0.5,
                summary="No vendor documents supplied.",
            )
        )

        dimensions = [delivery_dim, exposure_dim, cert_dim]
        scored = [d for d in dimensions if d.tier != "insufficient_data"]
        fails = [d for d in scored if d.tier == "fail"]
        flags = [d for d in scored if d.tier == "flag"]

        conditions: list[str] = []
        disqualifiers: list[str] = []

        if fails:
            recommendation = "do_not_qualify"
            for d in fails:
                disqualifiers.append(f"{d.name}: {d.summary}")
        elif delivery_dim.tier == "insufficient_data":
            recommendation = "insufficient_data"
            for d in flags:
                conditions.append(f"{d.name}: {d.summary}")
        elif not scored:
            recommendation = "insufficient_data"
        elif flags:
            recommendation = "conditionally_qualify"
            for d in flags:
                conditions.append(f"{d.name}: {d.summary}")
        else:
            recommendation = "prequalify"

        overall_score = round(sum(d.score for d in dimensions) / len(dimensions), 2)

        summary = {
            "prequalify": f"{inp.vendor_name} meets all assessed criteria.",
            "conditionally_qualify": (
                f"{inp.vendor_name} has {len(flags)} flagged dimension(s). "
                "Conditionally qualified pending resolution of the conditions listed."
            ),
            "do_not_qualify": (
                f"{inp.vendor_name} fails {len(fails)} scored dimension(s). "
                "Do not invite to bid until disqualifiers are resolved."
            ),
            "insufficient_data": (
                f"Insufficient evidence to assess {inp.vendor_name}. "
                "Provide completed PO history and vendor documents."
            ),
        }[recommendation]

        result = PrequalResult(
            vendor=inp.vendor_name,
            recommendation=recommendation,
            overall_score=overall_score,
            dimensions=dimensions,
            summary=summary,
            conditions=conditions,
            disqualifiers=disqualifiers,
        )

        findings: list[Finding] = []
        for d in dimensions:
            if d.tier in {"fail", "flag"}:
                findings.append(Finding(
                    id=f"preq-{d.name}",
                    kind=f"prequalification_{d.tier}",
                    summary=f"{inp.vendor_name} — {d.name}: {d.summary}",
                    confidence=d.score,
                    needs_human=d.tier == "fail",
                    sources=d.sources,
                ))

        handoff_required = recommendation in {"do_not_qualify", "conditionally_qualify", "insufficient_data"}
        reasons = disqualifiers + conditions

    return Envelope[PrequalResult](
        specialist=SPECIALIST,
        status="needs_human" if handoff_required else "ok",
        result=result,
        findings=findings,
        confidence=overall_score,
        handoff=Handoff(required=handoff_required, reasons=reasons[:20]),
        warnings=warnings,
        meta=box.get("meta"),
    )
