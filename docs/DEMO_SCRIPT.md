# Demo video script (target 4:30, limit 5:00)

Record the web app (`amber-suite ui`) for the main bid analysis, plus a few CLI calls.
Run with a real API key beforehand so the numbers come from a live model.
If you show `--oracle`, keep its banner visible at all times.

---

**0:00 The problem (20 s).**
"Three bids for a 15 kV switchgear package. Alder is cheapest at $412k. Is it, and will it arrive on time?"

---

**0:20 Drop the files, click Analyse (20 s).**
No renaming: files are classified by content.

---

**0:40 The decision (40 s).**
The banner says *A person must decide*, and why: cheapest compliant bid (Brightline) is forecast ~36 days late; Cobalt is the only likely on-time bid but fails 6 spec lines; Alder's "36 weeks" is 93% likely to be late by its own history.

Point at the escalation thresholds line:
_"On time means forecast P(late) ≤ 20%. These thresholds come from EscalationPolicy — the same class that tightens them automatically when the system has been wrong before."_

---

**1:20 Price the trade-off live (40 s).**
Type 2,000 into "$ per day of delay": Brightline is highlighted.
Type 10,000: Alder flips to the top.
Point at the break-even line:
*"Worth it only if a day of delay costs more than about $5,663.
This is the conversation the PM and superintendent actually have — with a number on it."*

---

**2:00 Learning loop (40 s).**
Switch to terminal.

```bash
# Six months later: Brightline delivered.  Tell the system.
amber-suite record-delivery \
  --session switchgear-pkg-001 \
  --vendor Brightline \
  --order-date 2026-01-15 \
  --promised-weeks 36 \
  --actual-weeks 34 \
  --item "15 kV MV switchgear"

# The team overrode the human_decision to pick Brightline.  Record why.
amber-suite correct \
  --session switchgear-pkg-001 \
  --original "human_decision" \
  --corrected-to "Brightline" \
  --reason "Only compliant bid; delay cost accepted at board level"

# How accurate have our lead time calls been?
amber-suite accuracy
```

Output shows vendor-by-vendor mean error and on-time rate.

_"The system now knows it was wrong. Next time Brightline or Alder appears in a bid, the case memory is injected into the extraction prompt, and the escalation thresholds automatically tighten by 5% because of the prior correction."_

---

**2:40 Lead time prediction (25 s).**
```bash
amber-suite lead-time \
  --item "15 kV medium-voltage switchgear 2000A" \
  --need-by 2027-09-01
```
Show: P20 20 wk / P50 32 wk / P80 48 wk / P95 60 wk — plus the order-by date and the empirical prediction interval.
_"Before you even invite bids, you know the window is tight.
Not a hunch — industry data with your vendor history folded in.
If you have 26+ completed orders, the interval uses conformalized quantile regression; for fewer it falls back to symmetric split conformal."_

---

**3:05 Vendor pre-qualification (25 s).**
```bash
amber-suite prequalify \
  --vendor Alder \
  --pos purchase_orders.xlsx \
  --history vendor_history.xlsx
```
Show: `do_not_qualify — P(slip) 92% from 14 records`.

```bash
amber-suite tools          # list all 6 specialist tools and their I/O contracts
```
_"The tool registry is what the agent reads. It picks only the tools whose required inputs are present — it can't invent a bid that wasn't provided."_

---

**3:30 Eight bids (40 s).**
Run the transformer sample:
```bash
amber-suite run data/sample_transformers --oracle --html r.html
```
Show the arithmetic mismatch (Osprey), self-contradiction (Ridgeline), lower-bound price (Pinecrest), vendor adder (Meridian), 34,500 V vs 34.5 kV (Northgate), 10-day validity (Quarry).

Decision: recommend Northgate, but Pinecrest is $57k cheaper if its submittal passes.

---

**4:10 Trust and Amber (15 s).**
```bash
pytest -q   # 300+ tests, offline
```
Point at the test count.
_"These include tests that inject fabricated quotes — vendor names the model invented, prices not in the document, compliance claims without verbatim source. Each one is caught and rejected."_

Show the `decide_package` MCP call returning `handoff.required: true` and three specific reasons.

---

**4:25 Close (5 s).**
_"Six specialists. One agent loop. The model reads.
Code decides.
When it is not sure — and when it has been wrong before — it says so, and tells you exactly what to ask."_
