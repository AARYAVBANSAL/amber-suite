"""Lead time prediction specialist.

Answers: "If I order this equipment today, when will it realistically arrive?"

Method — purely empirical, no unverified priors
------
1. Classify the equipment description into one of ~20 canonical categories
   (token-overlap scoring; no LLM).
2. Load the buyer's completed PO history. Classify each historical order the
   same way, then compute actual lead times (order_date → actual_delivery)
   for all orders in the same category.
3. Build the distribution from empirical data only:
     ≥ 10 orders  → empirical (high confidence)
      1–9 orders  → empirical (confidence scales with n)
        0 orders  → insufficient_data; track POs to build a data-driven estimate
   If a specific vendor is requested, vendor-specific orders are used first,
   then falls back to the full-category pool.
4. Apply explicit overrides: custom fabrication, market conditions.
5. Return dated P20/P50/P80/P95, drivers, assumptions, and —
   when need_by is supplied — an order-by date and risk flag.

No LLM calls. Runs in < 0.1 s.

The system improves as more PO data accumulates. After ~10 completed orders
of a category, the estimate stabilises. With 0 orders it returns
insufficient_data rather than a number from an unverified industry source.
"""
from __future__ import annotations

import os
import re
import tempfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from ..core.conformal import ConformalInterval, conformal_interval, conformal_interval_cqr
from ..core.schemas import DocRef, Envelope, Finding, Handoff, Source
from ..core.tables import read_rows
from ..core.usage import Tracker, run_meta
from .delivery_risk import HIST_FIELDS, PO_FIELDS, _history

SPECIALIST = "lead_time_prediction"

# ---------------------------------------------------------------------------
# Category definitions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Category:
    description: str
    drivers: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)


_CATS: dict[str, _Category] = {
    "switchgear_mv": _Category(
        description="Medium-voltage switchgear / switchboards (5–35 kV)",
        keywords=["switchgear", "switchboard", "medium voltage", "mv switchgear",
                  "5kv", "15kv", "27kv", "35kv", "secondary unit substation", "sus",
                  "primary unit substation", "pus", "metal clad", "metal-clad"],
        drivers=[
            "Custom engineering: each assembly is quote-and-build to order",
            "Medium-voltage breaker availability (Siemens, ABB, Eaton)",
            "Bus bar, relay and instrumentation lead times",
            "Factory high-pot and functional test queue",
        ],
    ),
    "switchgear_lv": _Category(
        description="Low-voltage switchgear / MCCs / LV panelboards (< 1 kV)",
        keywords=["low voltage switchgear", "lv switchgear", "480v switchgear", "600v switchgear",
                  "mcc", "motor control center", "motor control centre",
                  "panelboard", "distribution panel", "mlp", "main lug", "main breaker panel",
                  "switchboard 480", "switchboard 600"],
        drivers=[
            "Molded-case and power breaker availability",
            "Enclosure and bus fabrication queue",
            "UL/NEMA shop drawing and approval cycle",
        ],
    ),
    "transformer_distribution": _Category(
        description="Distribution transformer (< 1,000 kVA)",
        keywords=["distribution transformer", "dry type transformer", "dry-type transformer",
                  "unit substation transformer", "secondary transformer",
                  "transformer", "xfmr", "auto transformer", "autotransformer"],
        drivers=[
            "Core steel and grain-oriented silicon steel availability",
            "Coil winding and impregnation queue",
            "Enclosure fabrication and third-party testing",
        ],
    ),
    "transformer_power": _Category(
        description="Power transformer (≥ 1,000 kVA)",
        keywords=["power transformer", "large transformer", "mvp transformer",
                  "hvdc transformer", "generator step-up", "gsu", "substation transformer",
                  "1000 kva", "1mva", "5mva", "10mva", "20mva"],
        drivers=[
            "Grain-oriented electrical steel (GOES) availability is a key constraint",
            "Specialized winding labor and design engineering",
            "High-voltage bushing and tap-changer delivery",
            "Factory thermal and impulse testing (may require 3rd-party witness)",
            "Specialized heavy-lift shipping logistics",
        ],
    ),
    "ups": _Category(
        description="Uninterruptible power supply (UPS)",
        keywords=["ups", "uninterruptible power", "uninterruptible power supply",
                  "battery backup", "static ups", "online ups", "double conversion"],
        drivers=[
            "Battery module lead times (lithium or VRLA)",
            "Power electronics component availability",
            "Factory burn-in and load test",
        ],
    ),
    "generator_diesel": _Category(
        description="Emergency / standby diesel generator",
        keywords=["generator", "genset", "diesel generator", "emergency generator",
                  "standby generator", "epg", "back-up generator", "backup generator",
                  "diesel gen"],
        drivers=[
            "Engine block and alternator availability",
            "Enclosure / weatherproof housing fabrication",
            "EPA Tier 4 / CARB emissions testing and certification",
            "Automatic transfer switch (if supplied together)",
        ],
    ),
    "generator_gas": _Category(
        description="Natural gas / dual-fuel / microturbine generator",
        keywords=["natural gas generator", "gas generator", "dual fuel generator",
                  "microturbine", "lng generator", "propane generator",
                  "gas genset", "gas turbine generator"],
        drivers=[
            "Gas engine / turbine availability (longer than diesel)",
            "Emissions compliance and air permit requirements",
            "Fuel system integration and testing",
        ],
    ),
    "vfd": _Category(
        description="Variable frequency drive (VFD) / variable speed drive",
        keywords=["vfd", "variable frequency drive", "variable speed drive", "vsd",
                  "adjustable speed drive", "asd", "inverter drive", "ac drive",
                  "motor drive", "frequency converter"],
        drivers=[
            "Power semiconductor (IGBT) availability",
            "Control board component lead times",
            "Factory programming and test for custom configurations",
        ],
    ),
    "motor_standard": _Category(
        description="Electric motor (standard frame, up to ~500 HP)",
        keywords=["motor", "electric motor", "induction motor", "nema motor",
                  "pump motor", "fan motor", "blower motor", "compressor motor",
                  "ie3 motor", "premium efficiency motor"],
        drivers=[
            "Frame size and pole count — stock items ship quickly",
            "Non-standard voltages or frequencies require factory build",
            "ATEX/hazardous-area certification adds time",
        ],
    ),
    "motor_large": _Category(
        description="Large electric motor (> 500 HP / high voltage)",
        keywords=["large motor", "high voltage motor", "mv motor", "medium voltage motor",
                  "wound rotor motor", "synchronous motor", "5000hp", "1000hp", "2000hp",
                  "2300v motor", "4160v motor"],
        drivers=[
            "Custom winding design for voltage and frame",
            "Core lamination and insulation lead times",
            "High-voltage dynamic testing at manufacturer",
        ],
    ),
    "bus_duct": _Category(
        description="Busway / bus duct",
        keywords=["bus duct", "busduct", "busway", "plug-in busway", "feeder busway",
                  "bus bar system", "conductor system"],
        drivers=[
            "Copper / aluminium conductor pricing and availability",
            "Custom lengths and plug-in box configurations",
            "Factory current-cycling and insulation test",
        ],
    ),
    "ats": _Category(
        description="Automatic transfer switch (ATS)",
        keywords=["ats", "automatic transfer switch", "transfer switch", "bypass isolation",
                  "static transfer switch", "sts", "normal-emergency transfer"],
        drivers=[
            "Switching mechanism and control board availability",
            "Custom voltage and ampacity configurations",
            "UL 1008 testing and certification",
        ],
    ),
    "pdu": _Category(
        description="Power distribution unit (PDU) / power whip",
        keywords=["pdu", "power distribution unit", "rack pdu", "power strip", "power whip",
                  "precision power distribution", "empower"],
        drivers=[
            "Outlet and breaker availability",
            "Custom firmware and monitoring options",
        ],
    ),
    "control_panel": _Category(
        description="Custom control panel / automation cabinet",
        keywords=["control panel", "control cabinet", "control enclosure", "plc panel",
                  "automation panel", "mcp", "motor control panel", "jb", "junction box",
                  "instrument panel"],
        drivers=[
            "PLC / HMI hardware availability",
            "Enclosure and DIN rail fabrication",
            "Software development and factory acceptance test (FAT)",
        ],
    ),
    "cable_mv": _Category(
        description="Medium-voltage cable (> 1 kV)",
        keywords=["medium voltage cable", "mv cable", "5kv cable", "15kv cable", "35kv cable",
                  "mv wire", "mv conductor", "xlpe cable", "epr cable"],
        drivers=[
            "Insulation compound availability",
            "Reel fabrication and factory hi-pot test",
            "High-ampacity large conductors require factory scheduling",
        ],
    ),
    "cable_lv": _Category(
        description="Low-voltage wire / cable (< 1 kV)",
        keywords=["cable", "wire", "conductor", "thhn", "xhhw", "mc cable",
                  "low voltage cable", "lv cable", "control cable", "instrumentation cable"],
        drivers=["Copper pricing and availability", "High-volume custom lengths may require mill run"],
    ),
}

_GENERIC_TOKS = frozenset({
    "equipment", "unit", "assembly", "system", "package", "set", "type", "size",
    "phase", "single", "three", "and", "or", "for", "the", "of", "with", "new",
    "indoor", "outdoor", "floor", "wall", "ceiling", "mounted", "mount",
})


def _classify(description: str) -> tuple[str, _Category] | tuple[None, None]:
    """Return (category_key, category) for best keyword match, or (None, None)."""
    desc = description.casefold()
    toks = {t for t in re.findall(r"[a-z0-9]+", desc) if t not in _GENERIC_TOKS and len(t) >= 2}

    best_key, best_score = None, 0.0
    for key, cat in _CATS.items():
        kw_toks = {t for kw in cat.keywords for t in re.findall(r"[a-z0-9]+", kw) if t not in _GENERIC_TOKS and len(t) >= 2}
        # phrase match: each full keyword that appears in the description scores 2
        phrase = sum(2 for kw in cat.keywords if kw.casefold() in desc)
        # token overlap
        overlap = len(toks & kw_toks) / max(1, min(len(toks), len(kw_toks)))
        score = phrase * 1.0 + overlap
        if score > best_score:
            best_score, best_key = score, key

    threshold = 0.5
    if best_score < threshold:
        return None, None
    return best_key, _CATS[best_key]


def _weeks_to_date(order: date, weeks: float) -> date:
    return order + timedelta(days=round(weeks * 7))


# ---------------------------------------------------------------------------
# Public I/O models
# ---------------------------------------------------------------------------

class LeadTimeInput(BaseModel):
    equipment_description: str = Field(
        description="Free-text description of the equipment, e.g. '15 kV medium-voltage switchgear 2000 A'"
    )
    vendor: str | None = Field(default=None, description="Vendor name as it appears in the PO log")
    purchase_orders: DocRef | None = Field(default=None, description="PO log to refine estimate from vendor history")
    vendor_history: DocRef | None = Field(default=None, description="Explicit vendor slip history table")
    need_by: date | None = Field(default=None, description="Project need-by date; used to compute order-by and flag late risk")
    order_date: date | None = Field(default=None, description="Assumed order date; defaults to today")
    custom_fabrication: bool = Field(default=False, description="True for fully custom or non-catalogue items (adds ~30%)")
    market_conditions: Literal["tight", "normal", "loose"] = Field(
        default="normal",
        description="Current market availability: tight (+20%), normal, loose (-15%)",
    )
    voltage_class: Literal["low", "medium", "high"] | None = Field(
        default=None,
        description="Voltage class override: high (>35 kV) adds ~25%. Inferred from description if not set.",
    )
    learner_delivery_csv: str | None = Field(
        default=None,
        description=(
            "Recorded delivery history from OutcomeLearner.delivery_history_csv(vendor) "
            "in vendor_history CSV format. When supplied, these rows are merged with any "
            "vendor_history file so that every recorded delivery automatically updates "
            "the next forecast for that vendor."
        ),
    )


class LeadTimeBand(BaseModel):
    p20_weeks: float
    p50_weeks: float
    p80_weeks: float
    p95_weeks: float
    p20_date: date
    p50_date: date
    p80_date: date
    p95_date: date
    # Empirical interval — present when enough calibration orders exist
    conformal_lo_weeks: float | None = None
    conformal_hi_weeks: float | None = None
    conformal_lo_date: date | None = None
    conformal_hi_date: date | None = None
    conformal_coverage: float | None = None
    conformal_n: int | None = None
    conformal_guarantee: str | None = None


class LeadTimePredictionResult(BaseModel):
    equipment_description: str
    category: str | None
    category_description: str | None
    vendor: str | None
    order_date: date
    estimate: LeadTimeBand
    data_basis: str
    drivers: list[str]
    assumptions: list[str]
    sources: list[str]
    summary: str
    order_by_date: date | None = Field(default=None, description="Latest order date to hit need_by at P80 confidence")
    days_until_order_by: int | None = None
    need_by_risk: Literal["on_track", "at_risk", "too_late", "insufficient_data"] | None = None


# ---------------------------------------------------------------------------
# Empirical distribution from buyer's own PO data
# ---------------------------------------------------------------------------

_AGE_CUTOFF_MONTHS = 18  # orders older than this are excluded from the calibration set


def _actual_lead_times(
    cat_key: str,
    all_rows: list[dict],
    vendor: str | None = None,
    reference_date: date | None = None,
) -> list[float]:
    """Return actual lead times in weeks for completed orders matching cat_key.

    Orders whose *order_date* is older than _AGE_CUTOFF_MONTHS before
    reference_date (default: today) are excluded so that stale market
    conditions do not distort current estimates.

    When an item description is present, it must classify to cat_key.
    When no item is present and a vendor is specified, the row is included
    as vendor-performance data (vendor history files typically lack item columns).
    Without a vendor filter, item-less rows are always skipped.
    """
    from ..core.tables import parse_date

    ref = reference_date or date.today()
    cutoff = ref.replace(year=ref.year - 2, month=ref.month) if ref.month == 2 and ref.day == 29 else \
        date(ref.year - (_AGE_CUTOFF_MONTHS // 12), ref.month - (_AGE_CUTOFF_MONTHS % 12) or 12,
             ref.day) if (ref.month - _AGE_CUTOFF_MONTHS % 12) <= 0 else \
        date(ref.year - (_AGE_CUTOFF_MONTHS // 12) - (1 if ref.month <= _AGE_CUTOFF_MONTHS % 12 else 0),
             (ref.month - _AGE_CUTOFF_MONTHS % 12 - 1) % 12 + 1 if (ref.month - _AGE_CUTOFF_MONTHS % 12) <= 0 else
             ref.month - _AGE_CUTOFF_MONTHS % 12, ref.day)
    # Simpler: subtract approximately 18 months in days
    cutoff = ref - timedelta(days=round(_AGE_CUTOFF_MONTHS * 30.44))

    v = vendor.casefold().strip() if vendor else None
    lead_weeks: list[float] = []
    for r in all_rows:
        if v:
            rv = str(r.get("vendor") or "").casefold().strip()
            if not rv or not (rv == v or v in rv or rv in v):
                continue
        item = str(r.get("item") or "")
        if item:
            row_cat, _ = _classify(item)
            if row_cat != cat_key:
                continue
        elif not v:
            continue  # no item + no vendor filter: nothing to match on
        # else: vendor-matched row with no item — treat as vendor history
        a = parse_date(r.get("actual"))
        o = parse_date(r.get("order_date"))
        if a and o and a > o:
            if o < cutoff:
                continue  # too old — market conditions may have changed
            w = (a - o).days / 7.0
            if w > 0:
                lead_weeks.append(w)
    return lead_weeks


def _empirical_band(lead_weeks: list[float]) -> tuple[float, float, float, float]:
    lt = np.array(lead_weeks)
    return (
        float(np.percentile(lt, 20)),
        float(np.percentile(lt, 50)),
        float(np.percentile(lt, 80)),
        float(np.percentile(lt, 95)),
    )



# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run(inp: LeadTimeInput) -> Envelope[LeadTimePredictionResult]:
    tracker = Tracker()
    warnings: list[str] = []

    with run_meta(SPECIALIST, "none", "none (deterministic)", tracker) as box:
        order_date = inp.order_date or date.today()
        cat_key, cat = _classify(inp.equipment_description)

        if cat is None:
            supported = ", ".join(sorted(_CATS.keys()))
            warnings.append(
                f"Equipment description not recognised. Supported categories: {supported}. "
                "Return this specialist with a more specific description."
            )
            result = LeadTimePredictionResult(
                equipment_description=inp.equipment_description,
                category=None, category_description=None, vendor=inp.vendor,
                order_date=order_date,
                estimate=LeadTimeBand(
                    p20_weeks=0, p50_weeks=0, p80_weeks=0, p95_weeks=0,
                    p20_date=order_date, p50_date=order_date, p80_date=order_date, p95_date=order_date,
                ),
                data_basis="category not recognised",
                drivers=[], assumptions=[], sources=[],
                summary=f"Cannot estimate: equipment category not recognised from '{inp.equipment_description}'.",
                need_by_risk="insufficient_data",
            )
            return Envelope[LeadTimePredictionResult](
                specialist=SPECIALIST, status="needs_human",
                result=result, confidence=0.0,
                handoff=Handoff(required=True, reasons=["Equipment category not recognised; a person must classify it and re-run."]),
                warnings=warnings, meta=box.get("meta"),
            )

        assumptions: list[str] = []

        # --- load PO / history data ---
        prows: list[dict] = []
        hrows: list[dict] = []
        if inp.purchase_orders:
            _, prows, _ = read_rows(inp.purchase_orders, ("po_id", "item", "promised"), PO_FIELDS)
        if inp.vendor_history:
            _, hrows, _ = read_rows(inp.vendor_history, ("vendor",), HIST_FIELDS)

        # merge learner delivery records (automatically updates forecast after each delivery)
        if inp.learner_delivery_csv:
            tf_name = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".csv", delete=False, encoding="utf-8"
                ) as tf:
                    tf.write(inp.learner_delivery_csv)
                    tf_name = tf.name
                _, learner_rows, _ = read_rows(DocRef(path=tf_name), ("vendor",), HIST_FIELDS)
                hrows.extend(learner_rows)
            except (ValueError, FileNotFoundError):
                pass
            finally:
                if tf_name and os.path.exists(tf_name):
                    os.unlink(tf_name)

        all_rows = hrows + prows

        # --- build distribution: empirical only, no unverified industry priors ---
        vendor_weeks = _actual_lead_times(cat_key, all_rows, vendor=inp.vendor) if inp.vendor else []
        category_weeks = _actual_lead_times(cat_key, all_rows)

        # prefer vendor-specific data; fall back to full category pool
        cal_weeks = vendor_weeks if vendor_weeks else category_weeks
        n_data = len(cal_weeks)
        cal_label = f"vendor={inp.vendor}" if vendor_weeks else f"category={cat_key}"

        if n_data == 0:
            result = LeadTimePredictionResult(
                equipment_description=inp.equipment_description,
                category=cat_key,
                category_description=cat.description,
                vendor=inp.vendor,
                order_date=order_date,
                estimate=LeadTimeBand(
                    p20_weeks=0, p50_weeks=0, p80_weeks=0, p95_weeks=0,
                    p20_date=order_date, p50_date=order_date,
                    p80_date=order_date, p95_date=order_date,
                ),
                data_basis="no completed orders found",
                drivers=cat.drivers,
                assumptions=[
                    f"No completed orders for category '{cat_key}' in the PO log "
                    f"(looking within the last {_AGE_CUTOFF_MONTHS} months). "
                    "Record your first completed PO for this category to get a data-driven estimate.",
                ],
                sources=[],
                summary=(
                    f"{cat.description}: cannot estimate — no completed orders in PO history. "
                    "Track completed POs to build a data-driven estimate."
                ),
                need_by_risk="insufficient_data",
            )
            return Envelope[LeadTimePredictionResult](
                specialist=SPECIALIST, status="needs_human",
                result=result, confidence=0.0,
                handoff=Handoff(required=True, reasons=[
                    f"No completed orders for '{cat_key}'. "
                    f"Track completed POs (target: 10+ for a reliable estimate).",
                ]),
                warnings=warnings, meta=box.get("meta"),
            )

        p20, p50, p80, p95 = _empirical_band(cal_weeks)
        data_basis = (
            f"empirical from your data ({cal_label}, n={n_data} completed orders, "
            f"within {_AGE_CUTOFF_MONTHS} months)"
        )
        assumptions.append(f"Distribution basis: {data_basis}")
        if n_data < 10:
            assumptions.append(
                f"Based on {n_data} completed order(s). "
                "Track more POs for a more reliable estimate (target: 10+ orders)."
            )
        if n_data < 3:
            warnings.append(
                f"Only {n_data} completed order(s) for '{cat_key}' "
                f"within the last {_AGE_CUTOFF_MONTHS} months. "
                "This estimate is very approximate. Track more completed POs to improve accuracy."
            )

        # --- explicit override factors ---
        # infer voltage class if not specified
        voltage_class = inp.voltage_class
        if voltage_class is None:
            desc_low = inp.equipment_description.casefold()
            if any(x in desc_low for x in ["35kv", "69kv", "115kv", "138kv", "230kv", "345kv", "high voltage", ">35"]):
                voltage_class = "high"
            elif any(x in desc_low for x in ["480v", "600v", "208v", "low voltage", "lv"]):
                voltage_class = "low"

        mult = 1.0
        adj_notes = []

        if inp.custom_fabrication:
            mult *= 1.30
            adj_notes.append("custom fabrication (+30%)")

        if voltage_class == "high":
            mult *= 1.25
            adj_notes.append("high voltage class (>35 kV) (+25%)")

        market_mult = {"tight": 1.20, "normal": 1.00, "loose": 0.85}[inp.market_conditions]
        if inp.market_conditions != "normal":
            mult *= market_mult
            adj_notes.append(f"market_conditions={inp.market_conditions} ({market_mult:+.0%})")

        if adj_notes:
            assumptions.append("Explicit overrides applied: " + "; ".join(adj_notes))

        p20 *= mult; p50 *= mult; p80 *= mult; p95 *= mult

        # --- build estimate ---
        p20 = max(1.0, p20); p50 = max(p20, p50); p80 = max(p50, p80); p95 = max(p80, p95)

        # Empirical prediction interval
        # n >= 10: CQR (Romano et al. 2019) — asymmetric, better for right-skewed data
        # n < 10:  symmetric split conformal (Angelopoulos & Bates 2022)
        _cal_weeks = cal_weeks
        if len(_cal_weeks) >= 10:
            _ci: ConformalInterval | None = conformal_interval_cqr(
                calibration_lead_weeks=_cal_weeks,
                point_pred_weeks=p50,
                order_date=order_date,
                coverage=0.80,
            )
            # CQR needs more points than symmetric; fall back when n is too small for MAPIE
            if _ci is None:
                _ci = conformal_interval(
                    calibration_lead_weeks=_cal_weeks,
                    point_pred_weeks=p50,
                    order_date=order_date,
                    coverage=0.80,
                )
        else:
            _ci = conformal_interval(
                calibration_lead_weeks=_cal_weeks,
                point_pred_weeks=p50,
                order_date=order_date,
                coverage=0.80,
            )

        band = LeadTimeBand(
            p20_weeks=round(p20, 1), p50_weeks=round(p50, 1),
            p80_weeks=round(p80, 1), p95_weeks=round(p95, 1),
            p20_date=_weeks_to_date(order_date, p20),
            p50_date=_weeks_to_date(order_date, p50),
            p80_date=_weeks_to_date(order_date, p80),
            p95_date=_weeks_to_date(order_date, p95),
            conformal_lo_weeks=_ci.lo_weeks if _ci else None,
            conformal_hi_weeks=_ci.hi_weeks if _ci else None,
            conformal_lo_date=_ci.lo_date if _ci else None,
            conformal_hi_date=_ci.hi_date if _ci else None,
            conformal_coverage=_ci.coverage if _ci else None,
            conformal_n=_ci.n_calibration if _ci else None,
            conformal_guarantee=_ci.guarantee if _ci else None,
        )

        # --- need-by risk ---
        order_by: date | None = None
        days_until: int | None = None
        risk: str | None = None

        if inp.need_by:
            # Order-by: order_by + p80 weeks = need_by → order_by = need_by - p80 days
            order_by = inp.need_by - timedelta(days=round(p80 * 7))
            days_until = (order_by - order_date).days

            if band.p80_date <= inp.need_by:
                risk = "on_track"
            elif band.p50_date <= inp.need_by:
                risk = "at_risk"
            elif order_date > order_by:
                risk = "too_late"
            else:
                risk = "at_risk"

        # --- summary ---
        vendor_str = f" from {inp.vendor}" if inp.vendor else ""
        summary = (
            f"{cat.description}{vendor_str}: "
            f"P50 arrival in {p50:.0f} weeks (range {p20:.0f}–{p80:.0f} wk P20–P80)."
        )
        if order_by:
            if days_until is not None and days_until < 0:
                summary += f" ORDER WINDOW CLOSED: to hit {inp.need_by.isoformat()} at P80 confidence you needed to order {-days_until} day(s) ago."
            elif days_until is not None:
                summary += f" Order by {order_by.isoformat()} ({days_until} day(s) from now) to hit {inp.need_by.isoformat()} at P80 confidence."

        result = LeadTimePredictionResult(
            equipment_description=inp.equipment_description,
            category=cat_key,
            category_description=cat.description,
            vendor=inp.vendor,
            order_date=order_date,
            estimate=band,
            data_basis=data_basis,
            drivers=cat.drivers,
            assumptions=assumptions,
            sources=[],
            summary=summary,
            order_by_date=order_by,
            days_until_order_by=days_until,
            need_by_risk=risk,
        )

        # findings for risky situations
        findings: list[Finding] = []
        if risk in {"too_late", "at_risk"}:
            findings.append(Finding(
                id="lt-need-by",
                kind="lead_time_risk",
                summary=summary,
                confidence=0.7,
                needs_human=risk == "too_late",
                sources=[Source(doc="lead_time_prediction", locator="estimate", quote=summary, verified=True)],
            ))

        handoff_needed = risk in {"too_late", "at_risk"} or cat is None
        reasons: list[str] = []
        if risk == "too_late":
            reasons.append(f"Order window for {inp.need_by.isoformat()} already closed by {-days_until} day(s)")
        if risk == "at_risk":
            reasons.append(f"P80 arrival ({band.p80_date.isoformat()}) is after need-by ({inp.need_by.isoformat()})")

    # Confidence scales with data quality; 0 orders returns early (never reaches here)
    if cat is None:
        conf = 0.0
    elif n_data >= 10:
        conf = 0.85
    elif n_data >= 3:
        conf = 0.50 + (n_data / 10) * 0.35  # 3→0.605, 9→0.815
    else:
        conf = 0.25  # 1–2 orders: very limited data

    return Envelope[LeadTimePredictionResult](
        specialist=SPECIALIST,
        status="needs_human" if handoff_needed else "ok",
        result=result,
        findings=findings,
        confidence=conf,
        handoff=Handoff(required=handoff_needed, reasons=reasons[:10]),
        warnings=warnings,
        meta=box.get("meta"),
    )
