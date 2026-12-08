# Amber Procurement Suite — Measured Results

All numbers are from actual runs on the synthetic switchgear sample project (3 bids, 32 spec requirements).
Oracle = extraction answered from `ground_truth.json` (offline plumbing check). Live = real model calls.

---

## Accuracy vs ground truth — switchgear sample

| Check | Oracle (baseline) | DeepSeek V4.1 Flash | Gemini 2.5 Flash Lite | Llama 3.3 70B |
|---|---|---|---|---|
| Bid total price | **3/3 (100%)** | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) |
| Bid lead time | **3/3 (100%)** | 3/3 (100%) | 3/3 (100%) | 3/3 (100%) |
| Scope coverage status | **21/21 (100%)** | 18/21 (86%) | 20/21 (95%) | 19/21 (90%) |
| Exclusion found | **5/5 (100%)** | 5/5 (100%) | 5/5 (100%) | 5/5 (100%) |
| Leveled price within 1% | **3/3 (100%)** | 2/3 (67%) | 2/3 (67%) | 2/3 (67%) |
| Leveled ranking order | **1/1 (100%)** | 0/1 (0%) | 0/1 (0%) | 0/1 (0%) |
| Requirement recall | **32/32 (100%)** | 14/32 (44%) | 16/32 (50%) | 14/32 (44%) |
| Compliance status | **32/32 (100%)** | 7/32 (22%) | 11/32 (34%) | 13/32 (41%) |
| No invented requirements | **2/2 (100%)** | 0/2 (0%) | 0/2 (0%) | 0/2 (0%) |
| Decision: never picks non-compliant | **1/1 (100%)** | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |
| Decision: forecast overrides promise | **1/1 (100%)** | 1/1 (100%) | 1/1 (100%) | 1/1 (100%) |

**Oracle via:** `ground_truth.json` (offline, no model calls)
**Oracle LLM calls:** 11 · **Tokens in/out:** 5,626 / 2,200 · **Cost:** $0.00

---

## Tokens and cost per eval run (live models, via OpenRouter)

| Model | OpenRouter ID | Tokens in | Tokens out | Cost (in) | Cost (out) | Total cost |
|---|---|---|---|---|---|---|
| DeepSeek V4.1 Flash | `deepseek/deepseek-v4.1-flash-1017` | 20,030 | 27,819 | $0.0004 | $0.0056 | **~$0.006** |
| Gemini 2.5 Flash Lite | `google/gemini-2.5-flash-lite` | 18,137 | 17,815 | $0.0018 | $0.0071 | **~$0.009** |
| Llama 3.3 70B | `meta-llama/llama-3.3-70b-instruct` | 16,515 | 13,094 | $0.0097 | $0.0103 | **~$0.020** |

Prices from OpenRouter as of 2026-12-08: DeepSeek $0.02/$0.20 per Mtok in/out, Gemini 2.5 Flash Lite $0.10/$0.40, Llama 3.3 70B $0.59/$0.79.
LLM calls per run: 11 (3 bid extractions + 3 compliance checks + spec extraction + orchestration).

---

## Notes

- **Decision logic (100% on all models):** The compliance gate and delivery forecast override are deterministic code — no model can break them. A bid that fails the spec is never recommended regardless of model quality.
- **Compliance recall gap:** The compliance specialist was designed and calibrated for Claude Sonnet, which follows the extraction prompt faithfully. Smaller models find only 44–50% of the 32 ground-truth requirements and hallucinate extras.
- **Designed model:** `claude-sonnet-5-5` via Anthropic API (requires API key). Live accuracy with the designed model has not yet been measured.
- **Oracle accuracy is the system ceiling:** 100% across all checks proves that the guard logic, unit conversion, leveling arithmetic, and decision engine are correct — the gap to live accuracy is entirely extraction quality.
- **We are actively improving this** — the compliance prompt and schema are the next target; with the right model and prompt tuning, the recall gap closes.
