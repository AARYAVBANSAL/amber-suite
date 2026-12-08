# Amber Procurement Suite

**Drop in the bids, the spec, the submittals, the schedule and the PO log. Get one buying decision, and click any claim to see the exact page it came from.**

Track 03 (Vertical Agents), Kaya AI Grand Challenge. Three specialists Amber can call over MCP, plus a pipeline and a web app that chain them.

## Who it is for

A **procurement manager or estimator at a general contractor or data center owner**, buying long-lead electrical equipment (switchgear, UPS, transformers, generators).

Their job today: compare bids that each cover something different, check each supplier's product data against hundreds of spec lines, and watch the schedule for late equipment. Three documents, three people, days of work, and one missed exclusion or one late switchboard can cost weeks.
The challenge brief puts it as "one missed exclusion in a bid or one late switchboard can cost weeks of delay and millions of dollars" (Kaya AI Grand Challenge brief). On the supply side, a 2026 Schneider Electric post says lead time for some crucial electrical assets "is now measured in years" and cites US DOE for large power transformers at 18 to 36 months or more ([source](https://blog.se.com/datacenter/2026/07/02/why-supply-chains-are-changing-under-rising-demand-and-complexity/); a vendor blog, so treat it as context, not as our measurement).

## What they get

| Before | After |
|---|---|
| Lowest headline bid looks like the winner | Every bid levelled onto one scope; gaps priced as a range. On the sample, the lowest bid ($412,000) levels to $496,250 |
| Spec checks done line by line, by hand | Each requirement marked compliant / deviates / missing / unclear, citing spec clause and submittal page; units converted by code |
| "Is it going to be late?" is a hunch, or the vendor's promise | P50/P80 arrival from the vendor's own history, pushed through the schedule to the project finish. **The forecast overrides the promise** |
| Cheaper vs faster is argued in a meeting | **Priced trade-off:** "Alder costs $27,750 more than Brightline and saves 4.9 days of expected slip: worth it only above ~$5,663/day of delay." Type your $/day and the ranking recalculates |
| Two reviewers disagree and nobody notices | **Specialist disagreements are shown and resolved:** price vs compliance, promise vs forecast |
| Vendor pre-qualification is a manual checklist and gut feel | **Scored pre-qual card per vendor**: delivery P50/P80 from their own history, current shop load, certifications verified verbatim from their documents. Returns prequalify / conditionally qualify / do not qualify / insufficient data, with cited evidence for every dimension |
| Clarification emails written from scratch | **One ready-to-send request per vendor**, each ask quoting the clause or bid line it comes from, built by code (no peer prices or forecasts leaked) |
| Findings live in someone's head | One report; every claim is a button that opens the source page with the quote highlighted |
| Results re-typed into Excel | Excel workbook with live formulas: edit an adder or the $/day and totals and ranks recalculate |

How long it takes by hand varies by package, so we do not claim a time saving. Each run reports its own measured latency, tokens and cost.

## How the decision is made (all code, all stated in the output)

1. Level every bid. 2. Check every bid's submittal. 3. Forecast every bid's arrival from vendor history (no LLM, ~0.1 s), so 8 bids cost no more than 3.
4. A bid that **fails** compliance is never eligible. "On time" means forecast P(late) <= 20%; "at risk" <= 50%.
5. **recommend**: cheapest eligible bid that passes compliance and is on time, with confidence >= 0.6 (and a cheaper on-time bid with an unchecked submittal is named as worth checking).
   **conditional**: best on-time or at-risk bid whose submittal is unchecked, or (with `delay_cost_per_day`) lowest price + expected delay cost.
   **human_decision**: no bid is both compliant and on time and no delay cost was given. You get the options, what each one makes you accept, and the break-even $/day between them.
   **no_viable_bid**: nothing priced, or every bid fails the spec.
6. Cautions on every bid: vendor already late on another live PO, price validity that lapses before the order date, high-impact terms, lower-bound prices.

## Two sample projects

| Project | Bids | What it shows | Offline result |
|---|---|---|---|
| `data/sample_project` (switchgear) | 3 | No clean winner: cheapest fails spec, compliant one is late, the "on time" one is late by its own history | human decision, break-even $5,663/day |
| `data/sample_transformers` | 8 | Planted traps: totals that do not add up, a bid contradicting itself, an unpriceable gap, a vendor adder, 34,500 V vs 34.5 kV, a 10-day quote, a bidder late on another PO | recommend Northgate, name Pinecrest as $57,000 cheaper if its submittal passes |

Example reports (offline, clearly labelled): `docs/examples/`.

## Try it (2 minutes)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,ui]"
export ANTHROPIC_API_KEY=...
amber-suite ui                      # opens http://127.0.0.1:8765  (drop files, click Analyse)
```

No key yet? `amber-suite ui --oracle` runs either sample project offline. The page says so in a banner: extraction comes from the sample answer key, **not a model**. The checking, pricing, unit logic and delivery forecast are real. Use a real key for anything you show or measure.

Command line, on any folder (files are classified by content, no naming rules):

```bash
amber-suite run ./my_package --need-by 2027-09-01 --delay-cost 8000 --html decision.html --xlsx decision.xlsx
amber-suite lead-time --item "15 kV medium-voltage switchgear 2000A" --need-by 2027-09-01
amber-suite prequalify --vendor "Alder" --pos purchase_orders.xlsx --history vendor_history.xlsx
amber-suite eval                                        # accuracy vs the switchgear answer key, with tokens and latency
amber-suite eval --project data/sample_transformers     # 8 bids, planted traps, decision-level checks
pytest -q                                               # 325 tests, no network needed
```

**Private / offline deployment** (no data leaves your machine): `export AMBER_LLM_BACKEND=local AMBER_MODEL=qwen2.5:32b-instruct AMBER_BASE_URL=http://localhost:11434/v1`, then run any command. Delivery risk, lead time prediction, pre-qualification (PO-only mode), entity resolution, quote verification and all decision logic never make LLM calls regardless. See `docs/PRIVATE_DEPLOYMENT.md`.

Folder needs: 2+ bids, one spec, a schedule and a PO log (csv/xlsx; common header names are recognised). Optional: submittals, vendor history, an RFQ (scope is derived from it) or a `package.json`. Anything it cannot classify is listed, never guessed.

## Agent layer (Stages B – D)

The specialists are wrapped by an **agent layer** that makes the system adaptive across multiple runs.

| Component | What it does |
|---|---|
| **ToolRegistry** | Catalog of all 6 specialists: name, description, required/optional inputs, what it produces. `amber-suite tools` to browse. The orchestrator reads this to decide which tools to call. |
| **CaseMemory** | Surfaces prior run outcomes and human corrections as a formatted string injected into the LLM extraction prompt. "Alder was 93% late last time." |
| **OutcomeLearner** | Records actual deliveries and human overrides. `delivery_history_csv(vendor)` exports them in the same format `lead_time.run()` already reads for calibration — no retraining needed. `amber-suite accuracy` to review. |
| **Orchestrator** | ReAct-style loop: at each step the LLM picks the next tool from those whose required inputs are present, or says "done". Hard cap on steps; already-called tools are excluded. `amber-suite agent --session ID --task "..."` to run interactively. |
| **EscalationPolicy** | Single source of thresholds for "on time" (P(late) ≤ 20%), "at risk" (≤ 50%), and "recommend" vs "conditional" vs "human\_decision" (confidence ≥ 0.60). `effective_thresholds(prior_corrections)` tightens all thresholds by 5% per prior human correction (capped at 20%) — a system that has been overridden becomes more conservative. |
| **ModelCascade** | Run any specialist with a cheap model (Haiku). If confidence < 70%, re-run with the full model (Sonnet). Records both confidence scores. |

Learning loop CLI:
```bash
amber-suite agent --session pkg-001 --task "Analyze these switchgear bids" --docs bid_A.pdf spec.pdf vendor_history.csv
amber-suite correct --session pkg-001 --original "recommend Alder" --corrected-to "Brightline" --reason "bond capacity insufficient"
amber-suite record-delivery --session pkg-001 --vendor Brightline --order-date 2026-01-15 --promised-weeks 36 --actual-weeks 34
amber-suite accuracy            # on-time rate and mean error per vendor, all sessions
amber-suite tools               # browse the tool registry
```

## The specialists (MCP tools)

| Specialist | MCP tool | LLM? | What it does |
|---|---|---|---|
| Bid leveling | `level_bids` | Yes | Common scope, hidden exclusions, gaps priced from vendor's adder or peer bids, award range |
| Spec / submittal compliance | `check_submittal_compliance` | Yes | Per requirement: compliant / deviates / missing / unclear, citing spec clause and submittal page; units compared by code |
| Schedule and delivery risk | `assess_delivery_risk` | No | PO to activity linking, Monte Carlo arrival distribution (P50/P80/P90), project-finish impact, ranked actions |
| **Lead time prediction** | `predict_lead_time` | No | P20/P50/P80/P95 delivery range + empirical prediction interval (about 80% of past-like orders fell in this range) when ≥10 historical orders exist |
| **Vendor pre-qualification** | `prequalify_vendor` | Only for certs | Delivery track record, current shop load, certifications from documents. Returns prequalify / conditionally_qualify / do_not_qualify / insufficient_data |
| **Photo inspection** | `inspect_equipment_photo` | Vision | Job-site nameplate photo → extract ratings via Claude Vision → compare against PO/spec by code. Flags critical mismatches (voltage, kA, current). Pass .txt for offline text mode. |
| Package pipeline | `decide_package` | Yes | Chains all specialists; adds **entity resolution** (links same equipment across spec/bids/PO/schedule by TF-IDF cosine, Ditto/Magellan pattern) and **run checkpointing** (phase-level resume: if the process crashes after a phase completes, the next run skips that phase). |

### How they feed each other

```
Bid leveling ──► Compliance check (per vendor's submittal)
      │
      └──► Delivery risk (lead times → prospective orders → schedule impact)
                │
                └──► Lead time prediction (flags promises shorter than industry P20)

Vendor pre-qual  ──  run before bid invitation; output feeds the bid list
Lead time pred   ──  run standalone or as a cross-check inside the pipeline
```

Connect Amber: `{ "mcpServers": { "amber-suite": { "command": "python", "args": ["-m", "amber_suite.servers.suite"] } } }`. Single specialist: `python -m amber_suite.servers.bid_leveling` (or `compliance`, `delivery_risk`, `lead_time`, `vendor_prequalification`).

## Why you can trust it: the model reads, code decides

An LLM only **extracts** what a document says, with a verbatim quote. Everything that decides an answer is code:

- **Quote verification.** A quote must appear verbatim in the document or it is dropped or downgraded. Page and row locators come from the file, not the model. A fabricated total, vendor name, inclusion, requirement or submittal quote is rejected (each is a test).
- **Arithmetic and units.** Totals, leveled prices and unit conversion (kA to A, ft to in, years to months) are computed. Missing or incompatible units give `unclear`.
- **No invented prices.** A gap is priced from the vendor's own adder, else peer bids (low/mid/high), else left unpriced and the result is labelled a lower bound.
- **Silence is not proof.** If a document was too long for the model and got cut off, requirements it seems silent on become `unclear`, not `missing`, with a warning.
- **Delivery risk uses no LLM.** A seeded Monte Carlo over the vendor's slip history; assumptions are listed in every output.
- **Hand-off.** Every response carries `handoff.required`, reasons and questions. When unsure, it says so.

Every specialist returns the same `Envelope` (`amber_suite/core/schemas.py`): status, result, findings (each with sources `{doc, locator, quote, verified}` and confidence), handoff, warnings, and run meta (model, tokens, latency, cost).

## Models, cost, speed

- Default model `claude-sonnet-5-5` (`AMBER_MODEL` to change), structured output via forced tool use.
- Private/offline: `AMBER_LLM_BACKEND=local AMBER_MODEL=<name> AMBER_BASE_URL=http://localhost:11434/v1` for any OpenAI-compatible server. **Wired, not yet benchmarked.**
- Cost is computed from rates you set (`AMBER_PRICE_IN_PER_MTOK`, `AMBER_PRICE_OUT_PER_MTOK`), never hard-coded. See `docs/COST_AND_SPEED.md`.
- Delivery risk makes no LLM calls (about 0.1 s). Quote verification on a 300-page document takes about 0.1 s. `AMBER_CACHE_DIR` caches identical model calls.

## Data

All sample data is synthetic and generated by `data/make_sample_project.py` (fictional vendors, prices, specs, dates and history). No client data. See `docs/DATA.md`.

## Limits (read these)

- **Live-model accuracy is measured by `amber-suite eval`, not claimed here.** The tests prove the guards and the logic, including injected hallucinations. Extraction quality on real, messy documents depends on the model.
- Two synthetic packages (3 and 8 bids). Logic is generic but untested on real-world bid formats.
- The 20% / 50% P(late) thresholds are from `EscalationPolicy` and are stated defaults, not calibrated on real projects. The agent-layer components (Orchestrator, CascadeModel) are designed for real use but have only been tested on the synthetic samples.
- Schedule logic is finish-to-start, zero lag, calendar days. Scanned PDFs are rejected (no OCR). Drawings are out of scope.
- PO to activity linking uses an explicit id, else a conservative name match; the report asks a person to confirm name-only matches.
- Not built: product discovery (alternative manufacturer search), vendor discovery (finding new suppliers from public sources).

## Research techniques applied

| Technique | Reference | Where used |
|---|---|---|
| **Conformal prediction** | Angelopoulos & Bates 2022, arXiv 2107.07511 | `lead_time.py` — distribution-free 80% coverage guarantee on delivery intervals when ≥4 calibration orders exist |
| **Split conformal (ICP)** | Vovk et al. 2003; Algorithm 1 of A&B 2022 | `core/conformal.py` — absolute residual scores, finite-sample quantile |
| **Embedding entity resolution** | Li et al. "Ditto" PVLDB 2020; Konda et al. "Magellan" PVLDB 2016 | `core/entity_resolver.py` — TF-IDF cosine + single-linkage blocking by category; links same equipment across spec/bids/PO/schedule |
| **Vision-language extraction** | Claude Vision API | `specialists/photo_inspection.py` — nameplate OCR → structured ratings → code comparison |
| **Event sourcing / episodic memory** | Fowler "Event Sourcing" 2005; MemGPT-inspired | `core/session.py` — append-only SQLite log, change detection, full audit trail across the procurement lifecycle |
| **Monte Carlo delivery risk** | — | `specialists/delivery_risk.py` — seeded simulation of vendor slip history → P50/P80/P90 arrival |
| **Weighted blending** | — | `specialists/lead_time.py` — blend industry prior with empirical data weighted by sample count (n/10); orders older than 18 months excluded |

More: `docs/FAQ.md`, `docs/DEMO_SCRIPT.md`.
