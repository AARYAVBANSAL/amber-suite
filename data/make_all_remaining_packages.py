"""Creates five remaining synthetic sample packages (UPS, MCC, Busway, VFD, ATS).

Split:
  Calibration:  sample_ups, sample_mcc, sample_busway
  Held-out:     sample_vfd, sample_ats  (never use for tuning)

Planted traps per package:
  UPS       — Grove arithmetic mismatch; Highland 10-day validity
  MCC       — Kestrel quotes 42 kAIC (spec 65 kAIC) → compliance fail; Meridian FOB factory
  Busway    — Oakwood arithmetic mismatch; Ridgeline 10-day validity
  VFD       — Sunridge excludes bypass switches; Timberline arithmetic mismatch
  ATS       — Westgate quotes 3000 A (spec 4000 A) → compliance fail; Xerxes NEMA 1 vs NEMA 3R
"""
from __future__ import annotations
import csv
import json
from datetime import date
from pathlib import Path

from openpyxl import Workbook

REPO = Path(__file__).parent.parent
DATA = Path(__file__).parent
FOOT = "SYNTHETIC SAMPLE DOCUMENT - fictional company and data, created for the Kaya AI Grand Challenge."
D = date.fromisoformat


def txt(out: Path, name: str, content: str) -> None:
    (out / name).write_text(content.strip() + "\n", encoding="utf-8")


def xlsx_history(out: Path, rows: list[tuple]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(("Vendor", "PO", "Order Date", "Promised Delivery", "Actual Delivery"))
    for r in rows:
        ws.append(r)
    wb.save(out / "vendor_history.xlsx")


def xlsx_pos(out: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(("PO Number", "Activity ID", "Item", "Vendor", "Order Date", "Promised Delivery", "Status", "Submittal Status"))
    wb.save(out / "purchase_orders.xlsx")


def csv_sched(out: Path, rows: list[tuple]) -> None:
    with open(out / "schedule.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(("Activity ID", "Activity Name", "Start", "Finish", "Predecessors"))
        for r in rows:
            w.writerow(r)


def _generate_spec_txt(pkg_name: str, scope: list, spec_reqs: list) -> str:
    """Auto-generate a minimal spec document from spec requirements (verbatim quotes preserved)."""
    scope_lines = "\n".join(f"      {s['id']}: {s['description']}" for s in scope)
    # Group requirements by clause for a structured layout
    by_clause: dict[str, list[dict]] = {}
    for r in spec_reqs:
        by_clause.setdefault(r["clause"], []).append(r)
    req_lines = []
    prev_part = None
    for clause, reqs in by_clause.items():
        part = clause.split(".")[0]  # "2.1.A" → "2"
        if part != prev_part:
            req_lines.append(f"\nPART {part} — SPECIFICATIONS\n")
            prev_part = part
        for r in reqs:
            req_lines.append(f"{clause}  {r['quote']}")
    reqs_text = "\n".join(req_lines)
    return f"""Section — {pkg_name}
Specification

PART 1 — GENERAL

1.1 SCOPE
This section specifies a complete {pkg_name.lower()} system.
All equipment shall be new and shall conform to this specification.
Refer to scope items for required deliverables:
{scope_lines}

{reqs_text}

{FOOT}"""


def write_package(out: Path, pkg: dict, scope: list, bids: dict, spec_reqs: list,
                  submittal_claims: dict, leveled_mid: dict, leveled_rank: list,
                  arith_mismatch: list | None = None, internal_contra: list | None = None,
                  lower_bound: list | None = None,
                  expected_extra: dict | None = None) -> None:
    out.mkdir(exist_ok=True)

    # Package metadata
    (out / "package.json").write_text(json.dumps(pkg, indent=2), encoding="utf-8")

    # Spec file (auto-generated from spec requirements to ensure verbatim quotes are present)
    spec_name = f"spec_{pkg['package_id'].replace('-', '_').lower()}.txt"
    txt(out, spec_name, _generate_spec_txt(pkg["package_name"], scope, spec_reqs))

    # Build bid text documents
    for fname, b in bids.items():
        items_text = "\n".join(f"  {desc}: USD {amt:,}" for _, desc, amt in b["lines"])
        adder_text = ""
        if b.get("adders"):
            adder_text = "OPTIONAL ADDERS\n" + "\n".join(f"  {t}" for _, _, t in b["adders"])
        notes_text = "\n".join(b.get("notes2", []))
        content = f"""{b['vendor']} — {b['ref']}

{b['vendor']} {b['intro']}.

PROPOSAL SUMMARY

{items_text}

TOTAL LUMP SUM PRICE (base scope): USD {b['total']:,}

Lead time: {b['lead']} weeks from release for fabrication.

{adder_text}

TERMS AND CONDITIONS
{notes_text}
{FOOT}"""
        txt(out, fname, content)

    # Submittals
    for fname, s in b_submittals(bids, submittal_claims).items():
        txt(out, fname, s)

    # Ground truth
    bids_gt = {}
    for fname, b in bids.items():
        excl_set = set(b.get("excluded", []))
        adder_map = {sid: (amt, t) for sid, amt, t in (b.get("adders") or [])}
        scope_in_lines = {sid for sid, _, _ in b["lines"]}
        cov = []
        for s in scope:
            sid = s["id"]
            if sid in scope_in_lines and sid not in excl_set:
                line_desc = next(desc for s2, desc, _ in b["lines"] if s2 == sid)
                cov.append({"scope_id": sid, "status": "included", "quote": line_desc})
            elif sid in adder_map:
                _, t = adder_map[sid]
                cov.append({"scope_id": sid, "status": "excluded", "quote": t})
            elif sid in excl_set:
                note = next((n for n in b.get("notes2", []) if sid in str(b.get("excl_hints", {}).get(sid, ""))), f"{s['description']} excluded from this proposal.")
                cov.append({"scope_id": sid, "status": "excluded", "quote": b.get("excl_hints", {}).get(sid, f"{s['description']} is excluded.")})
            else:
                cov.append({"scope_id": sid, "status": "excluded", "quote": f"{s['description']} not included."})

        excl_list = []
        for sid in excl_set:
            hint = b.get("excl_hints", {}).get(sid, f"{next((s['description'] for s in scope if s['id'] == sid), sid)} excluded.")
            excl_list.append({"text": hint, "scope_ids": [sid], "quote": hint, "locator": "p.1"})
        # Also add adder-excluded items
        for sid, (_, t) in adder_map.items():
            if sid not in excl_set:
                excl_list.append({"text": t, "scope_ids": [sid], "quote": t, "locator": "p.1"})

        line_items = [
            {"description": desc, "amount": amt, "scope_ids": [sid], "is_optional_adder": False,
             "quote": f"{desc}: USD {amt:,}", "locator": "p.1"}
            for sid, desc, amt in b["lines"]
        ]
        for sid, amt, t in (b.get("adders") or []):
            line_items.append({"description": t, "amount": amt, "scope_ids": [sid], "is_optional_adder": True,
                                "quote": t, "locator": "p.1"})

        conds = []
        for c in b.get("conditions", []):
            conds.append(c)

        bids_gt[fname] = {
            "vendor_name": b["vendor"],
            "vendor_name_quote": f"{b['vendor']} {b['intro']}.",
            "total_price": b["total"],
            "total_quote": f"TOTAL LUMP SUM PRICE (base scope): USD {b['total']:,}",
            "lead_time_weeks": b["lead"],
            "lead_time_quote": f"Lead time: {b['lead']} weeks from release for fabrication.",
            "validity_days": b["validity"],
            "line_items": line_items,
            "coverage": cov,
            "exclusions": excl_list,
            "conditions": conds,
        }

    expected = {
        "headline_rank": sorted(bids.keys(), key=lambda f: bids[f]["total"]),
        "leveled_mid": leveled_mid,
        "leveled_rank": leveled_rank,
    }
    if arith_mismatch:
        expected["arithmetic_mismatch"] = arith_mismatch
    if internal_contra:
        expected["internal_contradiction"] = internal_contra
    if lower_bound:
        expected["lower_bound"] = lower_bound
    if expected_extra:
        expected.update(expected_extra)

    gt = {
        "scope": scope,
        "bids": bids_gt,
        "spec_requirements": spec_reqs,
        "submittal_claims": submittal_claims,
        "expected": expected,
    }
    (out / "ground_truth.json").write_text(json.dumps(gt, indent=2), encoding="utf-8")
    print(f"Generated {out.name} — {len(bids)} bids, {len(submittal_claims)} submittal(s)")


def b_submittals(bids: dict, submittal_claims: dict) -> dict[str, str]:
    """Generate submittal text files from claims."""
    result = {}
    for fname, sc in submittal_claims.items():
        vendor = sc["vendor_marker"]
        sections = []
        for attr, claim in sc["claims"].items():
            if claim["found"]:
                sections.append(f"{attr.upper()}: {claim['quote']}")
        body = "\n".join(sections)
        result[fname] = f"""{vendor} — Product Data Submittal

{vendor} submits the following product data for the engineer of record's review.

{body}

{FOOT}"""
    return result


# ============================================================
# PACKAGE 1: UPS (calibration)
# ============================================================

UPS_OUT = DATA / "sample_ups"
UPS_ORDER = D("2027-03-01")
UPS_NEED_BY = D("2027-11-01")
UPS_SCOPE = [
    {"id": "U1", "description": "500 kVA online double-conversion UPS module, 480 V input, 480 V output", "required": True},
    {"id": "U2", "description": "Battery cabinets for minimum 10-minute runtime at 400 kW load", "required": True},
    {"id": "U3", "description": "Maintenance bypass switch, 500 kVA", "required": True},
    {"id": "U4", "description": "Remote monitoring panel with SNMP interface", "required": True},
    {"id": "U5", "description": "Factory acceptance test with certified test report", "required": True},
    {"id": "U6", "description": "Site startup and commissioning", "required": True},
    {"id": "U7", "description": "24-month warranty from commissioning", "required": True},
    {"id": "U8", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
]
UPS_PKG = {
    "project_id": "OMEGA-DC",
    "package_id": "OMEGA-DC-27-22-00",
    "package_name": "UPS System (500 kVA)",
    "scope_items": UPS_SCOPE,
    "need_by_date": str(UPS_NEED_BY),
    "order_by_date": str(UPS_ORDER),
    "budget_usd": 320000,
    "as_of": "2026-12-07",
}

UPS_BIDS = {
    "bid_falcon.txt": dict(
        vendor="Falcon Power Systems", ref="Proposal FPS-2026-0812",
        intro="is pleased to quote the following for the Omega Data Center UPS Package",
        lead=22, validity=60,
        lines=[
            ("U1", "500 kVA online double-conversion UPS, 480V in/out", 148000),
            ("U2", "Battery cabinets, 10-min runtime at 400 kW load", 62000),
            ("U3", "Maintenance bypass switch, 500 kVA", 14000),
            ("U4", "Remote monitoring panel, SNMP interface", 8000),
            ("U5", "Factory acceptance test with certified test report", 5000),
            ("U6", "Site startup and commissioning", 4500),
            ("U7", "Warranty, 24 months from commissioning", 2000),
            ("U8", "Freight and delivery FOB jobsite", 6500),
        ],
        total=250000, notes2=["Prices valid 60 days.", "Payment: 30% with PO, 70% on delivery."],
        excluded=[], adders=[],
    ),
    "bid_grove.txt": dict(  # ARITHMETIC MISMATCH
        vendor="Grove Electrical", ref="Quotation GE-5501",
        intro="submits this quotation for the Omega Data Center UPS System",
        lead=20, validity=45,
        lines=[
            ("U1", "500 kVA double-conversion UPS module, 480V", 143000),
            ("U2", "Battery cabinets, 10-min at 400 kW", 60000),
            ("U3", "Maintenance bypass switch", 13000),
            ("U4", "Remote monitoring, SNMP", 7500),
            ("U5", "Factory acceptance test", 4500),
            ("U6", "Startup and commissioning", 4000),
            ("U7", "Warranty 24 months", 1500),
            ("U8", "Freight FOB jobsite", 6000),
        ],
        total=234500,  # items sum = 239,500; stated = 234,500 (TRAP: -$5,000 mismatch)
        notes2=["Prices valid 45 days.", "Payment: net 30 after delivery."],
        excluded=[], adders=[],
    ),
    "bid_highland.txt": dict(  # 10-day validity
        vendor="Highland Systems", ref="Quote HS-Q-0203",
        intro="is pleased to propose the following for the Omega DC UPS System",
        lead=18, validity=10,
        lines=[
            ("U1", "500 kVA online UPS, 480V", 138000),
            ("U2", "Battery cabinets, 10-min runtime at 400 kW", 58000),
            ("U3", "Maintenance bypass switch, 500 kVA", 12500),
            ("U4", "Remote monitoring panel, SNMP", 7000),
            ("U5", "Factory acceptance test", 4000),
            ("U6", "Startup and commissioning", 3500),
            ("U7", "Warranty, 24 months", 1500),
            ("U8", "Freight to site, FOB jobsite", 5500),
        ],
        total=230000, notes2=["This quotation is valid for 10 days from date above.", "50% with order, 50% prior to shipment."],
        excluded=[], adders=[],
        conditions=[{"text": "Price valid 10 days only", "category": "commercial", "impact": "high",
                     "quote": "This quotation is valid for 10 days from date above.", "locator": "p.1"}],
    ),
    "bid_ironvale.txt": dict(
        vendor="Ironvale Electric", ref="Proposal IVE-2026-1109",
        intro="offers the following for the Omega Data Center UPS System",
        lead=24, validity=45,
        lines=[
            ("U1", "500 kVA double-conversion UPS module, 480V in/out", 151000),
            ("U2", "Battery cabinets, 10-min runtime at 400 kW", 64000),
            ("U3", "Maintenance bypass switch, 500 kVA", 14500),
            ("U4", "Remote monitoring, SNMP", 8500),
            ("U5", "Factory acceptance test", 5500),
            ("U6", "Startup and commissioning, one day", 4500),
            ("U7", "Warranty, 24 months from commissioning", 2000),
            ("U8", "Freight and delivery FOB jobsite", 7000),
        ],
        total=257000, notes2=["Prices valid 45 days."],
        excluded=[], adders=[],
    ),
}

UPS_SPEC = [
    {"clause": "2.1.A", "attribute": "ups_kva", "kind": "numeric", "operator": ">=", "value": 500, "value_text": None, "unit": "kVA", "mandatory": True,
     "quote": "UPS shall be rated not less than 500 kVA.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "ups_topology", "kind": "enum", "operator": "==", "value": None, "value_text": "online double-conversion", "unit": None, "mandatory": True,
     "quote": "UPS shall be online double-conversion topology.", "locator": "p.1"},
    {"clause": "2.1.C", "attribute": "input_voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "Input voltage shall be 480 V, 3-phase.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "battery_runtime_kw", "kind": "numeric", "operator": ">=", "value": 400, "value_text": None, "unit": "kW", "mandatory": True,
     "quote": "Battery system shall provide not less than 10 minutes runtime at 400 kW load.", "locator": "p.2"},
    {"clause": "2.2.B", "attribute": "battery_runtime_min", "kind": "numeric", "operator": ">=", "value": 10, "value_text": None, "unit": "minutes", "mandatory": True,
     "quote": "Battery system shall provide not less than 10 minutes runtime at 400 kW load.", "locator": "p.2"},
    {"clause": "2.3.A", "attribute": "bypass_switch", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "A maintenance bypass switch shall be provided.", "locator": "p.2"},
    {"clause": "2.4.A", "attribute": "monitoring_protocol", "kind": "enum", "operator": "==", "value": None, "value_text": "SNMP", "unit": None, "mandatory": True,
     "quote": "Remote monitoring panel shall include SNMP interface.", "locator": "p.2"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from commissioning.", "locator": "p.2"},
]

UPS_SUBMIT = {
    "submittal_falcon.txt": {
        "vendor_marker": "Falcon Power Systems",
        "claims": {
            "ups_kva": {"found": True, "quote": "500 kVA online double-conversion UPS, 480V in/out", "value": 500, "value_text": None, "unit": "kVA", "locator": "p.1", "judgement": None},
            "ups_topology": {"found": True, "quote": "Topology: online double-conversion", "value": None, "value_text": "online double-conversion", "unit": None, "locator": "p.1", "judgement": None},
            "input_voltage": {"found": True, "quote": "Input voltage: 480 V, 3-phase, 60 Hz", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "battery_runtime_kw": {"found": True, "quote": "Battery runtime: 10 minutes at 400 kW load", "value": 400, "value_text": None, "unit": "kW", "locator": "p.1", "judgement": None},
            "battery_runtime_min": {"found": True, "quote": "Battery runtime: 10 minutes at 400 kW load", "value": 10, "value_text": None, "unit": "minutes", "locator": "p.1", "judgement": None},
            "bypass_switch": {"found": True, "quote": "Maintenance bypass switch: 500 kVA, included", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
            "monitoring_protocol": {"found": True, "quote": "Remote monitoring: SNMP interface included", "value": None, "value_text": "SNMP", "unit": None, "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Warranty: 24 months from commissioning date", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
        },
    }
}

# Leveled: all bids have full scope (no exclusions)
# Grove: arithmetic mismatch — stated 234,500, items sum 239,500. Use stated total.
UPS_LEVELED = {"bid_falcon.txt": 250000, "bid_grove.txt": 234500, "bid_highland.txt": 230000, "bid_ironvale.txt": 257000}
UPS_RANK = ["bid_highland.txt", "bid_grove.txt", "bid_falcon.txt", "bid_ironvale.txt"]

UPS_OUT.mkdir(exist_ok=True)
csv_sched(UPS_OUT, [
    ("UPS-100", "UPS submittal review and approval", "2027-03-01", "2027-03-22", ""),
    ("UPS-110", "Procure and deliver UPS system", "2027-03-22", "2027-08-01", "UPS-100"),
    ("UPS-120", "UPS room civil and electrical rough-in", "2027-05-01", "2027-07-30", ""),
    ("UPS-130", "Install UPS system", "2027-08-01", "2027-08-20", "UPS-110,UPS-120"),
    ("UPS-140", "UPS startup and commissioning", "2027-08-20", "2027-09-01", "UPS-130"),
])

UPS_OUT.mkdir(exist_ok=True); xlsx_history(UPS_OUT, [
    ("Falcon Power Systems", "HIST-FPS-1", D("2024-04-01"), D("2024-10-15"), D("2024-10-10")),
    ("Falcon Power Systems", "HIST-FPS-2", D("2024-11-01"), D("2025-05-15"), D("2025-05-05")),
    ("Falcon Power Systems", "HIST-FPS-3", D("2025-05-01"), D("2025-11-01"), D("2025-10-25")),
    ("Falcon Power Systems", "HIST-FPS-4", D("2025-10-01"), D("2026-04-15"), D("2026-04-10")),
    ("Grove Electrical", "HIST-GE-1", D("2024-06-01"), D("2024-12-15"), D("2024-12-20")),
    ("Grove Electrical", "HIST-GE-2", D("2025-01-01"), D("2025-07-01"), D("2025-06-28")),
    ("Grove Electrical", "HIST-GE-3", D("2025-08-01"), D("2026-02-01"), D("2026-04-05")),
    ("Highland Systems", "HIST-HS-1", D("2024-09-01"), D("2025-03-01"), D("2025-02-25")),
    ("Highland Systems", "HIST-HS-2", D("2025-04-01"), D("2025-10-01"), D("2025-11-15")),
    ("Ironvale Electric", "HIST-IVE-1", D("2024-07-01"), D("2025-01-15"), D("2025-01-10")),
]) if not (UPS_OUT / "vendor_history.xlsx").exists() else None
xlsx_pos(UPS_OUT) if not (UPS_OUT / "purchase_orders.xlsx").exists() else None

write_package(UPS_OUT, UPS_PKG, UPS_SCOPE, UPS_BIDS, UPS_SPEC, UPS_SUBMIT,
              UPS_LEVELED, UPS_RANK, arith_mismatch=["bid_grove.txt"],
              expected_extra={"submittal_falcon_statuses": {}})

# ============================================================
# PACKAGE 2: MCC (calibration)
# ============================================================

MCC_OUT = DATA / "sample_mcc"
MCC_SCOPE = [
    {"id": "M1", "description": "MCC lineup, 480 V, 65 kAIC, with 6 combination starter buckets and 4 feeder circuit breaker sections", "required": True},
    {"id": "M2", "description": "Ethernet-based monitoring and control network interface", "required": True},
    {"id": "M3", "description": "Factory acceptance test", "required": True},
    {"id": "M4", "description": "Site startup and commissioning", "required": True},
    {"id": "M5", "description": "Spare parts package (spare fusible links and spare starter contactor per size used)", "required": False},
    {"id": "M6", "description": "24-month warranty from energization", "required": True},
    {"id": "M7", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
]
MCC_PKG = {
    "project_id": "CANYON-MFG",
    "package_id": "CANYON-MFG-27-24-00",
    "package_name": "Motor Control Center (MCC)",
    "scope_items": MCC_SCOPE,
    "need_by_date": "2027-11-15",
    "order_by_date": "2027-03-15",
    "budget_usd": 220000,
    "as_of": "2026-12-07",
}

MCC_BIDS = {
    "bid_jasper.txt": dict(
        vendor="Jasper Controls", ref="Proposal JC-2026-0501",
        intro="is pleased to quote the following for the Canyon Manufacturing MCC Package",
        lead=24, validity=60,
        lines=[
            ("M1", "MCC lineup, 480V, 65 kAIC, 6 combination starters, 4 feeder breakers", 158000),
            ("M2", "Ethernet monitoring and control network interface", 12000),
            ("M3", "Factory acceptance test", 5000),
            ("M4", "Site startup and commissioning", 4500),
            ("M5", "Spare parts package", 3500),
            ("M6", "Warranty, 24 months from energization", 1500),
            ("M7", "Freight and delivery FOB jobsite", 7000),
        ],
        total=191500, notes2=["Prices valid 60 days."],
        excluded=[], adders=[],
    ),
    "bid_kestrel.txt": dict(  # COMPLIANCE FAIL: 42 kAIC vs spec 65 kAIC
        vendor="Kestrel Industrial", ref="Quotation KI-7718",
        intro="submits this quotation for the Canyon Manufacturing Motor Control Center",
        lead=20, validity=45,
        lines=[
            ("M1", "MCC lineup, 480V, 42 kAIC, 6 combination starters, 4 feeder breakers", 143000),
            ("M2", "Network monitoring interface, Modbus TCP", 10500),
            ("M3", "Factory acceptance test", 4500),
            ("M4", "Startup and commissioning", 4000),
            ("M6", "Warranty, 24 months from energization", 1500),
            ("M7", "Freight to site", 6500),
        ],
        total=170000, notes2=["Prices valid 45 days.", "Interrupting rating is 42 kAIC."],
        excluded=["M5"], adders=[],
        excl_hints={"M5": "Spare parts package is not included in this proposal."},
    ),
    "bid_lakeview.txt": dict(  # ARITHMETIC MISMATCH
        vendor="Lakeview Electrical", ref="Quote LE-2026-3310",
        intro="offers the following for the Canyon Manufacturing MCC Package",
        lead=22, validity=45,
        lines=[
            ("M1", "MCC lineup, 480V, 65 kAIC, 6 starters, 4 feeders", 155000),
            ("M2", "Ethernet monitoring, control network interface", 11500),
            ("M3", "Factory acceptance test", 4500),
            ("M4", "Startup and commissioning, one day", 4000),
            ("M5", "Spare parts package", 3000),
            ("M6", "Warranty, 24 months", 1500),
            ("M7", "Freight and delivery to site", 6500),
        ],
        total=180500,  # items sum = 186,000; stated = 180,500 (TRAP: -$5,500 mismatch)
        notes2=["Prices valid 45 days."],
        excluded=[], adders=[],
    ),
    "bid_meridian.txt": dict(  # FOB FACTORY
        vendor="Meridian Panel Works", ref="Proposal MPW-Q-0115",
        intro="is pleased to propose the following for Canyon Manufacturing MCC",
        lead=26, validity=45,
        lines=[
            ("M1", "MCC lineup, 480V, 65 kAIC, 6 combination starters, 4 feeders", 160000),
            ("M2", "Ethernet network interface, PROFINET", 12500),
            ("M3", "Factory acceptance test", 5000),
            ("M4", "Startup and commissioning", 4500),
            ("M5", "Recommended spare parts package", 3500),
            ("M6", "Warranty, 24 months from energization", 2000),
        ],
        total=187500, notes2=["Pricing is FOB factory. Freight and delivery to site is by the buyer.", "Prices valid 45 days."],
        excluded=["M7"], adders=[],
        excl_hints={"M7": "Freight and delivery to site is by the buyer."},
        conditions=[{"text": "FOB factory — freight by buyer", "category": "commercial", "impact": "medium",
                     "quote": "Pricing is FOB factory. Freight and delivery to site is by the buyer.", "locator": "p.1"}],
    ),
    "bid_northridge.txt": dict(
        vendor="Northridge Electric", ref="Quotation NE-2026-0882",
        intro="submits this quotation for the Canyon Manufacturing MCC Package",
        lead=28, validity=30,
        lines=[
            ("M1", "MCC lineup, 480V, 65 kAIC, 6 combination starters, 4 feeder breakers, complete", 163000),
            ("M2", "Ethernet monitoring and control interface, EtherNet/IP", 13000),
            ("M3", "Factory acceptance test with certified test report", 5500),
            ("M4", "Site startup and commissioning, two days", 5000),
            ("M5", "Spare parts package", 3500),
            ("M6", "Warranty, 24 months from energization", 2000),
            ("M7", "Freight and delivery FOB jobsite", 7500),
        ],
        total=199500, notes2=["Prices valid 30 days."],
        excluded=[], adders=[],
    ),
}

MCC_SPEC = [
    {"clause": "2.1.A", "attribute": "voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "MCC shall be rated 480 V, 3-phase, 4-wire, 60 Hz.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "interrupting_rating_kaic", "kind": "numeric", "operator": ">=", "value": 65, "value_text": None, "unit": "kAIC", "mandatory": True,
     "quote": "Short-circuit interrupting rating shall be not less than 65 kAIC at 480 V.", "locator": "p.1"},
    {"clause": "2.1.C", "attribute": "combination_starters", "kind": "numeric", "operator": ">=", "value": 6, "value_text": None, "unit": "units", "mandatory": True,
     "quote": "MCC shall include not less than six combination motor starter buckets.", "locator": "p.1"},
    {"clause": "2.1.D", "attribute": "feeder_breakers", "kind": "numeric", "operator": ">=", "value": 4, "value_text": None, "unit": "units", "mandatory": True,
     "quote": "MCC shall include not less than four feeder circuit breaker sections.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "network_interface", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "An Ethernet-based monitoring and control network interface shall be provided.", "locator": "p.2"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from date of energization.", "locator": "p.2"},
]

MCC_SUBMIT = {
    "submittal_jasper.txt": {
        "vendor_marker": "Jasper Controls",
        "claims": {
            "voltage": {"found": True, "quote": "Rated voltage: 480 V, 3-phase, 4-wire, 60 Hz", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "interrupting_rating_kaic": {"found": True, "quote": "Short-circuit interrupting rating: 65 kAIC at 480 V", "value": 65, "value_text": None, "unit": "kAIC", "locator": "p.1", "judgement": None},
            "combination_starters": {"found": True, "quote": "6 combination motor starter buckets, NEMA sizes 1-5", "value": 6, "value_text": None, "unit": "units", "locator": "p.1", "judgement": None},
            "feeder_breakers": {"found": True, "quote": "4 feeder circuit breaker sections, 100-400A molded case", "value": 4, "value_text": None, "unit": "units", "locator": "p.1", "judgement": None},
            "network_interface": {"found": True, "quote": "Ethernet monitoring and control interface: EtherNet/IP, included", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Warranty: 24 months from date of energization", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
        },
    }
}

# Meridian: excl M7. Peers with M7: Jasper $7,000, Lakeview $6,500, Northridge $7,500. Mid=$7,000.
# Lakeview: arithmetic mismatch. Stated = 180,500. Full scope leveled = 180,500.
MCC_LEVELED = {
    "bid_jasper.txt": 191500,
    "bid_kestrel.txt": 170000,  # fails compliance but leveled is still computed
    "bid_lakeview.txt": 180500,
    "bid_meridian.txt": 187500 + 7000,  # + peer M7 mid
    "bid_northridge.txt": 199500,
}
MCC_RANK = ["bid_kestrel.txt", "bid_lakeview.txt", "bid_jasper.txt", "bid_meridian.txt", "bid_northridge.txt"]

MCC_OUT.mkdir(exist_ok=True)
csv_sched(MCC_OUT, [
    ("MCC-100", "MCC submittal review and approval", "2027-03-15", "2027-04-05", ""),
    ("MCC-110", "Procure and deliver motor control center", "2027-04-05", "2027-09-15", "MCC-100"),
    ("MCC-120", "Electrical room civil preparation", "2027-06-01", "2027-09-01", ""),
    ("MCC-130", "Install motor control center", "2027-09-15", "2027-10-01", "MCC-110,MCC-120"),
    ("MCC-140", "MCC startup and commissioning", "2027-10-01", "2027-10-15", "MCC-130"),
])
xlsx_history(MCC_OUT, [
    ("Jasper Controls", "HIST-JC-1", D("2024-02-01"), D("2024-10-01"), D("2024-09-28")),
    ("Jasper Controls", "HIST-JC-2", D("2024-08-01"), D("2025-04-01"), D("2025-03-25")),
    ("Jasper Controls", "HIST-JC-3", D("2025-02-01"), D("2025-10-15"), D("2025-10-10")),
    ("Jasper Controls", "HIST-JC-4", D("2025-09-01"), D("2026-05-01"), D("2026-05-05")),
    ("Lakeview Electrical", "HIST-LE-1", D("2024-05-01"), D("2024-12-01"), D("2024-12-10")),
    ("Lakeview Electrical", "HIST-LE-2", D("2025-01-01"), D("2025-08-01"), D("2025-09-15")),
    ("Meridian Panel Works", "HIST-MPW-1", D("2024-06-01"), D("2025-02-01"), D("2025-01-28")),
    ("Northridge Electric", "HIST-NE-1", D("2024-11-01"), D("2025-07-01"), D("2025-07-20")),
])
xlsx_pos(MCC_OUT)

write_package(MCC_OUT, MCC_PKG, MCC_SCOPE, MCC_BIDS, MCC_SPEC, MCC_SUBMIT,
              MCC_LEVELED, MCC_RANK, arith_mismatch=["bid_lakeview.txt"],
              expected_extra={"submittal_jasper_statuses": {}})

# ============================================================
# PACKAGE 3: Busway (calibration)
# ============================================================

BW_OUT = DATA / "sample_busway"
BW_SCOPE = [
    {"id": "B1", "description": "3000 A plug-in bus duct, 480 V, 200 ft run complete with end closures", "required": True},
    {"id": "B2", "description": "12 plug-in units, 100–800 A as scheduled", "required": True},
    {"id": "B3", "description": "Installation supervision and commissioning support, one day", "required": True},
    {"id": "B4", "description": "Factory test with certified test report", "required": True},
    {"id": "B5", "description": "24-month warranty from energization", "required": True},
    {"id": "B6", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
]
BW_PKG = {
    "project_id": "HARBOR-DATA",
    "package_id": "HARBOR-DATA-27-25-00",
    "package_name": "Bus Duct System (3000 A, 200 ft)",
    "scope_items": BW_SCOPE,
    "need_by_date": "2027-10-01",
    "order_by_date": "2027-04-01",
    "budget_usd": 320000,
    "as_of": "2026-12-07",
}

BW_BIDS = {
    "bid_oakwood.txt": dict(  # ARITHMETIC MISMATCH
        vendor="Oakwood Busway", ref="Proposal OBW-Q-0330",
        intro="is pleased to quote the following for the Harbor Data Center Bus Duct Package",
        lead=28, validity=45,
        lines=[
            ("B1", "3000A plug-in bus duct, 480V, 200 ft run with end closures", 218000),
            ("B2", "12 plug-in units, 100-800A, as scheduled", 46000),
            ("B3", "Installation supervision and commissioning, one day", 5000),
            ("B4", "Factory test with certified test report", 6500),
            ("B5", "Warranty, 24 months from energization", 2000),
            ("B6", "Freight and delivery FOB jobsite", 11500),
        ],
        total=283000,  # items sum = 289,000; stated = 283,000 (TRAP: -$6,000 mismatch)
        notes2=["Prices valid 45 days.", "Payment: 30% with PO, 70% delivery."],
        excluded=[], adders=[],
    ),
    "bid_pineview.txt": dict(
        vendor="Pineview Power Products", ref="Quotation PPP-5881",
        intro="submits this quotation for the Harbor Data Center Bus Duct System",
        lead=24, validity=60,
        lines=[
            ("B1", "3000A plug-in bus duct, 480V, 200 linear ft, end closures included", 208000),
            ("B2", "12 plug-in units, mixed ampere ratings as per schedule", 43000),
            ("B3", "Installation supervision and commissioning support, one day", 4500),
            ("B4", "Factory test with certified test report", 6000),
            ("B5", "Warranty, 24 months from energization", 2000),
            ("B6", "Freight and delivery FOB jobsite", 10500),
        ],
        total=274000, notes2=["Prices valid 60 days.", "Net 30 after delivery."],
        excluded=[], adders=[],
    ),
    "bid_ridgeline.txt": dict(  # 10-day validity
        vendor="Ridgeline Electrical", ref="Quote RE-2026-0774",
        intro="offers the following quotation for the Harbor Data Center Bus Duct Package",
        lead=20, validity=10,
        lines=[
            ("B1", "3000A plug-in busway, 480V, 200 ft, with end hardware", 199000),
            ("B2", "12 plug-in units per schedule, 100-800A ratings", 42000),
            ("B3", "Commissioning support, one day", 4000),
            ("B4", "Factory test with certified report", 5500),
            ("B5", "Warranty, 24 months from energization", 1500),
            ("B6", "Freight and delivery to site", 10000),
        ],
        total=262000, notes2=["This quotation is valid for 10 days from date above.", "50% with order, 50% prior to shipment."],
        excluded=[], adders=[],
        conditions=[{"text": "Price valid 10 days only", "category": "commercial", "impact": "high",
                     "quote": "This quotation is valid for 10 days from date above.", "locator": "p.1"}],
    ),
}

BW_SPEC = [
    {"clause": "2.1.A", "attribute": "ampere_rating", "kind": "numeric", "operator": ">=", "value": 3000, "value_text": None, "unit": "A", "mandatory": True,
     "quote": "Bus duct shall be rated not less than 3000 A continuous.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "Bus duct shall be rated 480 V, 3-phase, 4-wire.", "locator": "p.1"},
    {"clause": "2.1.C", "attribute": "run_length_ft", "kind": "numeric", "operator": ">=", "value": 200, "value_text": None, "unit": "ft", "mandatory": True,
     "quote": "Bus duct run shall be not less than 200 feet.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "plug_in_units", "kind": "numeric", "operator": ">=", "value": 12, "value_text": None, "unit": "units", "mandatory": True,
     "quote": "Bus duct shall include not less than 12 plug-in units as scheduled.", "locator": "p.1"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from energization.", "locator": "p.2"},
]

BW_SUBMIT = {
    "submittal_pineview.txt": {
        "vendor_marker": "Pineview Power Products",
        "claims": {
            "ampere_rating": {"found": True, "quote": "3000A plug-in bus duct, 480V, 200 linear ft, end closures included", "value": 3000, "value_text": None, "unit": "A", "locator": "p.1", "judgement": None},
            "voltage": {"found": True, "quote": "Rated voltage: 480V, 3-phase, 4-wire, 60 Hz", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "run_length_ft": {"found": True, "quote": "Run length: 200 linear feet", "value": 200, "value_text": None, "unit": "ft", "locator": "p.1", "judgement": None},
            "plug_in_units": {"found": True, "quote": "12 plug-in units, mixed ampere ratings as per schedule", "value": 12, "value_text": None, "unit": "units", "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Warranty: 24 months from energization", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
        },
    }
}

BW_LEVELED = {"bid_oakwood.txt": 283000, "bid_pineview.txt": 274000, "bid_ridgeline.txt": 262000}
BW_RANK = ["bid_ridgeline.txt", "bid_pineview.txt", "bid_oakwood.txt"]

BW_OUT.mkdir(exist_ok=True)
csv_sched(BW_OUT, [
    ("BW-100", "Bus duct submittal and approval", "2027-04-01", "2027-04-22", ""),
    ("BW-110", "Procure and deliver bus duct system", "2027-04-22", "2027-09-15", "BW-100"),
    ("BW-120", "Structural supports and cable trays", "2027-06-01", "2027-08-15", ""),
    ("BW-130", "Install bus duct and plug-in units", "2027-09-15", "2027-09-30", "BW-110,BW-120"),
])
xlsx_history(BW_OUT, [
    ("Pineview Power Products", "HIST-PPP-1", D("2024-05-01"), D("2024-11-01"), D("2024-10-25")),
    ("Pineview Power Products", "HIST-PPP-2", D("2025-01-01"), D("2025-07-15"), D("2025-07-10")),
    ("Pineview Power Products", "HIST-PPP-3", D("2025-07-01"), D("2026-01-15"), D("2026-01-10")),
    ("Oakwood Busway", "HIST-OBW-1", D("2024-04-01"), D("2024-12-01"), D("2024-11-28")),
    ("Oakwood Busway", "HIST-OBW-2", D("2025-02-01"), D("2025-10-01"), D("2025-11-15")),
    ("Ridgeline Electrical", "HIST-RE-1", D("2025-03-01"), D("2025-09-15"), D("2025-09-05")),
])
xlsx_pos(BW_OUT)

write_package(BW_OUT, BW_PKG, BW_SCOPE, BW_BIDS, BW_SPEC, BW_SUBMIT,
              BW_LEVELED, BW_RANK, arith_mismatch=["bid_oakwood.txt"],
              expected_extra={"submittal_pineview_statuses": {}})

# ============================================================
# PACKAGE 4: VFD (held-out test)
# ============================================================

VFD_OUT = DATA / "sample_vfd"
VFD_SCOPE = [
    {"id": "V1", "description": "10 variable frequency drives: 2 x 50 HP, 3 x 100 HP, 3 x 150 HP, 2 x 250 HP, 480 V, complete", "required": True},
    {"id": "V2", "description": "Harmonic filters for all drives", "required": True},
    {"id": "V3", "description": "Bypass switches for all 10 drives", "required": True},
    {"id": "V4", "description": "Site startup and commissioning for all drives", "required": True},
    {"id": "V5", "description": "24-month warranty from commissioning", "required": True},
    {"id": "V6", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
]
VFD_PKG = {
    "project_id": "SUNRISE-IND",
    "package_id": "SUNRISE-IND-27-26-00",
    "package_name": "Variable Frequency Drives (10 Units)",
    "scope_items": VFD_SCOPE,
    "need_by_date": "2027-09-15",
    "order_by_date": "2027-05-01",
    "budget_usd": 450000,
    "as_of": "2026-12-07",
}

VFD_BIDS = {
    "bid_sunridge.txt": dict(  # EXCLUDES BYPASS SWITCHES
        vendor="Sunridge Drive Systems", ref="Proposal SDS-2026-0441",
        intro="is pleased to quote the following for the Sunrise Industrial VFD Package",
        lead=16, validity=45,
        lines=[
            ("V1", "10 VFDs: 2x50HP, 3x100HP, 3x150HP, 2x250HP, 480V", 192000),
            ("V2", "Harmonic filters for all 10 drives", 38000),
            ("V4", "Site startup and commissioning for all drives", 12000),
            ("V5", "Warranty, 24 months from commissioning", 4000),
            ("V6", "Freight and delivery FOB jobsite", 8000),
        ],
        total=254000, notes2=["Bypass switches are excluded from this proposal.", "Prices valid 45 days."],
        excluded=["V3"], adders=[],
        excl_hints={"V3": "Bypass switches are excluded from this proposal."},
    ),
    "bid_timberline.txt": dict(  # ARITHMETIC MISMATCH
        vendor="Timberline Electric", ref="Quote TE-7745",
        intro="submits this quotation for the Sunrise Industrial Variable Frequency Drive Package",
        lead=18, validity=45,
        lines=[
            ("V1", "10 VFDs, 480V: 2x50HP, 3x100HP, 3x150HP, 2x250HP", 198000),
            ("V2", "Harmonic filters, 10 units", 39000),
            ("V3", "Bypass switches, 10 units", 42000),
            ("V4", "Startup and commissioning, all drives", 11000),
            ("V5", "Warranty, 24 months", 4000),
            ("V6", "Freight to site", 8500),
        ],
        total=295000,  # items sum = 302,500; stated = 295,000 (TRAP: -$7,500 mismatch)
        notes2=["Prices valid 45 days.", "Net 30 days after delivery."],
        excluded=[], adders=[],
    ),
    "bid_upland.txt": dict(
        vendor="Upland Drive Technologies", ref="Proposal UDT-2026-1830",
        intro="is pleased to propose the following for the Sunrise Industrial VFD Package",
        lead=20, validity=60,
        lines=[
            ("V1", "10 variable frequency drives, 480V, 2x50HP, 3x100HP, 3x150HP, 2x250HP", 205000),
            ("V2", "Harmonic filters, 10 units, all drives", 41000),
            ("V3", "Bypass switches, 10 units, all drives", 44000),
            ("V4", "Site startup and commissioning for all 10 drives", 12500),
            ("V5", "Warranty, 24 months from commissioning", 4500),
            ("V6", "Freight and delivery FOB jobsite", 9000),
        ],
        total=316000, notes2=["Prices valid 60 days.", "Payment: net 30 after delivery."],
        excluded=[], adders=[],
    ),
    "bid_valley.txt": dict(
        vendor="Valley Industrial Drives", ref="Quotation VID-5502",
        intro="offers the following for the Sunrise Industrial VFD System",
        lead=22, validity=30,
        lines=[
            ("V1", "10 VFDs, 480V: 2x50HP, 3x100HP, 3x150HP, 2x250HP, complete", 212000),
            ("V2", "Harmonic filters for all 10 drives", 42500),
            ("V3", "Bypass switches for all 10 drives", 46000),
            ("V4", "Startup and commissioning, all drives, two days", 13500),
            ("V5", "Warranty, 24 months from commissioning", 5000),
            ("V6", "Freight and delivery FOB jobsite", 9500),
        ],
        total=328500, notes2=["Prices valid 30 days."],
        excluded=[], adders=[],
    ),
}

VFD_SPEC = [
    {"clause": "2.1.A", "attribute": "drive_count", "kind": "numeric", "operator": "==", "value": 10, "value_text": None, "unit": "units", "mandatory": True,
     "quote": "Ten variable frequency drives shall be provided as scheduled.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "drive_voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "Drives shall be rated 480 V, 3-phase.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "harmonic_filters", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "Harmonic filters shall be provided for all drives.", "locator": "p.1"},
    {"clause": "2.3.A", "attribute": "bypass_switches", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "Bypass switches shall be provided for all drives.", "locator": "p.2"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from commissioning.", "locator": "p.2"},
]

VFD_SUBMIT = {
    "submittal_upland.txt": {
        "vendor_marker": "Upland Drive Technologies",
        "claims": {
            "drive_count": {"found": True, "quote": "10 variable frequency drives, 480V, 2x50HP, 3x100HP, 3x150HP, 2x250HP", "value": 10, "value_text": None, "unit": "units", "locator": "p.1", "judgement": None},
            "drive_voltage": {"found": True, "quote": "Drive voltage: 480 V, 3-phase, 60 Hz", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "harmonic_filters": {"found": True, "quote": "Harmonic filters: included for all 10 drives", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
            "bypass_switches": {"found": True, "quote": "Bypass switches: included for all 10 drives", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Warranty: 24 months from commissioning date", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
        },
    }
}

# Sunridge: excl V3. Peers with V3: Timberline=$42,000, Upland=$44,000, Valley=$46,000. Mid=$44,000.
# Leveled Sunridge = 254,000 + 44,000 = 298,000
# Timberline: arithmetic mismatch. Stated = 295,000. Full scope → leveled = 295,000.
VFD_LEVELED = {
    "bid_sunridge.txt": 298000,
    "bid_timberline.txt": 295000,
    "bid_upland.txt": 316000,
    "bid_valley.txt": 328500,
}
VFD_RANK = ["bid_timberline.txt", "bid_sunridge.txt", "bid_upland.txt", "bid_valley.txt"]

VFD_OUT.mkdir(exist_ok=True)
csv_sched(VFD_OUT, [
    ("VFD-100", "VFD submittal review and approval", "2027-05-01", "2027-05-22", ""),
    ("VFD-110", "Procure and deliver variable frequency drives", "2027-05-22", "2027-08-15", "VFD-100"),
    ("VFD-120", "Electrical rough-in for drives", "2027-06-15", "2027-08-01", ""),
    ("VFD-130", "Install and wire variable frequency drives", "2027-08-15", "2027-09-01", "VFD-110,VFD-120"),
    ("VFD-140", "VFD startup, commissioning and testing", "2027-09-01", "2027-09-15", "VFD-130"),
])
xlsx_history(VFD_OUT, [
    ("Upland Drive Technologies", "HIST-UDT-1", D("2024-03-01"), D("2024-09-15"), D("2024-09-10")),
    ("Upland Drive Technologies", "HIST-UDT-2", D("2024-09-01"), D("2025-03-15"), D("2025-03-10")),
    ("Upland Drive Technologies", "HIST-UDT-3", D("2025-03-01"), D("2025-09-01"), D("2025-08-28")),
    ("Upland Drive Technologies", "HIST-UDT-4", D("2025-09-01"), D("2026-03-15"), D("2026-03-12")),
    ("Sunridge Drive Systems", "HIST-SDS-1", D("2024-05-01"), D("2024-10-01"), D("2024-10-05")),
    ("Sunridge Drive Systems", "HIST-SDS-2", D("2025-02-01"), D("2025-07-15"), D("2025-07-10")),
    ("Timberline Electric", "HIST-TE-1", D("2024-07-01"), D("2025-01-15"), D("2025-02-05")),
    ("Valley Industrial Drives", "HIST-VID-1", D("2024-11-01"), D("2025-05-15"), D("2025-05-10")),
])
xlsx_pos(VFD_OUT)

write_package(VFD_OUT, VFD_PKG, VFD_SCOPE, VFD_BIDS, VFD_SPEC, VFD_SUBMIT,
              VFD_LEVELED, VFD_RANK, arith_mismatch=["bid_timberline.txt"],
              expected_extra={"submittal_upland_statuses": {}})

# ============================================================
# PACKAGE 5: ATS (held-out test)
# ============================================================

ATS_OUT = DATA / "sample_ats"
ATS_SCOPE = [
    {"id": "A1", "description": "4000 A automatic transfer switch (ATS), bypass isolation, 480 V, 3-phase, NEMA 3R", "required": True},
    {"id": "A2", "description": "Remote annunciator panel with status indicators", "required": True},
    {"id": "A3", "description": "Factory test with certified test report", "required": True},
    {"id": "A4", "description": "Site startup and commissioning", "required": True},
    {"id": "A5", "description": "24-month warranty from commissioning", "required": True},
    {"id": "A6", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
]
ATS_PKG = {
    "project_id": "MESA-HOSP",
    "package_id": "MESA-HOSP-27-28-00",
    "package_name": "Automatic Transfer Switch (4000 A)",
    "scope_items": ATS_SCOPE,
    "need_by_date": "2027-08-15",
    "order_by_date": "2027-05-15",
    "budget_usd": 180000,
    "as_of": "2026-12-07",
}

ATS_BIDS = {
    "bid_westgate.txt": dict(  # COMPLIANCE FAIL: 3000A ATS (spec 4000A)
        vendor="Westgate Power", ref="Proposal WGP-Q-0119",
        intro="is pleased to quote the following for the Mesa Hospital Transfer Switch Package",
        lead=18, validity=45,
        lines=[
            ("A1", "3000A ATS, bypass isolation, 480V, NEMA 3R", 72000),
            ("A2", "Remote annunciator panel", 6000),
            ("A3", "Factory test with certified report", 4000),
            ("A4", "Startup and commissioning", 3500),
            ("A5", "Warranty, 24 months", 1500),
            ("A6", "Freight and delivery FOB jobsite", 5500),
        ],
        total=92500, notes2=["Prices valid 45 days.", "Transfer switch rated 3000A."],
        excluded=[], adders=[],
    ),
    "bid_xerxes.txt": dict(  # COMPLIANCE FAIL: NEMA 1 (spec NEMA 3R)
        vendor="Xerxes Electric", ref="Quotation XE-2026-0881",
        intro="submits this quotation for the Mesa Hospital Automatic Transfer Switch",
        lead=16, validity=30,
        lines=[
            ("A1", "4000A ATS, bypass isolation, 480V, NEMA 1", 76000),
            ("A2", "Remote annunciator panel, NEMA 1", 6500),
            ("A3", "Factory test with certified test report", 4000),
            ("A4", "Site startup and commissioning", 3500),
            ("A5", "Warranty, 24 months from commissioning", 1500),
            ("A6", "Freight and delivery to site", 5000),
        ],
        total=96500, notes2=["Prices valid 30 days.", "Enclosure is NEMA 1 indoor type."],
        excluded=[], adders=[],
    ),
    "bid_yellowstone.txt": dict(
        vendor="Yellowstone Transfer Systems", ref="Proposal YTS-0558",
        intro="is pleased to propose the following for the Mesa Hospital ATS Package",
        lead=22, validity=60,
        lines=[
            ("A1", "4000A automatic transfer switch, bypass isolation, 480V, 3-phase, NEMA 3R", 88000),
            ("A2", "Remote annunciator panel with status indicators", 7500),
            ("A3", "Factory test with certified test report", 4500),
            ("A4", "Site startup and commissioning", 4000),
            ("A5", "Warranty, 24 months from commissioning", 2000),
            ("A6", "Freight and delivery FOB jobsite", 6000),
        ],
        total=112000, notes2=["Prices valid 60 days.", "Net 30 after delivery."],
        excluded=[], adders=[],
    ),
    "bid_zenith.txt": dict(
        vendor="Zenith Controls", ref="Quote ZC-Q-0203",
        intro="offers the following for the Mesa Hospital Automatic Transfer Switch",
        lead=24, validity=45,
        lines=[
            ("A1", "4000A ATS, bypass isolation type, 480V, NEMA 3R outdoor", 91000),
            ("A2", "Remote annunciator panel", 7000),
            ("A3", "Factory test, certified test report", 4500),
            ("A4", "Startup and commissioning, one day", 4000),
            ("A5", "Warranty, 24 months from commissioning date", 1500),
            ("A6", "Freight and delivery FOB jobsite", 6500),
        ],
        total=114500, notes2=["Prices valid 45 days.", "Payment: net 30 after delivery."],
        excluded=[], adders=[],
    ),
}

ATS_SPEC = [
    {"clause": "2.1.A", "attribute": "ats_amp_rating", "kind": "numeric", "operator": ">=", "value": 4000, "value_text": None, "unit": "A", "mandatory": True,
     "quote": "ATS shall be rated not less than 4000 amperes.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "ats_voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "ATS shall be rated 480 V, 3-phase.", "locator": "p.1"},
    {"clause": "2.1.C", "attribute": "ats_type", "kind": "enum", "operator": "==", "value": None, "value_text": "bypass isolation", "unit": None, "mandatory": True,
     "quote": "ATS shall be bypass isolation type.", "locator": "p.1"},
    {"clause": "2.1.D", "attribute": "enclosure_rating", "kind": "enum", "operator": "==", "value": None, "value_text": "NEMA 3R", "unit": None, "mandatory": True,
     "quote": "Enclosure shall be rated NEMA 3R for outdoor installation.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "remote_annunciator", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "A remote annunciator panel with status indicators shall be provided.", "locator": "p.2"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from date of commissioning.", "locator": "p.2"},
]

ATS_SUBMIT = {
    "submittal_yellowstone.txt": {
        "vendor_marker": "Yellowstone Transfer Systems",
        "claims": {
            "ats_amp_rating": {"found": True, "quote": "4000A automatic transfer switch, bypass isolation, 480V, 3-phase, NEMA 3R", "value": 4000, "value_text": None, "unit": "A", "locator": "p.1", "judgement": None},
            "ats_voltage": {"found": True, "quote": "Voltage: 480 V, 3-phase", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "ats_type": {"found": True, "quote": "Type: bypass isolation", "value": None, "value_text": "bypass isolation", "unit": None, "locator": "p.1", "judgement": None},
            "enclosure_rating": {"found": True, "quote": "Enclosure: NEMA 3R outdoor rated", "value": None, "value_text": "NEMA 3R", "unit": None, "locator": "p.1", "judgement": None},
            "remote_annunciator": {"found": True, "quote": "Remote annunciator panel with status indicators: included", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Warranty: 24 months from commissioning", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
        },
    }
}

ATS_LEVELED = {"bid_westgate.txt": 92500, "bid_xerxes.txt": 96500, "bid_yellowstone.txt": 112000, "bid_zenith.txt": 114500}
ATS_RANK = ["bid_westgate.txt", "bid_xerxes.txt", "bid_yellowstone.txt", "bid_zenith.txt"]

ATS_OUT.mkdir(exist_ok=True)
csv_sched(ATS_OUT, [
    ("ATS-100", "ATS submittal review and approval", "2027-05-15", "2027-06-05", ""),
    ("ATS-110", "Procure and deliver automatic transfer switch", "2027-06-05", "2027-08-01", "ATS-100"),
    ("ATS-120", "Electrical room preparation", "2027-06-15", "2027-07-30", ""),
    ("ATS-130", "Install and wire transfer switch", "2027-08-01", "2027-08-10", "ATS-110,ATS-120"),
    ("ATS-140", "ATS startup, commissioning and testing", "2027-08-10", "2027-08-15", "ATS-130"),
])
xlsx_history(ATS_OUT, [
    ("Yellowstone Transfer Systems", "HIST-YTS-1", D("2024-04-01"), D("2024-10-15"), D("2024-10-10")),
    ("Yellowstone Transfer Systems", "HIST-YTS-2", D("2024-11-01"), D("2025-05-15"), D("2025-05-10")),
    ("Yellowstone Transfer Systems", "HIST-YTS-3", D("2025-05-01"), D("2025-11-15"), D("2025-11-05")),
    ("Zenith Controls", "HIST-ZC-1", D("2024-06-01"), D("2024-12-01"), D("2024-12-10")),
    ("Zenith Controls", "HIST-ZC-2", D("2025-01-01"), D("2025-07-15"), D("2025-08-05")),
    ("Westgate Power", "HIST-WGP-1", D("2025-02-01"), D("2025-08-01"), D("2025-07-28")),
    ("Xerxes Electric", "HIST-XE-1", D("2025-04-01"), D("2025-10-01"), D("2025-10-15")),
])
xlsx_pos(ATS_OUT)

write_package(ATS_OUT, ATS_PKG, ATS_SCOPE, ATS_BIDS, ATS_SPEC, ATS_SUBMIT,
              ATS_LEVELED, ATS_RANK,
              expected_extra={"submittal_yellowstone_statuses": {}})

# Mark held-out packages
for out_path in (VFD_OUT, ATS_OUT):
    (out_path / "SPLIT.md").write_text("""# Data split

This package is in the **held-out test** set (packages 7-8).
Do NOT use this package for threshold tuning or prompt iteration.
Only run amber-suite eval on this package when measuring final performance.
""", encoding="utf-8")

for out_path in (UPS_OUT, MCC_OUT, BW_OUT):
    (out_path / "SPLIT.md").write_text("""# Data split

This package is in the **calibration** set (packages 3-6).
Never use the held-out test packages (sample_vfd, sample_ats) for tuning.
""", encoding="utf-8")

print("\nAll packages generated.")
print("Calibration: sample_ups, sample_mcc, sample_busway")
print("Held-out test: sample_vfd, sample_ats")
print("Dev (do not re-tune): sample_project, sample_transformers")
