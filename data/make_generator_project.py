"""Generates calibration sample project: emergency diesel generator system (5 bids).

Planted traps:
  - Cascade Industrial Power: items add to USD 405,000 but stated total is USD 398,500 (arithmetic mismatch)
  - Delta PowerTech: price validity is 10 days from quote date — expires before order date

Expected result: recommend Echo Electric Group (cheapest leveled bid, passing submittal,
adequate delivery history), flag Cascade arithmetic mismatch and Delta validity caution.

Everything is invented: vendors, prices, specs, dates and history are fictional.
"""
from __future__ import annotations
import csv
import json
from datetime import date, timedelta
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).parent / "sample_generators"
OUT.mkdir(exist_ok=True)
FOOT = "SYNTHETIC SAMPLE DOCUMENT - fictional company and data, created for the Kaya AI Grand Challenge."
D = date.fromisoformat


def txt(name: str, content: str) -> None:
    (OUT / name).write_text(content.strip() + "\n", encoding="utf-8")


def xlsx_history(rows: list[tuple]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(("Vendor", "PO", "Order Date", "Promised Delivery", "Actual Delivery"))
    for r in rows:
        ws.append(r)
    wb.save(OUT / "vendor_history.xlsx")


def xlsx_pos(rows: list[tuple]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.append(("PO Number", "Activity ID", "Item", "Vendor", "Order Date", "Promised Delivery", "Status", "Submittal Status"))
    for r in rows:
        ws.append(r)
    wb.save(OUT / "purchase_orders.xlsx")


def csv_schedule(rows: list[tuple]) -> None:
    with open(OUT / "schedule.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(("Activity ID", "Activity Name", "Start", "Finish", "Predecessors"))
        for r in rows:
            w.writerow(r)


# ---------------------------------------------------------------------------
# Package context
# ---------------------------------------------------------------------------

ORDER_DATE = D("2027-02-01")
NEED_BY = D("2027-10-15")
QUOTE_DATE = D("2026-12-07")

PACKAGE = {
    "project_id": "DELTA-CTR",
    "package_id": "DELTA-CTR-27-32-00",
    "package_name": "Emergency Generator System (2000 kW)",
    "scope_items": [
        {"id": "G1", "description": "2000 kW standby diesel generator set, 480 V, 3-phase, 4-wire, 60 Hz, complete with engine, alternator and control panel", "required": True},
        {"id": "G2", "description": "Automatic transfer switch (ATS), 4000 A, bypass isolation type", "required": True},
        {"id": "G3", "description": "Sub-base fuel tank, minimum 500 gallons, integral with generator skid", "required": True},
        {"id": "G4", "description": "Outdoor weather-protective, sound-attenuated enclosure, NEMA 3R", "required": True},
        {"id": "G5", "description": "Factory acceptance test with certified test report", "required": True},
        {"id": "G6", "description": "Site startup and commissioning, one day", "required": True},
        {"id": "G7", "description": "24-month warranty from commissioning date", "required": True},
        {"id": "G8", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
    ],
    "need_by_date": str(NEED_BY),
    "order_by_date": str(ORDER_DATE),
    "budget_usd": 450000,
    "as_of": str(QUOTE_DATE),
}

# ---------------------------------------------------------------------------
# Spec document
# ---------------------------------------------------------------------------

txt("spec_26_32_00.txt", f"""
Section 26 32 00 - Emergency Generator Systems
Data Center Alpha — Division 26, Electrical

PART 1 — GENERAL

1.1 This section specifies a complete emergency diesel generator system for the Data Center Alpha project.
All equipment shall be new and shall conform to this specification.

PART 2 — PRODUCTS

2.1 Generator Set

A. Generator set shall be rated not less than 2000 kW at standby power, 0.8 power factor.

B. Generator shall be rated 480 volts, 3-phase, 4-wire, 60 Hz.

C. Engine shall be diesel-fueled, four-cycle.

D. Generator set shall conform to NFPA 110, Level 1 requirements.

2.2 Automatic Transfer Switch

A. Automatic transfer switch shall be rated not less than 4000 amperes.

B. Transfer switch shall be bypass isolation type.

C. Transfer switch shall conform to UL 1008.

2.3 Fuel System

A. Sub-base fuel tank shall have a minimum capacity of 500 gallons.

B. Tank shall be UL listed double-wall design.

2.4 Enclosure

A. Enclosure shall be rated NEMA 3R for outdoor installation.

B. Enclosure shall incorporate acoustic attenuation.

PART 3 — EXECUTION

3.1 Warranty

A. Warranty shall be not less than 24 months from date of commissioning.

3.2 Testing

A. Factory acceptance test shall be performed with certified test report.

B. Site startup and commissioning shall be performed by manufacturer's representative.

{FOOT}
""")

# ---------------------------------------------------------------------------
# Bid documents
# ---------------------------------------------------------------------------

BIDS_DEFINED = {
    "bid_alpine.txt": dict(
        vendor="Alpine Power Solutions",
        ref="Proposal APS-2026-0441",
        intro="is pleased to quote the following for the Data Center Alpha Emergency Generator Package",
        lead=22, validity=60,
        lines=[
            ("G1", "Generator set, 2000 kW standby, 480 V / 3-phase / 60 Hz, complete", 345000),
            ("G2", "Automatic transfer switch (ATS), 4000 A bypass isolation type", 29000),
            ("G3", "Sub-base fuel tank, 500 gallons", 12000),
            ("G4", "NEMA 3R outdoor sound-attenuated enclosure", 16000),
            ("G5", "Factory acceptance test with certified test report", 5000),
            ("G6", "Site startup and commissioning, one day", 3500),
            ("G7", "Warranty, 24 months from commissioning", 1500),
            ("G8", "Freight and delivery FOB jobsite", 8000),
        ],
        total=420000,
        notes2=[
            "Prices are valid for 60 days from the date of this proposal.",
            "Payment terms: 30 percent with purchase order, 70 percent on delivery.",
        ],
        excluded=[],
        adders=[],
    ),
    "bid_beacon.txt": dict(
        vendor="Beacon Generator Systems",
        ref="Quotation BGS-5912",
        intro="submits this quotation for the Data Center Alpha Emergency Generator Package",
        lead=20, validity=45,
        lines=[
            ("G1", "Generator set, 2000 kW standby, 480 V / 3-phase / 60 Hz, complete", 322000),
            ("G3", "Sub-base fuel tank, 500 gallons, integral with generator", 12000),
            ("G5", "Factory acceptance test with certified test report", 4500),
            ("G6", "Site startup and commissioning, one day", 3000),
            ("G7", "Warranty, 24 months from commissioning date", 1500),
            ("G8", "Freight and delivery FOB jobsite", 7000),
        ],
        total=350000,
        notes2=[
            "Automatic transfer switch (ATS), 4000 A bypass isolation, is excluded from base price. Optional adder: USD 24,000.",
            "NEMA 3R outdoor enclosure is excluded from base price. Optional adder: USD 19,000.",
            "Prices are valid for 45 days.",
        ],
        excluded=["G2", "G4"],
        adders=[("G2", 24000, "Automatic transfer switch (ATS), 4000 A bypass isolation, add: USD 24,000."),
                ("G4", 19000, "NEMA 3R outdoor sound-attenuated enclosure, add: USD 19,000.")],
    ),
    "bid_cascade.txt": dict(  # ARITHMETIC MISMATCH
        vendor="Cascade Industrial Power",
        ref="Quote CIP-2026-7731",
        intro="offers the following quotation for the Data Center Alpha Emergency Generator Package",
        lead=24, validity=30,
        lines=[
            ("G1", "Generator set, 2000 kW standby, 480 V, 3-phase, 60 Hz, complete", 338000),
            ("G2", "Automatic transfer switch, 4000 A bypass isolation", 26000),
            ("G3", "Sub-base fuel tank, 500 gallons", 11500),
            ("G4", "Outdoor NEMA 3R enclosure, sound-attenuated", 14500),
            ("G5", "Factory acceptance test with certified report", 4000),
            ("G6", "Startup and commissioning, one day", 2500),
            ("G7", "Warranty, 24 months from commissioning", 1500),
            ("G8", "Freight and delivery to site", 7000),
        ],
        total=398500,  # TRAP: items sum to 405,000 but stated total is 398,500
        notes2=[
            "Prices are valid for 30 days.",
            "Payment: net 30 days after delivery.",
        ],
        excluded=[],
        adders=[],
    ),
    "bid_delta.txt": dict(  # VALIDITY TRAP: 10-day quote
        vendor="Delta PowerTech",
        ref="Proposal DPT-Q-0882",
        intro="is pleased to quote the following for the Data Center Alpha Emergency Generator System",
        lead=18, validity=10,
        lines=[
            ("G1", "Generator set, 2000 kW standby, 480 V, 3-phase, 60 Hz", 325000),
            ("G2", "Transfer switch, 4000 A bypass isolation type", 25000),
            ("G3", "Fuel tank, 500 gallons, sub-base", 11000),
            ("G4", "Enclosure, NEMA 3R, sound-attenuated, outdoor", 13500),
            ("G5", "Factory acceptance test, certified report", 4000),
            ("G6", "Site startup and commissioning", 2500),
            ("G7", "Warranty, 24 months", 1000),
            ("G8", "Freight to jobsite", 6500),
        ],
        total=388500,
        notes2=[
            "This quotation is valid for 10 days from the date above.",
            "Payment: 50 percent with order, 50 percent prior to shipment.",
        ],
        excluded=[],
        adders=[],
    ),
    "bid_echo.txt": dict(  # EXCLUDES FREIGHT
        vendor="Echo Electric Group",
        ref="Quotation EEG-26-1105",
        intro="submits the following quotation for the Data Center Alpha Emergency Generator System",
        lead=19, validity=30,
        lines=[
            ("G1", "Generator set, 2000 kW standby, 480 V, 3-phase, 60 Hz, complete", 326000),
            ("G2", "Automatic transfer switch, 4000 A bypass isolation", 25500),
            ("G3", "Sub-base fuel tank, 500 gallons", 11000),
            ("G4", "NEMA 3R outdoor enclosure, sound-attenuated", 14000),
            ("G5", "Factory acceptance test with certified test report", 4000),
            ("G6", "Site startup and commissioning, one day", 2500),
            ("G7", "Warranty, 24 months from commissioning", 1000),
        ],
        total=384000,
        notes2=[
            "Pricing is FOB factory. Freight and delivery to site is by the buyer.",
            "Prices are valid for 30 days.",
        ],
        excluded=["G8"],
        adders=[],
    ),
}

for fname, b in BIDS_DEFINED.items():
    adder_lines = "\n".join(f"  {text}" for _, _, text in (b.get("adders") or []))
    items_lines = "\n".join(f"  {desc}: USD {amt:,}" for _, desc, amt in b["lines"])
    notes2_lines = "\n".join(b.get("notes2", []))
    content = f"""{b['vendor']} — {b['ref']}

{b['vendor']} {b['intro']}.

PROPOSAL SUMMARY

{items_lines}

TOTAL LUMP SUM PRICE (base scope): USD {b['total']:,}

Lead time: {b['lead']} weeks from release for fabrication.

{('OPTIONAL ADDERS\n' + adder_lines) if adder_lines else ''}

TERMS AND CONDITIONS
{notes2_lines}
{FOOT}
"""
    txt(fname, content)

# ---------------------------------------------------------------------------
# Submittal (Echo — the recommended vendor)
# ---------------------------------------------------------------------------

txt("submittal_echo.txt", f"""
Echo Electric Group — Product Data Submittal
Data Center Alpha Emergency Generator System
Submittal prepared for: Engineer of Record, Data Center Alpha

Echo Electric Group submits the following product data for the emergency generator system.

GENERATOR SET
Manufacturer: Echo Electric Group / engine by Cummins
Rated standby power: 2000 kW at 0.8 power factor, 480 V, 3-phase, 4-wire, 60 Hz
Engine: diesel-fueled, four-cycle, turbocharged
NFPA 110: Level 1 compliant

AUTOMATIC TRANSFER SWITCH
Type: bypass isolation
Rated current: 4000 A continuous
Listed to: UL 1008
Bypass isolation: included

FUEL TANK
Type: sub-base, double-wall, UL listed
Capacity: 500 gallons

ENCLOSURE
Type: outdoor, weather-protective
Rating: NEMA 3R
Acoustic attenuation: included

WARRANTY
Duration: 24 months from date of commissioning

TESTING
Factory acceptance test: included with certified test report

{FOOT}
""")

# ---------------------------------------------------------------------------
# Schedule
# ---------------------------------------------------------------------------

csv_schedule([
    ("GEN-100", "Generator submittal review and approval", "2027-02-01", "2027-02-22", ""),
    ("GEN-110", "Procure and deliver emergency generator system", "2027-02-22", "2027-07-15", "GEN-100"),
    ("GEN-120", "Site preparation — generator room slab and pad", "2027-05-01", "2027-07-30", ""),
    ("GEN-130", "Install emergency generator system", "2027-07-30", "2027-08-15", "GEN-110,GEN-120"),
    ("GEN-140", "Site startup, commissioning and load bank test", "2027-08-15", "2027-09-01", "GEN-130"),
    ("GEN-150", "Final acceptance and turnover", "2027-09-01", "2027-10-01", "GEN-140"),
])

# ---------------------------------------------------------------------------
# Vendor history
# ---------------------------------------------------------------------------

d = D
xlsx_history([
    # Beacon: 4 POs, all on time
    ("Beacon Generator Systems", "HIST-BGS-1", d("2024-03-15"), d("2024-10-01"), d("2024-09-28")),
    ("Beacon Generator Systems", "HIST-BGS-2", d("2024-07-20"), d("2025-02-15"), d("2025-02-10")),
    ("Beacon Generator Systems", "HIST-BGS-3", d("2025-01-10"), d("2025-08-01"), d("2025-07-25")),
    ("Beacon Generator Systems", "HIST-BGS-4", d("2025-06-01"), d("2026-01-15"), d("2026-01-20")),
    # Echo: 3 POs, 1 slightly late
    ("Echo Electric Group", "HIST-EEG-1", d("2024-05-01"), d("2024-11-15"), d("2024-11-10")),
    ("Echo Electric Group", "HIST-EEG-2", d("2024-11-01"), d("2025-05-20"), d("2025-05-28")),
    ("Echo Electric Group", "HIST-EEG-3", d("2025-04-01"), d("2025-11-15"), d("2025-11-05")),
    # Alpine: 5 POs, 2 late
    ("Alpine Power Solutions", "HIST-APS-1", d("2023-09-01"), d("2024-04-15"), d("2024-04-10")),
    ("Alpine Power Solutions", "HIST-APS-2", d("2024-02-01"), d("2024-08-20"), d("2024-10-15")),
    ("Alpine Power Solutions", "HIST-APS-3", d("2024-08-01"), d("2025-03-01"), d("2025-02-20")),
    ("Alpine Power Solutions", "HIST-APS-4", d("2025-01-15"), d("2025-09-01"), d("2025-11-05")),
    ("Alpine Power Solutions", "HIST-APS-5", d("2025-07-01"), d("2026-02-15"), d("2026-02-05")),
    # Cascade: 2 POs
    ("Cascade Industrial Power", "HIST-CIP-1", d("2024-06-01"), d("2025-02-15"), d("2025-03-10")),
    ("Cascade Industrial Power", "HIST-CIP-2", d("2025-02-01"), d("2025-10-01"), d("2025-09-25")),
    # Delta: 1 PO (insufficient for conformal)
    ("Delta PowerTech", "HIST-DPT-1", d("2025-03-01"), d("2025-09-15"), d("2025-09-10")),
])

# ---------------------------------------------------------------------------
# PO log (bidding phase — no existing POs for this package)
# ---------------------------------------------------------------------------

xlsx_pos([])  # no POs yet — package is at bidding stage

# ---------------------------------------------------------------------------
# Package.json
# ---------------------------------------------------------------------------

(OUT / "package.json").write_text(json.dumps(PACKAGE, indent=2), encoding="utf-8")

# ---------------------------------------------------------------------------
# Ground truth
# ---------------------------------------------------------------------------

SCOPE = PACKAGE["scope_items"]

# Items sum for each bid
def items_sum(bd):
    return sum(amt for _, _, amt in bd["lines"])

SPEC_REQS = [
    {"clause": "2.1.A", "attribute": "rated_standby_kw", "kind": "numeric", "operator": ">=", "value": 2000, "value_text": None, "unit": "kW", "mandatory": True,
     "quote": "Generator set shall be rated not less than 2000 kW at standby power, 0.8 power factor.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "rated_voltage", "kind": "numeric", "operator": "==", "value": 480, "value_text": None, "unit": "V", "mandatory": True,
     "quote": "Generator shall be rated 480 volts, 3-phase, 4-wire, 60 Hz.", "locator": "p.1"},
    {"clause": "2.1.B", "attribute": "frequency", "kind": "numeric", "operator": "==", "value": 60, "value_text": None, "unit": "Hz", "mandatory": True,
     "quote": "Generator shall be rated 480 volts, 3-phase, 4-wire, 60 Hz.", "locator": "p.1"},
    {"clause": "2.1.C", "attribute": "fuel_type", "kind": "enum", "operator": "==", "value": None, "value_text": "diesel", "unit": None, "mandatory": True,
     "quote": "Engine shall be diesel-fueled, four-cycle.", "locator": "p.1"},
    {"clause": "2.2.A", "attribute": "ats_amp_rating", "kind": "numeric", "operator": ">=", "value": 4000, "value_text": None, "unit": "A", "mandatory": True,
     "quote": "Automatic transfer switch shall be rated not less than 4000 amperes.", "locator": "p.2"},
    {"clause": "2.2.B", "attribute": "ats_type", "kind": "enum", "operator": "==", "value": None, "value_text": "bypass isolation", "unit": None, "mandatory": True,
     "quote": "Transfer switch shall be bypass isolation type.", "locator": "p.2"},
    {"clause": "2.3.A", "attribute": "fuel_tank_gallons", "kind": "numeric", "operator": ">=", "value": 500, "value_text": None, "unit": "gallons", "mandatory": True,
     "quote": "Sub-base fuel tank shall have a minimum capacity of 500 gallons.", "locator": "p.2"},
    {"clause": "2.4.A", "attribute": "enclosure_rating", "kind": "enum", "operator": "==", "value": None, "value_text": "NEMA 3R", "unit": None, "mandatory": True,
     "quote": "Enclosure shall be rated NEMA 3R for outdoor installation.", "locator": "p.2"},
    {"clause": "3.1.A", "attribute": "warranty_months", "kind": "numeric", "operator": ">=", "value": 24, "value_text": None, "unit": "months", "mandatory": True,
     "quote": "Warranty shall be not less than 24 months from date of commissioning.", "locator": "p.2"},
    {"clause": "3.2.A", "attribute": "factory_test", "kind": "presence", "operator": "present", "value": None, "value_text": None, "unit": None, "mandatory": True,
     "quote": "Factory acceptance test shall be performed with certified test report.", "locator": "p.2"},
]

SUBMITTAL_CLAIMS = {
    "submittal_echo.txt": {
        "vendor_marker": "Echo Electric Group",
        "claims": {
            "rated_standby_kw": {"found": True, "quote": "Rated standby power: 2000 kW at 0.8 power factor, 480 V, 3-phase, 4-wire, 60 Hz", "value": 2000, "value_text": None, "unit": "kW", "locator": "p.1", "judgement": None},
            "rated_voltage": {"found": True, "quote": "Rated standby power: 2000 kW at 0.8 power factor, 480 V, 3-phase, 4-wire, 60 Hz", "value": 480, "value_text": None, "unit": "V", "locator": "p.1", "judgement": None},
            "frequency": {"found": True, "quote": "Rated standby power: 2000 kW at 0.8 power factor, 480 V, 3-phase, 4-wire, 60 Hz", "value": 60, "value_text": None, "unit": "Hz", "locator": "p.1", "judgement": None},
            "fuel_type": {"found": True, "quote": "Engine: diesel-fueled, four-cycle, turbocharged", "value": None, "value_text": "diesel", "unit": None, "locator": "p.1", "judgement": None},
            "ats_amp_rating": {"found": True, "quote": "Rated current: 4000 A continuous", "value": 4000, "value_text": None, "unit": "A", "locator": "p.1", "judgement": None},
            "ats_type": {"found": True, "quote": "Type: bypass isolation", "value": None, "value_text": "bypass isolation", "unit": None, "locator": "p.1", "judgement": None},
            "fuel_tank_gallons": {"found": True, "quote": "Capacity: 500 gallons", "value": 500, "value_text": None, "unit": "gallons", "locator": "p.1", "judgement": None},
            "enclosure_rating": {"found": True, "quote": "Rating: NEMA 3R", "value": None, "value_text": "NEMA 3R", "unit": None, "locator": "p.1", "judgement": None},
            "warranty_months": {"found": True, "quote": "Duration: 24 months from date of commissioning", "value": 24, "value_text": None, "unit": "months", "locator": "p.1", "judgement": None},
            "factory_test": {"found": True, "quote": "Factory acceptance test: included with certified test report", "value": None, "value_text": "included", "unit": None, "locator": "p.1", "judgement": None},
        },
    }
}

# Leveled prices
# Alpine: full scope → leveled = 420,000
# Beacon: excl G2 (own adder 24,000) + G4 (own adder 19,000) → 350,000+43,000=393,000
# Cascade: arithmetic mismatch. Stated = 398,500. Full scope → leveled = 398,500
# Delta: full scope → leveled = 388,500
# Echo: excl G8. Peer G8 prices: Alpine=8000, Cascade=7000, Delta=6500. Mid=7000.
#        Leveled = 384,000 + 7,000 = 391,000

LEVELED_MID = {
    "bid_alpine.txt": 420000,
    "bid_beacon.txt": 393000,
    "bid_cascade.txt": 398500,
    "bid_delta.txt": 388500,
    "bid_echo.txt": 391000,
}

# Leveled rank: Delta(388.5k) < Echo(391k) < Beacon(393k) < Cascade(398.5k) < Alpine(420k)
LEVELED_RANK = ["bid_delta.txt", "bid_echo.txt", "bid_beacon.txt", "bid_cascade.txt", "bid_alpine.txt"]


def _bid_cov(b_key: str):
    b = BIDS_DEFINED[b_key]
    scope_ids_in_lines = {sid for sid, _, _ in b["lines"]}
    adder_ids = {sid for sid, _, _ in (b.get("adders") or [])}
    excl = set(b.get("excluded", []))
    cov = []
    for s in SCOPE:
        sid = s["id"]
        if sid in scope_ids_in_lines:
            # check if excluded in notes (Beacon G2/G4 are listed as excluded in notes2)
            if sid in excl:
                cov.append({"scope_id": sid, "status": "excluded", "quote": f"{sid} excluded from base price."})
            else:
                # find the line
                line = next((desc for s2, desc, _ in b["lines"] if s2 == sid), "")
                cov.append({"scope_id": sid, "status": "included", "quote": line})
        elif sid in adder_ids:
            adder_text = next((text for s2, _, text in (b.get("adders") or []) if s2 == sid), "")
            cov.append({"scope_id": sid, "status": "excluded", "quote": adder_text or f"{sid} available as adder."})
        elif sid in excl:
            cov.append({"scope_id": sid, "status": "excluded", "quote": f"{sid} excluded from this proposal."})
        else:
            cov.append({"scope_id": sid, "status": "excluded", "quote": f"{sid} not included."})
    return cov


def _bid_excl(b_key: str):
    b = BIDS_DEFINED[b_key]
    excls = []
    for sid in b.get("excluded", []):
        scope_desc = next((s["description"] for s in SCOPE if s["id"] == sid), sid)
        # find quote in notes2 or adders
        adder_match = next(
            (text for s2, _, text in (b.get("adders") or []) if s2 == sid), None
        )
        note_match = next(
            (n for n in b.get("notes2", []) if sid == "G2" and "ATS" in n or sid == "G4" and "enclosure" in n.lower() or sid == "G8" and "freight" in n.lower()), None
        )
        quote = adder_match or note_match or f"{scope_desc} excluded."
        excls.append({"text": scope_desc, "scope_ids": [sid], "quote": quote, "locator": "p.1"})
    return excls


BIDS_GT = {}
for fname, b in BIDS_DEFINED.items():
    # Find the total price the doc states
    stated_total = b["total"]
    lead = b["lead"]
    cov = _bid_cov(fname)
    excl = _bid_excl(fname)
    # Conditions
    conds = []
    if fname == "bid_delta.txt":
        conds.append({"text": "Price valid 10 days only", "category": "commercial", "impact": "high",
                      "quote": "This quotation is valid for 10 days from the date above.", "locator": "p.1"})
    if fname == "bid_echo.txt":
        conds.append({"text": "FOB factory — freight by buyer", "category": "commercial", "impact": "medium",
                      "quote": "Pricing is FOB factory. Freight and delivery to site is by the buyer.", "locator": "p.1"})

    line_items = [
        {"description": desc, "amount": amt, "scope_ids": [sid], "is_optional_adder": False,
         "quote": f"{desc}: USD {amt:,}", "locator": "p.1"}
        for sid, desc, amt in b["lines"]
    ]
    # Add adders
    for sid, amt, text in (b.get("adders") or []):
        line_items.append({"description": text, "amount": amt, "scope_ids": [sid], "is_optional_adder": True,
                           "quote": text, "locator": "p.1"})

    BIDS_GT[fname] = {
        "vendor_name": b["vendor"],
        "vendor_name_quote": f"{b['vendor']} {b['intro']}.",
        "total_price": stated_total,
        "total_quote": f"TOTAL LUMP SUM PRICE (base scope): USD {stated_total:,}",
        "lead_time_weeks": lead,
        "lead_time_quote": f"Lead time: {lead} weeks from release for fabrication.",
        "validity_days": b["validity"],
        "line_items": line_items,
        "coverage": cov,
        "exclusions": excl,
        "conditions": conds,
    }

GT = {
    "scope": SCOPE,
    "bids": BIDS_GT,
    "spec_requirements": SPEC_REQS,
    "submittal_claims": SUBMITTAL_CLAIMS,
    "expected": {
        "headline_rank": ["bid_delta.txt", "bid_echo.txt", "bid_beacon.txt", "bid_cascade.txt", "bid_alpine.txt"],
        "leveled_mid": LEVELED_MID,
        "leveled_rank": LEVELED_RANK,
        "arithmetic_mismatch": ["bid_cascade.txt"],
        "submittal_echo_statuses": {},  # all compliant
    },
}

(OUT / "ground_truth.json").write_text(json.dumps(GT, indent=2), encoding="utf-8")

# ---------------------------------------------------------------------------
# Split metadata
# ---------------------------------------------------------------------------

(OUT / "SPLIT.md").write_text("""# Data split

This package is in the **calibration** set (packages 3-6).
Never use the held-out test packages (sample_vfd, sample_ats) for tuning.
""", encoding="utf-8")

print(f"Generated {OUT} — {len(BIDS_DEFINED)} bids, 1 submittal")
print(f"  Traps: arithmetic mismatch (bid_cascade.txt), validity caution (bid_delta.txt)")
print(f"  Expected decision: recommend Echo Electric Group")
