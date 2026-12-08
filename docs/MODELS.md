# Models, libraries and research references

Verified facts only. Version numbers confirmed on PyPI as of 2026-12-07.

---

## Currently in use (core dependencies)

| Component | Library / model | Version | Licence | Notes |
|---|---|---|---|---|
| Extraction + decisions | `claude-sonnet-5-5` (default) | — | Anthropic ToS | Set `AMBER_MODEL` to change. Any OpenAI-compatible model works with `AMBER_LLM_BACKEND=local`. |
| Conformal prediction | `numpy` (quantile) | ≥1.24 | BSD | Algorithm 1 from Angelopoulos & Bates 2022, arXiv:2107.07511. No external conformal library needed; our `core/conformal.py` is 70 lines. |
| Entity resolution | `scikit-learn` (TF-IDF, cosine similarity) | ≥1.3 | BSD | TF-IDF + single-linkage blocking. Ditto / Magellan pattern (Li et al. PVLDB 2020; Konda et al. PVLDB 2016). |
| Delivery risk | `numpy` (Monte Carlo) | ≥1.24 | BSD | Seeded simulation; zero LLM calls. |
| Session memory | `sqlite3` (stdlib) | stdlib | Python PSF | Append-only event log, `core/session.py`. |
| Vision extraction | `anthropic` SDK | ≥0.40 | MIT | `complete_vision_json()` in `core/llm.py`; multimodal tool-use for structured output. |
| Table parsing | `openpyxl`, `csv` (stdlib) | ≥3.1 | MIT / PSF | Reads schedule.xlsx, vendor_history.xlsx, purchase_orders.xlsx. |
| Data validation | `pydantic` v2 | ≥2.5 | MIT | Envelope schema, all specialist I/O models. |
| Report generation | `jinja2`, `openpyxl` | ≥3.1 | BSD / MIT | HTML + Excel reports. |
| Web UI | `flask` | ≥3.0 | BSD | Drop-in MCP compatible. |

---

## Conformal prediction reference

**Paper confirmed real:**  
Angelopoulos, A. N. and Bates, S. "A Gentle Introduction to Conformal Prediction and Distribution-Free Uncertainty Quantification." arXiv:2107.07511 (2022).  
Algorithm 1 in that paper is called **split conformal prediction** (also known as inductive conformal prediction, ICP). Our `core/conformal.py` follows Algorithm 1 exactly: compute nonconformity scores on a calibration set, take the finite-sample `ceil((n+1)×coverage)/n` quantile, build a symmetric interval around the point prediction. The guarantee is P(actual ∈ interval) ≥ coverage by Theorem 1 of that paper.

---

## Planned extras (verified, not yet installed)

These are verified as real, installable packages. Not included by default because they add heavy dependencies. Install only when you intend to use them.

### `[ocr]` extras — layout-aware document parsing

```
pip install "amber-suite[ocr]"   # adds: docling
```

| Library | PyPI version | Licence | What it adds | CPU-only? |
|---|---|---|---|---|
| **docling** | 2.156.0 (released 2026-12-02) | MIT | Table-aware PDF parsing from IBM Research / LF AI & Data. Extracts column-spanned tables, page regions, figures. Used to replace the current plain-text PDF reader in `core/docs.py`. | Yes (layout model runs on CPU; OCR sub-model is slower on CPU) |

**When to use:** Phase 2. Improves extraction on multi-column tables and scanned submittals.

### `[calibrate]` extras — additional conformal methods

```
pip install "amber-suite[calibrate]"   # adds: MAPIE
```

| Library | PyPI version | Licence | What it adds | CPU-only? |
|---|---|---|---|---|
| **MAPIE** (scikit-learn-contrib) | 1.6.0 (released 2026-10-19) | BSD-3-Clause | Scikit-learn-compatible conformal methods: jackknife+, jackknife+-after-bootstrap, Conformalized Quantile Regression (CQR), adaptive conformal prediction. RAPS/LAC methods not confirmed by name in public docs — do not claim without testing. | Yes, fully sklearn-compatible |

**When to use:** Phase 3. Wraps our hand-rolled `core/conformal.py` with asymmetric CQR for right-skewed lead-time distributions (see the skewness note in `core/conformal.py`).

**Note:** Our current `core/conformal.py` already implements Algorithm 1 from Angelopoulos & Bates 2022 without MAPIE. MAPIE would add CQR and adaptive methods. The core guarantee is unchanged.

### `[link]` extras — probabilistic record linkage

```
pip install "amber-suite[link]"   # adds: splink
```

| Library | PyPI version | Licence | What it adds | CPU-only? |
|---|---|---|---|---|
| **splink** | 5.0.0 (released 2026-09-28) | MIT | Probabilistic record linkage using the Fellegi-Sunter model. Default backend is DuckDB (runs in-process, no server required). Replaces our TF-IDF entity resolver for high-volume deduplication. | Yes, DuckDB is pure C extensions — no GPU |

**When to use:** Phase 6. Useful when entity counts exceed ~1,000 items or when cross-document linkage requires probabilistic blocking.

### `[ner]` extras — named entity recognition

```
pip install "amber-suite[ner]"   # adds: gliner
```

| Library | PyPI version | Licence | What it adds | CPU-only? |
|---|---|---|---|---|
| **gliner** | 0.2.30 (released 2026-10-31) | Apache-2.0 | Schema-conditioned NER + structured extraction using small encoder-only models. Reduces LLM context usage on long spec documents by pre-extracting numeric requirements. | Yes, explicitly designed for CPU / edge deployment |

**When to use:** Phase 2–3. Pre-extract numeric requirements from long specs before passing to the LLM.

---

## Intentionally excluded (flag for each reason)

| Library | PyPI version | Reason not included |
|---|---|---|
| **tabpfn** | 10.3.0 (released 2026-11-26) | **Non-commercial model weights.** Apache-2.0 for the code, but TabPFN-3.5 weights are non-commercial (Hollmann et al., 2025, *Nature*). Slow on CPU; GPU with ~8 GB VRAM recommended. Do not ship as a default. Available behind `[forecast]` extras for non-commercial/research use only. |
| **whisperx** | 3.8.6 (released 2026-05-25) | Requires `pyannote-audio ≥4.0.0` for speaker diarization, which needs a HuggingFace gated model license (manual accept required). PyTorch dependency (~2 GB). GPU strongly recommended. Available behind `[audio]` extras for Phase 6; audio demo runs with text fixtures offline. |
| **opentelemetry-semantic-conventions** (GenAI) | 0.67b1 (pre-release, 2026-12-04) | Pre-release as of this writing. Use `gen_ai.provider.name` and `gen_ai.usage.input_tokens` / `gen_ai.usage.output_tokens` for new code (deprecated: `gen_ai.system`, `gen_ai.usage.prompt_tokens`, `gen_ai.usage.completion_tokens`). Will be added when it reaches stable release. |

---

## OpenTelemetry GenAI attribute names (for future tracing)

When we add span-level tracing (Phase 1), use these attribute names:

| Attribute | Old name (deprecated as of semconv v1.37.0, Aug 2025) | Use |
|---|---|---|
| `gen_ai.provider.name` | `gen_ai.system` | LLM provider (e.g. `"anthropic"`) |
| `gen_ai.usage.input_tokens` | `gen_ai.usage.prompt_tokens` | Input token count |
| `gen_ai.usage.output_tokens` | `gen_ai.usage.completion_tokens` | Output token count |
| `gen_ai.request.model` | — | Model name |
| `gen_ai.operation.name` | — | `"chat"`, `"embeddings"`, etc. |

Emit both old and new names during the transition window so existing dashboards keep working.

---

## Entity resolution references

| Technique | Reference | Implemented in |
|---|---|---|
| Blocking strategy | Konda et al. "Magellan: Toward Building Entity Matching Management Systems." PVLDB 9(10), 2016 | `core/entity_resolver.py` — block by equipment category before TF-IDF |
| Deep entity matching | Li et al. "Ditto: Deep Entity Matching with Pre-Trained Language Models." PVLDB 14(1), 2020 | Architecture inspiration; we use TF-IDF+cosine rather than BERT (no 400 MB dependency) on <20-token construction-domain strings |

---

*Last updated: 2026-12-07. Re-verify versions before adding any library as a mandatory dependency.*
