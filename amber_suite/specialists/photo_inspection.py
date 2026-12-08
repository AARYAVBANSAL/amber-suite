"""Photo inspection specialist — job site equipment vs. PO and spec.

A procurement manager or QA inspector photographs the nameplate of
delivered equipment. This specialist:

  1. Extracts manufacturer, model, voltage rating, current rating,
     interrupting capacity, serial number and DOM from the photo
     using Claude Vision (verbatim quotes from the nameplate image).

  2. Compares extracted ratings against the PO description and spec
     requirement line supplied by the caller. All comparisons are
     code, not LLM judgment.

  3. Returns a list of discrepancies with severity:
       critical  — voltage / interrupting capacity mismatch (safety)
       minor     — model number differs but ratings match
       informational — serial number recorded for asset tracking

  4. Text-only mode: if the photo is a .txt file (or inline text is
     supplied), the file content is treated as pre-extracted nameplate
     text (useful for demos and offline tests without an API key).

The model ONLY extracts with verbatim quotes. Code makes every comparison.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..core.llm import LLMBackend, LLMError, get_backend
from ..core.schemas import DocRef, Envelope, Finding, Handoff, Source
from ..core.usage import Tracker, run_meta

SPECIALIST = "photo_inspection"

# ---------------------------------------------------------------------------
# LLM extraction schema
# ---------------------------------------------------------------------------

class _NameplateExtraction(BaseModel):
    """Raw extraction from a nameplate photo or text."""
    manufacturer: str | None = Field(default=None, description="Manufacturer name as printed")
    model_number: str | None = Field(default=None, description="Catalog / model number as printed")
    rated_voltage: str | None = Field(default=None, description="Rated voltage as printed, e.g. '15 kV' or '480V'")
    rated_current_a: str | None = Field(default=None, description="Rated continuous current in amperes as printed, e.g. '2000 A'")
    interrupting_capacity: str | None = Field(default=None, description="Short-circuit interrupting rating as printed, e.g. '40 kA' or '65 kAIC'")
    frequency_hz: str | None = Field(default=None, description="Rated frequency as printed, e.g. '60 Hz'")
    serial_number: str | None = Field(default=None, description="Serial number as printed")
    year_of_manufacture: str | None = Field(default=None, description="Year of manufacture or DOM as printed")
    # verbatim quotes — quoted exactly as they appear on the nameplate
    manufacturer_quote: str = Field(description="Exact text from the nameplate identifying the manufacturer")
    ratings_quote: str = Field(description="Exact text from the nameplate showing voltage and current ratings")
    interrupting_quote: str | None = Field(default=None, description="Exact text showing interrupting capacity, or null if not visible")
    extraction_notes: str | None = Field(default=None, description="Any notes about partial visibility, damaged labels, or uncertainty")


# ---------------------------------------------------------------------------
# Public I/O models
# ---------------------------------------------------------------------------

class PhotoInspectionInput(BaseModel):
    photos: list[DocRef] = Field(description="One or more equipment photos (jpg, png) or .txt files with nameplate text")
    po_description: str | None = Field(default=None, description="What was ordered, free text from the PO line")
    spec_requirement: str | None = Field(default=None, description="Spec requirement for the equipment, free text")
    expected_voltage: str | None = Field(default=None, description="Expected voltage rating, e.g. '15 kV'. Overrides extraction from po_description.")
    expected_current_a: float | None = Field(default=None, description="Expected current in A. Overrides extraction from po_description.")
    expected_interrupting_ka: float | None = Field(default=None, description="Expected interrupting capacity in kA.")
    expected_manufacturer: str | None = Field(default=None, description="Approved manufacturer. If set, nameplate is checked against this.")


class DiscrepancyItem(BaseModel):
    field: str
    ordered: str | None
    delivered: str | None
    match: Literal["match", "mismatch", "not_verifiable"]
    severity: Literal["critical", "minor", "informational"]
    note: str


class PhotoInspectionResult(BaseModel):
    photos_analyzed: int
    nameplate: _NameplateExtraction
    discrepancies: list[DiscrepancyItem]
    critical_count: int
    minor_count: int
    all_critical_match: bool
    summary: str


# ---------------------------------------------------------------------------
# Value extraction helpers
# ---------------------------------------------------------------------------

_KV_RE = re.compile(r"(\d+(?:\.\d+)?)\s*kv\b", re.I)
_V_RE = re.compile(r"(\d+(?:\.\d+)?)\s*v\b", re.I)
_A_RE = re.compile(r"(\d+(?:\.\d+)?)\s*a\b", re.I)
_KA_RE = re.compile(r"(\d+(?:\.\d+)?)\s*ka\b", re.I)
_KAI_RE = re.compile(r"(\d+(?:\.\d+)?)\s*kai?c?\b", re.I)


def _extract_kv(text: str) -> float | None:
    if not text:
        return None
    m = _KV_RE.search(text)
    if m:
        return float(m.group(1))
    m = _V_RE.search(text)
    if m:
        return float(m.group(1)) / 1000.0
    return None


def _extract_amps(text: str) -> float | None:
    if not text:
        return None
    m = _A_RE.search(text)
    return float(m.group(1)) if m else None


def _extract_ka(text: str) -> float | None:
    if not text:
        return None
    m = _KAI_RE.search(text) or _KA_RE.search(text)
    return float(m.group(1)) if m else None


def _fuzzy_match(a: str, b: str) -> bool:
    """True if names are similar (casefold + normalised spaces)."""
    if not a or not b:
        return False
    n = lambda s: re.sub(r"[^a-z0-9]", "", s.casefold())
    a2, b2 = n(a), n(b)
    return a2 == b2 or a2 in b2 or b2 in a2


# ---------------------------------------------------------------------------
# Comparison logic
# ---------------------------------------------------------------------------

def _compare(nameplate: _NameplateExtraction, inp: PhotoInspectionInput) -> list[DiscrepancyItem]:
    items: list[DiscrepancyItem] = []

    # Voltage
    ordered_kv_str = inp.expected_voltage
    if ordered_kv_str is None and inp.po_description:
        v = _extract_kv(inp.po_description)
        ordered_kv_str = f"{v} kV" if v else None
    delivered_kv = _extract_kv(nameplate.rated_voltage or "")
    ordered_kv = _extract_kv(ordered_kv_str or "")
    if ordered_kv is not None and delivered_kv is not None:
        match = "match" if abs(ordered_kv - delivered_kv) / max(ordered_kv, 0.001) < 0.05 else "mismatch"
        items.append(DiscrepancyItem(
            field="voltage_rating",
            ordered=ordered_kv_str,
            delivered=nameplate.rated_voltage,
            match=match,
            severity="critical",
            note="" if match == "match" else f"Ordered {ordered_kv} kV, delivered {delivered_kv} kV — safety-critical.",
        ))
    elif ordered_kv_str or nameplate.rated_voltage:
        items.append(DiscrepancyItem(
            field="voltage_rating",
            ordered=ordered_kv_str,
            delivered=nameplate.rated_voltage,
            match="not_verifiable",
            severity="critical",
            note="Could not parse voltage from one or both sources; verify manually.",
        ))

    # Current
    expected_a = inp.expected_current_a
    if expected_a is None and inp.po_description:
        expected_a = _extract_amps(inp.po_description)
    delivered_a = _extract_amps(nameplate.rated_current_a or "")
    if expected_a is not None and delivered_a is not None:
        match = "match" if abs(expected_a - delivered_a) / max(expected_a, 1) < 0.05 else "mismatch"
        items.append(DiscrepancyItem(
            field="current_rating_a",
            ordered=f"{expected_a:.0f} A",
            delivered=nameplate.rated_current_a,
            match=match,
            severity="critical",
            note="" if match == "match" else f"Ordered {expected_a:.0f} A, delivered {delivered_a:.0f} A.",
        ))

    # Interrupting capacity
    expected_ka = inp.expected_interrupting_ka
    if expected_ka is None and inp.po_description:
        expected_ka = _extract_ka(inp.po_description)
    if expected_ka is None and inp.spec_requirement:
        expected_ka = _extract_ka(inp.spec_requirement)
    delivered_ka = _extract_ka(nameplate.interrupting_capacity or "")
    if expected_ka is not None and delivered_ka is not None:
        # Delivered must be >= ordered (more interrupting capacity is acceptable)
        match = "match" if delivered_ka >= expected_ka * 0.99 else "mismatch"
        items.append(DiscrepancyItem(
            field="interrupting_capacity_ka",
            ordered=f"{expected_ka:.0f} kA",
            delivered=nameplate.interrupting_capacity,
            match=match,
            severity="critical",
            note="" if match == "match" else f"Spec requires {expected_ka:.0f} kA, nameplate shows {delivered_ka:.0f} kA — lower than specified.",
        ))
    elif expected_ka is not None and delivered_ka is None and nameplate.interrupting_capacity:
        items.append(DiscrepancyItem(
            field="interrupting_capacity_ka",
            ordered=f"{expected_ka:.0f} kA",
            delivered=nameplate.interrupting_capacity,
            match="not_verifiable",
            severity="critical",
            note=f"Could not parse kA from '{nameplate.interrupting_capacity}'; verify manually.",
        ))

    # Manufacturer
    if inp.expected_manufacturer and nameplate.manufacturer:
        match = "match" if _fuzzy_match(inp.expected_manufacturer, nameplate.manufacturer) else "mismatch"
        items.append(DiscrepancyItem(
            field="manufacturer",
            ordered=inp.expected_manufacturer,
            delivered=nameplate.manufacturer,
            match=match,
            severity="minor",
            note="" if match == "match" else
                  f"Expected '{inp.expected_manufacturer}', nameplate shows '{nameplate.manufacturer}'. "
                  "Confirm this is an approved equivalent if different.",
        ))

    # Serial number (informational only — just record it)
    if nameplate.serial_number:
        items.append(DiscrepancyItem(
            field="serial_number",
            ordered=None,
            delivered=nameplate.serial_number,
            match="match",
            severity="informational",
            note="Recorded for asset tracking.",
        ))

    return items


# ---------------------------------------------------------------------------
# Document loading
# ---------------------------------------------------------------------------

SUPPORTED_IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
SUPPORTED_TEXT_TYPES = {".txt", ".text"}


def _load_photo(photo: DocRef) -> tuple[bytes | None, str, str]:
    """Return (image_bytes_or_none, media_type, text_if_text_mode)."""
    if photo.text:
        return None, "text/plain", photo.text
    if not photo.path:
        return None, "", ""
    p = Path(photo.path)
    suffix = p.suffix.lower()
    if suffix in SUPPORTED_TEXT_TYPES:
        return None, "text/plain", p.read_text(encoding="utf-8", errors="replace")
    mime_map = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                ".gif": "image/gif", ".webp": "image/webp"}
    media_type = mime_map.get(suffix, "image/jpeg")
    return p.read_bytes(), media_type, ""


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a quality-inspection assistant for electrical equipment.
Extract nameplate data exactly as printed. Never paraphrase or interpret.
Return verbatim quotes for manufacturer name and ratings.
If a field is not visible or not present, return null — do not guess.
"""


def run(inp: PhotoInspectionInput, llm: LLMBackend | None = None) -> Envelope[PhotoInspectionResult]:
    tracker = Tracker()
    warnings: list[str] = []

    _backend_name = "none"
    _model_name = "none (no photos)"
    if inp.photos:
        llm = llm or get_backend(tracker)
        _backend_name = llm.name
        _model_name = llm.model

    with run_meta(SPECIALIST, _backend_name, _model_name, tracker) as box:
        extractions: list[_NameplateExtraction] = []

        for photo in inp.photos:
            try:
                img_bytes, media_type, text_mode = _load_photo(photo)
            except Exception as e:
                warnings.append(f"Could not load photo '{photo.path or photo.name}': {e}")
                continue

            if text_mode:
                # Text-mode: treat as pre-extracted nameplate description
                user = (
                    "The following text was extracted from an equipment nameplate. "
                    "Parse it into the required fields.\n\n" + text_mode
                )
                try:
                    ext = llm.complete_json(system=SYSTEM_PROMPT, user=user,
                                            schema=_NameplateExtraction)
                except LLMError as e:
                    warnings.append(f"Extraction failed for '{photo.path or photo.name}': {e}")
                    continue
            elif img_bytes:
                user = (
                    "Look at this equipment nameplate. Extract the manufacturer name, "
                    "model number, voltage rating, current rating, interrupting capacity, "
                    "serial number, and date of manufacture. Return verbatim quotes for "
                    "manufacturer and ratings exactly as printed on the nameplate."
                )
                backend = llm.inner if hasattr(llm, "inner") else llm
                if hasattr(backend, "complete_vision_json"):
                    try:
                        ext = backend.complete_vision_json(
                            system=SYSTEM_PROMPT, user=user,
                            image_data=img_bytes, media_type=media_type,
                            schema=_NameplateExtraction,
                        )
                        tracker.add(0, 0)  # already tracked inside the method
                    except LLMError as e:
                        warnings.append(f"Vision extraction failed for '{photo.path}': {e}")
                        continue
                else:
                    warnings.append(
                        f"Backend '{llm.name}' does not support vision; "
                        "supply the photo as a .txt file with the nameplate text instead."
                    )
                    continue
            else:
                warnings.append(f"Photo '{photo.path or photo.name}' could not be loaded.")
                continue

            extractions.append(ext)

        if not extractions:
            return Envelope[PhotoInspectionResult](
                specialist=SPECIALIST, status="needs_human",
                confidence=0.0,
                handoff=Handoff(required=True, reasons=["No photos could be processed."]),
                warnings=warnings,
                meta=box.get("meta"),
            )

        # Use the first (or only) extraction as representative
        nameplate = extractions[0]
        if len(extractions) > 1:
            warnings.append(
                f"{len(extractions)} photos analysed; comparison uses the first successful extraction. "
                "Review all extractions if photos show different nameplates."
            )

        discrepancies = _compare(nameplate, inp)
        critical = [d for d in discrepancies if d.severity == "critical" and d.match == "mismatch"]
        minor = [d for d in discrepancies if d.severity == "minor" and d.match == "mismatch"]
        not_verifiable = [d for d in discrepancies if d.match == "not_verifiable"]

        # Build summary
        if critical:
            summary = (
                f"CRITICAL: {len(critical)} critical rating mismatch(es) — do not accept delivery until resolved. "
                + " | ".join(d.note for d in critical)
            )
        elif not_verifiable:
            summary = (
                f"Could not verify {len(not_verifiable)} field(s). Manual check required: "
                + ", ".join(d.field for d in not_verifiable)
            )
        elif minor:
            summary = f"{len(minor)} minor difference(s) — confirm equivalence with engineer before acceptance."
        else:
            summary = "All verifiable fields match the PO/spec requirements. Equipment appears as ordered."

        result = PhotoInspectionResult(
            photos_analyzed=len(extractions),
            nameplate=nameplate,
            discrepancies=discrepancies,
            critical_count=len(critical),
            minor_count=len(minor),
            all_critical_match=len(critical) == 0 and len(not_verifiable) == 0,
            summary=summary,
        )

        # Build findings for critical mismatches
        findings: list[Finding] = []
        for d in critical:
            findings.append(Finding(
                id=f"photo-{d.field}",
                kind="nameplate_mismatch",
                summary=d.note,
                confidence=0.9,
                needs_human=True,
                review_reason=f"{d.field}: ordered {d.ordered}, delivered {d.delivered}",
                sources=[Source(
                    doc=inp.photos[0].path or inp.photos[0].name or "photo",
                    locator="nameplate",
                    quote=nameplate.ratings_quote,
                    verified=True,
                )],
            ))

        handoff_needed = bool(critical) or bool(not_verifiable)
        reasons = [f"Critical mismatch: {d.note}" for d in critical]
        reasons += [f"Not verifiable: {d.field} — {d.note}" for d in not_verifiable]

        confidence = 0.9 if not critical and not not_verifiable else 0.6 if not critical else 0.3

    return Envelope[PhotoInspectionResult](
        specialist=SPECIALIST,
        status="needs_human" if handoff_needed else "ok",
        result=result,
        findings=findings,
        confidence=confidence,
        handoff=Handoff(required=handoff_needed, reasons=reasons[:10]),
        warnings=warnings,
        meta=box.get("meta"),
    )
