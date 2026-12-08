"""Decision report for a procurement manager: one self-contained HTML file + an Excel workbook.

The HTML works offline (no CDN). Every finding is clickable and opens the source page with the
quoted text highlighted, so a person can check any claim in one click.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .core.docs import load_document
from .core.schemas import DocRef, Envelope
from .pipeline import PackageDecision, PackageInput


def _collect_docs(env: Envelope[PackageDecision], inp: PackageInput | None) -> dict[str, list[dict]]:
    """name -> [{loc, text}] for every document a source points at."""
    refs: dict[str, DocRef] = {}
    if inp:
        for r in [*inp.bids, inp.spec, *inp.submittals, inp.schedule, inp.purchase_orders, inp.vendor_history, inp.rfq]:
            if r and r.path:
                refs[r.name or Path(r.path).name] = r
    wanted = {s.doc for f in env.findings for s in f.sources}
    out: dict[str, list[dict]] = {}
    for name in wanted:
        r = refs.get(name)
        if not r:
            continue
        try:
            d = load_document(r)
        except Exception:  # noqa: BLE001 - viewer is best-effort; quotes remain visible
            continue
        out[name] = [{"loc": p.locator, "text": p.text[:6000]} for p in d.pages[:300]]
    return out


def _build_provenance(env: Envelope[PackageDecision]) -> dict:
    """Build the 'How this was decided' provenance data for the report."""
    spans = env.meta.spans if env.meta else []
    d = env.result

    # Phase summaries with finding counts
    phases = []
    phases.append({
        "name": "bid_leveling",
        "label": "Bid leveling",
        "description": (
            f"Extracted and normalised {len(d.leveling.result.bids) if d.leveling.result else 0} bids. "
            f"Found {sum(len(b.gaps) for b in d.leveling.result.bids) if d.leveling.result else 0} scope gaps "
            f"across {len(d.leveling.result.bids) if d.leveling.result else 0} vendors."
        ),
        "findings": [f.summary for f in d.leveling.findings[:6]],
        "spans": [s for s in spans if s.get("phase") == "bid_leveling"],
    })

    for vendor, env_c in d.compliance.items():
        if not env_c.result:
            continue
        ok = sum(1 for i in env_c.result.items if i.status == "compliant")
        bad = sum(1 for i in env_c.result.items if i.mandatory and i.status in {"deviates", "missing"})
        phases.append({
            "name": f"compliance_{vendor}",
            "label": f"Spec compliance: {vendor}",
            "description": (
                f"Checked {len(env_c.result.items)} requirements. "
                f"{ok} compliant, {bad} mandatory problem(s). "
                f"Recommendation: {env_c.result.recommended_action.replace('_', ' ')}."
            ),
            "findings": [f.summary for f in env_c.findings[:4]],
            "spans": [s for s in spans if s.get("phase") == "compliance"],
        })

    if d.delivery_risk and d.delivery_risk.result:
        ranked = d.delivery_risk.result.ranked
        late = sum(1 for f in ranked if f.risk_tier in {"critical", "high"})
        phases.append({
            "name": "delivery_risk",
            "label": "Delivery risk",
            "description": (
                f"Monte Carlo simulation ({d.delivery_risk.result.assumptions.get('simulations', '?')} runs) "
                f"on {len(ranked)} prospective orders. "
                f"{late} at high/critical risk of arriving after need-by."
            ),
            "findings": [f.summary for f in d.delivery_risk.findings[:4]],
            "spans": [],  # delivery_risk is code-only (no LLM calls)
        })

    phases.append({
        "name": "decision",
        "label": "Decision",
        "description": f"Outcome: {d.outcome.replace('_', ' ')}. {d.summary}",
        "findings": [f.summary for f in env.findings[:1]],
        "spans": [s for s in spans if s.get("phase") == "decision"],
    })

    # Per-phase token totals
    phase_tokens: dict[str, dict] = {}
    for s in spans:
        ph = s.get("phase", "unknown")
        pt = phase_tokens.setdefault(ph, {"input": 0, "output": 0, "calls": 0, "duration_ms": 0})
        pt["input"] += s.get("gen_ai.usage.input_tokens", 0)
        pt["output"] += s.get("gen_ai.usage.output_tokens", 0)
        pt["calls"] += 1
        pt["duration_ms"] += s.get("duration_ms", 0)

    return {
        "phases": phases,
        "phase_tokens": phase_tokens,
        "total_spans": len(spans),
        "decision_basis": d.decision_basis,
        "disagreements": [x.model_dump(mode="json") for x in d.disagreements],
    }


def build_payload(env: Envelope[PackageDecision], inp: PackageInput | None = None) -> dict:
    d = env.result
    lev = d.leveling.result
    comp = {v: e.result.model_dump(mode="json") for v, e in d.compliance.items() if e.result}
    risk = d.delivery_risk.result.model_dump(mode="json") if d.delivery_risk and d.delivery_risk.result else None
    return {
        "generated": date.today().isoformat(),
        "decision": {"package_id": d.package_id, "outcome": d.outcome, "vendor": d.recommended_vendor, "bid_id": d.recommended_bid_id, "summary": d.summary,
                     "confidence": env.confidence, "actions": d.required_actions, "handoff": env.handoff.model_dump(mode="json"), "warnings": env.warnings,
                     "candidates": [c.model_dump(mode="json") for c in d.candidates],
                     "options": [o.model_dump(mode="json") for o in d.options], "tradeoffs": d.tradeoffs,
                     "disagreements": [x.model_dump(mode="json") for x in d.disagreements],
                     "vendor_requests": [r.model_dump(mode="json") for r in d.vendor_requests],
                     "basis": d.decision_basis,
                     "delay_cost_per_day": d.delay_cost_per_day},
        "leveling": lev.model_dump(mode="json") if lev else None,
        "compliance": comp, "risk": risk,
        "findings": [f.model_dump(mode="json") for f in env.findings[1:]],
        "meta": env.meta.model_dump(mode="json") if env.meta else None,
        "docs": _collect_docs(env, inp),
        "provenance": _build_provenance(env),
    }


def render_html(env: Envelope[PackageDecision], inp: PackageInput | None = None) -> str:
    data = json.dumps(build_payload(env, inp), ensure_ascii=False).replace("</", "<\\/")
    return _TEMPLATE.replace("__DATA__", data)


def write_html(env: Envelope[PackageDecision], path: str | Path, inp: PackageInput | None = None) -> Path:
    p = Path(path)
    p.write_text(render_html(env, inp), encoding="utf-8")
    return p


# ------------------------------------------------------------------ Excel

def export_xlsx(env: Envelope[PackageDecision], path: str | Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter as L

    d = env.result
    lev = d.leveling.result
    wb = Workbook()
    hdr = PatternFill("solid", fgColor="14213D")
    hf = Font(bold=True, color="FFFFFF")
    fills = {"included": "C8E6C9", "excluded": "F8C9C4", "partial": "FFE0A3", "not_addressed": "F8C9C4", "unverified": "E0E0E0"}

    def head(ws, row, vals):
        for i, v in enumerate(vals, 1):
            c = ws.cell(row=row, column=i, value=v)
            c.fill, c.font = hdr, hf

    ws = wb.active
    ws.title = "Decision"
    ws.append(["Package", d.package_id])
    ws.append(["Outcome", d.outcome.replace("_", " ")])
    ws.append(["Recommended", d.recommended_vendor or "none"])
    ws.append(["Confidence", env.confidence])
    ws.append(["Summary", d.summary])
    ws.append([])
    ws.append(["Actions before award"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for a in d.required_actions:
        ws.append(["", a])
    ws.append([])
    ws.append(["Needs a human"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
    for r in env.handoff.reasons:
        ws.append(["", r])
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 120

    ws = wb.create_sheet("Total cost")
    ws.append(["Cost of one day of project delay (USD/day) - edit me", d.delay_cost_per_day])
    ws["B1"].fill = PatternFill("solid", fgColor="FFF1D6")
    ws.append([])
    head(ws, 3, ["Vendor", "Leveled price (mid)", "Expected project slip (days)", "P(late)", "Spec compliance", "Eligible", "Price + delay cost", "Rank (eligible only)"])
    n0 = 4
    for k, c in enumerate(d.candidates):
        r = n0 + k
        ws.append([c.vendor, c.leveled_mid, c.mean_project_slip_days or 0, c.p_late, c.compliance.replace("_", " "), "no" if c.compliance_class == "fail" else "yes",
                   f"=B{r}+C{r}*$B$1", f'=IF(F{r}="yes",COUNTIFS($F${n0}:$F${n0 + len(d.candidates) - 1},"yes",$G${n0}:$G${n0 + len(d.candidates) - 1},"<"&G{r})+1,"-")'])
        for col in "BG":
            ws[f"{col}{r}"].number_format = "#,##0"
        ws[f"D{r}"].number_format = "0%"
    ws.append([])
    ws.append(["Type a $/day in B1: column G and the ranking recalculate. Bids that fail the spec are never eligible."])
    for t in d.tradeoffs:
        ws.append([t])
    for col, w in zip("ABCDEFGH", (34, 18, 24, 10, 22, 10, 20, 20)):
        ws.column_dimensions[col].width = w

    if d.vendor_requests:
        ws = wb.create_sheet("Vendor requests")
        head(ws, 1, ["Vendor", "#", "Question", "Subject"])
        for r in d.vendor_requests:
            for n, a in enumerate(r.asks, 1):
                ws.append([r.vendor, n, a, r.subject if n == 1 else ""])
                ws.cell(row=ws.max_row, column=3).alignment = Alignment(wrap_text=True, vertical="top")
        for col, w in zip("ABCD", (30, 5, 110, 50)):
            ws.column_dimensions[col].width = w

    if lev:
        bids = lev.bids
        ws = wb.create_sheet("Leveling")
        head(ws, 1, ["Scope item (mid adder editable)"] + [b.vendor for b in bids])
        ws.append(["Bid total (verified)"] + [b.headline_total for b in bids])
        scope = lev.scope
        for sc in scope:
            row = [f"{sc.id} {sc.description}"]
            for b in bids:
                g = next((g for g in b.gaps if g.scope_id == sc.id), None)
                row.append(g.adder_mid if g and g.adder_mid is not None else 0)
            ws.append(row)
        n = len(scope)
        ws.append(["Leveled total (mid) = total + adders"] + [f"=IF({L(i)}2=\"\",\"n/a\",SUM({L(i)}2:{L(i)}{2 + n}))" for i in range(2, len(bids) + 2)])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.append(["Leveled low"] + [b.leveled_low for b in bids])
        ws.append(["Leveled high"] + [b.leveled_high for b in bids])
        ws.append(["Lower bound only (unpriced gaps)"] + ["yes" if b.leveled_is_lower_bound else "no" for b in bids])
        ws.append(["Lead time (weeks)"] + [b.lead_time_weeks for b in bids])
        ws.append(["Expected delivery"] + [b.expected_delivery for b in bids])
        ws.append(["Meets need-by"] + [("yes" if b.meets_need_by else "NO" if b.meets_need_by is False else "?") for b in bids])
        ws.append([])
        ws.append(["Edit any adder above and the leveled total recalculates."])
        ws.column_dimensions["A"].width = 52
        for i in range(2, len(bids) + 2):
            ws.column_dimensions[L(i)].width = 26
            for r in range(2, 3 + n + 1):
                ws.cell(row=r, column=i).number_format = "#,##0"

        ws = wb.create_sheet("Scope coverage")
        head(ws, 1, ["Scope item"] + [b.vendor for b in bids])
        for sc in scope:
            ws.append([f"{sc.id} {sc.description}"] + [b.coverage.get(sc.id, "") for b in bids])
            for i, b in enumerate(bids, 2):
                st = b.coverage.get(sc.id, "")
                if st in fills:
                    ws.cell(row=ws.max_row, column=i).fill = PatternFill("solid", fgColor=fills[st])
        ws.column_dimensions["A"].width = 52
        for i in range(2, len(bids) + 2):
            ws.column_dimensions[L(i)].width = 26

        ws = wb.create_sheet("Gaps and conditions")
        head(ws, 1, ["Vendor", "Type", "Item", "Status / impact", "Adder low", "Adder mid", "Adder high", "Basis", "Source"])
        for b in bids:
            for g in b.gaps:
                s = g.basis_sources[0]
                ws.append([b.vendor, "gap", g.scope, g.status, g.adder_low, g.adder_mid, g.adder_high, g.basis, f"{s.doc} {s.locator}"])
            for c in b.conditions:
                ws.append([b.vendor, "condition", c["text"], c["impact"], None, None, None, c["category"], f"{c['source']['doc']} {c['source']['locator']}"])
        for col, w in zip("ABCDEFGHI", (30, 12, 55, 16, 12, 12, 12, 16, 28)):
            ws.column_dimensions[col].width = w

    for vendor, e in d.compliance.items():
        if not e.result:
            continue
        ws = wb.create_sheet(("Spec - " + vendor.split()[0])[:31])
        head(ws, 1, ["Req", "Clause", "Attribute", "Required", "Provided", "Status", "Severity", "Confidence", "Needs human", "Spec source", "Submittal source"])
        for i in e.result.items:
            ws.append([i.req_id, i.clause, i.attribute, i.required, i.provided, i.status, i.severity, i.confidence, "yes" if i.needs_human else "",
                       f"{i.spec_source.doc} {i.spec_source.locator}" + ("" if i.spec_source.verified else " (unverified)"),
                       f"{i.submittal_source.doc} {i.submittal_source.locator}" if i.submittal_source else ""])
            col = {"deviates": "F8C9C4", "missing": "F8C9C4", "unclear": "FFE0A3", "compliant": "C8E6C9"}[i.status]
            ws.cell(row=ws.max_row, column=6).fill = PatternFill("solid", fgColor=col)
        for col, w in zip("ABCDEFGHIJK", (7, 9, 30, 22, 26, 11, 10, 11, 12, 30, 30)):
            ws.column_dimensions[col].width = w

    if d.delivery_risk and d.delivery_risk.result:
        ws = wb.create_sheet("Delivery risk")
        head(ws, 1, ["PO", "Item", "Vendor", "Linked activity", "Need-by", "Arrival P50", "Arrival P80", "Arrival P90", "P(late)", "P(moves finish)", "Mean slip days", "Tier", "Confidence", "Basis"])
        for f in d.delivery_risk.result.ranked:
            ws.append([f.po_id, f.item, f.vendor, f"{f.linked_activity_id or ''} {f.linked_activity or ''}".strip(), f.need_by, f.arrival_p50, f.arrival_p80, f.arrival_p90,
                       f.p_late, f.p_project_slip, f.mean_project_slip_days, f.risk_tier, f.confidence, f.forecast_basis])
        for col, w in zip("ABCDEFGHIJKLMN", (14, 34, 28, 36, 12, 12, 12, 12, 9, 14, 13, 10, 11, 48)):
            ws.column_dimensions[col].width = w
        for r in range(2, ws.max_row + 1):
            for c in (9, 10):
                ws.cell(row=r, column=c).number_format = "0%"

    ws = wb.create_sheet("Findings and sources")
    head(ws, 1, ["Finding", "Kind", "Confidence", "Needs human", "Source doc", "Locator", "Verified", "Quote"])
    for f in env.findings[1:]:
        for s in (f.sources or [None]):
            ws.append([f.summary, f.kind, f.confidence, "yes" if f.needs_human else "", s.doc if s else "", s.locator if s else "", ("yes" if s.verified else "NO") if s else "", s.quote if s else ""])
    for col, w in zip("ABCDEFGH", (80, 24, 11, 12, 26, 14, 9, 80)):
        ws.column_dimensions[col].width = w
    for w in wb.worksheets:
        for row in w.iter_rows():
            for c in row:
                if c.alignment is None or not c.alignment.wrap_text:
                    c.alignment = Alignment(vertical="top", wrap_text=isinstance(c.value, str) and len(c.value) > 60)
        w.freeze_panes = "B2" if w.title in {"Leveling", "Scope coverage"} else None
    p = Path(path)
    wb.save(p)
    return p


_TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Package decision</title>
<style>
:root{--ink:#14213d;--mut:#5b6577;--bg:#f4f6fa;--card:#fff;--line:#dfe3ec;--amb:#e8890c;--ok:#2e7d32;--bad:#b3261e;--warn:#9a6700;--okbg:#e4f3e5;--badbg:#fbe4e1;--warnbg:#fff1d6}
@media(prefers-color-scheme:dark){:root{--ink:#e8ecf5;--mut:#a3adc2;--bg:#0f1626;--card:#18233a;--line:#2a3856;--okbg:#17321a;--badbg:#3d1b18;--warnbg:#3a2d0e;--ok:#7ccf80;--bad:#ff8a80;--warn:#f2c35b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 Calibri,"Segoe UI",system-ui,sans-serif}
main{max-width:1180px;margin:0 auto;padding:24px 16px 80px}h1{font:700 28px Cambria,Georgia,serif;margin:0 0 4px}h2{font:700 20px Cambria,Georgia,serif;margin:28px 0 10px}
.sub{color:var(--mut)}.banner{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:20px;display:flex;gap:18px;flex-wrap:wrap;align-items:center}
.badge{font-weight:700;padding:6px 14px;border-radius:999px;font-size:14px;white-space:nowrap}.b-recommend{background:var(--okbg);color:var(--ok)}.b-conditional,.b-human_decision{background:var(--warnbg);color:var(--warn)}.b-no_viable_bid{background:var(--badbg);color:var(--bad)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:12px;margin-top:14px}.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.kpi b{display:block;font:700 26px Cambria,Georgia,serif;color:var(--amb)}.kpi span{color:var(--mut);font-size:13px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:10px}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:14px}th{background:var(--ink);color:var(--bg);text-align:left;padding:8px 10px;font-weight:600}
td{padding:8px 10px;border-top:1px solid var(--line);vertical-align:top}.wrap{overflow-x:auto}
.pill{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12.5px;font-weight:600}.p-ok{background:var(--okbg);color:var(--ok)}.p-bad{background:var(--badbg);color:var(--bad)}.p-warn{background:var(--warnbg);color:var(--warn)}.p-mut{background:var(--line);color:var(--mut)}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:22px 0 12px}.tab{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;padding:7px 15px;cursor:pointer;font:inherit}.tab[aria-selected=true]{background:var(--ink);color:var(--bg);border-color:var(--ink)}
button.src{border:1px solid var(--line);background:transparent;color:var(--mut);border-radius:6px;padding:0 7px;margin:0 3px 0 0;cursor:pointer;font:12px Consolas,monospace}button.src:hover{border-color:var(--amb);color:var(--ink)}button.src.un{border-color:var(--bad);color:var(--bad)}
ul{margin:6px 0 0;padding-left:20px}li{margin:3px 0}.hand{border-color:var(--amb)}.hand h2{margin-top:0}
#drawer{position:fixed;top:0;right:0;width:min(560px,100%);height:100%;background:var(--card);border-left:1px solid var(--line);box-shadow:-8px 0 24px rgba(0,0,0,.15);transform:translateX(105%);transition:transform .2s;z-index:10;display:flex;flex-direction:column}
#drawer{visibility:hidden}#drawer.open{transform:none;visibility:visible}.dt{white-space:nowrap}#drawer header{padding:14px 16px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:10px}#drawer pre{margin:0;padding:16px;white-space:pre-wrap;overflow:auto;flex:1;font:13.5px/1.6 Consolas,monospace}
mark{background:#ffd54a;color:#000;padding:1px 2px;border-radius:3px}.x{border:0;background:none;font-size:22px;cursor:pointer;color:var(--ink)}
.foot{color:var(--mut);font-size:13px;margin-top:30px}.opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}.opt h3{margin:0 0 4px;font:700 17px Cambria,Georgia,serif}.lbl{display:inline-block;background:var(--ink);color:var(--bg);border-radius:999px;font-size:12px;padding:1px 9px;margin:0 4px 4px 0}
.dc{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:8px 0}.dc input{width:140px;padding:7px 9px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);font:inherit}.best{outline:2px solid var(--amb)}
.vs{display:grid;grid-template-columns:1fr auto 1fr;gap:10px;align-items:start}.vs .mid{font-weight:700;color:var(--amb);padding-top:2px}pre.mail{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:12px;font:13.5px/1.55 Consolas,monospace;margin:8px 0}
.btn{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:8px;padding:5px 12px;cursor:pointer;font:inherit;font-size:13px;margin-right:6px;text-decoration:none}@media print{#drawer,.tabs{display:none}.pane{display:block!important}}
</style></head><body><main id="app"></main><aside id="drawer" aria-label="Source viewer"><header><div><b id="dt"></b><div class="sub" id="dm"></div></div><button class="x" onclick="closeEv()" aria-label="Close">&times;</button></header><pre id="db"></pre></aside>
<script id="data" type="application/json">__DATA__</script>
<script>
const D=JSON.parse(document.getElementById('data').textContent);const SRC=[];
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const money=n=>n==null?'n/a':'$'+Math.round(n).toLocaleString('en-US');const pct=n=>n==null?'n/a':Math.round(n*100)+'%';
const OUT={recommend:'Recommend',conditional:'Conditional: confirm before award',human_decision:'A person must decide',no_viable_bid:'No viable bid'};
function ev(list){return (list||[]).map(s=>{SRC.push(s);return `<button class="src ${s.verified?'':'un'}" onclick="openEv(${SRC.length-1})" title="${s.verified?'Quote verified in document':'Quote NOT verified'}">${esc(s.doc)} ${esc(s.locator)}${s.verified?'':' ?'}</button>`}).join('')}
function openEv(i){const s=SRC[i];document.getElementById('dt').textContent=s.doc+'  '+s.locator;document.getElementById('dm').textContent=s.verified?'Quote found verbatim in the document':'WARNING: this quote could not be found verbatim';
 const pages=D.docs[s.doc]||[];const pg=pages.find(p=>p.loc===s.locator);let html;
 if(pg){html=esc(pg.text);if(s.quote){const words=s.quote.trim().split(/\s+/).map(w=>w.replace(/[.*+?^${}()|[\]\\]/g,'\\$&'));try{const re=new RegExp(esc(words.join('\\s+')).replace(/\\s\+/g,'\\s+'),'i');html=html.replace(re,m=>'<mark>'+m+'</mark>')}catch(e){}}}
 else{html=(s.quote?'<mark>'+esc(s.quote)+'</mark>':'(no excerpt)')+'\n\n(Source page text is not embedded for this item.)'}
 document.getElementById('db').innerHTML=html;document.getElementById('drawer').classList.add('open');const m=document.querySelector('#db mark');if(m)m.scrollIntoView({block:'center'})}
function closeEv(){document.getElementById('drawer').classList.remove('open')}document.addEventListener('keydown',e=>{if(e.key==='Escape')closeEv()});
const st=(s)=>({compliant:'p-ok',deviates:'p-bad',missing:'p-bad',unclear:'p-warn',included:'p-ok',excluded:'p-bad',partial:'p-warn',not_addressed:'p-bad',unverified:'p-mut'}[s]||'p-mut');
const tier=t=>({critical:'p-bad',high:'p-bad',medium:'p-warn',low:'p-ok',unknown:'p-mut',closed:'p-mut'}[t]||'p-mut');
function kpis(){const L=D.leveling,C=D.decision.candidates,out=[];
 if(L){const bids=L.bids.filter(b=>b.headline_total!=null);const low=bids.slice().sort((a,b)=>a.headline_total-b.headline_total)[0];
  if(low&&low.leveled_mid!=null)out.push(['<b>'+money(low.leveled_mid-low.headline_total)+'</b>','hidden cost in the lowest headline bid ('+esc(low.vendor)+': '+money(low.headline_total)+' becomes '+money(low.leveled_mid)+(low.leveled_is_lower_bound?' or more':'')+')']);
  const gaps=L.bids.reduce((n,b)=>n+b.gaps.length,0);out.push(['<b>'+gaps+'</b>','scope gaps found across '+L.bids.length+' bids, each priced from a vendor adder or peer bids']);}
 let dev=0,crit=0,chk=0;Object.values(D.compliance).forEach(r=>{chk++;r.items.forEach(i=>{if(i.mandatory&&(i.status==='deviates'||i.status==='missing')){dev++;if(i.severity==='critical')crit++}})});
 if(chk)out.push(['<b>'+dev+'</b>','mandatory spec problems caught in '+chk+' submittal'+(chk>1?'s':'')+(crit?' ('+crit+' critical)':'')]);
 const r=C.find(c=>c.bid_id===D.decision.bid_id);if(r&&r.p_late!=null)out.push(['<b>'+pct(r.p_late)+'</b>','chance the recommended bid arrives after the need-by date (forecast from vendor history, not the quote)']);
 else{const clean=C.filter(c=>c.compliance_class==='pass'&&c.schedule_class==='on_time').length;out.push(['<b>'+clean+' of '+C.length+'</b>','bids are both spec-compliant and forecast to arrive on time'])}
 return out.map(k=>`<div class="kpi">${k[0]}<span>${k[1]}</span></div>`).join('')}
const SC={on_time:['p-ok','on time'],at_risk:['p-warn','at risk'],late:['p-bad','late'],unknown:['p-mut','?']};
function dcost(){const el=document.getElementById('dcv');const v=el?parseFloat(el.value):D.decision.delay_cost_per_day;return isNaN(v)||v<0?null:v}
function ctable(){const dc=dcost();const C=D.decision.candidates;let best=null;
 if(dc!=null){C.filter(c=>c.compliance_class!=='fail'&&c.leveled_mid!=null).forEach(c=>{const t=c.leveled_mid+(c.mean_project_slip_days||0)*dc;if(best==null||t<best[1])best=[c.bid_id,t]})}
 const rows=C.map(c=>{const hb=D.leveling?D.leveling.bids.find(b=>b.bid_id===c.bid_id):null;const sc=SC[c.schedule_class]||SC.unknown;const tot=dc==null?null:c.leveled_mid+(c.mean_project_slip_days||0)*dc;
 return `<tr class="${best&&best[0]===c.bid_id?'best':''}"><td>${c.bid_id===D.decision.bid_id?'<b>&#9733; ':'<b>'}${esc(c.vendor)}</b>${c.cautions&&c.cautions.length?'<div class="sub">'+c.cautions.map(x=>'&#9888; '+esc(x)).join('<br>')+'</div>':''}</td><td>${hb?money(hb.headline_total):'n/a'}<div class="sub">rank ${hb&&hb.headline_rank||'-'}</div></td><td><b>${money(c.leveled_mid)}</b><div class="sub">${c.leveled_range?money(c.leveled_range[0])+' to '+money(c.leveled_range[1]):''}${c.leveled_is_lower_bound?' (lower bound)':''}</div></td>
 <td class="dt">${c.expected_delivery||'n/a'}<div class="sub">${c.lead_time_weeks!=null?c.lead_time_weeks+' wk quoted':''}</div></td>
 <td class="dt">${c.arrival_p50||'n/a'}<div class="sub">P80 ${c.arrival_p80||'n/a'}</div><span class="pill ${sc[0]}">${sc[1]}</span></td>
 <td>${pct(c.p_late)}<div class="sub">${c.mean_project_slip_days!=null?'exp. slip '+Math.round(c.mean_project_slip_days)+' d':''}</div></td>
 <td><span class="pill ${c.compliance_class==='pass'?'p-ok':c.compliance_class==='unknown'?'p-mut':'p-bad'}">${esc(c.compliance.replace(/_/g,' '))}</span>${c.compliance_open.length?'<div class="sub">'+c.compliance_open.slice(0,3).map(esc).join('; ')+(c.compliance_open.length>3?'; +'+(c.compliance_open.length-3)+' more':'')+'</div>':''}</td>
 <td>${tot==null?'<span class="sub">enter $/day</span>':'<b>'+money(tot)+'</b>'+(c.compliance_class==='fail'?'<div class="sub">not eligible</div>':'')}</td></tr>`}).join('');
 return `<div class="wrap"><table><tr><th>Vendor</th><th>Headline</th><th>Leveled price</th><th>Quoted delivery</th><th>Forecast arrival</th><th>P(late)</th><th>Spec compliance</th><th>Price + delay cost</th></tr>${rows}</table></div>`}
function dcbox(){return `<div class="card"><div class="dc"><b>What does one day of project delay cost you?</b> $<input id="dcv" type="number" min="0" step="500" value="${D.decision.delay_cost_per_day!=null?D.decision.delay_cost_per_day:''}" oninput="rerank()" placeholder="e.g. 8000"> per day <span class="sub">Liquidated damages + extended general conditions. The table re-ranks as you type: leveled price + expected project slip &times; $/day. Bids that fail the spec are never eligible.</span></div></div>`}
function cands(){return `<div id="ctab">${ctable()}</div>`}
function rerank(){document.getElementById('ctab').innerHTML=ctable()}
function decide(){const d=D.decision;let h='<h2>Rank on total cost</h2>'+dcbox()+'<div class="sub" style="margin:-4px 0 6px">The Candidates tab below re-ranks live; the highlighted row is cheapest overall among eligible bids.</div>';
 if(d.options&&d.options.length&&d.outcome!=='recommend'){h+=`<h2>Your options</h2><div class="opts">${d.options.map(o=>`<div class="card opt"><div>${o.labels.map(l=>'<span class="lbl">'+esc(l)+'</span>').join('')}</div><h3>${esc(o.vendor)}</h3><div><b>${money(o.leveled_mid)}</b> leveled${o.p_late!=null?' &middot; P(late) '+pct(o.p_late):''}</div><div class="sub" style="margin-top:6px">You accept:</div><ul>${o.what_you_accept.map(x=>'<li>'+esc(x)+'</li>').join('')}</ul></div>`).join('')}</div>`}
 if(d.tradeoffs&&d.tradeoffs.length)h+=`<h2>Trade-offs, priced</h2><div class="card"><ul>${d.tradeoffs.map(t=>'<li>'+esc(t)+'</li>').join('')}</ul></div>`;
 if(d.disagreements&&d.disagreements.length)h+=`<h2>Where the specialists disagreed</h2>${d.disagreements.map(x=>`<div class="card"><b>${esc(x.vendor)}</b> <span class="sub">${esc(x.specialists.join(' vs '))}</span><div class="vs" style="margin-top:8px"><div>${esc(x.says_a)}</div><div class="mid">but</div><div>${esc(x.says_b)}</div></div><div style="margin-top:8px"><span class="pill p-warn">resolved</span> ${esc(x.resolution)}</div></div>`).join('')}`;
 if(d.basis)h+=`<p class="sub">${esc(d.basis)}</p>`;return h}
function rfis(){const R=D.decision.vendor_requests||[];if(!R.length)return'<p class="sub">Nothing to ask the vendors.</p>';
 return '<p class="sub">Written by code from the cited findings, not by a model. Peer prices and our delivery forecast are never disclosed to a vendor. Review before sending.</p>'+R.map((r,i)=>`<div class="card"><h2 style="margin-top:0">${esc(r.vendor)} <span class="sub" style="font-size:14px">${r.asks.length} question${r.asks.length>1?'s':''}</span></h2><div><b>Subject:</b> ${esc(r.subject)}</div><pre class="mail" id="mail${i}">${esc(r.body)}</pre><button class="btn" onclick="cp(${i})">Copy</button><a class="btn" href="mailto:?subject=${encodeURIComponent(r.subject)}&body=${encodeURIComponent(r.body)}">Open in email</a>${r.citations.length?'<details style="margin-top:8px"><summary class="sub">Where each ask comes from ('+r.citations.length+')</summary><ul>'+r.citations.map(c=>'<li class="sub">'+esc(c)+'</li>').join('')+'</ul></details>':''}</div>`).join('')}
function cp(i){const t=document.getElementById('mail'+i).textContent;(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).catch(()=>{const r=document.createRange();r.selectNode(document.getElementById('mail'+i));getSelection().removeAllRanges();getSelection().addRange(r)})}
function matrix(){const L=D.leveling;if(!L)return'<p class="sub">No leveling result.</p>';
 const head='<tr><th>Scope item</th>'+L.bids.map(b=>'<th>'+esc(b.vendor)+'</th>').join('')+'</tr>';
 const rows=L.scope.map(s=>'<tr><td>'+esc(s.id)+' '+esc(s.description)+'</td>'+L.bids.map(b=>{const g=b.gaps.find(g=>g.scope_id===s.id);const c=b.coverage[s.id];
  return '<td><span class="pill '+st(c)+'">'+esc((c||'').replace(/_/g,' '))+'</span>'+(g?'<div class="sub">'+(g.adder_mid!=null?'+'+money(g.adder_mid)+' ('+esc(g.basis.replace(/_/g,' '))+')':'unpriced')+'</div><div>'+ev(g.basis_sources.slice(0,3))+'</div>':'<div>'+ev(b.coverage_sources[s.id]?[b.coverage_sources[s.id]]:[])+'</div>')+'</td>'}).join('')+'</tr>').join('');
 const cond=L.bids.map(b=>b.conditions.length?`<div class="card"><b>${esc(b.vendor)}</b><ul>${b.conditions.map(c=>'<li><span class="pill '+(c.impact==='high'?'p-bad':c.impact==='medium'?'p-warn':'p-mut')+'">'+esc(c.impact)+'</span> '+esc(c.text)+' '+ev([c.source])+'</li>').join('')}</ul></div>`:'').join('');
 return `<div class="wrap"><table>${head}${rows}</table></div><h2>Conditions and qualifications</h2>${cond||'<p class="sub">None found.</p>'}`}
function comp(){const ks=Object.keys(D.compliance);if(!ks.length)return'<p class="sub">No submittals were checked.</p>';
 return ks.map(v=>{const r=D.compliance[v];const rows=r.items.map(i=>`<tr><td>${esc(i.clause)}</td><td>${esc(i.attribute.replace(/_/g,' '))}${i.mandatory?'':' <span class="sub">(advisory)</span>'}</td><td>${esc(i.required)}</td><td>${esc(i.provided||'nothing')}</td><td><span class="pill ${st(i.status)}">${esc(i.status)}</span>${i.severity!=='none'?' <span class="sub">'+esc(i.severity)+'</span>':''}${i.needs_human?' <span class="pill p-warn">check</span>':''}</td><td>${ev([i.spec_source].concat(i.submittal_source?[i.submittal_source]:[]))}</td></tr>`).join('');
  return `<h2>${esc(v)}: ${esc(r.recommended_action.replace(/_/g,' '))}</h2><div class="wrap"><table><tr><th>Clause</th><th>Requirement</th><th>Required</th><th>Provided</th><th>Status</th><th>Sources</th></tr>${rows}</table></div>`}).join('')}
function risk(){const R=D.risk;if(!R)return'<p class="sub">Delivery risk was not computed.</p>';
 const rows=R.ranked.map(f=>`<tr><td><b>${esc(f.po_id)}</b><div class="sub">${esc(f.item)}</div></td><td>${esc(f.vendor||'')}</td><td>${esc(f.linked_activity||'not linked')}<div class="sub">${esc(f.link_method.replace(/_/g,' '))}</div></td><td class="dt">${f.need_by||'n/a'}</td><td class="dt">${f.arrival_p50||'n/a'}<div class="sub">P80 ${f.arrival_p80||'n/a'}</div></td><td>${pct(f.p_late)}</td><td>${pct(f.p_project_slip)}${f.mean_project_slip_days!=null?'<div class="sub">mean '+f.mean_project_slip_days+' d</div>':''}</td><td><span class="pill ${tier(f.risk_tier)}">${esc(f.risk_tier)}</span><div class="sub">conf ${f.confidence}</div></td><td>${ev(f.sources)}${f.actions.length?'<ul>'+f.actions.slice(0,2).map(a=>'<li>'+esc(a.action)+'</li>').join('')+'</ul>':''}</td></tr>`).join('');
 const a=R.assumptions;return `<div class="wrap"><table><tr><th>PO</th><th>Vendor</th><th>Needed by activity</th><th>Need-by</th><th>Arrival</th><th>P(late)</th><th>P(moves finish)</th><th>Risk</th><th>Evidence and actions</th></tr>${rows}</table></div><p class="sub">Assumptions: ${esc(a.schedule_logic)}; ${a.receiving_buffer_days}-day receiving buffer; ${a.simulations} simulations (seed ${a.seed}); no-history prior ${esc(a.no_history_prior)}.</p>`}
function finds(){return D.findings.map(f=>`<div class="card"><span class="pill ${f.needs_human?'p-warn':'p-mut'}">${esc(f.kind.replace(/_/g,' '))}</span> ${esc(f.summary)} <span class="sub">conf ${f.confidence}</span><div>${ev(f.sources)}</div>${f.review_reason?'<div class="sub">Review: '+esc(f.review_reason)+'</div>':''}</div>`).join('')}
function prov(){const P=D.provenance;if(!P)return'<p class="sub">No provenance data.</p>';
 const fmtTok=(t)=>t?`${t.calls} call${t.calls!==1?'s':''}, ${(t.input||0).toLocaleString()} in / ${(t.output||0).toLocaleString()} out tokens, ${((t.duration_ms||0)/1000).toFixed(1)} s`:'code only (no model calls)';
 const ph=P.phases.map(p=>{const tok=P.phase_tokens[p.name.includes('compliance')?'compliance':p.name];
  return`<div class="card"><h2 style="margin-top:0;font-size:16px">${esc(p.label)}</h2><p style="margin:4px 0">${esc(p.description)}</p><div class="sub" style="margin:4px 0">${fmtTok(tok)}</div>${p.findings.length?'<ul style="margin:6px 0">'+p.findings.map(f=>'<li class="sub">'+esc(f)+'</li>').join('')+'</ul>':''}</div>`}).join('');
 const dis=P.disagreements&&P.disagreements.length?`<h2>Where specialists disagreed</h2>${P.disagreements.map(x=>`<div class="card"><b>${esc(x.vendor)}</b> <span class="sub">${esc(x.specialists.join(' vs '))}</span><div class="vs" style="margin-top:8px"><div>${esc(x.says_a)}</div><div class="mid">but</div><div>${esc(x.says_b)}</div></div><div style="margin-top:8px"><span class="pill p-warn">resolved</span> ${esc(x.resolution)}</div></div>`).join('')}`:'';
 const basis=P.decision_basis?`<div class="card sub" style="margin-top:12px">${esc(P.decision_basis)}</div>`:'';
 return`<p class="sub">Every decision is made by code, not by the model. The model only extracts facts with verbatim quotes that code then verifies. This tab shows what each specialist found, what they disagreed on, and how the disagreements were resolved.</p>${ph}${dis}${basis}`}
const PANES=[['Candidates',cands],['Vendor requests ('+((D.decision.vendor_requests||[]).length)+')',rfis],['Scope matrix',matrix],['Spec compliance',comp],['Delivery risk',risk],['How this was decided',prov],['All findings ('+D.findings.length+')',finds]];
function show(i){document.querySelectorAll('.pane').forEach((p,j)=>p.style.display=i===j?'block':'none');document.querySelectorAll('.tab').forEach((t,j)=>t.setAttribute('aria-selected',i===j))}
function build(){const d=D.decision,m=D.meta;let h=(m&&m.backend==='oracle'?'<div class="card" style="border-color:var(--warn);background:var(--warnbg)"><b>Offline demo output.</b> Document reading was answered from the sample answer key, not by an AI model. The checking, pricing, units, forecast and decision logic are the real code.</div>':'')+`<h1>${esc(d.package_id)}</h1><div class="sub">Decision report generated ${esc(D.generated)}</div>
 <div class="banner" style="margin-top:14px"><span class="badge b-${esc(d.outcome)}">${esc(OUT[d.outcome]||d.outcome)}</span><div style="flex:1;min-width:260px"><div style="font-size:18px"><b>${d.vendor?esc(d.vendor):d.outcome==='human_decision'?'No single pick: the options and their costs are below':'No recommendation'}</b></div><div>${esc(d.summary)}</div></div><div class="sub">confidence<br><b style="font-size:22px;color:var(--ink)">${d.confidence}</b></div></div>
 <div class="grid">${kpis()}</div>`+decide();
 if(d.actions.length)h+=`<h2>Do before award</h2><div class="card"><ul>${d.actions.map(a=>'<li>'+esc(a)+'</li>').join('')}</ul></div>`;
 if(d.handoff.required)h+=`<div class="card hand"><h2>A person needs to look at</h2><ul>${d.handoff.reasons.filter(a=>!/^(Specialists disagreed|Pipeline outcome is)/.test(a)).map(a=>'<li>'+esc(a)+'</li>').join('')}</ul>${d.handoff.questions.length?'<b>Questions</b><ul>'+d.handoff.questions.map(a=>'<li>'+esc(a)+'</li>').join('')+'</ul>':''}</div>`;
 if(d.warnings.length)h+=`<div class="card"><b>Warnings</b><ul>${d.warnings.map(a=>'<li>'+esc(a)+'</li>').join('')}</ul></div>`;
 h+=`<div class="tabs" role="tablist">${PANES.map((p,i)=>`<button class="tab" role="tab" onclick="show(${i})">${esc(p[0])}</button>`).join('')}</div>`+PANES.map(p=>`<section class="pane">${p[1]()}</section>`).join('');
 h+=`<div class="foot">Every source chip opens the document page with the quote highlighted. A red chip with ? means the quote could not be verified and must not be relied on.${m?'<br>Run: '+m.llm_calls+' model calls, '+m.input_tokens+' input and '+m.output_tokens+' output tokens, '+m.latency_s+' s, model '+esc(m.model)+', est. cost '+(m.est_cost_usd==null?'not set':'$'+m.est_cost_usd):''}</div>`;
 document.getElementById('app').innerHTML=h;show(0);document.title=d.package_id+' decision'}
build();
</script></body></html>"""
