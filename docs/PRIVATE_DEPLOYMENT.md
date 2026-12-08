# Private deployment: running Amber Suite entirely offline

**All data, prompts and outputs stay on your machine. Nothing leaves it.**

This matters for data-centre owner-operators, government projects and legal teams that cannot send bid documents or vendor information to a public cloud.

## What runs offline already (always, no setup needed)

| Component | LLM calls | Notes |
|---|---|---|
| Delivery risk | None | Monte Carlo; runs in ~0.1 s |
| Lead time prediction | None | Statistical model; runs in < 0.01 s |
| Vendor pre-qualification (PO data only) | None | Deterministic when no documents supplied |
| Quote verification | None | String search in the loaded document |
| All decision logic | None | The model reads; code decides |

For many package decisions, the only LLM calls are bid extraction (3–8 bids) and compliance checks (spec + submittals). Everything else is code.

## Running the LLM specialists locally

### Ollama (macOS / Linux, one command)

```bash
# 1. Install Ollama (https://ollama.com/download)
curl -fsSL https://ollama.com/install.sh | sh

# 2. Pull a model (Qwen 2.5 32B is the best free option on a 32 GB Mac)
ollama pull qwen2.5:32b-instruct

# 3. Set environment variables and run
export AMBER_LLM_BACKEND=local
export AMBER_MODEL=qwen2.5:32b-instruct
export AMBER_BASE_URL=http://localhost:11434/v1
export AMBER_API_KEY=local

amber-suite demo      # live extraction, entirely offline
amber-suite eval      # accuracy measurement, offline
```

Ollama runs the model server in the background after the first `ollama run` or `ollama pull`. Restart it with `ollama serve` if needed.

### Any OpenAI-compatible server (vLLM, llama.cpp, LM Studio)

```bash
export AMBER_LLM_BACKEND=local
export AMBER_MODEL=your-model-name
export AMBER_BASE_URL=http://your-server:8000/v1
export AMBER_API_KEY=your-key-or-local
```

Amber tries `response_format: json_schema` first; if the server returns 400 or 422 it falls back to `json_object` automatically. Both structured-output modes work.

## Accuracy with local models

The accuracy of extraction scales with model capability. Rough guidance:

| Model tier | Bid extraction | Compliance | Notes |
|---|---|---|---|
| Cloud (Claude Sonnet / GPT-4o) | High | High | Reference baseline |
| Qwen 2.5 32B / Llama 3.1 70B (local) | Good | Good | Recommended for private deployment |
| Qwen 2.5 7B / Llama 3.1 8B (local) | Moderate | Moderate | Acceptable for a first pass |

The critical guards — quote verification, unit conversion, hallucination detection — are code, not model. A weaker model that invents a quote has that quote dropped before it reaches the output.

Measure your model's accuracy with `amber-suite eval` and compare to the answer key.

## Caching for free re-runs

```bash
export AMBER_CACHE_DIR=~/.amber_cache
```

Identical prompts (same model, same document, same system prompt) are served from disk. After a first run on a project, re-runs are free and instant. The cache is safe to share; it contains only structured model outputs, never the raw documents.

## Hardware requirements (approximate)

| Model | RAM | Speed (M-series Mac) |
|---|---|---|
| Qwen 2.5 7B Q4 | 8 GB | ~40 tok/s |
| Qwen 2.5 32B Q4 | 24 GB | ~12 tok/s |
| Llama 3.1 70B Q4 | 48 GB | ~6 tok/s |

A 3-bid switchgear run with Qwen 2.5 32B takes about 4–8 minutes on a MacBook Pro M3 (vs ~15 s with Claude Sonnet over the network). Enable `AMBER_CACHE_DIR` after the first run.

## One-command setup

```bash
pip install -e ".[dev,ui]"
ollama pull qwen2.5:32b-instruct
export AMBER_LLM_BACKEND=local AMBER_MODEL=qwen2.5:32b-instruct AMBER_BASE_URL=http://localhost:11434/v1 AMBER_API_KEY=local
amber-suite ui
```
