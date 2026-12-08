"""Package pipeline: bid leveling -> spec compliance -> delivery risk, each feeding the next.

This is the "conductor" for one buying decision. Every step is also available as a
standalone specialist, so Amber can call them individually or call `run_package`.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from .core.entity_resolver import EntityCluster, EntityItem, resolve
from .core.llm import LLMBackend, get_backend
from .core.schemas import DocRef, Envelope, Finding, Handoff, PackageContext, Source
from .core.session import SessionStore
from .core.usage import Tracker, est_cost
from .specialists import bid_leveling as bl
from .specialists import compliance as cp
from .specialists import delivery_risk as dr
from .specialists import lead_time as lt

SPECIALIST = "package_pipeline"


class PackageInput(BaseModel):
    package: PackageContext
    bids: list[DocRef]
    spec: DocRef
    submittals: list[DocRef] = Field(default_factory=list, description="Submittals; set `party` to the vendor name so they can be matched to bids")
    schedule: DocRef
    purchase_orders: DocRef
    vendor_history: DocRef | None = None
    install_activity_id: str | None = Field(default=None, description="Schedule activity that uses the equipment, if known")
    rfq: DocRef | None = Field(default=None, description="Used only to derive scope when package.scope_items is empty")


class Candidate(BaseModel):
    bid_id: str
    vendor: str
    leveled_mid: float | None
    leveled_range: tuple[float, float] | None
    expected_delivery: date | None = Field(description="Order date + the bid's quoted lead time (the vendor's promise)")
    meets_need_by: bool | None = Field(description="Whether the vendor's PROMISE meets need-by; see schedule_class for the forecast")
    compliance: str  # approve | approve_as_noted | revise_and_resubmit | human_review | not_checked
    compliance_open: list[str]
    lead_time_weeks: float | None = None
    leveled_is_lower_bound: bool = False
    p_late: float | None = None
    p_project_slip: float | None = None
    mean_project_slip_days: float | None = None
    p80_project_slip_days: float | None = None
    arrival_p50: date | None = None
    arrival_p80: date | None = None
    risk_tier: str | None = None
    forecast_basis: str | None = None
    compliance_class: Literal["pass", "unknown", "fail"] = "unknown"
    schedule_class: Literal["on_time", "at_risk", "late", "unknown"] = "unknown"
    days_short_p80: int | None = Field(default=None, description="Days the P80 arrival (+ receiving buffer) lands after need-by; what the vendor must recover")
    expected_delay_cost: float | None = None
    risk_adjusted_mid: float | None = Field(default=None, description="leveled_mid + mean project slip x delay_cost_per_day")
    quote_expires_by: date | None = Field(default=None, description="Latest expiry of the price, assuming the quote is dated on or before as_of")
    cautions: list[str] = Field(default_factory=list)


class Option(BaseModel):
    """One way the buyer could go, with what it costs them. Shown when there is no clean pick."""
    labels: list[str]
    bid_id: str
    vendor: str
    leveled_mid: float | None
    p_late: float | None
    mean_project_slip_days: float | None
    compliance: str
    what_you_accept: list[str]


class Disagreement(BaseModel):
    """Two specialists said different things about the same bid; how it was resolved."""
    bid_id: str
    vendor: str
    specialists: list[str]
    says_a: str
    says_b: str
    resolution: str


class VendorRequest(BaseModel):
    """A clarification request ready to send, built only from cited findings (no model writes it)."""
    bid_id: str
    vendor: str
    subject: str
    asks: list[str]
    citations: list[str]
    body: str


class EntityResolutionSummary(BaseModel):
    """Cross-document entity links: same equipment across spec, bids, PO log and schedule."""
    n_items: int
    n_clusters: int
    n_resolved: int
    n_ambiguous: int
    warnings: list[str]
    clusters: list[dict] = Field(default_factory=list, description="Simplified cluster data for display")


class PackageDecision(BaseModel):
    package_id: str
    outcome: Literal["recommend", "conditional", "human_decision", "no_viable_bid"]
    recommended_bid_id: str | None
    recommended_vendor: str | None
    summary: str
    candidates: list[Candidate]
    required_actions: list[str]
    options: list[Option] = Field(default_factory=list)
    tradeoffs: list[str] = Field(default_factory=list, description="Break-even statements: how much a day of delay must cost for the faster bid to be worth it")
    disagreements: list[Disagreement] = Field(default_factory=list)
    vendor_requests: list[VendorRequest] = Field(default_factory=list)
    decision_basis: str = ""
    delay_cost_per_day: float | None = None
    leveling: Envelope[bl.BidLevelingResult]
    compliance: dict[str, Envelope[cp.ComplianceResult]]
    delivery_risk: Envelope[dr.DeliveryRiskResult] | None
    entity_resolution: EntityResolutionSummary | None = Field(
        default=None,
        description="How the same equipment was linked across spec, bids, PO log and schedule",
    )


# thresholds come from EscalationPolicy — change them there, not here
from .agent.escalation import EscalationPolicy as _EscalationPolicy
_DEFAULT_POLICY = _EscalationPolicy()
ON_TIME_P_LATE = _DEFAULT_POLICY.p_late_on_time
AT_RISK_P_LATE = _DEFAULT_POLICY.p_late_at_risk


def _money(x: float | None) -> str:
    return "n/a" if x is None else f"${x:,.0f}"


_GENERIC_VENDOR_WORDS = frozenset({
    "electric", "electrical", "electronics", "construction", "systems", "solutions",
    "industries", "industrial", "incorporated", "company", "corporation", "group",
    "tech", "technology", "technologies", "services", "engineering", "engineers",
    "power", "energy", "controls", "automation", "supply", "suppliers",
})


def _same_vendor(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    na = re.sub(r"\(unverified\)", "", a).casefold().strip()
    nb = re.sub(r"\(unverified\)", "", b).casefold().strip()
    if na == nb or na in nb or nb in na:
        return True
    ka = [w for w in re.findall(r"[a-z0-9]+", na) if len(w) >= 4 and w not in _GENERIC_VENDOR_WORDS][:1]
    kb = [w for w in re.findall(r"[a-z0-9]+", nb) if len(w) >= 4 and w not in _GENERIC_VENDOR_WORDS][:1]
    return bool(ka and kb and ka == kb)


def _match(vendor: str, subs: list[DocRef]) -> DocRef | None:
    """Match a submittal to a bid's vendor: explicit `party`, then filename, then document content."""
    from pathlib import Path as _Path

    from .core.docs import load_document

    v = vendor.replace("(unverified)", "").strip().casefold()
    if not v:
        return None
    for s in subs:
        p = (s.party or "").strip().casefold()
        if p and (p in v or v in p):
            return s
    key = [w for w in re.findall(r"[a-z0-9]+", v) if len(w) >= 4 and w not in _GENERIC_VENDOR_WORDS][:1]
    hits = []
    for s in subs:
        if s.party:
            continue
        # filename check: submittal_harbor.pdf -> "harbor" matches before we open the file
        if s.path and key:
            fname = _Path(s.path).stem.casefold()
            if re.search(rf"\b{re.escape(key[0])}\b", fname):
                hits.append(s)
                continue
        try:
            head = load_document(s).full_text().casefold()[:6000]
        except Exception:  # noqa: BLE001
            continue
        if v in head or (key and re.search(rf"\b{re.escape(key[0])}\b", head)):
            hits.append(s)
    return hits[0] if len(hits) == 1 else None  # ambiguous or none: never guess


def run(inp: PackageInput, llm: LLMBackend | None = None) -> Envelope[PackageDecision]:
    import time

    from .core.runner import RunManifest
    from .specialists.bid_leveling import BidLevelingResult
    from .specialists.compliance import ComplianceResult

    tracker = Tracker()
    llm = llm or get_backend(tracker)
    pkg = inp.package
    t0 = time.perf_counter()
    as_of = pkg.as_of or date.today()

    # Build doc hashes for resume matching (best-effort)
    _doc_hashes: dict[str, str] = {}
    for _doc in [inp.spec] + inp.bids + inp.submittals + ([inp.vendor_history] if inp.vendor_history else []):
        if _doc and _doc.path:
            try:
                from .core.session import SessionStore
                _doc_hashes[_doc.path] = SessionStore.hash_file(_doc.path)
            except OSError:
                pass

    # Find an in-progress run to resume, or start a fresh one (non-fatal)
    _manifest: RunManifest | None = None
    try:
        _model_name = getattr(llm, "model", "") or ""
        _manifest = (RunManifest.resume(pkg.package_id, _doc_hashes, model_name=_model_name)
                     or RunManifest.start(pkg.package_id, _doc_hashes, model_name=_model_name))
    except Exception:  # noqa: BLE001
        pass  # manifest is optional — a failure must never abort a real run

    def _checkpoint(phase: str, result) -> None:
        if _manifest:
            _manifest.checkpoint_phase(phase, result)

    def _load_phase_json(phase: str):
        return _manifest.load_phase_json(phase) if _manifest else None

    # 1. bid leveling
    llm.tracker.current_phase = "bid_leveling"
    _lev_data = _load_phase_json("bid_leveling")
    if _lev_data is not None:
        lev = Envelope[BidLevelingResult].model_validate(_lev_data)
    else:
        lev = bl.run(bl.BidLevelingInput(package=pkg, bids=inp.bids, rfq=inp.rfq), llm)
        _checkpoint("bid_leveling", lev)
    bids = lev.result.bids if lev.result else []
    ranked = sorted([b for b in bids if b.leveled_mid is not None], key=lambda b: b.leveled_mid)
    by_id = {b.bid_id: b for b in ranked}

    # 2. compliance for every bid that has a submittal (parallel)
    llm.tracker.current_phase = "compliance"
    _comp_data = _load_phase_json("compliance")
    comp: dict[str, Envelope[cp.ComplianceResult]] = {}
    if _comp_data is not None:
        comp = {v: Envelope[ComplianceResult].model_validate(e) for v, e in _comp_data.items()}
    else:
        jobs = [(b, _match(b.vendor, inp.submittals)) for b in ranked]
        jobs = [(b, s) for b, s in jobs if s is not None]
        if jobs:
            with ThreadPoolExecutor(max_workers=3) as ex:
                results = list(ex.map(lambda j: cp.run(cp.ComplianceInput(spec=inp.spec, submittal=j[1], package=pkg), llm), jobs))
            comp = {b.vendor: r for (b, _), r in zip(jobs, results)}
        _checkpoint("compliance", comp)

    # 3. candidates, with compliance
    cands: list[Candidate] = []
    for b in ranked:
        ce = comp.get(b.vendor)
        action = ce.result.recommended_action if ce and ce.result else "not_checked"
        open_items = [f"{i.attribute} ({i.status}, {i.severity})" for i in ce.result.items if i.status in {"deviates", "missing"} and i.mandatory] if ce and ce.result else []
        cls = "pass" if action in {"approve", "approve_as_noted"} else "fail" if action in {"revise_and_resubmit", "reject"} else "unknown"
        c = Candidate(bid_id=b.bid_id, vendor=b.vendor, leveled_mid=b.leveled_mid, leveled_range=(b.leveled_low, b.leveled_high), expected_delivery=b.expected_delivery,
                      meets_need_by=b.meets_need_by, compliance=action, compliance_open=open_items, lead_time_weeks=b.lead_time_weeks,
                      leveled_is_lower_bound=b.leveled_is_lower_bound, compliance_class=cls)
        if b.validity_days:
            c.quote_expires_by = as_of + timedelta(days=int(b.validity_days))
        cands.append(c)

    # 4. delivery risk for EVERY bid with a verified lead time (deterministic, ~0.1 s, so no reason to stop at three)
    llm.tracker.current_phase = "delivery_risk"
    start = pkg.order_by_date or as_of
    focus = [c for c in cands if c.lead_time_weeks is not None]
    pros = [dr.ProspectiveOrder(vendor=c.vendor, item=pkg.package_name or "package equipment", order_date=start, lead_time_weeks=c.lead_time_weeks,
                                activity_id=inp.install_activity_id, need_by=pkg.need_by_date, id=f"Bid {c.bid_id}", origin=f"bid_leveling:{c.bid_id}") for c in focus]
    risk = None
    if pros:
        risk = dr.run(dr.DeliveryRiskInput(schedule=inp.schedule, purchase_orders=inp.purchase_orders, vendor_history=inp.vendor_history, prospective_orders=pros, as_of=as_of))
        _checkpoint("delivery_risk", risk)
        by_po = {f.po_id: f for f in risk.result.ranked}
        buffer = risk.result.assumptions.get("receiving_buffer_days", 7)
        for c in focus:
            f = by_po.get(f"Bid {c.bid_id}")
            if f:
                c.p_late, c.p_project_slip, c.mean_project_slip_days, c.p80_project_slip_days = f.p_late, f.p_project_slip, f.mean_project_slip_days, f.p80_project_slip_days
                c.arrival_p50, c.arrival_p80, c.risk_tier, c.forecast_basis = f.arrival_p50, f.arrival_p80, f.risk_tier, f.forecast_basis
                if f.arrival_p80 and pkg.need_by_date:
                    c.days_short_p80 = max(0, (f.arrival_p80 + timedelta(days=buffer) - pkg.need_by_date).days)

    # schedule class: the forecast beats the promise when we have one
    for c in cands:
        if c.p_late is not None:
            c.schedule_class = "on_time" if c.p_late <= ON_TIME_P_LATE else "at_risk" if c.p_late <= AT_RISK_P_LATE else "late"
        elif c.meets_need_by is not None:
            c.schedule_class = "on_time" if c.meets_need_by else "late"
        if pkg.delay_cost_per_day is not None and c.leveled_mid is not None:
            c.expected_delay_cost = round((c.mean_project_slip_days or 0.0) * pkg.delay_cost_per_day, 2)
            c.risk_adjusted_mid = round(c.leveled_mid + c.expected_delay_cost, 2)

    # lead time sanity check: flag promises shorter than industry P20 (runs offline in < 0.01 s)
    _lt_desc = pkg.package_name or (" ".join(pkg.scope_items[:3]) if hasattr(pkg, "scope_items") and pkg.scope_items else "")
    _lt_cautions: dict[str, str] = {}
    if _lt_desc:
        _lt_env = lt.run(lt.LeadTimeInput(equipment_description=_lt_desc, order_date=as_of))
        if _lt_env.result.category is not None:
            _p20 = _lt_env.result.estimate.p20_weeks
            _cat_desc = _lt_env.result.category_description or _lt_env.result.category
            for _c in cands:
                if _c.lead_time_weeks and _c.lead_time_weeks < _p20 * 0.80:
                    _lt_cautions[_c.bid_id] = (
                        f"Delivery promise ({_c.lead_time_weeks:.0f} wk) is more than 20% below the industry P20 "
                        f"({_p20:.0f} wk) for {_cat_desc}. Confirm this is realistic before award."
                    )

    # cautions: vendor exposure on live POs, quote expiry, high-impact commercial/technical terms
    live = [f for f in (risk.result.ranked if risk and risk.result else []) if f.status != "prospective"]
    for c in cands:
        for f in live:
            if _same_vendor(f.vendor, c.vendor) and f.risk_tier in {"critical", "high"}:
                c.cautions.append(f"Same vendor already has {f.po_id} ({f.item}) at {f.risk_tier} risk: P(late) {f.p_late:.0%}"
                                  + (f", linked to '{f.linked_activity}'" if f.linked_activity else "") + ". Awarding this package adds to that exposure.")
        if c.quote_expires_by and pkg.order_by_date and c.quote_expires_by <= pkg.order_by_date:
            c.cautions.append(f"Price is valid {by_id[c.bid_id].validity_days} days, so it lapses by {c.quote_expires_by} at the latest, on or before the planned order date {pkg.order_by_date}.")
        for cond in by_id[c.bid_id].conditions:
            if cond.get("impact") == "high":
                c.cautions.append(f"High-impact term: {cond['text']} ({cond['source']['doc']} {cond['source']['locator']})")
        if c.leveled_is_lower_bound:
            c.cautions.append("Leveled price is a lower bound: at least one gap could not be priced from any bid.")
        if c.bid_id in _lt_cautions:
            c.cautions.append(_lt_cautions[c.bid_id])

    # 5. decision
    use_cost = pkg.delay_cost_per_day is not None
    key = (lambda c: (c.risk_adjusted_mid if c.risk_adjusted_mid is not None else c.leveled_mid, c.leveled_is_lower_bound)) if use_cost else (lambda c: (c.leveled_mid, c.leveled_is_lower_bound))
    basis = (f"Ranked on leveled price + expected delay cost at {_money(pkg.delay_cost_per_day)}/day of project slip." if use_cost
             else "Ranked on leveled price. No delay cost per day was given, so schedule risk is shown as break-even costs instead of being priced in.")
    basis += f" 'On time' means the forecast P(late) is at most {ON_TIME_P_LATE:.0%}; 'at risk' up to {AT_RISK_P_LATE:.0%}."
    viable = sorted([c for c in cands if c.compliance_class != "fail"], key=key)
    actions: list[str] = []
    chosen: Candidate | None = None

    def first(pred) -> Candidate | None:
        return next((c for c in viable if pred(c)), None)

    clean = first(lambda c: c.compliance_class == "pass" and c.schedule_class == "on_time")
    timely = first(lambda c: c.schedule_class == "on_time") or first(lambda c: c.schedule_class == "at_risk")
    if not cands:
        outcome, summary = "no_viable_bid", "No bid had a verifiable total price, so nothing can be recommended."
    elif not viable:
        outcome = "no_viable_bid"
        summary = "Every priced bid fails the specification as submitted. Ask the bidders to resubmit compliant products, or re-bid."
    elif clean:
        chosen = clean
        outcome = "recommend" if not clean.leveled_is_lower_bound and clean.risk_tier not in {"critical", "high"} else "conditional"
        summary = f"{clean.vendor} is the {'lowest risk-adjusted' if use_cost else 'lowest leveled-price'} bid that passes spec compliance and is forecast to arrive on time."
    elif timely:
        chosen, outcome = timely, "conditional"
        bits = []
        if timely.compliance_class == "unknown":
            bits.append("its submittal has not been checked against the spec")
            actions.append(f"Obtain and check the product submittal from {timely.vendor} before award")
        if timely.schedule_class == "at_risk":
            bits.append(f"its forecast still carries a {timely.p_late:.0%} chance of arriving after need-by")
        summary = f"{timely.vendor} is the best bid that is forecast to arrive in time, but " + " and ".join(bits) + "."
    elif use_cost:
        chosen = viable[0]
        outcome = "conditional"
        summary = (f"No bid is forecast to arrive on time. At {_money(pkg.delay_cost_per_day)}/day of delay, {chosen.vendor} has the lowest total of price plus expected delay cost "
                   f"({_money(chosen.risk_adjusted_mid)}), accepting about {chosen.mean_project_slip_days or 0:.0f} days of expected project slip.")
        if chosen.compliance_class == "unknown":
            actions.append(f"Obtain and check the product submittal from {chosen.vendor} before award")
    else:
        outcome = "human_decision"
        cheapest_ok = next((c for c in viable if c.compliance_class == "pass"), None)
        fastest = min([c for c in cands if c.p_late is not None], key=lambda c: (c.p_late, c.mean_project_slip_days or 0, c.compliance_class == "fail"), default=None)
        parts = ["No bid is both spec-compliant and forecast to arrive on time, so this is a trade-off for a person to make."]
        if cheapest_ok:
            parts.append(f"{cheapest_ok.vendor} is the cheapest compliant bid ({_money(cheapest_ok.leveled_mid)}) but is forecast to move the project finish by about "
                         f"{cheapest_ok.mean_project_slip_days or 0:.0f} days on average.")
        if fastest and fastest.compliance_class == "fail":
            parts.append(f"{fastest.vendor} is the most likely to arrive on time (P(late) {fastest.p_late:.0%}) but fails {len(fastest.compliance_open)} mandatory spec requirement(s) as submitted.")
        summary = " ".join(parts)

    # options: the distinct ways to go, each with what the buyer would be accepting
    def accept(c: Candidate) -> list[str]:
        out = []
        if c.compliance_class == "fail":
            out.append(f"Fails the spec as submitted: {'; '.join(c.compliance_open[:4])}{'; ...' if len(c.compliance_open) > 4 else ''}")
        elif c.compliance_class == "unknown":
            out.append("Submittal not checked: spec compliance unknown")
        if c.p_late is not None and c.schedule_class != "on_time":
            out.append(f"{c.p_late:.0%} chance of arriving after need-by; " + (f"expected project slip {c.mean_project_slip_days:.0f} days (P80 {c.p80_project_slip_days or 0:.0f})"
                                                                               if c.mean_project_slip_days is not None else "project impact not computed (no schedule link)"))
        elif c.schedule_class == "late":
            out.append("Vendor's own lead time misses need-by")
        out += [ct for ct in c.cautions if ct.startswith(("Same vendor", "Price is valid", "Leveled price is a lower bound"))]
        return out or ["Nothing material"]

    options: dict[str, Option] = {}

    def add_opt(label: str, c: Candidate | None) -> None:
        if c is None:
            return
        o = options.get(c.bid_id) or Option(labels=[], bid_id=c.bid_id, vendor=c.vendor, leveled_mid=c.leveled_mid, p_late=c.p_late,
                                            mean_project_slip_days=c.mean_project_slip_days, compliance=c.compliance, what_you_accept=accept(c))
        o.labels.append(label)
        options[c.bid_id] = o

    if len(cands) > 1:
        add_opt("Lowest leveled price", min(cands, key=lambda c: c.leveled_mid))
        add_opt("Cheapest compliant", next((c for c in sorted(cands, key=lambda c: c.leveled_mid) if c.compliance_class == "pass"), None))
        timed = [c for c in cands if c.p_late is not None]
        if timed:
            add_opt("Most likely on time", min(timed, key=lambda c: (c.p_late, c.mean_project_slip_days or 0, c.compliance_class == "fail", c.leveled_mid)))
        if use_cost and viable:
            add_opt("Lowest price + delay cost", viable[0])

    # trade-offs: walk the cost/delay frontier. Only bids that are not beaten on BOTH price and expected slip get a break-even;
    # each break-even is between neighbours on the frontier, so 8 bids give at most 7 lines, not 28.
    tradeoffs: list[str] = []
    vt = sorted([c for c in viable if c.mean_project_slip_days is not None and c.leveled_mid is not None], key=lambda c: (c.leveled_mid, c.mean_project_slip_days))
    frontier: list[Candidate] = []
    dominated: list[tuple[Candidate, Candidate]] = []
    for c in vt:
        if frontier and c.mean_project_slip_days >= frontier[-1].mean_project_slip_days - 0.5:
            dominated.append((c, frontier[-1]))
        else:
            frontier.append(c)
    for cheap, dear in zip(frontier, frontier[1:]):
        saved = cheap.mean_project_slip_days - dear.mean_project_slip_days
        extra = dear.leveled_mid - cheap.leveled_mid
        be = extra / saved
        t = (f"{dear.vendor} costs {_money(extra)} more than {cheap.vendor} and cuts expected project slip by {saved:.1f} days: "
             f"worth it only if a day of delay costs more than about {_money(be)}.")
        if use_cost:
            t += f" At your {_money(pkg.delay_cost_per_day)}/day, {'paying for ' + dear.vendor.rstrip('.') + ' is worth it' if pkg.delay_cost_per_day > be else cheap.vendor.rstrip('.') + ' is cheaper overall'}."
        if "unknown" in (dear.compliance_class, cheap.compliance_class):
            t += " (Assumes the unchecked submittal passes.)"
        tradeoffs.append(t)
    if dominated:
        tradeoffs.append("Dominated (cost more and are not forecast to arrive sooner): "
                         + "; ".join(f"{c.vendor} vs {b.vendor}" for c, b in dominated) + ".")

    # a cheaper bid that is also on time but unproven deserves a look before paying the premium
    if outcome == "recommend" and chosen:
        alt = next((c for c in viable if c.bid_id != chosen.bid_id and c.leveled_mid < chosen.leveled_mid and c.schedule_class == "on_time" and c.compliance_class == "unknown"), None)
        if alt:
            gaps_ = [g.scope for g in by_id[alt.bid_id].gaps if g.basis == "unpriced"]
            summary += (f" {alt.vendor} is {_money(chosen.leveled_mid - alt.leveled_mid)} cheaper and also forecast on time, but its submittal has not been checked"
                        + (f" and '{gaps_[0]}' is unpriced" if gaps_ else "") + ": worth asking for both before paying the premium.")
            actions.append(f"{alt.vendor}: request the product submittal" + (" and a price for " + ", ".join(gaps_) if gaps_ else "")
                           + f"; if it passes it saves about {_money(chosen.leveled_mid - alt.leveled_mid)} over {chosen.vendor}")

    # disagreements between specialists, and how each was resolved
    dis: list[Disagreement] = []
    lr = lev.result.recommendation if lev.result else None
    if lr and lr.bid_id:
        lc = next((c for c in cands if c.bid_id == lr.bid_id), None)
        if lc and lc.compliance_class == "fail":
            dis.append(Disagreement(bid_id=lc.bid_id, vendor=lc.vendor, specialists=["bid_leveling", "spec_compliance"],
                                    says_a=f"Bid leveling ranks it first: {_money(lc.leveled_mid)} leveled.",
                                    says_b=f"Compliance finds {len(lc.compliance_open)} mandatory problem(s): {'; '.join(lc.compliance_open[:3])}{'; ...' if len(lc.compliance_open) > 3 else ''}.",
                                    resolution="Compliance wins. A bid that fails mandatory spec requirements is never recommended on price."))
    for c in cands:
        if c.meets_need_by and c.schedule_class == "late":
            dis.append(Disagreement(bid_id=c.bid_id, vendor=c.vendor, specialists=["bid_leveling", "delivery_risk"],
                                    says_a=f"Quoted lead time of {c.lead_time_weeks:g} weeks lands on {c.expected_delivery}, before need-by {pkg.need_by_date}.",
                                    says_b=f"This vendor's delivery history puts P50 arrival at {c.arrival_p50} and P80 at {c.arrival_p80}: P(late) {c.p_late:.0%} ({c.forecast_basis}).",
                                    resolution="The forecast wins over the promise, because it is based on what this vendor actually delivered before. Ask the vendor for a committed date."))
        if c.meets_need_by is False and c.schedule_class == "on_time":
            dis.append(Disagreement(bid_id=c.bid_id, vendor=c.vendor, specialists=["bid_leveling", "delivery_risk"],
                                    says_a=f"Quoted lead time lands on {c.expected_delivery}, after need-by {pkg.need_by_date}.",
                                    says_b=f"Vendor history suggests it usually beats its quote (P(late) {c.p_late:.0%}).",
                                    resolution="Treated as at risk: a quote that misses need-by on paper is not relied on to arrive early. Ask for a committed date."))
            c.schedule_class = "at_risk"

    # per-bid actions
    for c in cands:
        if c.compliance_class == "fail":
            actions.append(f"{c.vendor}: do not award as submitted; open items: " + "; ".join(c.compliance_open[:6]))
        if c.days_short_p80 and c.schedule_class in {"late", "at_risk"} and c.bid_id == (chosen.bid_id if chosen else None):
            actions.append(f"{c.vendor}: needs to recover about {c.days_short_p80} days to be on site by need-by with 80% confidence; get a committed ship date and price an expedite")
        if c.meets_need_by is False and (outcome != "recommend" or (chosen and c.bid_id == chosen.bid_id)):
            actions.append(f"{c.vendor}: quoted delivery {c.expected_delivery} is after need-by {pkg.need_by_date}; ask about expedite or partial release")
    if chosen:
        for ct in chosen.cautions:
            if ct.startswith("Same vendor") or ct.startswith("Price is valid"):
                actions.append(f"{chosen.vendor}: {ct}")
        if chosen.risk_tier in {"critical", "high"}:
            actions.append(f"{chosen.vendor}: delivery history suggests a {chosen.p_late:.0%} chance of arriving after need-by; agree a recovery plan before award")

    if outcome == "human_decision" and not use_cost:
        actions.append("Give the cost of one day of project delay (delay_cost_per_day) and the suite will rank the bids on price plus expected delay cost")
    requests = _vendor_requests(pkg, cands, by_id, comp, inp)

    raw_reasons = lev.handoff.reasons + [r for e in comp.values() for r in e.handoff.reasons] + (risk.handoff.reasons if risk else [])
    link_reasons = [r for r in raw_reasons if "by name only" in r]
    handoff_reasons = list(dict.fromkeys(r for r in raw_reasons if "by name only" not in r))
    if link_reasons:  # one question, not one per bid
        m = re.search(r"matched to '([^']+)'", link_reasons[0])
        if m and m.group(1) != "None":
            handoff_reasons.append(
                f"The package was matched to schedule activity '{m.group(1)}' by name only; confirm which activity needs it (or pass install_activity_id)")
    # confidence is about the CHOSEN bid's evidence, not about other bids
    if chosen:
        lr_ = lev.result.recommendation if lev.result else None
        if lr_ and lr_.bid_id == chosen.bid_id:
            c_lev = lev.confidence
        else:
            srcs = list(by_id[chosen.bid_id].coverage_sources.values())
            c_lev = 0.9 * (sum(x.verified for x in srcs) / len(srcs) if srcs else 0.5) - (0.15 if chosen.leveled_is_lower_bound else 0.0)
        f_ = next((f for f in (risk.result.ranked if risk and risk.result else []) if f.po_id == f"Bid {chosen.bid_id}"), None)
        confs = [c_lev] + ([comp[chosen.vendor].confidence] if chosen.vendor in comp else [0.6]) + ([f_.confidence] if f_ else [0.5])
    else:
        confs = [lev.confidence] + ([risk.confidence] if risk else [])
    conf = round(max(0.0, min(confs)), 2)
    if outcome == "human_decision":
        conf = min(conf, 0.5)
    if outcome == "recommend" and conf < _DEFAULT_POLICY.auto_recommend_threshold:
        outcome = "conditional"
        summary += f" Confidence in the supporting evidence is {conf}, so confirm before award."
    if outcome in {"conditional", "human_decision", "no_viable_bid"}:
        handoff_reasons.insert(0, f"Pipeline outcome is '{outcome}': {summary}")
    for d_ in dis:
        handoff_reasons.append(f"Specialists disagreed on {d_.vendor} ({' vs '.join(d_.specialists)}): {d_.resolution}")
    questions = list(lev.handoff.questions)
    if outcome == "human_decision" and not use_cost:
        questions.insert(0, "What does one day of project-finish delay cost (liquidated damages plus extended general conditions)?")

    # Entity resolution: link same equipment across spec, bids, PO log and schedule
    _er_items: list[EntityItem] = []
    for si in pkg.scope_items:
        _er_items.append(EntityItem(id=f"spec::{si.id}", source="spec", text=si.description))
    for b in bids:
        for it in getattr(b, "line_items", []) or []:
            desc = getattr(it, "description", "") or getattr(it, "scope", "") or ""
            if desc:
                _er_items.append(EntityItem(id=f"{b.bid_id}::{it.scope_id if hasattr(it, 'scope_id') else desc[:30]}", source=f"bid_{b.bid_id}", text=desc))
        # Also add the bid-level description
        _er_items.append(EntityItem(id=f"{b.bid_id}::bid", source=f"bid_{b.bid_id}", text=b.vendor + " " + (pkg.package_name or "")))
    _er_result = None
    if len(_er_items) >= 2:
        try:
            _er_result = resolve(_er_items)
            _er_summary = EntityResolutionSummary(
                n_items=len(_er_items),
                n_clusters=len(_er_result.clusters),
                n_resolved=_er_result.n_resolved,
                n_ambiguous=_er_result.n_ambiguous,
                warnings=_er_result.warnings,
                clusters=[
                    {
                        "id": c.canonical_id,
                        "category": c.category,
                        "confidence": c.confidence,
                        "needs_human": c.needs_human,
                        "items": [{"source": it.source, "text": it.raw} for it in c.items],
                        "reasons": c.reasons,
                    }
                    for c in _er_result.clusters if len(c.items) > 1
                ],
            )
        except Exception:
            _er_summary = None
    else:
        _er_summary = None

    decision = PackageDecision(package_id=pkg.package_id, outcome=outcome, recommended_bid_id=chosen.bid_id if chosen else None, recommended_vendor=chosen.vendor if chosen else None,
                               summary=summary, candidates=cands, required_actions=list(dict.fromkeys(actions)), options=list(options.values()), tradeoffs=tradeoffs,
                               disagreements=dis, vendor_requests=requests, decision_basis=basis, delay_cost_per_day=pkg.delay_cost_per_day, leveling=lev, compliance=comp, delivery_risk=risk,
                               entity_resolution=_er_summary)
    llm.tracker.current_phase = "decision"
    u = llm.tracker.usage
    _spans = [s.as_dict() for s in llm.tracker.spans]
    from .core.schemas import RunMeta
    meta = RunMeta(specialist=SPECIALIST, backend=llm.name, model=llm.model, llm_calls=u.calls, input_tokens=u.input_tokens, output_tokens=u.output_tokens, cache_hits=u.cache_hits,
                   latency_s=round(time.perf_counter() - t0, 2), est_cost_usd=est_cost(u.input_tokens, u.output_tokens),
                   spans=_spans)
    findings = [Finding(id="decision", kind="package_decision", summary=summary, confidence=conf, needs_human=outcome != "recommend", sources=[], data={"outcome": outcome})]
    for d_ in dis:
        findings.append(Finding(id=f"disagree-{d_.bid_id}-{d_.specialists[1]}", kind="specialist_disagreement", confidence=0.9, needs_human=True,
                                review_reason=d_.resolution, summary=f"{d_.vendor}: {d_.says_a} BUT {d_.says_b}", sources=[], data={"specialists": d_.specialists}))
    for c in cands:
        for ct in c.cautions:
            if ct.startswith("Same vendor"):
                findings.append(Finding(id=f"exposure-{c.bid_id}", kind="vendor_exposure", confidence=0.85, summary=f"{c.vendor}: {ct}",
                                        sources=[s for f in live if _same_vendor(f.vendor, c.vendor) for s in f.sources[:1]]))
            elif ct.startswith("Price is valid"):
                src = next((cd["source"] for cd in by_id[c.bid_id].conditions if "valid" in cd["text"].casefold()), None)
                findings.append(Finding(id=f"expiry-{c.bid_id}", kind="quote_expiry", confidence=0.7, summary=f"{c.vendor}: {ct}",
                                        sources=[Source(**src)] if src else [], needs_human=False))
    findings += lev.findings + [f for e in comp.values() for f in e.findings] + (risk.findings if risk else [])
    _env = Envelope[PackageDecision](specialist=SPECIALIST, status="ok" if outcome == "recommend" and not handoff_reasons else "needs_human", result=decision, findings=findings,
                                     confidence=conf, handoff=Handoff(required=bool(handoff_reasons), reasons=handoff_reasons[:30], questions=questions[:12]),
                                     warnings=lev.warnings + [w for e in comp.values() for w in e.warnings] + (risk.warnings if risk else []), meta=meta)

    # Session logging — append-only event log for change detection on re-runs
    # Non-fatal: a session write failure must never abort a real procurement run.
    try:
        _sid = f"{pkg.project_id}.{pkg.package_id}"
        _store = SessionStore()
        _store.log_run(_sid, outcome=outcome, recommended_vendor=chosen.vendor if chosen else None,
                       summary=summary[:200], doc_hashes=_doc_hashes, confidence=conf)
    except Exception:  # noqa: BLE001
        pass  # session logging is optional

    # Complete the run manifest (non-fatal)
    try:
        if _manifest:
            _manifest.complete(_spans)
    except Exception:  # noqa: BLE001
        pass

    return _env


def _vendor_requests(pkg: PackageContext, cands: list[Candidate], by_id: dict, comp: dict, inp: PackageInput) -> list[VendorRequest]:
    """Clarification emails built from cited findings only. Peer prices and our internal forecast are never disclosed."""
    out: list[VendorRequest] = []
    name = pkg.package_name or pkg.package_id
    spec_name = inp.spec.name or (inp.spec.path and inp.spec.path.rsplit("/", 1)[-1]) or "the specification"
    for c in cands:
        b = by_id[c.bid_id]
        asks: list[str] = []
        cites: list[str] = []
        for g in b.gaps:
            s = g.basis_sources[0] if g.basis_sources else None
            word = "excludes" if g.status == "excluded" else "only partly covers" if g.status == "partial" else "does not mention"
            asks.append(f"Your quotation {word} '{g.scope}'. Please confirm a firm price to include it in full" + (" (or confirm the adder you quoted)" if g.basis == "vendor_adder" else "") + ".")
            if s:
                cites.append(f"{s.doc} {s.locator}" + (f': "{s.quote}"' if s.quote else ""))
        ce = comp.get(c.vendor)
        if ce and ce.result:
            for i in ce.result.items:
                if i.mandatory and i.status in {"deviates", "missing", "unclear"}:
                    got = f"your submittal shows {i.provided}" if i.provided else "your submittal does not address it"
                    asks.append(f"Spec {i.clause} says \"{i.requirement_text.strip().rstrip('.')}\"; {got}. Can you provide a compliant product, and what is the effect on price and lead time?")
                    cites.append(f"{i.spec_source.doc} {i.spec_source.locator}: \"{i.spec_source.quote}\"" + (f" / {i.submittal_source.doc} {i.submittal_source.locator}" if i.submittal_source else ""))
        elif c.compliance == "not_checked":
            asks.append(f"Please send product data / submittal for review against {spec_name} before award.")
        if pkg.need_by_date and c.schedule_class in {"late", "at_risk"}:
            asks.append(f"We need the equipment on site by {pkg.need_by_date}. Please give a committed ship date for an order released {pkg.order_by_date or pkg.as_of}, your current shop load, and the cost to expedite if needed.")
        if c.quote_expires_by and pkg.order_by_date and c.quote_expires_by <= pkg.order_by_date + timedelta(days=30):
            asks.append(f"Please extend price validity to at least {pkg.order_by_date + timedelta(days=45)} so the review can finish before release.")
        for cond in b.conditions:
            if cond.get("impact") == "high" and cond.get("category") == "commercial" and "valid" not in cond["text"].casefold():
                asks.append(f"Please clarify or cap this term: {cond['text']}.")
                cites.append(f"{cond['source']['doc']} {cond['source']['locator']}: \"{cond['source']['quote']}\"")
        if not asks:
            continue
        asks = list(dict.fromkeys(asks))
        vendor = c.vendor.replace(" (unverified)", "")
        body = "\n".join([f"Hello {vendor} team,", "",
                          f"Thank you for your proposal for {name} ({pkg.package_id}). Before we can finish our evaluation, please respond to the following:", ""]
                         + [f"{n}. {a}" for n, a in enumerate(asks, 1)]
                         + ["", "A written reply by return would help us keep to our award date.", "", "Regards,", "[Your name]"])
        out.append(VendorRequest(bid_id=c.bid_id, vendor=vendor, subject=f"{name}: clarifications before award ({pkg.package_id})", asks=asks, citations=list(dict.fromkeys(cites)), body=body))
    return out


def render_report(env: Envelope[PackageDecision]) -> str:
    d = env.result
    L = [f"# Package decision: {d.package_id}", "", f"**Outcome: {d.outcome.replace('_', ' ')}** (confidence {env.confidence})", "", d.summary, "", f"_{d.decision_basis}_", ""]
    if d.leveling.result:
        lr = d.leveling.result
        L += [lr.leveling_note.split("; recommended is")[0] + ".", ""]
        if lr.recommendation.vendor and lr.recommendation.vendor != d.recommended_vendor:
            L += [f"Price alone favoured {lr.recommendation.vendor}; compliance and delivery checks changed the pick.", ""]
    L += ["## Candidates (by leveled price)", "", "| Bid | Vendor | Leveled price (range) | Quoted delivery | Forecast P50 / P80 | P(late) | Exp. slip | Compliance |", "|---|---|---|---|---|---|---|---|"]
    for c in d.candidates:
        rng = f"{c.leveled_mid:,.0f} ({c.leveled_range[0]:,.0f}-{c.leveled_range[1]:,.0f})" if c.leveled_mid else "n/a"
        pl_ = f"{c.p_late:.0%} ({c.schedule_class.replace('_', ' ')})" if c.p_late is not None else c.schedule_class
        sl = f"{c.mean_project_slip_days:.0f} d" if c.mean_project_slip_days is not None else "n/a"
        L.append(f"| {c.bid_id} | {c.vendor} | {rng} | {c.expected_delivery or 'n/a'} | {c.arrival_p50 or 'n/a'} / {c.arrival_p80 or 'n/a'} | {pl_} | {sl} | {c.compliance.replace('_', ' ')} |")
    if d.options:
        L += ["", "## Options", ""]
        for o in d.options:
            L.append(f"- **{o.vendor}** ({', '.join(o.labels)}), {_money(o.leveled_mid)}: you accept " + "; ".join(o.what_you_accept))
    if d.tradeoffs:
        L += ["", "## Trade-offs", ""] + [f"- {t}" for t in d.tradeoffs]
    if d.disagreements:
        L += ["", "## Where the specialists disagreed", ""]
        for x in d.disagreements:
            L.append(f"- **{x.vendor}** ({' vs '.join(x.specialists)}): {x.says_a} / {x.says_b} -> {x.resolution}")
    if d.required_actions:
        L += ["", "## Actions before award", ""] + [f"- {a}" for a in d.required_actions]
    if env.handoff.required:
        L += ["", "## Needs a human", ""] + [f"- {r}" for r in env.handoff.reasons]
        if env.handoff.questions:
            L += ["", "Questions:"] + [f"- {q}" for q in env.handoff.questions]
    if d.vendor_requests:
        L += ["", "## Vendor clarification requests (ready to send)", ""]
        for r in d.vendor_requests:
            L += [f"### {r.vendor}: {len(r.asks)} question(s)", "", f"Subject: {r.subject}", "", "```", r.body, "```", ""]
    L += ["", "## Evidence", ""]
    for f in env.findings[1:]:
        srcs = "; ".join(f"{s.doc} {s.locator}" + ("" if s.verified else " (UNVERIFIED)") for s in f.sources[:3])
        L.append(f"- [{f.kind}] {f.summary} _(conf {f.confidence}; {srcs})_")
    if env.meta:
        m = env.meta
        L += ["", f"_Run: {m.llm_calls} LLM calls, {m.input_tokens} in / {m.output_tokens} out tokens, {m.latency_s}s, model {m.model}, est. cost {m.est_cost_usd if m.est_cost_usd is not None else 'set AMBER_PRICE_* to compute'}_"]
    return "\n".join(L)
