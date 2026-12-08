# Project context for Claude Code

Read this first. It is the handoff from the chat session where v3 of this project was built.

## The competition
- **Kaya AI Grand Challenge**, Edition 2. Kaya's product is **Amber**, a procurement agent for construction that delegates work to specialist agents. Entries are specialist agents Amber could rely on.
- We compete in **Track 3**. The project targets two questions from the brief: "compare eight bids with different scopes and exclusions, and cite every number" and "how long will a transformer really take to arrive, and how sure can you be?"
- **Round 1 (Build) closes Sunday 2026-12-06.** A working repo **and** a demo video are mandatory; otherwise the entry is ineligible. Top 10 announced Dec 12; live finale in Mumbai Dec 17.
- Scoring: Accuracy 40%, Customer value 30%, Trustworthiness 20% (cite sources, sensible confidence, nothing made up), Build quality 10% (easy to run, cost and speed per run, code quality).
- "Not sure, check with a human" scores better than a confident wrong answer. Fabricated sources, vendors, products or model numbers are heavily penalized.
- Rules: any model is allowed, but **name the model and report cost per run**. Public data must be cited; no confidential client data.
- Discord: https://discord.gg/U7sXWeS4

## What the product is
Amber Procurement Suite: for one equipment package it
1. levels the bids (`amber_suite/specialists/bid_leveling.py`): common scope, hidden exclusions, gaps priced from vendor adders or peer bids;
2. checks each submittal against the spec (`specialists/compliance.py`): per requirement, units converted in code;
3. forecasts delivery (`specialists/delivery_risk.py`): Monte Carlo on vendor history, pushed through the schedule; no LLM;
4. predicts lead time (`specialists/lead_time.py`): P20/P50/P80/P95 for 20 equipment categories, weighted blend of your PO data and industry prior, **empirical prediction intervals** (about 80% of past-like orders fell in this range) when ≥4 calibration points; no LLM;
5. pre-qualifies vendors (`specialists/vendor_prequalification.py`): delivery track record, shop exposure, certifications; no LLM unless documents are supplied;
6. inspects delivered equipment (`specialists/photo_inspection.py`): job-site nameplate photo → Claude Vision extracts ratings → code compares against PO/spec; flags critical mismatches;
7. decides (`amber_suite/pipeline.py`, `decide_package`): chains all specialists; entity resolution links same equipment across spec/bids/PO/schedule; session memory logs every run to SQLite for change detection on re-runs.

Interfaces: CLI (`amber_suite/cli.py`), web app (`ui.py`), MCP servers (`amber_suite/servers/`), HTML + Excel reports (`report.py`).
Design rule: **the LLM only extracts, with verbatim quotes that code verifies; code makes every decision.**
`--oracle` mode answers extraction from a sample's `ground_truth.json` (offline plumbing check only, labelled as such in every output).

## What was changed in v3 (this session)
- **Decision engine v2** (`pipeline.py`): the delivery *forecast* overrides the vendor's *promise* (on time = P(late) <= 20%, at risk <= 50%); a bid that fails compliance is never eligible; outcomes are recommend / conditional / human_decision / no_viable_bid.
  On the switchgear sample the old version wrongly recommended Alder (93% likely late, submittal unchecked, $27,750 dearer than compliant Brightline). Now: `human_decision` with options and a break-even of ~$5,663/day of delay.
- `PackageContext.delay_cost_per_day` (CLI `--delay-cost`, web form field): ranks bids on leveled price + expected slip x $/day.
- Trade-offs follow the cost/delay **frontier** (break-even between neighbours; dominated bids listed once).
- Explicit **specialist disagreements** (leveling vs compliance; promise vs forecast) with the resolution.
- Cautions: vendor exposure on other live POs, quote validity lapsing before the order date, high-impact terms, lower-bound prices.
- **Vendor clarification emails** built by code from cited findings (never leak peer prices or our forecast; tested).
- Confidence is scored on the chosen bid's own evidence; recommend with confidence < 0.6 is downgraded to conditional.
- Report: options, priced trade-offs, disagreements, live "$ per day of delay" re-rank box, Vendor requests tab, oracle banner. Excel: "Total cost" sheet with live formulas, "Vendor requests" sheet.
- **Second sample**: `data/sample_transformers/` (8 bids, generator `data/make_transformer_project.py`) with planted traps: arithmetic mismatch (Osprey), self-contradiction (Ridgeline), unpriceable gap -> lower bound (Pinecrest), vendor adder (Meridian), 34,500 V vs 34.5 kV (Northgate), 10-day validity (Quarry), vendor exposure (Kestrel). Expected result: recommend Northgate, name Pinecrest as $57,000 cheaper if its submittal passes.
- Bugs fixed: "pad-mount" was matched as an install activity (linking failed); decimals split "shall" sentences (spurious extra spec pass); spec re-read per submittal (now read once per run). Model calls: 9 -> 6 (3 bids), 20 -> 13 (8 bids).
- Eval: `--project` option, planted-trap checks, decision-level checks. Tests: 92 passing (`tests/test_eight_bids.py` is new).
- Docs updated: README, docs/FAQ.md, docs/DATA.md, docs/COST_AND_SPEED.md, docs/DEMO_SCRIPT.md (4:30 script), docs/examples/. Deck: `submission/build_deck.js` -> 13 slides (`node submission/build_deck.js`).

## Commands
```
pip install -e ".[dev,ui]"
pip install -e ".[dev,ui,ocr,calibrate]"               # + docling PDF backend + MAPIE CQR
pytest -q                                              # 325 tests, offline
amber-suite demo --oracle                              # offline, switchgear sample
amber-suite run data/sample_transformers --oracle --html r.html --xlsx r.xlsx
amber-suite ui --oracle                                # web app, both samples
export ANTHROPIC_API_KEY=...                           # never commit it
amber-suite eval                                       # live accuracy, switchgear
amber-suite eval --project data/sample_transformers    # live accuracy, 8 bids
amber-suite eval --all-packages --oracle               # aggregate accuracy, all 6 calibration packages
AMBER_TEST_MAPIE=1 pytest tests/test_conformal.py      # CQR tests (needs mapie>=1.6)
amber-suite eval --project data/sample_generators      # 5-bid generator package
amber-suite lead-time --item "15 kV medium-voltage switchgear 2000A" --need-by 2027-09-01
amber-suite prequalify --vendor Alder --pos data/sample_project/purchase_orders.xlsx --history data/sample_project/vendor_history.xlsx
amber-suite photo --photos nameplate.jpg --voltage "15 kV" --current 2000 --interrupting-ka 40
amber-suite status                                     # show all procurement session history
```
Cost per run is printed when `AMBER_PRICE_IN_PER_MTOK` and `AMBER_PRICE_OUT_PER_MTOK` are set.

## Phase 3 additions (completed 2026-12-07)
- **Conformalized Quantile Regression (CQR)**: `conformal_interval_cqr()` in `core/conformal.py` — asymmetric prediction intervals using MAPIE 1.6's `ConformalizedQuantileRegressor`. For right-skewed lead-time distributions, CQR stretches the upper tail more than the lower tail, giving tighter (more informative) intervals than symmetric split conformal.
- **Lead time selection**: `lead_time.py` now uses CQR when n ≥ 10 calibration orders, symmetric split conformal when n < 10. CQR falls back gracefully to symmetric if `mapie` is not installed.
- **`ConformalInterval` enriched**: added `method: str` ("symmetric" or "cqr") and `empirical_coverage: float | None` (fraction of calibration points inside the interval — an in-sample reliability signal).
- **[calibrate] extra**: `pyproject.toml` now has `calibrate = ["mapie>=1.6", "scikit-learn>=1.3"]`.
- **MAPIE 1.6 API notes**: `SplitConformalRegressor(prefit=True)` and `ConformalizedQuantileRegressor(prefit=True)` require `.conformalize()` NOT `.fit()`. `predict_interval()` returns `(pred, bounds)` where `bounds[:, 0, 0]` = lo and `bounds[:, 1, 0]` = hi. CQR needs 3 quantile estimators in order `[alpha/2, 1-alpha/2, 0.5]`.
- **Tests**: 8 CQR tests in `test_conformal.py`; run with `AMBER_TEST_MAPIE=1 pytest tests/test_conformal.py` (skipped by default to avoid requiring the calibrate extra).

## Phase 2 additions (completed 2026-12-07)
- **Docling PDF backend**: `_load_pdf_docling()` in `core/docs.py` — layout-aware loading; tables extracted as Markdown tables, multi-column text read in order. Requires `pip install "amber-suite[ocr]"`. Select with `AMBER_PDF_BACKEND=docling` or `auto`. Default remains `pypdf` for stability.
- **Backend selection**: `AMBER_PDF_BACKEND` env var: `pypdf` (default), `docling` (require), `auto` (try docling, fallback to pypdf).
- **[ocr] extra**: `pyproject.toml` now has `ocr = ["docling>=2.5"]`.
- **Tests**: 7 docling tests in `test_core.py`; run with `AMBER_TEST_DOCLING=1 pytest tests/test_core.py` (skipped by default to avoid loading PyTorch in the full suite).

## Phase 1 additions (completed 2026-12-07)
- **Run manifest**: every pipeline run writes `~/.amber_sessions/runs/{package_id}/{run_id}/manifest.json`. Phases (bid_leveling, compliance, delivery_risk) are checkpointed as JSON. A crashed run resumes from the last good checkpoint on restart.
- **Span logging**: every LLM call records `gen_ai.provider.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`, `start_ms`, `end_ms` in `RunMeta.spans`. Oracle (scripted) calls are not timed; live calls are.
- **"How this was decided" tab**: the HTML report now has a 7th tab showing each phase, what it found, how many tokens it used, and where the specialists disagreed and how the disagreement was resolved.
- **Crash test**: `tests/test_crash_resume.py` (7 tests) covers manifest lifecycle, checkpoint round-trip, resume matching, and the full kill-and-resume scenario.

## Stages B–E added (2026-12-08)

### Stage B — Agent layer
- `amber_suite/agent/registry.py`: ToolRegistry with `build_default_registry()` — all 6 specialists with I/O contracts
- `amber_suite/agent/memory.py`: CaseMemory — prior runs + cross-package vendor intel + correction injection
- `amber_suite/agent/orchestrator.py`: ReAct Orchestrator — LLM picks next tool from applicable set, loops until done
- `amber_suite/specialists/bid_leveling.py`: `BidLevelingInput.prior_context` — case memory injected into LLM prompt
- CLI: `amber-suite agent --session ID --task "..."`, `amber-suite tools`
- Tests: `tests/test_agent.py` (25 tests)

### Stage C — Learning from outcomes
- `amber_suite/core/session.py`: `log_correction()`, `log_delivery()` — append-only event log
- `amber_suite/agent/learning.py`: OutcomeLearner — `corrections_context()`, `delivery_history_csv(vendor)`, `accuracy_report()`
- CaseMemory updated to include corrections in `prior_context()`
- CLI: `amber-suite correct`, `amber-suite record-delivery`, `amber-suite accuracy`
- Tests: `tests/test_learning.py` (22 tests)

### Stage D — Calibrated escalation and model cascade
- `amber_suite/agent/escalation.py`: EscalationPolicy — calibrated thresholds, `assess()` with EscalationTrigger list + HumanBrief, `effective_thresholds(prior_corrections)` tightens by 5% per correction
- `amber_suite/agent/cascade.py`: ModelCascade — Haiku → Sonnet cascade, records both confidence scores
- `pipeline.py`: ON_TIME_P_LATE and AT_RISK_P_LATE now read from EscalationPolicy
- Tests: `tests/test_escalation.py` (28 tests)

### Stage E — Demo story
- `docs/DEMO_SCRIPT.md`: Updated 4:30 script including learning loop segment and agent CLI
- `README.md`: New "Agent layer" section; test count updated to 300+
- CLI: `amber-suite tools` lists tool registry

### Stage F — Final pass (completed 2026-12-08)
- `CLAUDE.md`: Test count updated from 223 to 306; slide references updated for 14-slide deck
- `submission/build_deck.js`: New slide 4 "An agent loop that learns" (6-card 2×3 grid showing all agent-layer components); trust slide updated to 306 tests; Round 2 bullet updated to remove already-built lead-time prediction
- `docs/FAQ.md`: "What is not implemented?" updated to remove standalone lead-time predictor and vendor prequalification (both are built)
- Tests confirmed: `pytest -q` → 306 passed, 13 skipped

## What is left (in order)
1. Get an Anthropic API key (Claude Pro does not include API usage; create one at platform.claude.com with some credit), or ask Kaya on Discord for credits.
2. Run both `amber-suite eval` commands with the key. **Live-model accuracy has never been measured.** Fix whatever the live model gets wrong (prompt or validation issues), then put the accuracy, model name and cost per run into README.md and the deck (slides 12 and 14).
3. Ask Kaya on Discord: what documents/formats judges will feed the agent, and what accuracy is scored on. Adjust accordingly.
4. Slide 1 of the deck: team name, members, division (currently says "Students division" as a placeholder).
5. Record the demo video following docs/DEMO_SCRIPT.md (best moment: typing a $/day and watching the pick flip; new best moment: typing a correction and watching the thresholds tighten on the next run).
6. Push to GitHub (no keys, no .env), then submit repo link + video before the deadline.

## Ground rules for changes
- Never let the model decide; keep extraction verified by quotes.
- Never fabricate vendors, prices or sources, even in samples (samples are clearly marked fictional).
- Keep `pytest -q` green; add a test for every behaviour change.
