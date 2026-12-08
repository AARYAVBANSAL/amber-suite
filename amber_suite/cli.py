"""Command line: amber-suite {level,comply,risk,package,demo,eval,serve}"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from pydantic import BaseModel

from .core.schemas import DocRef, PackageContext

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_project"


def _dump(env: BaseModel, out: str | None) -> None:
    txt = env.model_dump_json(indent=2)
    if out:
        Path(out).write_text(txt)
        print(f"wrote {out}")
    else:
        print(txt)


def _date(v):
    return date.fromisoformat(v) if v else None


def _pkg(path: str) -> PackageContext:
    return PackageContext(**json.loads(Path(path).read_text()))


def _sample_input(oracle_offline: bool):
    from .pipeline import PackageInput

    if not (SAMPLE / "package.json").exists():
        import runpy

        runpy.run_path(str(SAMPLE.parent / "make_sample_project.py"), run_name="__main__")
    D = SAMPLE
    return PackageInput(package=_pkg(str(D / "package.json")), bids=[DocRef(path=str(D / f"bid_{x}.pdf")) for x in "ABC"], spec=DocRef(path=str(D / "spec_26_24_13.pdf")),
                        submittals=[DocRef(path=str(D / "submittal_B.pdf"), party="Brightline"), DocRef(path=str(D / "submittal_C.pdf"), party="Cobalt")],
                        schedule=DocRef(path=str(D / "schedule.xlsx")), purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
                        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")), install_activity_id="A200")


def _llm(oracle: bool, folder: Path | None = None):
    if oracle:
        from .testing import OracleLLM

        truth = (Path(folder) / "ground_truth.json") if folder else SAMPLE / "ground_truth.json"
        if not truth.exists():
            sys.exit(f"--oracle needs an answer key at {truth}; it only works on the bundled sample projects.")
        print(f"!! --oracle: extraction answered from {truth.parent.name}/ground_truth.json (offline plumbing check). The deterministic logic is real; the extraction is NOT a model.", file=sys.stderr)
        return OracleLLM(truth)
    return None


def _run_story() -> None:  # noqa: PLR0912
    """Narrative offline demo — no API key required.

    Runs the full story from DEMO_SCRIPT.md using --oracle throughout:
      1. Switchgear bid analysis (3 bids)
      2. Learning loop (record delivery + correction)
      3. Lead-time prediction (no PO data → needs_human)
      4. Vendor prequalification
      5. Eight-bid transformer run
    """
    import tempfile
    import os

    _hr = lambda: print("\n" + "─" * 68 + "\n")  # noqa: E731

    print("=" * 68)
    print("  Amber Procurement Suite  –  story demo  (offline / --oracle)")
    print("=" * 68)
    print("!! All extraction answered from ground_truth.json (offline check).")
    print("   Deterministic logic is real; LLM extraction is scripted.\n")

    # ── 1. Switchgear: 3 bids ───────────────────────────────────────────
    print("STEP 1 / 5  Switchgear package — 3 bids")
    _hr()
    from .pipeline import PackageInput, render_report, run as pl_run
    from .testing import OracleLLM

    D = SAMPLE
    if not (D / "package.json").exists():
        import runpy
        runpy.run_path(str(D.parent / "make_sample_project.py"), run_name="__main__")

    oracle_llm = OracleLLM(D / "ground_truth.json")
    si = PackageInput(
        package=_pkg(str(D / "package.json")),
        bids=[DocRef(path=str(D / f"bid_{x}.pdf")) for x in "ABC"],
        spec=DocRef(path=str(D / "spec_26_24_13.pdf")),
        submittals=[DocRef(path=str(D / "submittal_B.pdf"), party="Brightline"),
                    DocRef(path=str(D / "submittal_C.pdf"), party="Cobalt")],
        schedule=DocRef(path=str(D / "schedule.xlsx")),
        purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
        install_activity_id="A200",
    )
    env = pl_run(si, oracle_llm)
    rec = env.result
    print(f"Decision:  {rec.outcome}")
    print(f"Recommended vendor:  {rec.recommended_vendor or '—'}")
    if rec.required_actions:
        print(f"Top action:  {rec.required_actions[0][:100]}")
    if rec.options:
        print(f"Options: {len(rec.options)}")

    # ── 2. Learning loop ────────────────────────────────────────────────
    _hr()
    print("STEP 2 / 5  Learning loop — record delivery + correction")
    _hr()
    from .agent.learning import OutcomeLearner
    from .core.session import SessionStore

    with tempfile.TemporaryDirectory() as td:
        store = SessionStore(Path(td) / "demo.db")
        learner = OutcomeLearner(store)

        learner.record_delivery(
            "switchgear-pkg-001",
            vendor="Brightline",
            order_date="2026-01-15",
            promised_weeks=36.0,
            actual_weeks=34.0,
            equipment_description="15 kV medium-voltage switchgear",
        )
        learner.record_correction(
            "switchgear-pkg-001",
            original="human_decision",
            corrected_to="Brightline",
            vendor="Brightline",
            reason="Only compliant bid; delay cost accepted at board level",
        )
        report = learner.accuracy_report("switchgear-pkg-001")
        print(report)

    # ── 3. Lead-time prediction ──────────────────────────────────────────
    _hr()
    print("STEP 3 / 5  Lead-time prediction (no PO history → needs_human)")
    _hr()
    from .specialists import lead_time as lt_mod
    from datetime import date as date_cls

    lt_env = lt_mod.run(lt_mod.LeadTimeInput(
        equipment_description="15 kV medium-voltage switchgear 2000A",
        order_date=date_cls.today(),
    ))
    print(f"Category:  {lt_env.result.category}")
    print(f"Status:    {lt_env.status}")
    print(f"Need-by risk:  {lt_env.result.need_by_risk}")
    print(f"Drivers:")
    for d in lt_env.result.drivers[:3]:
        print(f"  - {d}")

    # ── 4. Vendor prequalification ───────────────────────────────────────
    _hr()
    print("STEP 4 / 5  Vendor prequalification — Alder")
    _hr()
    from .specialists import vendor_prequalification as vq_mod

    vq_env = vq_mod.run(vq_mod.VendorPrequalInput(
        vendor_name="Alder",
        purchase_orders=DocRef(path=str(D / "purchase_orders.xlsx")),
        vendor_history=DocRef(path=str(D / "vendor_history.xlsx")),
    ))
    print(f"Recommendation:  {vq_env.result.recommendation}")
    print(f"Score:  {vq_env.result.overall_score:.2f}")
    print(f"Summary:  {vq_env.result.summary[:100]}")

    # ── 5. Eight-bid transformer run ─────────────────────────────────────
    _hr()
    print("STEP 5 / 5  Transformer package — 8 bids")
    _hr()
    DT = SAMPLE.parent / "sample_transformers"
    if not (DT / "package.json").exists():
        import runpy
        runpy.run_path(str(DT.parent / "make_transformer_project.py"), run_name="__main__")

    oracle_t = OracleLLM(DT / "ground_truth.json")
    from .discover import discover
    td_input = discover(DT)
    env_t = pl_run(td_input.input, oracle_t)
    rec_t = env_t.result
    print(f"Decision:  {rec_t.outcome}")
    print(f"Recommended vendor:  {rec_t.recommended_vendor or '—'}")
    if rec_t.leveling and rec_t.leveling.result and rec_t.leveling.result.bids:
        print(f"Bids leveled:  {len(rec_t.leveling.result.bids)}")
    if rec_t.required_actions:
        print(f"Top action:  {rec_t.required_actions[0][:100]}")

    _hr()
    print("Story demo complete — all steps ran offline.")
    print()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="amber-suite")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("level", help="level bids")
    s.add_argument("--package", required=True, help="package.json (PackageContext)")
    s.add_argument("--bids", nargs="+", required=True)
    s.add_argument("--rfq")
    s.add_argument("--out")

    s = sub.add_parser("comply", help="check a submittal against a spec")
    s.add_argument("--spec", required=True)
    s.add_argument("--submittal", required=True)
    s.add_argument("--out")

    s = sub.add_parser("risk", help="delivery risk from schedule + POs")
    s.add_argument("--schedule", required=True)
    s.add_argument("--pos", required=True)
    s.add_argument("--history")
    s.add_argument("--as-of", default=date.today().isoformat())
    s.add_argument("--out")

    for name in ("demo", "eval"):
        s = sub.add_parser(name, help="run the sample project" if name == "demo" else "score extraction against the sample ground truth")
        s.add_argument("--oracle", action="store_true", help="offline plumbing check using ground truth instead of a model")
        s.add_argument("--json", help="also write the full JSON here")
        s.add_argument("--delay-cost", type=float, help="USD per day of project delay")
        s.add_argument("--project", help="a sample project folder with ground_truth.json (default: the switchgear sample)")
        s.add_argument("--all-packages", action="store_true", help="run eval on all calibration packages and report aggregate accuracy")
        if name == "demo":
            s.add_argument("--story", action="store_true",
                           help="run the full narrative demo offline: bid analysis, learning loop, "
                                "lead-time, prequalification, eight-bid transformer run")

    s = sub.add_parser("run", help="run the full decision on a project folder (files are auto-classified)")
    s.add_argument("folder")
    s.add_argument("--need-by")
    s.add_argument("--order-by")
    s.add_argument("--budget", type=float)
    s.add_argument("--name")
    s.add_argument("--activity", help="schedule activity id that uses the equipment")
    s.add_argument("--delay-cost", type=float, help="USD cost of one day of project delay; ranks bids on price + expected delay cost")
    s.add_argument("--html", help="write the decision report here")
    s.add_argument("--xlsx", help="write the Excel workbook here")
    s.add_argument("--json", help="write the full JSON here")
    s.add_argument("--oracle", action="store_true")

    s = sub.add_parser("ui", help="local web app")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--oracle", action="store_true", help="offline demo mode on the sample project only")

    s = sub.add_parser("lead-time", help="estimate realistic delivery range for an equipment category")
    s.add_argument("--item", required=True, help="equipment description, e.g. '15 kV medium-voltage switchgear 2000 A'")
    s.add_argument("--vendor", help="vendor name (optional; refines estimate from PO history)")
    s.add_argument("--pos", help="PO log csv/xlsx (used if --vendor is set)")
    s.add_argument("--history", help="vendor history csv/xlsx")
    s.add_argument("--need-by", help="project need-by date ISO 8601 (triggers order-by calculation)")
    s.add_argument("--order-date", help="assumed order date ISO 8601 (default: today)")
    s.add_argument("--market", choices=["tight", "normal", "loose"], default="normal")
    s.add_argument("--custom", action="store_true", help="custom fabrication (+30%%)")
    s.add_argument("--out")

    s = sub.add_parser("prequalify", help="pre-qualify a vendor from PO history and optional documents")
    s.add_argument("--vendor", required=True, help="vendor name as it appears in the PO log")
    s.add_argument("--pos", required=True, help="PO log (csv/xlsx)")
    s.add_argument("--history", help="vendor history table (csv/xlsx)")
    s.add_argument("--out")

    s = sub.add_parser("photo", help="inspect a delivered equipment photo against PO/spec")
    s.add_argument("--photos", nargs="+", required=True, help=".jpg/.png photos or .txt files with nameplate text")
    s.add_argument("--po", help="PO description (free text), e.g. '15 kV MV switchgear 2000A 40kA'")
    s.add_argument("--spec", help="spec requirement text for this equipment")
    s.add_argument("--voltage", help="expected voltage, e.g. '15 kV'")
    s.add_argument("--current", type=float, help="expected current in A")
    s.add_argument("--interrupting-ka", type=float, help="expected interrupting capacity in kA")
    s.add_argument("--manufacturer", help="approved manufacturer name")
    s.add_argument("--out")

    s = sub.add_parser("status", help="show procurement session history")
    s.add_argument("--package", help="package session ID (default: show all)")
    s.add_argument("--db", help="path to session database (default: ~/.amber_sessions/amber.db)")

    s = sub.add_parser("correct", help="record a human correction to the system recommendation")
    s.add_argument("--session", required=True, help="package session ID")
    s.add_argument("--original", required=True, help="what the system recommended, e.g. 'recommend Alder'")
    s.add_argument("--corrected-to", required=True, dest="corrected_to", help="what you decided instead")
    s.add_argument("--vendor", help="vendor you chose (optional)")
    s.add_argument("--reason", default="", help="free-text explanation (injected into future runs)")
    s.add_argument("--db", help="path to session database")

    s = sub.add_parser("record-delivery", help="record actual delivery for a completed order")
    s.add_argument("--session", required=True, help="package session ID")
    s.add_argument("--vendor", required=True, help="vendor name")
    s.add_argument("--order-date", required=True, dest="order_date", help="order date ISO 8601, e.g. 2026-01-15")
    s.add_argument("--promised-weeks", required=True, type=float, dest="promised_weeks")
    s.add_argument("--actual-weeks", required=True, type=float, dest="actual_weeks")
    s.add_argument("--item", default="", help="equipment description (optional)")
    s.add_argument("--db", help="path to session database")

    s = sub.add_parser("accuracy", help="show prediction accuracy and correction history")
    s.add_argument("--session", help="package session ID (default: aggregate all)")
    s.add_argument("--db", help="path to session database")

    s = sub.add_parser("agent", help="run the ReAct orchestrator over available documents")
    s.add_argument("--session", required=True, help="package session ID (used for case memory)")
    s.add_argument("--task", required=True, help="natural-language task description")
    s.add_argument("--docs", nargs="*", default=[], help="available document paths (classified by content)")
    s.add_argument("--vendors", nargs="*", default=[], help="vendor names for cross-package memory lookup")
    s.add_argument("--oracle", action="store_true", help="offline demo — use the sample answer key")
    s.add_argument("--db", help="path to session database")

    s = sub.add_parser("tools", help="list all available specialist tools and their requirements")

    s = sub.add_parser("serve", help="start the MCP server on stdio")
    s.add_argument("specialist", nargs="?", choices=["bid_leveling", "compliance", "delivery_risk", "vendor_prequalification", "package", "photo_inspection"])

    a = ap.parse_args(argv)
    try:
        _dispatch(a)
    except Exception as e:  # noqa: BLE001 - CLI boundary
        from .core.llm import LLMError

        if isinstance(e, LLMError) and "authentication" in str(e).lower():
            sys.exit("No API key found. Set ANTHROPIC_API_KEY (or AMBER_LLM_BACKEND=local for a local model), "
                     "or add --oracle to the demo/eval to check the plumbing offline.")
        raise


def _dispatch(a) -> None:

    if a.cmd == "level":
        from .specialists import bid_leveling as m

        _dump(m.run(m.BidLevelingInput(package=_pkg(a.package), bids=[DocRef(path=p) for p in a.bids], rfq=DocRef(path=a.rfq) if a.rfq else None)), a.out)
    elif a.cmd == "comply":
        from .specialists import compliance as m

        _dump(m.run(m.ComplianceInput(spec=DocRef(path=a.spec), submittal=DocRef(path=a.submittal))), a.out)
    elif a.cmd == "risk":
        from .specialists import delivery_risk as m

        _dump(m.run(m.DeliveryRiskInput(schedule=DocRef(path=a.schedule), purchase_orders=DocRef(path=a.pos), vendor_history=DocRef(path=a.history) if a.history else None, as_of=date.fromisoformat(a.as_of))), a.out)
    elif a.cmd == "lead-time":
        from .specialists import lead_time as m

        _dump(m.run(m.LeadTimeInput(
            equipment_description=a.item,
            vendor=a.vendor,
            purchase_orders=DocRef(path=a.pos) if a.pos else None,
            vendor_history=DocRef(path=a.history) if a.history else None,
            need_by=_date(a.need_by),
            order_date=_date(a.order_date),
            market_conditions=a.market,
            custom_fabrication=a.custom,
        )), a.out)
    elif a.cmd == "prequalify":
        from .specialists import vendor_prequalification as m

        _dump(m.run(m.VendorPrequalInput(vendor_name=a.vendor, purchase_orders=DocRef(path=a.pos), vendor_history=DocRef(path=a.history) if a.history else None)), a.out)
    elif a.cmd == "photo":
        from .specialists import photo_inspection as m

        _dump(m.run(m.PhotoInspectionInput(
            photos=[DocRef(path=p) for p in a.photos],
            po_description=a.po,
            spec_requirement=a.spec,
            expected_voltage=a.voltage,
            expected_current_a=a.current,
            expected_interrupting_ka=getattr(a, "interrupting_ka", None),
            expected_manufacturer=a.manufacturer,
        )), a.out)
    elif a.cmd == "status":
        from .core.session import SessionStore

        store = SessionStore(a.db) if a.db else SessionStore()
        if a.package:
            print(store.render_history(a.package))
        else:
            print(store.render_all())
    elif a.cmd == "correct":
        from .agent.learning import OutcomeLearner
        from .core.session import SessionStore

        store = SessionStore(a.db) if a.db else SessionStore()
        learner = OutcomeLearner(store)
        learner.record_correction(
            a.session,
            original=a.original,
            corrected_to=a.corrected_to,
            vendor=a.vendor,
            reason=a.reason,
        )
        print(f"Correction recorded for session '{a.session}'.")
    elif a.cmd == "record-delivery":
        from .agent.learning import OutcomeLearner
        from .core.session import SessionStore

        store = SessionStore(a.db) if a.db else SessionStore()
        learner = OutcomeLearner(store)
        learner.record_delivery(
            a.session,
            vendor=a.vendor,
            order_date=a.order_date,
            promised_weeks=a.promised_weeks,
            actual_weeks=a.actual_weeks,
            equipment_description=a.item,
        )
        on_time = "on time" if a.actual_weeks <= a.promised_weeks else "LATE"
        err = a.actual_weeks - a.promised_weeks
        sign = "+" if err >= 0 else ""
        print(
            f"Delivery recorded for '{a.vendor}' in session '{a.session}': "
            f"promised={a.promised_weeks}wk actual={a.actual_weeks}wk "
            f"({sign}{err:.1f}wk) [{on_time}]"
        )
    elif a.cmd == "accuracy":
        from .agent.learning import OutcomeLearner
        from .core.session import SessionStore

        store = SessionStore(a.db) if a.db else SessionStore()
        learner = OutcomeLearner(store)
        print(learner.accuracy_report(session_id=a.session))
    elif a.cmd == "tools":
        from .agent.registry import build_default_registry
        r = build_default_registry()
        print("Amber Specialist Tools\n" + "=" * 44)
        print(r.describe())
    elif a.cmd == "agent":
        from .agent import CaseMemory, Orchestrator, build_default_registry
        from .core.session import SessionStore
        from .core.llm import get_backend
        from .core.usage import Tracker

        store = SessionStore(a.db) if a.db else SessionStore()
        memory = CaseMemory(store=store)
        registry = build_default_registry()

        llm = _llm(a.oracle) if a.oracle else get_backend(Tracker())

        # Classify available inputs from document extensions / names
        available: set[str] = set()
        for doc_path in (a.docs or []):
            p = Path(doc_path)
            name = p.name.lower()
            if any(x in name for x in ("bid", "quote", "proposal")):
                available.add("bids")
                available.add("package")
            elif any(x in name for x in ("spec", "specification")):
                available.add("spec")
            elif any(x in name for x in ("submittal", "product_data")):
                available.add("submittal")
            elif any(x in name for x in ("schedule", "gantt", "lookahead")):
                available.add("schedule")
            elif any(x in name for x in ("po", "purchase_order", "purchase_orders")):
                available.add("purchase_orders")
            elif any(x in name for x in ("history", "vendor_history")):
                available.add("vendor_history")

        rule_policy = None
        if a.oracle:
            from .agent.orchestrator import RulePolicy
            rule_policy = RulePolicy()
        orch = Orchestrator(llm, registry, memory, rule_policy=rule_policy)
        result = orch.run(
            session_id=a.session,
            task=a.task,
            available=available,
            vendors=a.vendors or None,
        )

        print(f"Session: {result.session_id}")
        print(f"Task: {result.task}")
        print(f"Prior case memory used: {result.prior_context_used}")
        print()
        if result.steps:
            print(f"Steps taken ({len(result.steps)}):")
            for i, step in enumerate(result.steps, 1):
                print(f"  {i}. [{step.tool}] {step.rationale}")
        else:
            print("No tools were applicable for the given documents.")
        if result.tools_skipped:
            print(f"Tools skipped (not called by agent): {', '.join(result.tools_skipped)}")
        print()
        print("Conclusion:")
        print(result.conclusion)
    elif a.cmd == "demo":
        if getattr(a, "story", False):
            _run_story()
        else:
            from .pipeline import render_report, run

            si = _sample_input(a.oracle)
            si.package.delay_cost_per_day = a.delay_cost
            env = run(si, _llm(a.oracle))
            print(render_report(env))
            if a.json:
                Path(a.json).write_text(env.model_dump_json(indent=2))
    elif a.cmd == "eval":
        from .evaluate import evaluate

        if getattr(a, "all_packages", False):
            from .discover import discover

            cal_packages = [
                SAMPLE.parent / "sample_project",
                SAMPLE.parent / "sample_transformers",
                SAMPLE.parent / "sample_generators",
                SAMPLE.parent / "sample_ups",
                SAMPLE.parent / "sample_mcc",
                SAMPLE.parent / "sample_busway",
            ]
            totals: dict[str, tuple[int, int]] = {}
            for pkg_path in cal_packages:
                gt_path = pkg_path / "ground_truth.json"
                if not gt_path.exists():
                    print(f"  skip {pkg_path.name}: no ground_truth.json")
                    continue
                d = discover(str(pkg_path))
                if d.input is None:
                    print(f"  skip {pkg_path.name}: {'; '.join(d.notes)}")
                    continue
                print(f"\n--- {pkg_path.name} ---")
                rows = evaluate(d.input, _llm(a.oracle, pkg_path), gt_path, None)
                for k, v in rows["rows"].items():
                    a2, b2 = totals.get(k, (0, 0))
                    totals[k] = (a2 + v["correct"], b2 + v["total"])
            if totals:
                print("\nAGGREGATE ACROSS ALL CALIBRATION PACKAGES")
                for k, (a2, b2) in totals.items():
                    pct = f"{100 * a2 // b2}%" if b2 else "n/a"
                    print(f"  {k:<44} {a2}/{b2} ({pct})")
        elif a.project:
            from .discover import discover

            d = discover(a.project)
            if d.input is None:
                sys.exit("; ".join(d.notes))
            evaluate(d.input, _llm(a.oracle, Path(a.project)), Path(a.project) / "ground_truth.json", a.json)
        else:
            evaluate(_sample_input(a.oracle), _llm(a.oracle), SAMPLE / "ground_truth.json", a.json)
    elif a.cmd == "run":
        from . import pipeline as pl, report
        from .discover import discover

        d = discover(a.folder, need_by=_date(a.need_by), order_by=_date(a.order_by), budget_usd=a.budget, package_name=a.name)
        print("Files:", json.dumps(d.roles))
        for n, why in d.unclassified:
            print(f"  not used: {n} ({why})")
        for n in d.notes:
            print("  note:", n)
        if d.input is None:
            sys.exit("Cannot run yet; see notes above.")
        if a.activity:
            d.input.install_activity_id = a.activity
        if a.delay_cost is not None:
            d.input.package.delay_cost_per_day = a.delay_cost
        env = pl.run(d.input, _llm(a.oracle, Path(a.folder)))
        print(pl.render_report(env))
        if a.html:
            print("report:", report.write_html(env, a.html, d.input))
        if a.xlsx:
            print("excel:", report.export_xlsx(env, a.xlsx))
        if a.json:
            Path(a.json).write_text(env.model_dump_json(indent=2))
    elif a.cmd == "ui":
        from .ui import serve

        serve(a.port, a.oracle)
    elif a.cmd == "serve":
        from .servers.suite import build

        build(a.specialist).run()


if __name__ == "__main__":
    main()
