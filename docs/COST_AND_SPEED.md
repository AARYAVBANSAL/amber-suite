# Cost and speed per run

**Measured here:** delivery risk makes no LLM calls and runs in about 0.1 s on the sample.

**LLM specialists:** the sandbox had no API key, so live token counts are not measured in this document. Run `amber-suite eval --json run.json`
(or `amber-suite demo --json run.json`); every response carries `meta` with calls, input/output tokens, latency and cost.

Number of model calls (verified with the offline oracle, which counts the same calls a model would receive):

| Project | Calls | Breakdown |
|---|---|---|
| Switchgear, 3 bids, 2 submittals | 6 | 3 bids + 1 spec (read once, shared) + 2 submittals |
| Transformers, 8 bids, 4 submittals | 13 | 8 bids + 1 spec + 4 submittals |

The spec is read once per run and shared by every submittal check (before: re-read per submittal, plus a spurious recall pass whenever a requirement contained a decimal like 34.5 kV: 9 and 20 calls). A second spec pass now only runs when a 'shall' sentence was genuinely missed.
Delivery risk is forecast for every bid at no model cost. Bid and submittal calls run in parallel.

**Estimating dollars:** set `AMBER_PRICE_IN_PER_MTOK` / `AMBER_PRICE_OUT_PER_MTOK` to the current price for your model.
A third-party aggregator listed claude-sonnet-5-5 at $2.00 in / $10.00 out per million tokens (pricepertoken.com, checked 2026-12-05).
Confirm against Anthropic's own pricing page before quoting it in a submission.
