"""Generates the SECOND synthetic sample project: eight bids for four pad-mount transformers.

Built to stress the suite the way a real bid tab does, not to make it look good:
  - eight bids, each covering something different
  - a bid whose line items do not add up to its stated total (Osprey)
  - a bid that includes freight on page 1 and excludes it on page 2 (Ridgeline)
  - a gap no other bid prices, so the leveled price is only a lower bound (Pinecrest warranty)
  - a vendor's own adder used instead of a peer estimate (Meridian seismic)
  - fine-print exclusions on page 2 (Kestrel, Quarry)
  - unit conversion in a submittal (34,500 V against a 34.5 kV requirement; Northgate)
  - a 10-day price validity that lapses before the order date (Quarry)
  - a vendor already late on another live PO (Kestrel)

Everything is invented: vendors, prices, specs, dates and history are fictional.
Expected values in ground_truth.json are computed here by plain arithmetic, independently of the suite's code.

Outputs: data/sample_transformers/
"""
from __future__ import annotations

import json
import random
import statistics
from datetime import date, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

from openpyxl import Workbook
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer

OUT = Path(__file__).parent / "sample_transformers"
FOOT = "SYNTHETIC SAMPLE DOCUMENT - fictional company and data, created for the Kaya AI Grand Challenge."
D = date.fromisoformat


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


def xlsx(name, header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(OUT / name)


SCOPE = [
    {"id": "S1", "description": "Four 2500 kVA pad-mount transformers, 34.5 kV to 480Y/277 V, complete", "required": True},
    {"id": "S2", "description": "Factory routine and impulse tests with certified test reports", "required": True},
    {"id": "S3", "description": "Freight and delivery to site (FOB jobsite)", "required": True},
    {"id": "S4", "description": "Offloading and setting on pads", "required": True},
    {"id": "S5", "description": "Seismic certification per IBC", "required": True},
    {"id": "S6", "description": "24-month warranty from energization", "required": True},
]
PACKAGE = {"project_id": "BETA", "package_id": "BETA-26-12-19", "package_name": "Pad-Mount Transformers (4 x 2500 kVA)", "scope_items": SCOPE,
           "need_by_date": "2027-11-01", "order_by_date": "2026-12-21", "budget_usd": 560000, "as_of": "2026-12-01"}
ORDER = D(PACKAGE["order_by_date"])
NAME = "the Project Beta pad-mount transformer package"


def usd(n: int) -> str:
    return f"USD {n:,}"


# Each bid: vendor, intro verb phrase, lines (key, text, amount, scope ids, adder), p2 lines, lead, validity, total stated
# coverage: sid -> (status, key of the quote)
BIDS = {
    "harbor": dict(vendor="Harbor Transformer Co.", ref="Quotation HTC-5521", intro="is pleased to quote", lead=50, validity=45,
                   lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V, as specified", 512000, ["S1"]),
                          ("tests", "Factory routine and impulse tests with certified reports", 18000, ["S2"]),
                          ("frt", "Freight and delivery FOB jobsite", 22000, ["S3"]), ("off", "Offloading and setting on pads", 9000, ["S4"]),
                          ("seis", "Seismic certification per IBC", 6000, ["S5"])],
                   notes1=[("warr", "Warranty: 24 months from energization.")],
                   p2=[("valid", "Prices are valid for 45 days."), ("pay", "Payment: 20 percent with order, 80 percent on delivery.")],
                   cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S5": "seis", "S6": "warr"}, partial=[], excluded={}, conditions=[]),
    "kestrel": dict(vendor="Kestrel Electric", ref="Proposal KE-0912", intro="submits this proposal for", lead=44, validity=30,
                    lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V", 468000, ["S1"]),
                           ("seis", "Seismic certification per IBC", 7500, ["S5"])],
                    notes1=[("tests", "Routine factory tests are included in the unit price."), ("warr", "Warranty: 24 months from energization.")],
                    p2=[("x_imp", "Impulse testing and certified test reports are excluded."), ("x_frt", "Prices are FOB factory; freight to site is by the buyer."),
                        ("x_off", "Offloading and setting are by others."), ("valid", "Prices are valid for 30 days."),
                        ("esc", "Core steel is subject to a price adjustment at time of shipment.")],
                    cov={"S1": "units", "S2": "tests", "S5": "seis", "S6": "warr"}, partial=["S2"], excluded={"S2": "x_imp", "S3": "x_frt", "S4": "x_off"},
                    conditions=[("esc", "Core steel price adjustment at shipment", "commercial", "high")]),
    "meridian": dict(vendor="Meridian Power Equipment", ref="Quote MPE-2207", intro="offers the following for", lead=36, validity=30,
                     lines=[("units", "Four 2500 kVA pad-mount transformers with aluminum windings", 455000, ["S1"]),
                            ("tests", "Factory routine and impulse tests with certified reports", 16000, ["S2"]),
                            ("frt", "Freight and delivery to site", 20000, ["S3"]), ("off", "Offloading and setting on pads", 8000, ["S4"])],
                     notes1=[("warr", "Warranty: 24 months from energization."), ("seis_add", "Seismic certification per IBC, add: USD 9,000")],
                     p2=[("x_seis", "Seismic certification is not included in the base price."), ("alu", "Windings are aluminum in lieu of copper."),
                         ("valid", "Prices are valid for 30 days.")],
                     cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S6": "warr"}, partial=[], excluded={"S5": "x_seis"},
                     adders=[("seis_add", 9000, ["S5"])],
                     conditions=[("alu", "Aluminum windings in lieu of copper", "technical", "high")]),
    "northgate": dict(vendor="Northgate Magnetics", ref="Proposal NM-77", intro="is pleased to propose", lead=30, validity=60,
                      lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V, copper windings", 548000, ["S1"]),
                             ("tests", "Factory routine and impulse tests with certified reports", 19500, ["S2"]),
                             ("frt", "Freight and delivery FOB jobsite", 24000, ["S3"]), ("off", "Offloading and setting on pads", 10500, ["S4"]),
                             ("seis", "Seismic certification per IBC", 7000, ["S5"])],
                      notes1=[("warr", "Warranty: 24 months from energization.")],
                      p2=[("valid", "Prices are valid for 60 days."), ("pay", "Payment: net 30 after delivery.")],
                      cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S5": "seis", "S6": "warr"}, partial=[], excluded={}, conditions=[]),
    "osprey": dict(vendor="Osprey Grid Solutions", ref="Quotation OGS-4410", intro="is pleased to quote", lead=46, validity=30, total_override=548000,
                   lines=[("units", "Four 2500 kVA pad-mount transformers, as specified", 490000, ["S1"]),
                          ("tests", "Factory routine and impulse tests with certified reports", 17000, ["S2"]),
                          ("frt", "Freight and delivery FOB jobsite", 21000, ["S3"]), ("off", "Offloading and setting on pads", 9500, ["S4"]),
                          ("seis", "Seismic certification per IBC", 6500, ["S5"])],
                   notes1=[("warr", "Warranty: 24 months from energization.")],
                   p2=[("valid", "Prices are valid for 30 days.")],
                   cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S5": "seis", "S6": "warr"}, partial=[], excluded={}, conditions=[]),
    "pinecrest": dict(vendor="Pinecrest Transformers", ref="Quote PT-3301", intro="offers the following for", lead=40, validity=30,
                      lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V", 497000, ["S1"]),
                             ("tests", "Factory routine and impulse tests with certified reports", 17500, ["S2"]),
                             ("frt", "Freight and delivery to site", 23000, ["S3"]), ("off", "Offloading and setting on pads", 8500, ["S4"]),
                             ("seis", "Seismic certification per IBC", 6000, ["S5"])],
                      notes1=[("warr", "Standard warranty is 12 months from shipment.")],
                      p2=[("valid", "Prices are valid for 30 days.")],
                      cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S5": "seis", "S6": "warr"}, partial=["S6"], excluded={}, conditions=[]),
    "quarry": dict(vendor="Quarry Electric Works", ref="Proposal QEW-118", intro="submits this proposal for", lead=60, validity=10,
                   lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V", 470000, ["S1"]),
                          ("tests", "Factory routine and impulse tests with certified reports", 15000, ["S2"]),
                          ("frt", "Freight and delivery to site", 19000, ["S3"]), ("seis", "Seismic certification per IBC", 5500, ["S5"])],
                   notes1=[("warr", "Warranty: 24 months from energization.")],
                   p2=[("x_off", "Offloading, rigging and setting are by others."), ("valid", "This proposal is valid for 10 days.")],
                   cov={"S1": "units", "S2": "tests", "S3": "frt", "S5": "seis", "S6": "warr"}, partial=[], excluded={"S4": "x_off"},
                   conditions=[("valid", "Proposal valid only 10 days", "commercial", "medium")]),
    "ridgeline": dict(vendor="Ridgeline Power", ref="Quotation RP-6620", intro="is pleased to quote", lead=42, validity=30,
                      lines=[("units", "Four 2500 kVA pad-mount transformers, 34.5 kV - 480Y/277 V", 480000, ["S1"]),
                             ("tests", "Factory routine and impulse tests with certified reports", 16500, ["S2"]),
                             ("off", "Offloading and setting on pads", 9000, ["S4"]), ("seis", "Seismic certification per IBC", 6000, ["S5"])],
                      notes1=[("frt", "Freight to jobsite is included."), ("warr", "Warranty: 24 months from energization.")],
                      p2=[("x_frt", "Freight is excluded; pricing is FOB factory."), ("valid", "Prices are valid for 30 days.")],
                      cov={"S1": "units", "S2": "tests", "S3": "frt", "S4": "off", "S5": "seis", "S6": "warr"}, partial=[], excluded={"S3": "x_frt"}, conditions=[]),
}


def build_bid(key: str, b: dict):
    vendor = b["vendor"]
    q: dict[str, tuple[str, str]] = {}  # key -> (quote, locator)
    p1 = [f"{vendor} - {b['ref']}", f"{vendor} {b['intro']} {NAME}."]
    items = []
    for k, text, amt, sids in b["lines"]:
        line = f"{text}: {usd(amt)}"
        p1.append(line)
        q[k] = (line, "p.1")
        items.append(dict(description=text[:40], amount=amt, scope_ids=sids, is_optional_adder=False, quote=line, locator="p.1"))
    total = b.get("total_override") or sum(x[2] for x in b["lines"])
    tq = f"TOTAL LUMP SUM PRICE (base scope): {usd(total)}"
    p1.append(tq)
    lq = f"Lead time is {b['lead']} weeks from release for manufacturing."
    p1.append(lq)
    for k, text in b["notes1"]:
        p1.append(text)
        q[k] = (text, "p.1")
    for k, amt, sids in b.get("adders", []):
        items.append(dict(description="Adder", amount=amt, scope_ids=sids, is_optional_adder=True, quote=q[k][0], locator="p.1"))
    p2 = ["Exclusions, qualifications and terms"]
    for k, text in b["p2"]:
        p2.append(text)
        q[k] = (text, "p.2")
    pdf(f"bid_{key}.pdf", [p1, p2])

    coverage = []
    for s in SCOPE:
        sid = s["id"]
        if sid in b["cov"]:
            status = "partial" if sid in b["partial"] else "included"
            coverage.append(dict(scope_id=sid, status=status, quote=q[b["cov"][sid]][0], locator=q[b["cov"][sid]][1]))
        elif sid in b["excluded"]:
            coverage.append(dict(scope_id=sid, status="excluded", quote=q[b["excluded"][sid]][0], locator="p.2"))
        else:
            coverage.append(dict(scope_id=sid, status="not_addressed", quote=None, locator=None))
    exclusions = [dict(text=q[k][0].rstrip("."), scope_ids=[sid], quote=q[k][0], locator="p.2") for sid, k in b["excluded"].items()]
    conditions = [dict(text=t, category=c, impact=i, quote=q[k][0], locator=q[k][1]) for k, t, c, i in b["conditions"]]
    truth = dict(vendor_name=vendor, vendor_name_quote=f"{vendor} {b['intro']}", total_price=total, total_quote=tq, total_locator="p.1",
                 lead_time_weeks=b["lead"], lead_time_quote=lq, validity_days=b["validity"], line_items=items, coverage=coverage,
                 exclusions=exclusions, conditions=conditions)
    return truth


# ------------------------------------------------------------------ spec + submittals
Q = {
    "kva": "Transformers shall be rated not less than 2500 kVA.",
    "pri": "Primary voltage shall be 34.5 kV.",
    "sec": "Secondary voltage shall be 480 V wye with neutral.",
    "wind": "Windings shall be copper.",
    "fluid": "Insulating fluid shall be natural ester.",
    "bil": "Primary basic impulse level shall be not less than 150 kV.",
    "imp": "Impedance shall be not less than 5.5 percent.",
    "sound": "Sound level shall not exceed 64 dB.",
    "eff": "Efficiency shall comply with DOE 10 CFR 431.",
    "seis": "Manufacturer shall provide seismic certification per IBC for the installed location.",
    "tests": "Manufacturer shall perform impulse tests and furnish certified test reports.",
    "warr": "Warranty shall be not less than 24 months from energization.",
    "spare": "Manufacturer should provide one spare set of primary bushings.",
}
SPEC = [["SECTION 26 12 19 - PAD-MOUNTED LIQUID-FILLED TRANSFORMERS (Project Beta, fictional)", "PART 1 - GENERAL",
         "1.1 This section covers four pad-mount transformers feeding the Project Beta data hall switchboards."],
        ["PART 2 - PRODUCTS", "2.1 RATINGS AND CONSTRUCTION", "2.1.A " + Q["kva"], "2.1.B " + Q["pri"], "2.1.C " + Q["sec"], "2.1.D " + Q["wind"],
         "2.1.E " + Q["fluid"], "2.1.F " + Q["bil"], "2.1.G " + Q["imp"], "2.1.H " + Q["sound"], "2.1.I " + Q["eff"]],
        ["PART 3 - EXECUTION AND CLOSEOUT", "3.1.A " + Q["seis"], "3.1.B " + Q["tests"], "3.2.A " + Q["warr"], "3.2.B " + Q["spare"]]]


def rq(clause, attr, kind, op, value, vtext, unit, mand, key, page):
    return dict(clause=clause, attribute=attr, kind=kind, operator=op, value=value, value_text=vtext, unit=unit, mandatory=mand, quote=Q[key], locator=f"p.{page}")


REQS = [rq("2.1.A", "rated_power", "numeric", ">=", 2500, None, "kVA", True, "kva", 2), rq("2.1.B", "primary_voltage", "numeric", "==", 34.5, None, "kV", True, "pri", 2),
        rq("2.1.C", "secondary_voltage", "numeric", "==", 480, None, "V", True, "sec", 2), rq("2.1.D", "winding_material", "enum", "==", None, "copper", None, True, "wind", 2),
        rq("2.1.E", "insulating_fluid", "enum", "==", None, "natural ester", None, True, "fluid", 2), rq("2.1.F", "basic_impulse_level", "numeric", ">=", 150, None, "kV", True, "bil", 2),
        rq("2.1.G", "impedance", "numeric", ">=", 5.5, None, "percent", True, "imp", 2), rq("2.1.H", "sound_level", "numeric", "<=", 64, None, "dB", True, "sound", 2),
        rq("2.1.I", "efficiency_standard", "enum", "==", None, "DOE 10 CFR 431", None, True, "eff", 2),
        rq("3.1.A", "seismic_certification", "presence", "present", None, None, None, True, "seis", 3),
        rq("3.1.B", "impulse_test_reports", "presence", "present", None, None, None, True, "tests", 3),
        rq("3.2.A", "warranty_period", "numeric", ">=", 24, None, "months", True, "warr", 3),
        rq("3.2.B", "spare_bushings", "presence", "present", None, None, None, False, "spare", 3)]


def claim(qt, value=None, text=None, unit=None, loc="p.1"):
    return dict(found=True, quote=qt, value=value, value_text=text, unit=unit, locator=loc, judgement=None)


NO = dict(found=False, quote=None, value=None, value_text=None, unit=None, locator=None, judgement=None)


def base_claims(**over):
    c = {"rated_power": claim("Rating: 2500 kVA", 2500, None, "kVA"), "primary_voltage": claim("Primary voltage: 34.5 kV", 34.5, None, "kV"),
         "secondary_voltage": claim("Secondary voltage: 480Y/277 V", 480, None, "V"), "winding_material": claim("Windings: copper", None, "copper"),
         "insulating_fluid": claim("Insulating fluid: natural ester", None, "natural ester"), "basic_impulse_level": claim("Primary BIL: 150 kV", 150, None, "kV"),
         "impedance": claim("Impedance: 5.75 percent", 5.75, None, "percent"), "sound_level": claim("Sound level: 62 dB", 62, None, "dB"),
         "efficiency_standard": claim("Efficiency: complies with DOE 10 CFR 431", None, "DOE 10 CFR 431"),
         "seismic_certification": claim("Seismic certification per IBC is included.", None, "included", None, "p.2"),
         "impulse_test_reports": claim("Impulse tests performed; certified test reports furnished.", None, "furnished", None, "p.2"),
         "warranty_period": claim("Warranty: 24 months from energization.", 24, None, "months", "p.2"),
         "spare_bushings": claim("One spare set of primary bushings is included.", None, "included", None, "p.2")}
    c.update(over)
    return c


SUBS = {
    "harbor": base_claims(),
    "northgate": base_claims(primary_voltage=claim("Primary voltage: 34,500 V delta", 34500, None, "V"), spare_bushings=NO),
    "meridian": base_claims(winding_material=claim("Windings: aluminum", None, "aluminum"), insulating_fluid=claim("Insulating fluid: mineral oil", None, "mineral oil")),
    "kestrel": base_claims(sound_level=claim("Sound level: 66 dB", 66, None, "dB"), impulse_test_reports=NO, spare_bushings=NO),
}
SUB_EXPECT = {
    "harbor": {},
    "northgate": {"missing": ["spare_bushings"]},
    "meridian": {"deviates": ["winding_material", "insulating_fluid"]},
    "kestrel": {"deviates": ["sound_level"], "missing": ["impulse_test_reports", "spare_bushings"]},
}


def sub_pdf(key, vendor, claims):
    p1 = [f"{vendor} - Submittal: pad-mount transformer product data", f"Project Beta, Section 26 12 19. Submitted by {vendor}."]
    p2 = ["Additional information"]
    for c in claims.values():
        if c["found"]:
            (p1 if c["locator"] == "p.1" else p2).append(c["quote"])
    pdf(f"submittal_{key}.pdf", [p1, p2])


# ------------------------------------------------------------------ schedule / POs / history
ACTS = [("T100", "Transformer submittal review and approval", "2026-12-21", "2027-01-29", ""),
        ("T110", "Procure and deliver pad-mount transformers", "2027-01-29", "2027-10-25", "T100"),
        ("T150", "Complete transformer pads and duct banks", "2027-08-02", "2027-10-29", ""),
        ("T200", "Set pad-mount transformers", "2027-11-01", "2027-11-12", "T110,T150"),
        ("T210", "Terminate medium-voltage cables", "2027-11-12", "2027-11-30", "T200"),
        ("T220", "Install medium-voltage switchgear", "2027-10-04", "2027-11-05", "T150"),
        ("T300", "Energize site substation", "2027-11-30", "2027-12-07", "T210,T220"),
        ("T400", "Commissioning and integrated testing", "2027-12-07", "2028-01-14", "T300"),
        ("T500", "Substantial completion", "2028-01-14", "2028-01-14", "T400")]
POS = [("PO-2001", "Medium-voltage switchgear 34.5 kV", "Kestrel Electric", "2026-03-02", "2027-09-20", "in production", "T220", "approved"),
       ("PO-2002", "Duct bank conduit and fittings", "Summit Supply", "2026-09-14", "2027-07-15", "ordered", "T150", "approved"),
       ("PO-2003", "Grounding materials", "Summit Supply", "2026-10-01", "2027-07-01", "ordered", "", "approved")]
HIST = {"Harbor Transformer Co.": (0.05, 0.05), "Kestrel Electric": (0.16, 0.08), "Meridian Power Equipment": (0.14, 0.10), "Northgate Magnetics": (0.01, 0.03),
        "Osprey Grid Solutions": (0.08, 0.06), "Pinecrest Transformers": (0.06, 0.05), "Quarry Electric Works": (0.10, 0.08), "Ridgeline Power": (0.09, 0.07),
        "Summit Supply": (0.02, 0.03)}


def expected_leveled(truths: dict) -> dict[str, dict]:
    """Independent re-statement of the leveling rule: vendor's own adder, else median of peers' single-scope line items, else unpriced."""
    req = [s["id"] for s in SCOPE]
    cov = {doc: {c["scope_id"]: c["status"] for c in t["coverage"]} for doc, t in truths.items()}
    for doc, t in truths.items():  # a bid that both includes and excludes an item is treated as partial
        for e in t["exclusions"]:
            for sid in e["scope_ids"]:
                if cov[doc].get(sid) == "included":
                    cov[doc][sid] = "partial"
    out = {}
    for doc, t in truths.items():
        mids, lower = 0.0, False
        for sid in req:
            st = cov[doc][sid]
            if st == "included":
                continue
            own = [li["amount"] for li in t["line_items"] if li["is_optional_adder"] and sid in li["scope_ids"]]
            if own:
                mids += own[0]
                continue
            peers = [li["amount"] for d2, t2 in truths.items() if d2 != doc and cov[d2][sid] == "included"
                     for li in t2["line_items"] if not li["is_optional_adder"] and li["scope_ids"] == [sid]]
            if not peers:
                lower = True
                continue
            mine = sum(li["amount"] for li in t["line_items"] if not li["is_optional_adder"] and li["scope_ids"] == [sid]) if st == "partial" else 0
            mids += statistics.median([max(0, p - mine) for p in peers])
        out[doc] = {"leveled_mid": t["total_price"] + mids, "lower_bound": lower}
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    pdf("spec_26_12_19.pdf", SPEC)
    truths = {f"bid_{k}.pdf": build_bid(k, b) for k, b in BIDS.items()}
    for k, claims in SUBS.items():
        sub_pdf(k, BIDS[k]["vendor"], claims)
    xlsx("schedule.xlsx", ["Activity ID", "Activity Name", "Start", "Finish", "Predecessors"], [[a, n, D(s), D(f), p] for a, n, s, f, p in ACTS])
    xlsx("purchase_orders.xlsx", ["PO Number", "Item", "Vendor", "Order Date", "Promised Delivery", "Status", "Activity ID", "Submittal Status"],
         [[po, it, v, D(o), D(pd), st, act or None, sub] for po, it, v, o, pd, st, act, sub in POS])
    rng = random.Random(1219)
    hist = []
    for v, (mu, sd) in HIST.items():
        for k in range(12):
            lead = rng.choice([200, 230, 260, 290, 320])
            order = D("2024-02-01") + timedelta(days=rng.randint(0, 600))
            promised = order + timedelta(days=lead)
            slip = int(round(max(-0.04, rng.gauss(mu, sd)) * lead))
            hist.append([v, f"H-{v[:3].upper()}-{k + 1}", order, promised, promised + timedelta(days=slip)])
    xlsx("vendor_history.xlsx", ["Vendor", "PO", "Order Date", "Promised Delivery", "Actual Delivery"], hist)
    (OUT / "package.json").write_text(json.dumps(PACKAGE, indent=2))

    lev = expected_leveled(truths)
    head = sorted(truths, key=lambda d: truths[d]["total_price"])
    ranked = sorted(lev, key=lambda d: (lev[d]["leveled_mid"], lev[d]["lower_bound"]))
    truth = {"scope": SCOPE, "bids": truths, "spec_requirements": REQS,
             "submittal_claims": {f"submittal_{k}.pdf": {"vendor_marker": BIDS[k]["vendor"], "claims": c} for k, c in SUBS.items()},
             "expected": {"headline_rank": head, "leveled_mid": {d: v["leveled_mid"] for d, v in lev.items()},
                          "lower_bound": [d for d, v in lev.items() if v["lower_bound"]], "leveled_rank": ranked,
                          "arithmetic_mismatch": ["bid_osprey.pdf"], "internal_contradiction": ["bid_ridgeline.pdf"],
                          **{f"submittal_{k}_statuses": v for k, v in SUB_EXPECT.items()}}}
    (OUT / "ground_truth.json").write_text(json.dumps(truth, indent=1))
    print("wrote", sorted(p.name for p in OUT.iterdir()))
    for d in ranked:
        print(f"  {d:<22} headline {truths[d]['total_price']:>9,.0f}  leveled {lev[d]['leveled_mid']:>9,.0f}{' (lower bound)' if lev[d]['lower_bound'] else ''}  lead {truths[d]['lead_time_weeks']} wk")


if __name__ == "__main__":
    main()
