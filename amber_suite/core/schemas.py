"""Shared data formats for every specialist in the suite.

Every specialist returns an `Envelope`. Findings carry sources and a confidence,
and the envelope carries an explicit human hand-off, so Amber (or any other
agent) can decide whether to trust the result without reading free text.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


class Source(BaseModel):
    """Where a fact came from. `verified` is set by code, never by the model."""

    doc: str = Field(description="File name or document id")
    locator: str = Field(description="Page, sheet+row, or clause, e.g. 'p.3' or 'POs!R7'")
    quote: str | None = Field(default=None, description="Verbatim excerpt from the document")
    verified: bool = Field(default=False, description="True only if the quote was found verbatim in the document text")


class Finding(BaseModel):
    id: str
    kind: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)
    sources: list[Source] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human: bool = False
    review_reason: str | None = None


class Handoff(BaseModel):
    required: bool = False
    reasons: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)


class RunMeta(BaseModel):
    specialist: str
    version: str = SCHEMA_VERSION
    backend: str = "none"
    model: str = "none"
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    latency_s: float = 0.0
    est_cost_usd: float | None = None
    spans: list[dict] = Field(default_factory=list, description="Per-LLM-call spans with OTel GenAI attribute names")


R = TypeVar("R", bound=BaseModel)


class Envelope(BaseModel, Generic[R]):
    schema_version: str = SCHEMA_VERSION
    specialist: str
    status: Literal["ok", "needs_human", "error"] = "ok"
    result: R | None = None
    findings: list[Finding] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    handoff: Handoff = Field(default_factory=Handoff)
    warnings: list[str] = Field(default_factory=list)
    meta: RunMeta | None = None


# ---- shared input vocabulary -------------------------------------------------

class ScopeItem(BaseModel):
    id: str
    description: str
    required: bool = True


class PackageContext(BaseModel):
    """The one object every specialist understands: what is being bought."""

    project_id: str = "project"
    package_id: str = "package"
    package_name: str = ""
    scope_items: list[ScopeItem] = Field(default_factory=list)
    need_by_date: date | None = Field(default=None, description="Date equipment must be on site")
    order_by_date: date | None = Field(default=None, description="Date the order will be placed")
    budget_usd: float | None = None
    as_of: date | None = None
    delay_cost_per_day: float | None = Field(
        default=None, ge=0,
        description="What one day of project-finish slip costs (liquidated damages + extended general conditions), USD/day. "
                    "If given, bids are ranked on leveled price + expected delay cost; if not, the break-even daily cost is reported instead.")


class DocRef(BaseModel):
    """A document passed by path (local file) or inline text."""

    name: str | None = None
    path: str | None = None
    text: str | None = None
    party: str | None = Field(default=None, description="Vendor/author hint, optional")
