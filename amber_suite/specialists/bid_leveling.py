"""Bid leveling specialist.

LLM extracts what each bid says (with verbatim quotes). Code verifies quotes and
totals, builds the scope-coverage matrix, prices the gaps from vendor adders or
peer bids (never from thin air), levels the totals, and ranks the bids.
"""
from __future__ import annotations

import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from ..core.docs import Document, load_document
from ..core.llm import LLMBackend, get_backend
from ..core.schemas import DocRef, Envelope, Finding, Handoff, PackageContext, ScopeItem, Source
from ..core.usage import Tracker, run_meta
from ..core.verify import number_in_text, verify_source

SPECIALIST = "bid_leveling"
GAP_STATUSES = {"excluded", "not_addressed", "partial", "unverified"}


# ---- LLM-facing schemas ------------------------------------------------------

class CoverageEntry(BaseModel):
    scope_id: str
    status: Literal["included", "excluded", "partial", "not_addressed"]
    quote: str | None = Field(default=None, description="Verbatim text proving included/excluded/partial. None only for not_addressed")
    locator: str | None = None


class PricedItem(BaseModel):
    description: str
    amount: float | None = None
    scope_ids: list[str] = Field(default_factory=list, description="Scope ids this priced line covers")
    is_optional_adder: bool = Field(default=False, description="True if this is an add price for scope NOT in the base total")
    quote: str
    locator: str


class Exclusion(BaseModel):
    text: str
    scope_ids: list[str] = Field(default_factory=list)
    quote: str
    locator: str


class Condition(BaseModel):
    text: str
    category: Literal["commercial", "technical", "schedule", "other"]
    impact: Literal["low", "medium", "high"]
    quote: str
    locator: str


class BidExtraction(BaseModel):
    vendor_name: str
    vendor_name_quote: str
    currency: str = "USD"
    total_price: float | None = Field(default=None, description="Bid total as a number; None if not stated")
    total_quote: str | None = None
    total_locator: str | None = None
    lead_time_weeks: float | None = None
    lead_time_quote: str | None = None
    validity_days: int | None = None
    price_basis: Literal["lump_sum", "unit_priced", "mixed", "unclear"] = "unclear"
    line_items: list[PricedItem] = Field(default_factory=list)
    coverage: list[CoverageEntry] = Field(default_factory=list)
    exclusions: list[Exclusion] = Field(default_factory=list)
    conditions: list[Condition] = Field(default_factory=list)


class ScopeExtraction(BaseModel):
    scope_items: list[ScopeItem]
    quotes: dict[str, str] = Field(default_factory=dict, description="scope id -> verbatim RFQ quote")


# ---- public I/O --------------------------------------------------------------

class BidLevelingInput(BaseModel):
    package: PackageContext
    bids: list[DocRef]
    rfq: DocRef | None = Field(default=None, description="Used only to derive scope if package.scope_items is empty")


class Gap(BaseModel):
    scope_id: str
    scope: str
    status: str
    adder_low: float | None
    adder_mid: float | None
    adder_high: float | None
    basis: Literal["vendor_adder", "peer_estimate", "unpriced"]
    basis_sources: list[Source] = Field(default_factory=list)


class BidSummary(BaseModel):
    bid_id: str
    vendor: str
    doc: str
    headline_total: float | None
    total_verified: bool
    lead_time_weeks: float | None
    validity_days: int | None
    coverage: dict[str, str]
    coverage_sources: dict[str, Source] = Field(default_factory=dict)
    gaps: list[Gap]
    exclusions: list[str]
    conditions: list[dict]
    leveled_low: float | None
    leveled_mid: float | None
    leveled_high: float | None
    leveled_is_lower_bound: bool
    expected_delivery: date | None
    meets_need_by: bool | None
    headline_rank: int | None
    leveled_rank: int | None


class AwardRecommendation(BaseModel):
    bid_id: str | None
    vendor: str | None
    leveled_price_mid: float | None
    leveled_price_range: tuple[float, float] | None
    lead_time_weeks: float | None
    expected_delivery: date | None
    within_budget: bool | None
    provisional: bool
    reasons: list[str]
    risks: list[str]
    alternatives: list[str]


class BidLevelingResult(BaseModel):
    package_id: str
    scope: list[ScopeItem]
    bids: list[BidSummary]
    recommendation: AwardRecommendation
    leveling_note: str


# ---- prompts -----------------------------------------------------------------

SYS_BID = """You are a construction estimator leveling a supplier bid against a common scope.
Rules:
- Report ONLY what the bid text says. Never assume, infer or fill gaps. Never invent vendors, prices or dates.
- Every `quote` MUST be copied exactly from the bid text; `locator` is the [[...]] marker before it.
- `coverage` must contain exactly one entry per scope id given. Use 'included' only with a quote showing it is in the price,
  'excluded' only with a quote saying it is not, 'partial' if limited, and 'not_addressed' if the bid is silent.
- Capture every exclusion, assumption, qualification and commercial condition (escalation, validity, payment, cancellation,
  freight/terms, testing, warranty limits). Rate impact on cost/schedule risk.
- A price offered to ADD scope on top of the base total is a line item with is_optional_adder=true.
- total_price is the bid's own stated total for the base scope as a plain number."""

SYS_SCOPE = "Extract the list of scope items a bidder must price from this RFQ. Give each a short id (S1, S2, ...), a description, and required=true unless optional. quotes maps id to an exact RFQ quote."


def _extract_bid(
    llm: LLMBackend,
    doc: Document,
    scope: list[ScopeItem],
) -> BidExtraction:
    scope_txt = "\n".join(f"- {s.id}: {s.description}{'' if s.required else ' (optional)'}" for s in scope)
    return llm.complete_json(
        system=SYS_BID,
        user=f"COMMON SCOPE:\n{scope_txt}\n\nBID TEXT:\n{doc.render_for_llm()}",
        schema=BidExtraction,
    )


def _median(xs: list[float]) -> float:
    return float(statistics.median(xs))


def run(inp: BidLevelingInput, llm: LLMBackend | None = None) -> Envelope[BidLevelingResult]:
    tracker = Tracker()
    llm = llm or get_backend(tracker)
    tracker = llm.tracker
    warnings: list[str] = []
    findings: list[Finding] = []
    pkg = inp.package
    as_of = pkg.as_of or date.today()

    with run_meta(SPECIALIST, llm.name, llm.model, tracker) as box:
        docs = [load_document(b) for b in inp.bids]
        if len(docs) < 2:
            warnings.append("Fewer than two bids: peer-based gap pricing is unavailable")

        scope = list(pkg.scope_items)
        if not scope:
            if not inp.rfq:
                raise ValueError("Provide package.scope_items or an rfq document to derive scope from")
            rfq = load_document(inp.rfq)
            ex = llm.complete_json(system=SYS_SCOPE, user=rfq.render_for_llm(), schema=ScopeExtraction)
            scope = [s for s in ex.scope_items if rfq.find_quote(ex.quotes.get(s.id, ""))]
            warnings.append(f"Scope was derived from the RFQ ({len(scope)} verified items); confirm it is complete")
            if not scope:
                raise ValueError("Could not derive any verifiable scope items from the RFQ")
        scope_by_id = {s.id: s for s in scope}

        with ThreadPoolExecutor(max_workers=min(4, len(docs))) as ex_pool:
            extractions = list(ex_pool.map(
                lambda d: _extract_bid(llm, d, scope), docs
            ))

        for doc in docs:
            if doc.truncated:
                warnings.append(f"{doc.name} is longer than the model's reading budget and was cut off; anything after the cut-off (often exclusions) was NOT read. Review it manually.")
        # ---------- verification + coverage matrix ----------
        bids: list[dict] = []
        for n, (doc, ext) in enumerate(zip(docs, extractions), 1):
            bid_id = f"B{n}"
            vname_src = verify_source(doc, doc.name, None, ext.vendor_name_quote)
            vendor = ext.vendor_name if vname_src.verified else f"{ext.vendor_name} (unverified)"
            if not vname_src.verified:
                warnings.append(f"{bid_id}: vendor name not found verbatim in the document")

            total_ok = False
            if ext.total_price is not None:
                tsrc = verify_source(doc, doc.name, ext.total_locator, ext.total_quote)
                total_ok = tsrc.verified and number_in_text(ext.total_price, ext.total_quote or "")
                if not total_ok:
                    warnings.append(f"{bid_id}: total price {ext.total_price:,.0f} could not be verified in the document; excluded from ranking confidence")
            total = ext.total_price if total_ok else None

            cov: dict[str, tuple[str, Source | None]] = {}
            by_id = {c.scope_id: c for c in ext.coverage if c.scope_id in scope_by_id}
            for sid in scope_by_id:
                c = by_id.get(sid)
                if c is None or c.status == "not_addressed":
                    cov[sid] = ("not_addressed", Source(doc=doc.name, locator="no mention found"))
                    continue
                src = verify_source(doc, doc.name, c.locator, c.quote)
                cov[sid] = (c.status if src.verified else "unverified", src)

            # internal contradiction check: exclusion list vs coverage claiming 'included'
            exclusions_out: list[str] = []
            for e in ext.exclusions:
                esrc = verify_source(doc, doc.name, e.locator, e.quote)
                if not esrc.verified:
                    continue
                exclusions_out.append(e.text)
                for sid in e.scope_ids:
                    if sid in cov and cov[sid][0] == "included":
                        findings.append(Finding(
                            id=f"{bid_id}-contradiction-{sid}", kind="internal_contradiction", confidence=0.9, needs_human=True,
                            review_reason="Bid both includes and excludes this item", sources=[cov[sid][1], esrc],
                            summary=f"{vendor}: scope '{scope_by_id[sid].description}' is marked included and also excluded"))
                        cov[sid] = ("partial", esrc)
                    elif sid in cov and cov[sid][0] in {"not_addressed", "unverified"}:
                        cov[sid] = ("excluded", esrc)

            items = []
            for li in ext.line_items:
                s = verify_source(doc, doc.name, li.locator, li.quote)
                if s.verified and (li.amount is None or number_in_text(li.amount, li.quote)):
                    items.append((li, s))
            base_items = [li.amount for li, _ in items if li.amount is not None and not li.is_optional_adder]
            if total and base_items and len(base_items) >= 2 and abs(sum(base_items) - total) / total > 0.005:
                findings.append(Finding(
                    id=f"{bid_id}-arith", kind="arithmetic_mismatch", confidence=0.85, needs_human=True,
                    review_reason="Line items do not add up to the stated total",
                    summary=f"{vendor}: line items sum to {sum(base_items):,.0f} but total is {total:,.0f}",
                    sources=[s for _, s in items[:3]]))

            conds = []
            for c in ext.conditions:
                csrc = verify_source(doc, doc.name, c.locator, c.quote)
                if csrc.verified:
                    conds.append((c, csrc))
                    if c.impact == "high":
                        findings.append(Finding(
                            id=f"{bid_id}-cond-{len(conds)}", kind="high_impact_condition", confidence=0.8, needs_human=False,
                            summary=f"{vendor}: {c.text} ({c.category})", sources=[csrc], data={"category": c.category}))

            bids.append(dict(id=bid_id, doc=doc, ext=ext, vendor=vendor, total=total, cov=cov, items=items, conds=conds, excl=exclusions_out))

        # ---------- gap pricing (vendor adder > peer estimate > unpriced) ----------
        def peer_prices(sid: str, skip: str) -> list[tuple[float, Source, str]]:
            out = []
            for b in bids:
                if b["id"] == skip or b["cov"].get(sid, ("", None))[0] != "included":
                    continue
                for li, s in b["items"]:
                    if li.amount and not li.is_optional_adder and li.scope_ids == [sid]:
                        out.append((li.amount, s, b["vendor"]))
            return out

        for b in bids:
            gaps: list[Gap] = []
            for sid, (status, src) in b["cov"].items():
                sc = scope_by_id[sid]
                if status not in GAP_STATUSES or not sc.required:
                    continue
                own = [(li.amount, s) for li, s in b["items"] if li.is_optional_adder and li.amount and sid in li.scope_ids]
                if own:
                    amt, s = own[0]
                    gaps.append(Gap(scope_id=sid, scope=sc.description, status=status, adder_low=amt, adder_mid=amt, adder_high=amt, basis="vendor_adder", basis_sources=[src, s]))
                    continue
                peers = peer_prices(sid, b["id"])
                if peers:
                    vals = [p[0] for p in peers]
                    if status == "partial":  # vendor already prices part of it: only the shortfall is a gap
                        own_amt = sum(li.amount for li, _ in b["items"] if li.amount and not li.is_optional_adder and li.scope_ids == [sid])
                        vals = [max(0.0, v - own_amt) for v in vals]
                    gaps.append(Gap(scope_id=sid, scope=sc.description, status=status, adder_low=min(vals), adder_mid=_median(vals), adder_high=max(vals), basis="peer_estimate",
                                    basis_sources=[src] + [p[1] for p in peers]))
                else:
                    gaps.append(Gap(scope_id=sid, scope=sc.description, status=status, adder_low=None, adder_mid=None, adder_high=None, basis="unpriced", basis_sources=[src]))
            b["gaps"] = gaps
            if b["total"] is not None:
                priced = [g for g in gaps if g.basis != "unpriced"]
                b["lv"] = (b["total"] + sum(g.adder_low for g in priced), b["total"] + sum(g.adder_mid for g in priced), b["total"] + sum(g.adder_high for g in priced))
                b["lower_bound"] = any(g.basis == "unpriced" for g in gaps)
            else:
                b["lv"], b["lower_bound"] = None, True
            for g in gaps:
                sev_conf = 0.9 if g.basis == "vendor_adder" else 0.75 if g.basis == "peer_estimate" else 0.8
                findings.append(Finding(
                    id=f"{b['id']}-gap-{g.scope_id}", kind="hidden_exclusion" if g.status in {"excluded"} else "scope_gap", confidence=sev_conf,
                    needs_human=g.basis == "unpriced", review_reason="Gap cannot be priced from any bid; get a quote" if g.basis == "unpriced" else None,
                    sources=g.basis_sources[:4],
                    summary=f"{b['vendor']}: '{g.scope}' is {g.status.replace('_', ' ')}"
                            + (f"; estimated adder {g.adder_mid:,.0f} ({g.basis.replace('_', ' ')})" if g.adder_mid is not None else "; adder cannot be estimated"),
                    data={"scope_id": g.scope_id, "adder_low": g.adder_low, "adder_mid": g.adder_mid, "adder_high": g.adder_high, "basis": g.basis}))

            lt = b["ext"].lead_time_weeks
            lt_src = verify_source(b["doc"], b["doc"].name, None, b["ext"].lead_time_quote) if (lt is not None and b["ext"].lead_time_quote) else None
            b["lead"] = lt if (lt_src and lt_src.verified and number_in_text(lt, b["ext"].lead_time_quote or "")) else None
            if lt is not None and b["lead"] is None:
                warnings.append(f"{b['id']}: lead time could not be verified in the document; ignored")
            start = pkg.order_by_date or as_of
            b["delivery"] = start + timedelta(weeks=b["lead"]) if b["lead"] is not None else None
            b["meets"] = (b["delivery"] <= pkg.need_by_date) if (b["delivery"] and pkg.need_by_date) else None

        # ---------- ranking ----------
        headline = sorted([b for b in bids if b["total"] is not None], key=lambda b: b["total"])
        for r, b in enumerate(headline, 1):
            b["h_rank"] = r
        leveled = sorted([b for b in bids if b["lv"] is not None], key=lambda b: (b["lv"][1], b["lower_bound"]))
        for r, b in enumerate(leveled, 1):
            b["l_rank"] = r

        # ---------- recommendation ----------
        reasons, risks, alts = [], [], []
        pool = [b for b in leveled if b["meets"] is not False] or leveled
        rec_bid = pool[0] if pool else None
        conf = 0.9
        if rec_bid is None:
            conf = 0.0
            risks.append("No bid has a verifiable total price")
        else:
            if leveled and pool[0] is not leveled[0]:
                reasons.append(f"{leveled[0]['vendor']} is cheaper after leveling but misses the need-by date")
            if not any(b["meets"] is not False for b in leveled) and pkg.need_by_date:
                risks.append("No bid meets the need-by date")
                conf = min(conf, 0.4)
            lo, mid, hi = rec_bid["lv"]
            reasons.append(f"Lowest leveled price among eligible bids: {mid:,.0f} (range {lo:,.0f}-{hi:,.0f})")
            n_gaps = len(rec_bid["gaps"])
            reasons.append("Covers every required scope item" if n_gaps == 0 else f"{n_gaps} required scope item(s) need confirmation: " + ", ".join(g.scope for g in rec_bid["gaps"]))
            if rec_bid["delivery"]:
                reasons.append(f"Lead time {rec_bid['lead']:g} weeks -> expected delivery {rec_bid['delivery'].isoformat()}" + (f" (need-by {pkg.need_by_date.isoformat()})" if pkg.need_by_date else ""))
            elif pkg.need_by_date:
                risks.append("Lead time not verifiable in the winning bid; delivery date unknown")
                conf = min(conf, 0.6)
            second = next((b for b in pool[1:]), None)
            if second and second["lv"] and hi >= second["lv"][0]:
                risks.append(f"Leveled range overlaps {second['vendor']} ({second['lv'][0]:,.0f}-{second['lv'][2]:,.0f}); price alone does not separate them")
                conf = min(conf, 0.65)
            unpriced = [g for g in rec_bid["gaps"] if g.basis == "unpriced"]
            if unpriced:
                risks.append("Unpriced gaps: " + ", ".join(g.scope for g in unpriced) + " (leveled price is a lower bound)")
                conf -= min(0.3, 0.1 * len(unpriced))
            for c, _ in rec_bid["conds"]:
                if c.impact == "high":
                    risks.append(f"High-impact condition: {c.text}")
                    conf -= 0.05
            if rec_bid["total"] is None:
                conf = min(conf, 0.4)
            for b in pool[1:3]:
                alts.append(f"{b['vendor']}: leveled {b['lv'][1]:,.0f}" + (f", delivery {b['delivery'].isoformat()}" if b["delivery"] else ""))
            vf = [s.verified for b in bids for (_, s) in b["cov"].values() if s.locator != "no mention found"]
            if vf:
                conf *= 0.5 + 0.5 * (sum(vf) / len(vf))
        within = None
        if rec_bid and pkg.budget_usd:
            within = rec_bid["lv"][2] <= pkg.budget_usd
            if rec_bid["lv"][1] > pkg.budget_usd:
                risks.append(f"Leveled price exceeds budget {pkg.budget_usd:,.0f}")
            elif not within:
                risks.append(f"Upper end of leveled range exceeds budget {pkg.budget_usd:,.0f}")
        conf = round(max(0.0, min(conf, 0.97)), 2)

        hand_reasons = [f.review_reason + f" ({f.summary})" for f in findings if f.needs_human and f.review_reason]
        if conf < 0.7:
            hand_reasons.insert(0, f"Recommendation confidence {conf} is below 0.70")
        provisional = bool(hand_reasons)

        rec = AwardRecommendation(
            bid_id=rec_bid["id"] if rec_bid else None, vendor=rec_bid["vendor"] if rec_bid else None,
            leveled_price_mid=round(rec_bid["lv"][1], 2) if rec_bid else None,
            leveled_price_range=(round(rec_bid["lv"][0], 2), round(rec_bid["lv"][2], 2)) if rec_bid else None,
            lead_time_weeks=rec_bid["lead"] if rec_bid else None, expected_delivery=rec_bid["delivery"] if rec_bid else None,
            within_budget=within, provisional=provisional, reasons=reasons, risks=risks, alternatives=alts)

        h_low = headline[0] if headline else None
        note = "Leveling could not be completed."
        if rec_bid and h_low:
            if h_low is rec_bid:
                note = f"The lowest headline bid ({h_low['vendor']}) is also the lowest after leveling."
            else:
                note = (f"Lowest headline bid is {h_low['vendor']} at {h_low['total']:,.0f}, but after pricing the scope it leaves out it levels to "
                        f"{h_low['lv'][1]:,.0f}{' or more' if h_low['lower_bound'] else ''}; recommended is {rec_bid['vendor']}.") if h_low["lv"] else note

        summaries = []
        for b in bids:
            lv = b["lv"]
            summaries.append(BidSummary(
                bid_id=b["id"], vendor=b["vendor"], doc=b["doc"].name, headline_total=b["total"], total_verified=b["total"] is not None,
                lead_time_weeks=b["lead"], validity_days=b["ext"].validity_days, coverage={k: v[0] for k, v in b["cov"].items()}, coverage_sources={k: v[1] for k, v in b["cov"].items() if v[1] is not None and v[1].locator != "no mention found"},
                gaps=b["gaps"], exclusions=b["excl"], conditions=[{"text": c.text, "category": c.category, "impact": c.impact, "source": s.model_dump()} for c, s in b["conds"]],
                leveled_low=round(lv[0], 2) if lv else None, leveled_mid=round(lv[1], 2) if lv else None, leveled_high=round(lv[2], 2) if lv else None,
                leveled_is_lower_bound=b["lower_bound"], expected_delivery=b["delivery"], meets_need_by=b["meets"],
                headline_rank=b.get("h_rank"), leveled_rank=b.get("l_rank")))
        result = BidLevelingResult(package_id=pkg.package_id, scope=scope, bids=summaries, recommendation=rec, leveling_note=note)

    return Envelope[BidLevelingResult](
        specialist=SPECIALIST, status="needs_human" if provisional else "ok", result=result, findings=findings, confidence=conf,
        handoff=Handoff(required=provisional, reasons=hand_reasons[:20],
                        questions=[f"Request a price from {next(b['vendor'] for b in bids if b['id'] == f.id.split('-')[0])} for: {scope_by_id[f.data['scope_id']].description}" for f in findings if f.data.get("basis") == "unpriced"][:10]),
        warnings=warnings, meta=box.get("meta"))
