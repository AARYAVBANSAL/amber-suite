# Amber Procurement Suite — Final Demo Video Script

**Target length:** 4:45 – 5:00
**Format:** screen recording + voiceover. Face not required.
**Oracle mode is used throughout.** That means extraction is answered from a pre-built answer key — no live API calls, no key on screen, runs in under five seconds. Every decision, every price, every forecast is the real code. The script says so out loud.

---

## Pre-flight checklist (do before recording, don't show API keys)

```bash
pip install -e ".[dev,ui]"

# confirm both reports exist
ls video/report_switchgear.html   # ~114 KB
ls video/report_transformers.html # ~152 KB

# start the web app — keep this terminal running
amber-suite ui --oracle
# → open http://127.0.0.1:8765 and confirm the page loads
```

**Three things to have open before you hit record:**
- Terminal A: the `amber-suite ui --oracle` server (can be minimised — just needs to stay alive)
- Terminal B: clean prompt, font 18 pt, dark theme — this is what the viewer sees
- Browser: `http://127.0.0.1:8765` on the switchgear sample tab

**Font size:** terminal 18 pt, browser zoom 110 %
**Never type or paste an API key on screen.**

---

## Segment 1 — The problem `0:00 – 0:30`

**Screen:** Terminal B, clean prompt. Type nothing yet.

**Say:**
> "A procurement manager buying switchgear gets three bids. The lowest headline price is $412,000 — Alder. But Alder excludes four scope items. Once you price those exclusions from the other bids, Alder's leveled total jumps to $496,250 — third place. That's an $84,250 hidden cost in the headline winner. Amber Procurement Suite finds that in one run, and every number links back to the page and sentence it was read from."

---

## Segment 2 — Run via the web app `0:30 – 1:15`

**Screen:** switch to the browser at `http://127.0.0.1:8765`.

**What to do:**
1. Click **"Sample — switchgear (3 bids)"** — the button is already there.
2. Click **Analyse**.
3. While it runs: *"It reads the spec, three bids, two submittals, the schedule, and the purchase-order log."*
4. The page opens the report.

**What you will see on the report page (top to bottom):**

First, a warning card in amber:
> *"Offline demo output. Document reading was answered from the sample answer key, not by an AI model. The checking, pricing, units, forecast and decision logic are the real code."*

Then the package title: **ALPHA-26-24-13**

Then the decision banner. The pill badge reads:
> **A person must decide**

And beside it in large text:
> **No single pick: the options and their costs are below**

Then four KPI cards:
- **$84,250** — hidden cost in the lowest headline bid (Alder: $412,000 becomes $496,250)
- **6** — scope gaps found across 3 bids, each priced from a vendor adder or peer bids
- **6** — mandatory spec problems caught in 1 submittal
- **0 of 3** — bids are both spec-compliant and forecast to arrive on time

**Say:**
> "The page opens with an orange warning: offline demo output. That's honest — extraction is from the answer key, not a live model. The decision logic is real. The badge says 'A person must decide'. Not a confident wrong answer — no single pick — and it tells you exactly why: the cheapest bid fails the spec, the compliant one is forecast to arrive late, and the on-time one was never submittal-checked."

---

## Segment 3 — Rank on total cost `1:15 – 1:40`

**Screen:** scroll down slightly to the **Rank on total cost** heading.

**What to do:**
1. Find the input box labelled **"What does one day of project delay cost you?"**
2. Type `6000` and watch the table update live.

**What appears:** the candidates table (the **Candidates** tab is selected by default):

| Vendor | Headline | Leveled price | Quoted delivery | Forecast arrival | P(late) | Spec compliance | Price + delay cost |
|---|---|---|---|---|---|---|---|
| Cobalt | $437,800 | **$456,300** | 2027-06-29 | 2027-08-13 · P80 2027-08-28 | 24% · at risk | revise and resubmit | recalculates |
| Brightline | $468,500 | **$468,500** | 2027-09-21 | 2027-10-02 · P80 2027-10-08 | 100% · late | approve as noted | recalculates |
| Alder | $412,000 | **$496,250** | 2027-08-24 | 2027-09-18 · P80 2027-10-12 | 93% · late | not checked | recalculates |

The row that is cheapest on total cost gets a highlight border as you type.

**Say:**
> "Below the banner is a heading: 'Rank on total cost'. There's a single input: what does one day of delay cost your project? Type six thousand — the board's standing threshold for liquidated damages. The table re-ranks live. At that number, Brightline's on-time delivery is worth its premium over Cobalt. Change the number, change the pick — without re-running the model. The table header is there in the report: Vendor, Headline, Leveled price, Quoted delivery, Forecast arrival, P-late, Spec compliance, Price plus delay cost."

---

## Segment 4 — Your options and Trade-offs `1:40 – 2:00`

**Screen:** scroll up slightly to the **Your options** heading (just above the input box).

**What to see:** two side-by-side cards under the heading **Your options**:
- **Cobalt Electric Manufacturing** — Lowest leveled price · Most likely on time — $456,300 — *"You accept: Fails the spec as submitted..."*
- **Brightline Power Systems** — Cheapest compliant — $468,500 — *"You accept: 100% chance of arriving after need-by..."*

Then below: **Trade-offs, priced** — one bullet:
> *"Alder costs $27,750 more than Brightline and cuts expected slip by 4.9 days: worth it only above ~$5,663/day"*

**Say:**
> "Above the input, under 'Your options', the report shows you exactly what you're buying with each choice — and what you're accepting. Each option card lists the trade-off you live with. Below that, 'Trade-offs, priced': Alder costs twenty-seven thousand more than Brightline and saves about five days of slip. It's only worth it if a day of delay costs you more than five-thousand six-hundred and sixty-three dollars. That's a code calculation, not a model opinion."

---

## Segment 5 — Source chip `2:00 – 2:18`

**Screen:** stay in the Candidates tab. Find any small grey button in a table cell — it looks like a filename and page number, e.g. `bid_A.pdf p.2`.

**What to do:** click one of those small monospace buttons.

**What appears:** a drawer slides in from the right showing the source document page, with the quoted text highlighted in yellow.

**Say:**
> "Every number in the table is a button. Click the source chip — a small grey tag showing document name and page — and a panel opens with the page text, and the sentence the system read is highlighted in yellow. A chip with a red question mark means the quote could not be verified in the document. The footer says it directly: 'A red chip with ? means the quote could not be verified and must not be relied on.' Fabricated sources cannot survive this check."

---

## Segment 6 — Specialist disagreements `2:18 – 2:35`

**Screen:** scroll down to the heading **Where the specialists disagreed** (it's on the main page, above the tab row).

**What you see:** cards, each showing two positions separated by the word **but**, and a `resolved` pill at the bottom.

**Say:**
> "Under 'Where the specialists disagreed', the report names every case where two specialists came to different conclusions — for example, leveling ranks a vendor second, but the delivery forecast puts it at high risk. Each card shows what each side said, the word 'but' in the middle, and how the conflict was resolved. The resolution is a code rule, not a model vote. This section only appears when there's a real disagreement — if specialists agree, it's not shown."

---

## Segment 7 — Vendor requests tab `2:35 – 2:52`

**Screen:** click the tab labelled **Vendor requests (3)**.

**What you see:** one ready-to-send clarification email per vendor. At the top of the tab, the note reads:
> *"Written by code from the cited findings, not by a model. Peer prices and our delivery forecast are never disclosed to a vendor. Review before sending."*

Each email has a Copy button and an **Open in email** link.

**Say:**
> "The 'Vendor requests' tab has one email per vendor, built by code from the findings. The note at the top is honest: written by code from cited findings, not by a model. Peer prices and our delivery forecast are never sent to a vendor. Each question cites the spec clause it comes from. Click Copy or Open in email to use it directly."

---

## Segment 8 — The agent story `2:52 – 3:40`

**Screen:** switch to Terminal B. Run these commands one at a time.

```bash
amber-suite demo --story
```

**What appears — exact output:**
```
====================================================================
  Amber Procurement Suite  –  story demo  (offline / --oracle)
====================================================================
!! All extraction answered from ground_truth.json (offline check).
   Deterministic logic is real; LLM extraction is scripted.

STEP 1 / 5  Switchgear package — 3 bids
Decision:  human_decision
Recommended vendor:  —
Top action:  Cobalt Electric Manufacturing: do not award as submitted; open items: bus_material (deviates, major)

STEP 2 / 5  Learning loop — record delivery + correction
Deliveries recorded: 1  on-time rate: 100%
  Brightline   n=1  mean=-2.0wk  median=-2.0wk
Human corrections: 1
  'human_decision' → 'Brightline'  (Only compliant bid; delay cost accepted at board level)

STEP 3 / 5  Lead-time prediction (no PO history → needs_human)
Category:  switchgear_mv
Status:    needs_human

STEP 4 / 5  Vendor prequalification — Alder
Recommendation:  do_not_qualify   Score:  0.48

STEP 5 / 5  Transformer package — 8 bids
Decision:  recommend
Recommended vendor:  Northgate Magnetics
Bids leveled:  8
Top action:  Pinecrest Transformers: request the product submittal and a price for 24-month warranty
```

**Say:**
> "The story demo runs five specialists offline in sequence. Step 1: same switchgear decision — human decision, no clean pick. Step 2: learning loop. We log that after the board awarded Brightline, it arrived two weeks early. The system records that — mean minus two weeks, median minus two weeks. And the human correction: the board overrode human-decision to Brightline. On the next run for a similar package, that vendor history feeds directly into the lead-time forecast. No retraining needed. Step 3: lead-time prediction on a new item — not enough history, says needs-human. That's the right answer when data is thin. Step 4: Alder prequalification — do not qualify, score 0.48. Step 5: eight-bid transformer package — recommend Northgate Magnetics."

---

## Segment 9 — Transformers report and planted traps `3:40 – 4:20`

**Screen:** switch to the browser. Open `video/report_transformers.html` (drag to Chrome, or open a new tab and paste the path).

**What you see:**
- Oracle warning card at top (same as before)
- Badge: **Recommend** (green)
- Bold text: **Northgate Magnetics**
- KPI cards for 8 bids

**Say:**
> "Eight bids. The badge is green: 'Recommend Northgate Magnetics'. The lowest headline bid is not the recommendation — the system leveled all eight and found the traps."

**Screen:** scroll to All findings tab (click **All findings (N)**) and point at specific entries.

**Say:**
> "Seven traps were planted in this dataset. Here are five the report names. Osprey: arithmetic mismatch — their line items don't add up to their stated total. Ridgeline: self-contradiction in scope — they include and exclude the same item. Northgate writes 34,500 V instead of 34.5 kV — the same number in different notation; the system flags it for human verification rather than silently accepting it. Quarry's quote is valid for ten days; a caution appears because it lapses before the typical order date. And Pinecrest is flagged as the top action: fifty-seven thousand cheaper than Northgate if its submittal passes — the report says go get the submittal before you close out. These are findings, not model opinions. Each one has a source chip."

---

## Segment 10 — How this was decided tab `4:20 – 4:35`

**Screen:** click the **How this was decided** tab on either report.

**What you see:** phase cards — Bid leveling, Spec compliance (per vendor), Delivery risk, Decision. Each shows how many calls were made, how many tokens, and what each specialist found. The note at the top reads:
> *"Every decision is made by code, not by the model. The model only extracts facts with verbatim quotes that code then verifies."*

**Say:**
> "The last tab is 'How this was decided'. Every phase is listed: bid leveling, compliance per vendor, delivery risk, decision. For oracle runs it shows zero tokens — the extraction was scripted. For a live run with the designed model, this tab shows the real token counts, durations, and what each specialist found. The note at the top is the design rule: every decision is made by code, not by the model."

---

## Segment 11 — Honest limits and what's next `4:35 – 5:00`

**Screen:** stay on the report or switch back to Terminal B. No new commands.

**Say:**
> "What doesn't work yet: live accuracy with the designed model — Claude Sonnet — has not been measured. We ran oracle mode and three free models via OpenRouter. Free models score 100% on pricing and decision logic, but find only 44 to 50 percent of the 32 spec requirements. The compliance prompt was designed for Sonnet, and that gap is the next thing we're fixing. Scanned PDFs are out of scope — the system reads digital-native PDFs. The 20 and 50 percent delivery thresholds are stated defaults from EscalationPolicy, not calibrated on real project data. What is working: 329 automated tests, offline, no key needed. Every claim has a source chip. Every decision is a code path you can read and test. We'll keep improving it."

---

## Quick-reference command sheet

```bash
# Start web app (oracle mode — no key needed)
amber-suite ui --oracle

# Full offline story
amber-suite demo --story

# Generate HTML reports
amber-suite run data/sample_project --oracle --html report_switchgear.html
amber-suite run data/sample_transformers --oracle --html report_transformers.html

# Learning loop commands
amber-suite correct --session PKG --original "human_decision" \
    --corrected-to "Brightline" --reason "reason here"
amber-suite record-delivery --session PKG --vendor Brightline \
    --order-date 2026-01-15 --promised-weeks 36 --actual-weeks 34
amber-suite accuracy

# Lead-time standalone
amber-suite lead-time --item "15 kV medium-voltage switchgear 2000A" --need-by 2027-09-01
```

---

## What is confirmed from source vs what to avoid saying

| Confirmed from source code / runs | Do NOT say |
|---|---|
| Badge: "A person must decide" | ~~"HUMAN DECISION"~~ |
| Badge: "Recommend" (transformers) | ~~"RECOMMEND NORTHGATE"~~ in caps |
| Heading: "Rank on total cost" | "Total cost ranking" or similar paraphrase |
| Heading: "Where the specialists disagreed" | ~~"Specialist disagreements"~~ (close but not exact) |
| Tab: "How this was decided" | ~~"Decision trail"~~ or similar |
| $84,250 hidden cost (Alder $412K → $496,250) | Any different number |
| Break-even ~$5,663/day | "about $6,000" or other approximations |
| Brightline mean delivery −2.0 weeks (early) | "two weeks early" is fine — it IS in the output |
| Oracle banner text (exact, as written above) | Any paraphrase |
| demo --story exact output (shown above) | Any output not matching that exact text |

All confirmed as of 2026-12-08.
