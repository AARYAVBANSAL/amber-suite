"""Spec and submittal compliance specialist.

Division of labour (this is what makes it trustworthy):
  LLM   -> extracts requirements and submittal claims, each with a verbatim quote
  code  -> verifies every quote against the document, normalises units, compares
           numbers, decides the status, scores confidence, and routes doubt to a human
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from typing import Literal

from pydantic import BaseModel, Field

from ..core import units
from ..core.docs import Document, load_document, _squash
from ..core.llm import LLMBackend, get_backend
from ..core.schemas import DocRef, Envelope, Finding, Handoff, PackageContext, Source
from ..core.usage import Tracker, run_meta
from ..core.verify import verify_source

SPECIALIST = "spec_submittal_compliance"
CRITICAL_WORDS = ("short-circuit", "short circuit", "sccr", "listing", "listed", "ul ", "seismic", "arc", "ground", "safety", "fire", "interrupting", "withstand")
SHALL_RE = re.compile(r"(?:[^.;\n]|\.(?=\d))*\b(shall|must|is required to|are required to)\b(?:[^.;\n]|\.(?=\d))*[.;]?", re.I)  # '34.5 kV' is not a sentence end


# ---- LLM-facing schemas ------------------------------------------------------

class Requirement(BaseModel):
    clause: str = Field(description="Clause/paragraph number exactly as written in the spec, or '' if none")
    attribute: str = Field(description="snake_case name of the property, e.g. short_circuit_rating, bus_material")
    kind: Literal["numeric", "enum", "presence", "text"]
    operator: Literal[">=", "<=", "==", "in", "present"] = "present"
    value: float | None = Field(default=None, description="Numeric threshold as a number, if kind=numeric")
    value_text: str | None = Field(default=None, description="Required text value; use ' | ' to separate acceptable alternatives")
    unit: str | None = None
    mandatory: bool = Field(description="True for shall/must; False for may/should/advisory")
    quote: str = Field(description="Exact verbatim sentence or fragment from the spec stating the requirement")
    locator: str = Field(description="The [[locator]] marker of the page it appears on")


class SpecExtraction(BaseModel):
    requirements: list[Requirement]


class Claim(BaseModel):
    req_id: str
    found: bool = Field(description="True only if the submittal states something about this requirement")
    value: float | None = None
    value_text: str | None = None
    unit: str | None = None
    quote: str | None = Field(default=None, description="Exact verbatim text from the submittal")
    locator: str | None = None
    judgement: Literal["meets", "conflicts", "cannot_tell"] | None = Field(
        default=None, description="Only for kind=text requirements: does the quoted text satisfy the requirement?")


class SubmittalExtraction(BaseModel):
    claims: list[Claim]


# ---- public I/O --------------------------------------------------------------

class ComplianceInput(BaseModel):
    spec: DocRef
    submittal: DocRef
    package: PackageContext | None = None


class ComplianceItem(BaseModel):
    req_id: str
    clause: str
    attribute: str
    requirement_text: str
    mandatory: bool
    status: Literal["compliant", "deviates", "missing", "unclear"]
    severity: Literal["critical", "major", "minor", "none"]
    required: str
    provided: str | None
    comparison_note: str
    spec_source: Source
    submittal_source: Source | None
    confidence: float
    needs_human: bool
    review_reason: str | None = None


class ComplianceResult(BaseModel):
    spec_doc: str
    submittal_doc: str
    items: list[ComplianceItem]
    counts: dict[str, int]
    recommended_action: Literal["approve", "approve_as_noted", "revise_and_resubmit", "human_review"]
    critical_open: list[str]
    requirement_coverage: dict[str, float | int]


# ---- prompts -----------------------------------------------------------------

SYS_SPEC = """You extract testable requirements from a construction specification.
Rules:
- One requirement per item. Split sentences that contain several requirements.
- `quote` MUST be copied exactly from the spec text. Never paraphrase. Never invent clauses.
- `locator` must be the [[...]] marker preceding the text you quote.
- Use kind=numeric with operator/value/unit when a number is required (>= for minimums, <= for maximums, == for exact).
- Use kind=enum when a specific value/standard/material is required (value_text; list alternatives with ' | ').
- Use kind=presence for items that must be provided (certificates, test reports, drawings).
- Use kind=text only when nothing above fits.
- mandatory=true for 'shall'/'must'/'required'; false for 'may'/'should'/'recommended'.
- If the text contains no requirements, return an empty list."""

SYS_SUB = """You read a supplier submittal and report what it states for each spec requirement.
Rules:
- Report only what the submittal literally says. If it is silent on a requirement, set found=false. Do not infer or assume.
- `quote` MUST be copied exactly from the submittal text. `locator` is the [[...]] marker before it.
- Put numbers in `value` with `unit` as written (e.g. 50, 'kA'). Put text values in `value_text`.
- For kind=text requirements also set `judgement` (meets/conflicts/cannot_tell) based only on the quote.
- Return one claim per requirement id given."""


def _chunks(doc: Document, pages_per_chunk: int = 10, overlap: int = 1) -> list[str]:
    out = []
    for i in range(0, len(doc.pages), pages_per_chunk):
        start = max(0, i - overlap) if i > 0 else 0
        sub = Document(doc.name, doc.pages[start : i + pages_per_chunk])
        out.append(sub.render_for_llm())
    return out


_MEMO_GUARD = __import__("threading").Lock()


def _extract_requirements(llm: LLMBackend, spec: Document) -> tuple[list[Requirement], list[str]]:
    """One spec is read once per backend instance, even when several submittals are checked against it in parallel."""
    import hashlib
    import threading

    key = hashlib.sha256(spec.full_text().encode()).hexdigest()
    with _MEMO_GUARD:
        memo = llm.__dict__.setdefault("_spec_memo", {})
        locks = llm.__dict__.setdefault("_spec_locks", {})
        lock = locks.setdefault(key, threading.Lock())
    with lock:
        if key not in memo:
            memo[key] = _extract_requirements_uncached(llm, spec)
        reqs, warns = memo[key]
    return [r.model_copy() for r in reqs], list(warns)


def _extract_requirements_uncached(llm: LLMBackend, spec: Document) -> tuple[list[Requirement], list[str]]:
    warnings: list[str] = []

    def one(text: str) -> list[Requirement]:
        return llm.complete_json(system=SYS_SPEC, user=f"SPEC TEXT:\n{text}", schema=SpecExtraction).requirements

    with ThreadPoolExecutor(max_workers=4) as ex:
        raw = [r for part in ex.map(one, _chunks(spec)) for r in part]

    # Verify every requirement quote; drop invented ones.
    kept: list[Requirement] = []
    dropped = 0
    for r in raw:
        if spec.find_quote(r.quote):
            kept.append(r)
        else:
            dropped += 1
    if dropped:
        warnings.append(f"{dropped} extracted requirement(s) dropped: quote not found verbatim in the spec")

    seen: set[tuple[str, str]] = set()
    uniq: list[Requirement] = []
    for r in kept:
        k = (_squash(r.quote), r.attribute.casefold())
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    kept = uniq

    # Recall check: 'shall' sentences nobody extracted -> one targeted second pass.
    squashed_quotes = [_squash(r.quote) for r in kept]
    uncovered = []
    for m in SHALL_RE.finditer(spec.full_text()):
        s = m.group(0).strip()
        sq = _squash(s)
        if len(sq) < 20:
            continue
        if not any(sq in q or q in sq for q in squashed_quotes):
            uncovered.append(s)
    if uncovered:
        for batch_start in range(0, len(uncovered), 60):
            text = "\n".join(f"- {s}" for s in uncovered[batch_start : batch_start + 60])
            extra = llm.complete_json(system=SYS_SPEC, user=f"These sentences from the spec were missed. Extract requirements from them (quote them exactly; locator may be 'unknown'):\n{text}", schema=SpecExtraction).requirements
            for r in extra:
                loc = spec.find_quote(r.quote)
                if loc:
                    r.locator = loc
                    kept.append(r)
    return kept, warnings


def _extract_claims(llm: LLMBackend, sub: Document, reqs: dict[str, Requirement]) -> dict[str, Claim]:
    ids = list(reqs)
    batches = [ids[i : i + 25] for i in range(0, len(ids), 25)]
    text = sub.render_for_llm()

    def one(batch: list[str]) -> list[Claim]:
        listing = "\n".join(
            f"- id={i} kind={reqs[i].kind} attribute={reqs[i].attribute} requirement: {reqs[i].quote}" for i in batch)
        return llm.complete_json(system=SYS_SUB, user=f"REQUIREMENTS:\n{listing}\n\nSUBMITTAL TEXT:\n{text}", schema=SubmittalExtraction).claims

    with ThreadPoolExecutor(max_workers=4) as ex:
        claims = [c for part in ex.map(one, batches) for c in part]
    return {c.req_id: c for c in claims if c.req_id in reqs}


def _severity(req: Requirement, status: str) -> str:
    if status == "compliant":
        return "none"
    if not req.mandatory:
        return "minor"
    blob = f"{req.attribute} {req.quote}".casefold()
    return "critical" if any(w in blob for w in CRITICAL_WORDS) else "major"


def _fmt_req(r: Requirement) -> str:
    if r.kind == "numeric" and r.value is not None:
        return f"{r.operator} {r.value:g}{(' ' + r.unit) if r.unit else ''}"
    if r.value_text:
        return r.value_text
    return "must be provided" if r.kind == "presence" else r.quote[:80]


def _fmt_claim(c: Claim | None) -> str | None:
    if not c or not c.found:
        return None
    if c.value is not None:
        return f"{c.value:g}{(' ' + c.unit) if c.unit else ''}"
    return c.value_text or (c.quote[:80] if c.quote else None)


def _terms_near_miss(req: Requirement, sub: Document) -> bool:
    """True if the attribute's key words co-occur on one page although no claim was extracted."""
    stop = {"rating", "type", "of", "the", "and", "for", "min", "max", "minimum", "maximum"}
    toks = [t for t in req.attribute.casefold().split("_") if t and t not in stop and len(t) > 2]
    if not toks:
        return False
    return any(all(t in p.text.casefold() for t in toks) for p in sub.pages)


def _decide(req: Requirement, claim: Claim | None, sub: Document, sub_name: str, truncated: bool = False) -> tuple[str, float, str, bool, str | None, Source | None]:
    """-> (status, confidence, note, needs_human, reason, submittal_source)"""
    if claim is None or not claim.found:
        if truncated:
            return "unclear", 0.3, "Submittal was cut off before the model finished reading it, so silence proves nothing", True, "Submittal too long to read fully; check manually", None
        near = _terms_near_miss(req, sub)
        if near:
            return "missing", 0.5, "No claim extracted, but related terms appear in the submittal", True, "Related wording exists in submittal; confirm it is really silent", None
        return "missing", 0.8, "Submittal is silent on this requirement", False, None, None

    src = verify_source(sub, sub_name, claim.locator, claim.quote)
    if not src.verified:
        return "unclear", 0.3, "Submittal quote could not be verified in the document", True, "Cited submittal text not found verbatim", src

    if req.kind == "numeric" and req.value is not None:
        if claim.value is None:
            return "unclear", 0.4, "Submittal has text but no extractable number", True, "Number not extractable", src
        ok, note = units.compare(req.operator, claim.value, claim.unit, req.value, req.unit)
        if ok is None:
            return "unclear", 0.4, note, True, f"Not comparable: {note}", src
        return ("compliant" if ok else "deviates"), 0.95, note, False, None, src

    if req.kind == "presence":
        return "compliant", 0.9, "Item is provided in the submittal", False, None, src

    if req.kind in {"enum"} and req.value_text:
        options = [_squash(o) for o in req.value_text.split("|") if _squash(o)]
        got = _squash(claim.value_text or claim.quote or "")
        if any(o in got or got in o for o in options if got):
            return "compliant", 0.88, "Value matches an accepted option", False, None, src
        sim = max((SequenceMatcher(None, o, got).ratio() for o in options), default=0.0)
        return "deviates", (0.8 if sim < 0.6 else 0.6), "Stated value differs from required value", sim >= 0.6, ("Wording is close; confirm it is a true deviation" if sim >= 0.6 else None), src

    # free-text requirement: accept the model's judgement, but never above 0.7 and always flag
    if claim.judgement == "meets":
        return "compliant", 0.7, "Judgement-based (free-text requirement)", True, "Free-text requirement: engineer to confirm", src
    if claim.judgement == "conflicts":
        return "deviates", 0.7, "Judgement-based (free-text requirement)", True, "Free-text requirement: engineer to confirm", src
    return "unclear", 0.4, "Cannot tell from quoted text", True, "Free-text requirement not decidable", src


def run(inp: ComplianceInput, llm: LLMBackend | None = None) -> Envelope[ComplianceResult]:
    tracker = Tracker()
    llm = llm or get_backend(tracker)
    tracker = llm.tracker
    with run_meta(SPECIALIST, llm.name, llm.model, tracker) as box:
        spec, sub = load_document(inp.spec), load_document(inp.submittal)
        reqs_list, warnings = _extract_requirements(llm, spec)
        reqs = {f"R{i:03d}": r for i, r in enumerate(reqs_list, 1)}
        claims = _extract_claims(llm, sub, reqs) if reqs else {}
        if sub.truncated:
            warnings.append(f"{sub.name} is longer than the model's reading budget; requirements it appears silent on are marked 'unclear', not 'missing'")

        items: list[ComplianceItem] = []
        for rid, r in reqs.items():
            status, conf, note, nh, reason, ssrc = _decide(r, claims.get(rid), sub, sub.name, sub.truncated)
            spec_src = verify_source(spec, spec.name, r.locator, r.quote)
            sev = _severity(r, status)
            if not r.mandatory and status != "compliant":
                nh = False  # advisory items never block
            items.append(ComplianceItem(
                req_id=rid, clause=r.clause, attribute=r.attribute, requirement_text=r.quote, mandatory=r.mandatory,
                status=status, severity=sev, required=_fmt_req(r), provided=_fmt_claim(claims.get(rid)),
                comparison_note=note, spec_source=spec_src, submittal_source=ssrc, confidence=conf, needs_human=nh, review_reason=reason))

        counts = {s: sum(1 for i in items if i.status == s) for s in ("compliant", "deviates", "missing", "unclear")}
        crit = [i.req_id for i in items if i.severity == "critical" and i.status in {"deviates", "missing"}]
        major = [i for i in items if i.severity == "major" and i.status in {"deviates", "missing"}]
        unclear_mand = [i for i in items if i.status == "unclear" and i.mandatory]
        if not items:
            action = "human_review"
            warnings.append("No requirements could be extracted; nothing was checked")
        elif crit or major:
            action = "revise_and_resubmit"
        elif unclear_mand:
            action = "human_review"
        elif any(i.status != "compliant" for i in items):
            action = "approve_as_noted"
        else:
            action = "approve"

        shall_total = len(SHALL_RE.findall(spec.full_text()))
        mand = sum(1 for r in reqs.values() if r.mandatory)
        coverage = {"mandatory_requirements_extracted": mand, "shall_sentences_in_spec": shall_total,
                    "ratio": round(mand / shall_total, 2) if shall_total else 1.0}
        if shall_total and mand < 0.8 * shall_total:
            warnings.append(f"Possible missed requirements: extracted {mand} mandatory items vs {shall_total} 'shall' sentences")

        result = ComplianceResult(spec_doc=spec.name, submittal_doc=sub.name, items=items, counts=counts,
                                  recommended_action=action, critical_open=crit, requirement_coverage=coverage)

        findings = []
        for i in items:
            if i.status == "compliant":
                continue
            srcs = [i.spec_source] + ([i.submittal_source] if i.submittal_source else [])
            findings.append(Finding(
                id=f"cmp-{i.req_id}", kind=f"submittal_{i.status}", confidence=i.confidence, needs_human=i.needs_human,
                review_reason=i.review_reason, sources=srcs,
                summary=f"{i.attribute}: required {i.required}; provided {i.provided or 'nothing'} ({i.status}, {i.severity})",
                data={"clause": i.clause, "severity": i.severity, "req_id": i.req_id}))

        reasons = [f"{i.req_id} ({i.attribute}): {i.review_reason}" for i in items if i.needs_human and i.review_reason]
        reasons += [w for w in warnings if w.startswith("Possible missed")]
        confs = [i.confidence for i in items] or [0.0]
        overall = round(sum(confs) / len(confs), 2)
        if shall_total and mand < 0.8 * shall_total:
            overall = min(overall, 0.6)
    status = "needs_human" if reasons or action == "human_review" else "ok"
    return Envelope[ComplianceResult](
        specialist=SPECIALIST, status=status, result=result, findings=findings, confidence=overall,
        handoff=Handoff(required=bool(reasons), reasons=reasons[:25],
                        questions=[f"Confirm {i.attribute} ({i.req_id})" for i in items if i.needs_human and i.mandatory][:15]),
        warnings=warnings, meta=box.get("meta"))
