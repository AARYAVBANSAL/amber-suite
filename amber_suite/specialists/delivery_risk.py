"""Schedule and delivery risk specialist.

Deterministic by design (no LLM needed): links POs to schedule activities, forecasts
arrival as a distribution from vendor history, pushes the delay through the schedule
logic to get project-finish impact, and ranks. Assumptions are declared in the output.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, timedelta
from difflib import SequenceMatcher
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from ..core.schemas import DocRef, Envelope, Finding, Handoff, Source
from ..core.tables import parse_date, read_rows
from ..core.usage import Tracker, run_meta

SPECIALIST = "schedule_delivery_risk"
GENERIC = {"install", "installation", "set", "erect", "deliver", "delivery", "procure", "procurement", "receive", "receipt", "and", "of", "the", "for", "ea", "lot", "to", "at", "new", "supply", "fabricate", "fabrication", "submittal", "order", "ship", "test", "testing", "commissioning", "area", "level", "floor"}
USE_RE = re.compile(r"install|\bset\b|erect|energi[sz]|commission|connect|terminat|(?<![-\w])mount\b|rough|hook", re.I)  # 'pad-mount' is a product, not a use
SCHED_FIELDS = ("activity_id", "name", "start", "finish", "predecessors")
PO_FIELDS = ("po_id", "item", "vendor", "order_date", "promised", "eta", "actual", "status", "link_activity", "submittal_status", "quantity")
HIST_FIELDS = ("vendor", "order_date", "promised", "actual", "slip_days")
SUPPLY_RE = re.compile(r"deliver|procure|fabricat|submittal|\border\b|\bship|receiv|release", re.I)


class ProspectiveOrder(BaseModel):
    """An order not yet placed (e.g. the bid-leveling recommendation)."""
    vendor: str
    item: str
    order_date: date
    lead_time_weeks: float
    activity_id: str | None = None
    need_by: date | None = None
    id: str | None = Field(default=None, description="Label shown in output, e.g. 'Bid B2'")
    origin: str = Field(default="prospective order", description="Where this came from, for citation, e.g. 'bid_leveling:B2'")


class DeliveryRiskInput(BaseModel):
    schedule: DocRef
    purchase_orders: DocRef
    vendor_history: DocRef | None = None
    prospective_orders: list[ProspectiveOrder] = Field(default_factory=list)
    as_of: date
    receiving_buffer_days: int = Field(default=7, description="Days between arrival at site/warehouse and use (receiving, inspection, staging)")
    simulations: int = 10000
    seed: int = 7


class Action(BaseModel):
    action: str
    evidence: str


class POForecast(BaseModel):
    po_id: str
    item: str
    vendor: str | None
    status: str | None
    promised: date | None
    eta: date | None
    linked_activity_id: str | None
    linked_activity: str | None
    link_method: str
    link_confidence: float
    need_by: date | None
    arrival_p50: date | None
    arrival_p80: date | None
    arrival_p90: date | None
    p_late: float | None
    p_project_slip: float | None
    mean_project_slip_days: float | None
    p80_project_slip_days: float | None
    risk_tier: Literal["critical", "high", "medium", "low", "unknown", "closed"]
    forecast_basis: str
    confidence: float
    actions: list[Action]
    sources: list[Source]


class DeliveryRiskResult(BaseModel):
    as_of: date
    ranked: list[POForecast]
    unlinked: list[str]
    assumptions: dict[str, Any]
    project_finish_baseline: date | None


# ---- schedule logic ------------------------------------------------------------

class Schedule:
    def __init__(self, rows: list[dict]):
        self.act: dict[str, dict] = {}
        for r in rows:
            aid = str(r["activity_id"]).strip()
            s, f = parse_date(r.get("start")), parse_date(r.get("finish"))
            if not aid or s is None or f is None:
                continue
            self.act[aid] = {"id": aid, "name": str(r.get("name") or aid), "start": s, "finish": f,
                             "preds": self._preds(r.get("predecessors")), "row": r}
        self.succ: dict[str, list[str]] = defaultdict(list)
        for a in self.act.values():
            a["preds"] = [p for p in a["preds"] if p in self.act]
            for p in a["preds"]:
                self.succ[p].append(a["id"])
        self.topo = self._toposort()
        self.baseline_finish = max((a["finish"] for a in self.act.values()), default=None)

    @staticmethod
    def _preds(v: Any) -> list[str]:
        if v in (None, ""):
            return []
        return [m.group(1) for m in re.finditer(r"([A-Za-z0-9_.\-]+?)(?:FS|SS|FF|SF)?(?:[+-]\d+d?)?(?:,|;|$)", str(v).replace(" ", ""))]

    def _toposort(self) -> list[str]:
        indeg = {i: len(a["preds"]) for i, a in self.act.items()}
        q = [i for i, d in indeg.items() if d == 0]
        order = []
        while q:
            n = q.pop()
            order.append(n)
            for s in self.succ[n]:
                indeg[s] -= 1
                if indeg[s] == 0:
                    q.append(s)
        return order if len(order) == len(self.act) else list(self.act)  # cycles: fall back to listed order

    def slip_curve(self, aid: str, max_days: int = 400) -> np.ndarray:
        """project_slip[d] = days the project finish moves if `aid` starts d days late (FS, zero-lag logic)."""
        desc = self._descendants(aid)
        base_finish = self.baseline_finish
        curve = np.zeros(max_days + 1)
        a0 = self.act[aid]
        for d in range(max_days + 1):
            shift: dict[str, int] = {aid: d}
            for n in desc:
                a = self.act[n]
                new_start = max([a["start"]] + [self.act[p]["finish"] + timedelta(days=shift.get(p, 0)) for p in a["preds"]])
                shift[n] = (new_start - a["start"]).days
            new_finish = max(self.act[n]["finish"] + timedelta(days=sh) for n, sh in shift.items())
            curve[d] = max(0, (max(new_finish, base_finish) - base_finish).days)
        return curve

    def _descendants(self, aid: str) -> list[str]:
        seen, stack = set(), [aid]
        while stack:
            for s in self.succ[stack.pop()]:
                if s not in seen:
                    seen.add(s)
                    stack.append(s)
        return [n for n in self.topo if n in seen]


# ---- linking -----------------------------------------------------------------

def _tokens(s: str) -> set[str]:
    toks = {t for t in re.findall(r"[a-z0-9]+", s.casefold()) if t not in GENERIC and len(t) > 1}
    return {t[:-1] if len(t) > 4 and t.endswith("s") and not t.endswith("ss") else t for t in toks}  # transformers ~ transformer


def _score(item: str, name: str) -> float:
    a, b = _tokens(item), _tokens(name)
    if not a or not b:
        return 0.0
    inter = len(a & b)
    overlap, jac = inter / min(len(a), len(b)), inter / len(a | b)
    seq = SequenceMatcher(None, " ".join(sorted(a)), " ".join(sorted(b))).ratio()
    return 0.5 * overlap + 0.3 * jac + 0.2 * seq


def _is_supply(name: str) -> bool:
    return bool(SUPPLY_RE.search(name)) and not USE_RE.search(name)


LINK_MIN = 0.55


def link_activity(item: str, sched: Schedule, explicit: str | None) -> tuple[str | None, str, float, list[str]]:
    """-> (activity_id, method, confidence, candidate ids for a human).

    A PO is needed by the activity that USES the item, so use/other activities are
    preferred over procurement activities of the same name.
    """
    if explicit and str(explicit).strip() in sched.act:
        return str(explicit).strip(), "explicit_id", 0.98, []
    scored = sorted(((_score(item, a["name"]), a["id"]) for a in sched.act.values()), reverse=True)
    cands = [i for sc, i in scored[:3] if sc > 0.2]
    for pool, tag, damp in ((lambda a: not _is_supply(a), "fuzzy_name", 0.9), (_is_supply, "fuzzy_name_supply_activity", 0.55)):
        ranked = [(sc, i) for sc, i in scored if pool(sched.act[i]["name"])]
        if not ranked or ranked[0][0] < LINK_MIN:
            continue
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.05:
            return None, "ambiguous", round(ranked[0][0] * 0.5, 2), cands
        return ranked[0][1], tag, round(min(0.9, ranked[0][0] * damp), 2), []
    return None, "unlinked", 0.0, cands


# ---- forecasting -------------------------------------------------------------

def _history(rows: list[dict]) -> dict[str, list[tuple[str, float | None, float]]]:
    """vendor -> [(kind, lead_days|None, slip_days)]"""
    out: dict[str, list[tuple[str, float | None, float]]] = defaultdict(list)
    for r in rows:
        v = str(r.get("vendor") or "").strip().casefold()
        if not v:
            continue
        p, a, o = parse_date(r.get("promised")), parse_date(r.get("actual")), parse_date(r.get("order_date"))
        if p and a:
            lead = (p - o).days if o and p > o else None
            out[v].append(("hist", float(lead) if lead else None, float((a - p).days)))
        elif r.get("slip_days") not in (None, ""):
            out[v].append(("hist", None, float(r["slip_days"])))
    return out


def _sample_delay(rng: np.random.Generator, n: int, remaining_days: float, vendor: str | None, hist: dict, pooled: list) -> tuple[np.ndarray, str, float]:
    vh = hist.get((vendor or "").casefold(), [])

    def from_hist(h):
        ratios = np.array([s / l for _, l, s in h if l], dtype=float)
        absl = np.array([s for _, l, s in h if not l], dtype=float)
        parts = []
        if len(ratios):
            parts.append(rng.choice(ratios, n) * remaining_days)
        if len(absl):
            parts.append(rng.choice(absl, n))
        pick = rng.random(n) < (len(ratios) / max(1, len(ratios) + len(absl)))
        d = np.where(pick, parts[0], parts[-1]) if len(parts) == 2 else parts[0]
        return d * rng.uniform(0.9, 1.1, n)  # kernel jitter

    if len(vh) >= 5:
        return from_hist(vh), f"vendor history (n={len(vh)})", 0.8 if len(vh) >= 10 else 0.65
    if len(pooled) >= 8:
        return from_hist(pooled), f"pooled history across vendors (n={len(pooled)}); vendor has {len(vh)} record(s)", 0.45
    d = rng.triangular(0.0, 0.05, 0.30, n) * remaining_days
    return d, "generic prior (no usable history)", 0.3


def run(inp: DeliveryRiskInput) -> Envelope[DeliveryRiskResult]:
    tracker = Tracker()
    warnings: list[str] = []
    with run_meta(SPECIALIST, "none", "none (deterministic)", tracker) as box:
        sname, srows, _ = read_rows(inp.schedule, ("activity_id", "name", "start", "finish"), SCHED_FIELDS)
        sched = Schedule(srows)
        pname, prows, pmap = read_rows(inp.purchase_orders, ("po_id", "item", "promised"), PO_FIELDS)
        hist: dict = {}
        pooled: list = []
        if inp.vendor_history:
            _, hrows, _ = read_rows(inp.vendor_history, ("vendor",), HIST_FIELDS)
            hist = _history(hrows)
            pooled = [x for v in hist.values() for x in v]
        else:
            warnings.append("No vendor history supplied: forecasts use a generic prior and carry low confidence")

        rng = np.random.default_rng(inp.seed)
        items: list[dict] = []
        for r in prows:
            items.append(dict(po_id=str(r["po_id"]), item=str(r["item"]), vendor=r.get("vendor"), status=(str(r["status"]).casefold() if r.get("status") else None),
                              order=parse_date(r.get("order_date")), promised=parse_date(r.get("promised")), eta=parse_date(r.get("eta")), actual=parse_date(r.get("actual")),
                              explicit=r.get("link_activity"), submittal=(str(r["submittal_status"]).casefold() if r.get("submittal_status") else None),
                              src=Source(doc=pname, locator=r["_loc"], quote=r["_quote"], verified=True)))
        for i, p in enumerate(inp.prospective_orders, 1):
            items.append(dict(po_id=p.id or f"PROSPECTIVE-{i}", item=p.item, vendor=p.vendor, status="prospective", order=p.order_date,
                              promised=p.order_date + timedelta(weeks=p.lead_time_weeks), eta=None, actual=None, explicit=p.activity_id, submittal=None, need_by=p.need_by,
                              src=Source(doc=p.origin, locator="recommendation", quote=f"{p.vendor}: {p.item}, lead time {p.lead_time_weeks:g} weeks from {p.order_date.isoformat()}", verified=True)))

        curves: dict[str, np.ndarray] = {}
        out: list[POForecast] = []
        unlinked: list[str] = []
        N = inp.simulations
        for it in items:
            aid, method, lconf, cands = link_activity(it["item"], sched, it.get("explicit"))
            act = sched.act.get(aid) if aid else None
            need = it.get("need_by") or ((act["finish"] if method == "fuzzy_name_supply_activity" else act["start"]) if act else None)
            srcs = [it["src"]]
            if act:
                srcs.append(Source(doc=sname, locator=act["row"]["_loc"], quote=act["row"]["_quote"], verified=True))
            actions: list[Action] = []
            tier: str = "unknown"
            arr = {"p50": None, "p80": None, "p90": None}
            p_late = p_slip = mean_slip = p80_slip = None
            basis, conf = "n/a", 0.0

            if it["actual"] or it["status"] in {"delivered", "received", "closed"}:
                tier, basis, conf = "closed", "delivered", 0.95
                a = it["actual"]
                arr = {"p50": a, "p80": a, "p90": a}
                if a and need:
                    p_late = 1.0 if a + timedelta(days=inp.receiving_buffer_days) > need else 0.0
            elif it["promised"] is None and it["eta"] is None:
                warnings.append(f"{it['po_id']}: no promised date or ETA; cannot forecast")
            else:
                base = it["eta"] or it["promised"]
                remaining = max(1.0, (base - inp.as_of).days)
                shipped = it["status"] in {"shipped", "in transit", "in-transit", "intransit"}
                if shipped and it["eta"]:
                    delay = rng.triangular(0, 2, 7, N)
                    basis, bconf = "shipped: ETA + transit prior triangular(0,2,7) days (assumption)", 0.7
                else:
                    delay, basis, bconf = _sample_delay(rng, N, remaining, it["vendor"], hist, pooled)
                arrival = np.maximum(float((base - inp.as_of).days) + delay, 0)  # days after as_of
                days = np.ceil(arrival).astype(int)
                p50, p80, p90 = (inp.as_of + timedelta(days=int(np.percentile(days, q))) for q in (50, 80, 90))
                arr = {"p50": p50, "p80": p80, "p90": p90}
                conf = round(bconf * (lconf if method != "explicit_id" else 1.0) if act else bconf * 0.5, 2)
                if need:
                    lateness = days + inp.receiving_buffer_days - (need - inp.as_of).days  # >0 means too late for need-by
                    p_late = float(np.mean(lateness > 0))
                    if act:
                        if aid not in curves:
                            curves[aid] = sched.slip_curve(aid)
                        cv = curves[aid]
                        slip = cv[np.clip(np.maximum(lateness, 0), 0, len(cv) - 1).astype(int)]
                        p_slip, mean_slip, p80_slip = float(np.mean(slip > 0)), float(np.mean(slip)), float(np.percentile(slip, 80))
                        tier = "critical" if p_slip >= 0.5 else "high" if p_slip >= 0.25 else "medium" if p_late >= 0.5 or p_slip >= 0.1 else "low"
                    else:
                        tier = "high" if p_late >= 0.5 else "medium" if p_late >= 0.25 else "low"
                        warnings.append(f"{it['po_id']}: need-by given but no schedule link; project impact not computed")
                if act is None and not it.get("need_by"):
                    unlinked.append(it["po_id"])
                    tier = "unknown"

                # evidence-based actions
                if tier in {"critical", "high"} and p_late is not None:
                    if not shipped:
                        actions.append(Action(action=f"Get written production status and ship date from {it['vendor']}; escalate to their management if unanswered in 2 business days",
                                              evidence=f"P(late)={p_late:.0%}; basis: {basis}"))
                    if p80_slip and p80_slip >= 7:
                        actions.append(Action(action="Price an expedite or partial shipment, and run product discovery for an in-stock equivalent as a fallback",
                                              evidence=f"80th-percentile project slip {p80_slip:.0f} days"))
                if it["submittal"] and it["submittal"] not in {"approved", "approved as noted", "ar", "a"}:
                    actions.append(Action(action="Close submittal approval; fabrication cannot be released until it is approved", evidence=f"submittal status = '{it['submittal']}'"))
                if tier in {"critical", "high", "medium"} and act:
                    actions.append(Action(action=f"Review resequencing around '{act['name']}' with the superintendent", evidence=f"need-by {need.isoformat()}, forecast P80 arrival {arr['p80'].isoformat()}"))
                if tier == "low":
                    actions.append(Action(action="Monitor; no action needed now", evidence=f"P(late)={p_late:.0%}" if p_late is not None else "low risk"))

            if method in {"unlinked", "ambiguous"} and not it.get("need_by"):
                if it["po_id"] not in unlinked:
                    unlinked.append(it["po_id"])
                actions.append(Action(action=f"Confirm which schedule activity needs this item (candidates: {', '.join(cands) or 'none'})", evidence=f"link method: {method}"))

            out.append(POForecast(
                po_id=it["po_id"], item=it["item"], vendor=it["vendor"], status=it["status"], promised=it["promised"], eta=it["eta"],
                linked_activity_id=aid, linked_activity=act["name"] if act else None, link_method=method, link_confidence=lconf,
                need_by=need, arrival_p50=arr["p50"], arrival_p80=arr["p80"], arrival_p90=arr["p90"],
                p_late=None if p_late is None else round(p_late, 3), p_project_slip=None if p_slip is None else round(p_slip, 3),
                mean_project_slip_days=None if mean_slip is None else round(mean_slip, 1), p80_project_slip_days=None if p80_slip is None else round(p80_slip, 1),
                risk_tier=tier, forecast_basis=basis, confidence=conf, actions=actions, sources=srcs))

        order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "unknown": 4, "closed": 5}
        out.sort(key=lambda f: (order[f.risk_tier], -(f.mean_project_slip_days or 0), -(f.p_late or 0)))

        findings, reasons = [], []
        for f in out:
            if f.risk_tier in {"critical", "high", "medium"}:
                weak_link = f.link_method not in {"explicit_id"} and f.link_confidence < 0.75
                weak_hist = "prior" in f.forecast_basis or "pooled" in f.forecast_basis
                low_ev = f.confidence < 0.5 and (weak_link or weak_hist)
                reason = None
                if low_ev:
                    who = f"{f.po_id} ({f.item}, {f.vendor})"
                    reason = (f"{who}: forecast rests on little vendor history ({f.forecast_basis})" if weak_hist else
                              f"{who}: matched to '{f.linked_activity}' by name only; confirm which schedule activity needs it")
                findings.append(Finding(
                    id=f"risk-{f.po_id}", kind=f"delivery_risk_{f.risk_tier}", confidence=f.confidence, needs_human=low_ev,
                    review_reason=reason, sources=f.sources,
                    summary=f"{f.item} ({f.vendor}): P(late)={f.p_late:.0%}"
                            + (f", {f.p_project_slip:.0%} chance it moves project finish (mean {f.mean_project_slip_days} days)" if f.p_project_slip is not None else "")
                            + f"; P50 arrival {f.arrival_p50}, P80 {f.arrival_p80}",
                    data={"tier": f.risk_tier, "basis": f.forecast_basis}))
                if low_ev:
                    reasons.append(reason)
        for po in unlinked:
            reasons.append(f"{po}: could not link to a schedule activity")
            findings.append(Finding(id=f"link-{po}", kind="unlinked_po", confidence=0.9, needs_human=True, review_reason="PO could not be matched to a schedule activity",
                                    sources=[next(f.sources[0] for f in out if f.po_id == po)], summary=f"{po} has no reliable schedule link"))
        assumptions = {"receiving_buffer_days": inp.receiving_buffer_days, "simulations": N, "seed": inp.seed,
                       "calendar_days": True, "schedule_logic": "finish-to-start, zero lag, durations held constant",
                       "no_history_prior": "delay = triangular(0, 5%, 30%) of remaining lead time",
                       "shipped_transit_prior": "triangular(0, 2, 7) days"}
        result = DeliveryRiskResult(as_of=inp.as_of, ranked=out, unlinked=unlinked, assumptions=assumptions, project_finish_baseline=sched.baseline_finish)

    scored = [f.confidence for f in out if f.risk_tier != "closed"] or [0.0]
    return Envelope[DeliveryRiskResult](
        specialist=SPECIALIST, status="needs_human" if reasons else "ok", result=result, findings=findings,
        confidence=round(sum(scored) / len(scored), 2), handoff=Handoff(required=bool(reasons), reasons=reasons[:25]),
        warnings=warnings, meta=box.get("meta"))
