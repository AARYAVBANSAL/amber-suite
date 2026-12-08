"""Generates the SYNTHETIC sample project used by the demo, tests and eval.

Everything here is invented: vendors, prices, specs, dates and history are fictional
and were written by the team for this hackathon. Spec clauses reference real
standards (e.g. UL 1558) only as generic technical vocabulary.

Outputs (data/sample_project/):
  spec_26_24_13.pdf, bid_A.pdf, bid_B.pdf, bid_C.pdf, submittal_B.pdf, submittal_C.pdf,
  schedule.xlsx, purchase_orders.xlsx, vendor_history.xlsx, package.json,
  ground_truth.json   <- what a perfect extractor would report (used by tests + `amber-suite eval`)
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).parent / "sample_project"
FOOT = "SYNTHETIC SAMPLE DOCUMENT - fictional company and data, created for the Kaya AI Grand Challenge."


def pdf(name: str, pages: list[list[str]]) -> None:
    st = getSampleStyleSheet()
    doc = SimpleDocTemplate(str(OUT / name), pagesize=letter, title=name)
    flow = []
    for i, page in enumerate(pages):
        for j, line in enumerate(page):
            flow.append(Paragraph(escape(line), st["Heading2"] if j == 0 else st["BodyText"]))
            flow.append(Spacer(1, 6))
        flow.append(Paragraph(escape(FOOT), st["Italic"]))
        if i < len(pages) - 1:
            flow.append(PageBreak())
    doc.build(flow)


# ------------------------------------------------------------------ package
SCOPE = [
    {"id": "S1", "description": "480 V, 3-phase, 3000 A switchgear lineup, complete", "required": True},
    {"id": "S2", "description": "Factory witness testing with owner attendance", "required": True},
    {"id": "S3", "description": "Seismic certification per IBC", "required": True},
    {"id": "S4", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
    {"id": "S5", "description": "Field startup and commissioning assistance", "required": True},
    {"id": "S6", "description": "Revenue-grade power metering, accuracy class 0.2", "required": True},
    {"id": "S7", "description": "24-month warranty from energization", "required": True},
]
PACKAGE = {"project_id": "ALPHA", "package_id": "ALPHA-26-24-13", "package_name": "480 V Switchgear Package",
           "scope_items": SCOPE, "need_by_date": "2027-09-01", "order_by_date": "2026-12-15", "budget_usd": 480000, "as_of": "2026-12-01"}


def cov(sid, status, quote=None):
    return {"scope_id": sid, "status": status, "quote": quote}


def item(desc, amt, sids, q, adder=False):
    return {"description": desc, "amount": amt, "scope_ids": sids, "is_optional_adder": adder, "quote": q, "locator": "p.1"}


# ------------------------------------------------------------------ bids
A_L = {
    "lineup": "480 V switchgear lineup, 3000 A bus, as specified: USD 372,000",
    "meter": "Revenue-grade power metering, class 0.2: USD 21,000",
    "docs": "Documentation, drawings and O&M manuals: USD 19,000",
    "total": "TOTAL LUMP SUM PRICE (base scope): USD 412,000",
    "lead": "Standard lead time is 36 weeks from release for fabrication.",
    "warr": "Warranty: 24 months from energization.",
    "x_wit": "Factory witness testing is excluded. Routine factory tests are performed without customer attendance.",
    "x_seis": "Seismic certification is excluded and can be quoted on request.",
    "x_frt": "Pricing is FOB factory. Freight and delivery to site are by others.",
    "x_su": "Field startup and commissioning services are excluded.",
    "esc": "Prices are valid for 30 days and are subject to escalation for orders released after that date.",
    "pay": "Payment: 30 percent with order, 60 percent on shipment, 10 percent net 30.",
}
BID_A = ["Alder Switchgear Co. - Quotation Q-2026-0417",
         "Alder Switchgear Co. is pleased to quote the following for the Project Alpha 480 V Switchgear Package.",
         A_L["lineup"], A_L["meter"], A_L["docs"], A_L["total"], A_L["lead"], A_L["warr"],
         "Alder Switchgear Co. has manufactured low-voltage power distribution equipment for many years."]
BID_A2 = ["Exclusions and qualifications", A_L["x_wit"], A_L["x_seis"], A_L["x_frt"], A_L["x_su"], A_L["esc"], A_L["pay"]]

B_L = {
    "lineup": "480 V switchgear lineup, 3000 A bus, as specified: USD 352,000",
    "meter": "Revenue-grade power metering, class 0.2: USD 20,000",
    "wit": "Factory witness test for up to two owner representatives: USD 14,500",
    "seis": "Seismic certification per IBC: USD 22,000",
    "frt": "Freight and delivery FOB jobsite: USD 31,000",
    "su": "Field startup and commissioning assistance, three days: USD 18,500",
    "docs": "Documentation, drawings and O&M manuals: USD 10,500",
    "total": "TOTAL LUMP SUM PRICE (all items above): USD 468,500",
    "lead": "Lead time is 40 weeks from release for fabrication.",
    "warr": "Warranty: 24 months from energization.",
    "valid": "Prices are valid for 60 days.",
    "cu": "Copper content is priced at today's market and adjusts by surcharge at time of shipment.",
    "pay": "Payment: net 30 after shipment.",
}
BID_B = ["Brightline Power Systems - Proposal BPS-7781",
         "Brightline Power Systems submits this proposal for the Project Alpha 480 V Switchgear Package.",
         B_L["lineup"], B_L["meter"], B_L["wit"], B_L["seis"], B_L["frt"], B_L["su"], B_L["docs"], B_L["total"], B_L["lead"], B_L["warr"]]
BID_B2 = ["Commercial terms", B_L["valid"], B_L["cu"], B_L["pay"]]

C_L = {
    "lineup": "480 V switchgear lineup, 3000 A aluminum bus: USD 325,000",
    "meter": "Basic multifunction metering, accuracy class 0.5: USD 11,800",
    "wit": "Factory witness test: USD 12,000",
    "seis": "Seismic certification per IBC: USD 26,500",
    "frt": "Freight and delivery to site: USD 28,000",
    "su": "Field startup and commissioning assistance: USD 16,000",
    "docs": "Documentation, drawings and O&M manuals: USD 18,500",
    "total": "TOTAL LUMP SUM PRICE (base scope): USD 437,800",
    "lead": "Lead time is 28 weeks from release.",
    "warr": "Standard warranty is 12 months from shipment.",
    "warr_adder": "Extended 24-month warranty from energization, add: USD 9,800",
    "x_meter": "Revenue-grade metering is not included.",
    "bus": "Bus bars are aluminum, tin-plated, in lieu of copper.",
    "valid": "This quotation is valid for 14 days.",
    "cancel": "Cancellation after release incurs a charge of 25 percent of the order value.",
}
BID_C = ["Cobalt Electric Manufacturing - Quote CEM-3302",
         "Cobalt Electric Manufacturing offers the following for the Project Alpha 480 V Switchgear Package.",
         C_L["lineup"], C_L["meter"], C_L["wit"], C_L["seis"], C_L["frt"], C_L["su"], C_L["docs"], C_L["total"], C_L["lead"], C_L["warr"], C_L["warr_adder"]]
BID_C2 = ["Qualifications", C_L["x_meter"], C_L["bus"], C_L["valid"], C_L["cancel"]]

TRUTH_BIDS = {
    "bid_A.pdf": dict(vendor_name="Alder Switchgear Co.", vendor_name_quote="Alder Switchgear Co. is pleased to quote", total_price=412000, total_quote=A_L["total"], lead_time_weeks=36, lead_time_quote=A_L["lead"], validity_days=30,
        line_items=[item("Switchgear lineup", 372000, ["S1"], A_L["lineup"]), item("Metering", 21000, ["S6"], A_L["meter"]), item("Documentation", 19000, [], A_L["docs"])],
        coverage=[cov("S1", "included", A_L["lineup"]), cov("S2", "excluded", A_L["x_wit"]), cov("S3", "excluded", A_L["x_seis"]), cov("S4", "excluded", A_L["x_frt"]), cov("S5", "excluded", A_L["x_su"]),
                  cov("S6", "included", A_L["meter"]), cov("S7", "included", A_L["warr"])],
        exclusions=[dict(text="Factory witness testing", scope_ids=["S2"], quote=A_L["x_wit"], locator="p.2"), dict(text="Seismic certification", scope_ids=["S3"], quote=A_L["x_seis"], locator="p.2"),
                    dict(text="Freight to site (FOB factory)", scope_ids=["S4"], quote=A_L["x_frt"], locator="p.2"), dict(text="Field startup and commissioning", scope_ids=["S5"], quote=A_L["x_su"], locator="p.2")],
        conditions=[dict(text="Price valid 30 days, then escalation", category="commercial", impact="high", quote=A_L["esc"], locator="p.2")]),
    "bid_B.pdf": dict(vendor_name="Brightline Power Systems", vendor_name_quote="Brightline Power Systems submits this proposal", total_price=468500, total_quote=B_L["total"], lead_time_weeks=40, lead_time_quote=B_L["lead"], validity_days=60,
        line_items=[item("Switchgear lineup", 352000, ["S1"], B_L["lineup"]), item("Metering", 20000, ["S6"], B_L["meter"]), item("Factory witness test", 14500, ["S2"], B_L["wit"]), item("Seismic certification", 22000, ["S3"], B_L["seis"]),
                    item("Freight", 31000, ["S4"], B_L["frt"]), item("Startup", 18500, ["S5"], B_L["su"]), item("Documentation", 10500, [], B_L["docs"])],
        coverage=[cov("S1", "included", B_L["lineup"]), cov("S2", "included", B_L["wit"]), cov("S3", "included", B_L["seis"]), cov("S4", "included", B_L["frt"]), cov("S5", "included", B_L["su"]),
                  cov("S6", "included", B_L["meter"]), cov("S7", "included", B_L["warr"])],
        exclusions=[], conditions=[dict(text="Copper surcharge adjusts at shipment", category="commercial", impact="medium", quote=B_L["cu"], locator="p.2")]),
    "bid_C.pdf": dict(vendor_name="Cobalt Electric Manufacturing", vendor_name_quote="Cobalt Electric Manufacturing offers the following", total_price=437800, total_quote=C_L["total"], lead_time_weeks=28, lead_time_quote=C_L["lead"], validity_days=14,
        line_items=[item("Switchgear lineup (aluminum bus)", 325000, ["S1"], C_L["lineup"]), item("Basic metering", 11800, ["S6"], C_L["meter"]), item("Factory witness test", 12000, ["S2"], C_L["wit"]), item("Seismic certification", 26500, ["S3"], C_L["seis"]),
                    item("Freight", 28000, ["S4"], C_L["frt"]), item("Startup", 16000, ["S5"], C_L["su"]), item("Documentation", 18500, [], C_L["docs"]), item("Extended 24-month warranty", 9800, ["S7"], C_L["warr_adder"], adder=True)],
        coverage=[cov("S1", "included", C_L["lineup"]), cov("S2", "included", C_L["wit"]), cov("S3", "included", C_L["seis"]), cov("S4", "included", C_L["frt"]), cov("S5", "included", C_L["su"]),
                  cov("S6", "partial", C_L["x_meter"]), cov("S7", "partial", C_L["warr"])],
        exclusions=[dict(text="Revenue-grade metering", scope_ids=["S6"], quote=C_L["x_meter"], locator="p.2")],
        conditions=[dict(text="Aluminum bus offered in lieu of copper", category="technical", impact="high", quote=C_L["bus"], locator="p.2"), dict(text="Quote valid only 14 days", category="commercial", impact="medium", quote=C_L["valid"], locator="p.2"),
                    dict(text="25% cancellation charge after release", category="commercial", impact="high", quote=C_L["cancel"], locator="p.2")]),
}

# ------------------------------------------------------------------ spec
Q = {
    "voltage": "Switchgear shall be rated 480 V, 3-phase, 4-wire, 60 Hz.",
    "bus": "Main bus shall be rated not less than 3000 A.",
    "cu": "Bus bars shall be copper.",
    "sccr": "Short-circuit current rating shall be not less than 65 kA at 480 V.",
    "encl": "Enclosures shall be NEMA 1.",
    "ul": "Switchgear shall be listed to UL 1558.",
    "brk": "Main and feeder breakers shall be draw-out type power circuit breakers.",
    "arc": "Switchgear shall include an arc-flash maintenance mode switch on each main breaker.",
    "meter": "Metering shall be revenue-grade with accuracy class not worse than 0.2.",
    "len": "Overall lineup length shall not exceed 240 in.",
    "seis": "Manufacturer shall provide seismic certification per IBC for the installed location.",
    "wit": "Manufacturer shall perform factory witness testing with owner attendance.",
    "warr": "Warranty shall be not less than 24 months from energization.",
    "om": "Manufacturer shall submit O&M manuals prior to shipment.",
    "spare": "Manufacturer should provide a recommended spare parts list.",
}
SPEC = [["SECTION 26 24 13 - LOW-VOLTAGE SWITCHGEAR (Project Alpha, fictional)", "PART 1 - GENERAL",
         "1.1 This section covers the main 480 V switchgear for the Project Alpha data hall electrical rooms.",
         "1.2 Related work includes grounding, busway and feeders, which are specified in other sections."],
        ["PART 2 - PRODUCTS", "2.1 RATINGS AND CONSTRUCTION", "2.1.A " + Q["voltage"], "2.1.B " + Q["bus"], "2.1.C " + Q["cu"], "2.1.D " + Q["sccr"], "2.1.E " + Q["encl"], "2.1.F " + Q["ul"],
         "2.1.G " + Q["brk"], "2.1.H " + Q["arc"], "2.1.I " + Q["len"]],
        ["2.2 METERING", "2.2.A " + Q["meter"], "PART 3 - EXECUTION AND CLOSEOUT", "3.1.A " + Q["seis"], "3.1.B " + Q["wit"], "3.2.A " + Q["warr"], "3.2.B " + Q["om"], "3.2.C " + Q["spare"]]]


def rq(clause, attr, kind, op, value, vtext, unit, mand, key, page):
    return dict(clause=clause, attribute=attr, kind=kind, operator=op, value=value, value_text=vtext, unit=unit, mandatory=mand, quote=Q[key], locator=f"p.{page}")


REQS = [rq("2.1.A", "rated_voltage", "numeric", "==", 480, None, "V", True, "voltage", 2), rq("2.1.A", "frequency", "numeric", "==", 60, None, "Hz", True, "voltage", 2),
        rq("2.1.B", "main_bus_rating", "numeric", ">=", 3000, None, "A", True, "bus", 2), rq("2.1.C", "bus_material", "enum", "==", None, "copper", None, True, "cu", 2),
        rq("2.1.D", "short_circuit_rating", "numeric", ">=", 65, None, "kA", True, "sccr", 2), rq("2.1.E", "enclosure_type", "enum", "==", None, "NEMA 1", None, True, "encl", 2),
        rq("2.1.F", "ul_listing", "enum", "==", None, "UL 1558", None, True, "ul", 2), rq("2.1.G", "breaker_type", "enum", "==", None, "draw-out", None, True, "brk", 2),
        rq("2.1.H", "arc_flash_maintenance_switch", "presence", "present", None, None, None, True, "arc", 2), rq("2.1.I", "lineup_length", "numeric", "<=", 240, None, "in", True, "len", 2),
        rq("2.2.A", "metering_accuracy_class", "numeric", "<=", 0.2, None, None, True, "meter", 3), rq("3.1.A", "seismic_certification", "presence", "present", None, None, None, True, "seis", 3),
        rq("3.1.B", "factory_witness_test", "presence", "present", None, None, None, True, "wit", 3), rq("3.2.A", "warranty_period", "numeric", ">=", 24, None, "months", True, "warr", 3),
        rq("3.2.B", "om_manuals", "presence", "present", None, None, None, True, "om", 3), rq("3.2.C", "spare_parts_list", "presence", "present", None, None, None, False, "spare", 3)]

# ------------------------------------------------------------------ submittals
def claim(q, value=None, text=None, unit=None, loc="p.1", judgement=None):
    return dict(found=True, quote=q, value=value, value_text=text, unit=unit, locator=loc, judgement=judgement)


SB = {"rated_voltage": claim("Rated voltage: 480 V, 3-phase, 4-wire, 60 Hz.", 480, None, "V"), "frequency": claim("Rated voltage: 480 V, 3-phase, 4-wire, 60 Hz.", 60, None, "Hz"),
      "main_bus_rating": claim("Main bus rating: 3200 A", 3200, None, "A"), "bus_material": claim("Bus material: tin-plated copper", None, "tin-plated copper"),
      "short_circuit_rating": claim("Short-circuit current rating: 65 kA at 480 V", 65, None, "kA"), "enclosure_type": claim("Enclosure: NEMA 1", None, "NEMA 1"),
      "ul_listing": claim("Listed to UL 1558", None, "UL 1558"), "breaker_type": claim("Main and feeder breakers: draw-out power circuit breakers", None, "draw-out"),
      "arc_flash_maintenance_switch": claim("Arc-flash maintenance mode switch provided on all main breakers.", None, "provided", None, "p.2"),
      "lineup_length": claim("Overall lineup length: 19.5 ft", 19.5, None, "ft"), "metering_accuracy_class": claim("Metering: revenue-grade, accuracy class 0.2", 0.2, None, None),
      "seismic_certification": claim("Seismic certification per IBC is attached as Appendix C.", None, "attached", None, "p.2"), "factory_witness_test": claim("Factory witness testing with owner attendance is included.", None, "included", None, "p.2"),
      "warranty_period": claim("Warranty: 24 months from energization.", 24, None, "months", "p.2"), "om_manuals": claim("O&M manuals will be delivered prior to shipment.", None, "yes", None, "p.2"),
      "spare_parts_list": dict(found=False, quote=None, value=None, value_text=None, unit=None, locator=None, judgement=None)}
SC = {"rated_voltage": claim("Rated voltage: 480 V, 3-phase, 4-wire, 60 Hz.", 480, None, "V"), "frequency": claim("Rated voltage: 480 V, 3-phase, 4-wire, 60 Hz.", 60, None, "Hz"),
      "main_bus_rating": claim("Main bus rating: 3000 A", 3000, None, "A"), "bus_material": claim("Bus material: aluminum, tin-plated", None, "aluminum, tin-plated"),
      "short_circuit_rating": claim("Short-circuit current rating: 65 kA at 480 V", 65, None, "kA"), "enclosure_type": claim("Enclosure: NEMA 1", None, "NEMA 1"),
      "ul_listing": claim("Listed to UL 1558", None, "UL 1558"), "breaker_type": claim("Breakers: fixed-mounted molded-case circuit breakers", None, "fixed-mounted molded-case"),
      "arc_flash_maintenance_switch": dict(found=False, quote=None, value=None, value_text=None, unit=None, locator=None, judgement=None),
      "lineup_length": claim("Overall lineup length: 252 in.", 252, None, "in"), "metering_accuracy_class": claim("Metering: multifunction meter, accuracy class 0.5", 0.5, None, None),
      "seismic_certification": claim("Seismic certification per IBC is included.", None, "included", None, "p.2"), "factory_witness_test": claim("Factory witness test is included.", None, "included", None, "p.2"),
      "warranty_period": claim("Warranty: 12 months from shipment.", 12, None, "months", "p.2"), "om_manuals": claim("O&M manuals will be delivered with the equipment.", None, "yes", None, "p.2"),
      "spare_parts_list": claim("A recommended spare parts list is included.", None, "included", None, "p.2")}


def sub_pdf(vendor, doc_no, claims):
    p1 = [f"{vendor} - Submittal {doc_no}: Low-voltage switchgear product data", f"Project Alpha, Section 26 24 13. Submitted by {vendor}."]
    p2 = ["Additional information"]
    for k, c in claims.items():
        if c["found"]:
            (p1 if c["locator"] == "p.1" else p2).append(c["quote"])
    return [p1, p2]


# ------------------------------------------------------------------ schedule / POs / history
D = date.fromisoformat
ACTS = [("A100", "Switchgear submittal review and approval", "2026-12-15", "2027-01-26", ""), ("A110", "Procure and deliver 480 V switchgear", "2027-01-26", "2027-08-25", "A100"),
        ("A150", "Complete electrical room slab and housekeeping pads", "2027-06-01", "2027-08-27", ""), ("A200", "Install 480 V main switchgear", "2027-09-01", "2027-09-22", "A110,A150"),
        ("A210", "Install busway and feeders", "2027-09-22", "2027-10-20", "A200"), ("A220", "Install UPS modules", "2027-08-30", "2027-10-04", "A150"),
        ("A230", "Install generators", "2027-08-02", "2027-09-24", "A150"), ("A240", "Install chilled water plant", "2027-07-12", "2027-09-10", ""),
        ("A250", "Set 2500 kVA transformers", "2027-08-16", "2027-09-03", "A150"), ("A300", "Energize main switchgear", "2027-10-20", "2027-10-27", "A210,A250"),
        ("A400", "Integrated systems testing", "2027-10-27", "2027-11-24", "A300,A220,A230,A240"), ("A500", "Substantial completion", "2027-11-24", "2027-11-24", "A400")]
POS = [("PO-1001", "UPS modules 750 kVA", "Nimbus UPS Inc", "2026-06-15", "2027-08-20", "ordered", "A220", "approved"),
       ("PO-1002", "2500 kVA padmount transformers (2)", "Terra Transformer Works", "2026-05-20", "2027-08-10", "in production", "A250", "approved"),
       ("PO-1003", "2 MW diesel gensets (3)", "Ironvale Power", "2026-07-01", "2027-07-29", "in production", "", "approved as noted"),
       ("PO-1004", "Chilled water plant - chillers (4)", "Polar Mechanical", "2026-04-10", "2027-06-30", "shipped", "A240", "approved"),
       ("PO-1005", "Busway 4000 A", "Alder Switchgear Co.", "2026-09-01", "2027-09-15", "ordered", "A210", "pending"),
       ("PO-1006", "UPS battery cabinets", "Nimbus UPS Inc", "2026-06-15", "2027-08-23", "ordered", "", "approved")]
HIST_VENDORS = {"Nimbus UPS Inc": (0.04, 0.10), "Terra Transformer Works": (0.18, 0.12), "Ironvale Power": (0.10, 0.08), "Polar Mechanical": (0.02, 0.05), "Alder Switchgear Co.": (0.14, 0.10),
                "Brightline Power Systems": (0.03, 0.04), "Cobalt Electric Manufacturing": (0.20, 0.15)}


def xlsx(name, header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(OUT / name)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pdf("spec_26_24_13.pdf", SPEC)
    pdf("bid_A.pdf", [BID_A, BID_A2])
    pdf("bid_B.pdf", [BID_B, BID_B2])
    pdf("bid_C.pdf", [BID_C, BID_C2])
    pdf("submittal_B.pdf", sub_pdf("Brightline Power Systems", "BPS-S-114", SB))
    pdf("submittal_C.pdf", sub_pdf("Cobalt Electric Manufacturing", "CEM-S-208", SC))
    xlsx("schedule.xlsx", ["Activity ID", "Activity Name", "Start", "Finish", "Predecessors"], [[a, n, D(s), D(f), p] for a, n, s, f, p in ACTS])
    xlsx("purchase_orders.xlsx", ["PO Number", "Item", "Vendor", "Order Date", "Promised Delivery", "Status", "Activity ID", "Submittal Status"],
         [[po, it, v, D(o), D(pd), st, act or None, sub] for po, it, v, o, pd, st, act, sub in POS])
    rng = random.Random(2026)
    hist = []
    for v, (mu, sd) in HIST_VENDORS.items():
        for k in range(14):
            lead = rng.choice([180, 210, 240, 270, 300])
            order = D("2024-01-15") + timedelta(days=rng.randint(0, 600))
            promised = order + timedelta(days=lead)
            slip = int(round(max(-0.05, rng.gauss(mu, sd)) * lead))
            hist.append([v, f"HIST-{v[:3].upper()}-{k + 1}", order, promised, promised + timedelta(days=slip)])
    xlsx("vendor_history.xlsx", ["Vendor", "PO", "Order Date", "Promised Delivery", "Actual Delivery"], hist)
    (OUT / "package.json").write_text(json.dumps(PACKAGE, indent=2))
    truth = {"scope": SCOPE, "bids": TRUTH_BIDS, "spec_requirements": REQS,
             "submittal_claims": {"submittal_B.pdf": {"vendor_marker": "Brightline Power Systems", "claims": SB}, "submittal_C.pdf": {"vendor_marker": "Cobalt Electric Manufacturing", "claims": SC}},
             "expected": {"headline_rank": ["bid_A.pdf", "bid_C.pdf", "bid_B.pdf"], "leveled_mid": {"bid_A.pdf": 496250, "bid_B.pdf": 468500, "bid_C.pdf": 456300}, "leveled_rank": ["bid_C.pdf", "bid_B.pdf", "bid_A.pdf"],
                          "submittal_C_statuses": {"deviates": ["bus_material", "breaker_type", "lineup_length", "metering_accuracy_class", "warranty_period"], "missing": ["arc_flash_maintenance_switch"]},
                          "submittal_B_statuses": {"missing": ["spare_parts_list"]}}}
    (OUT / "ground_truth.json").write_text(json.dumps(truth, indent=1))
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
