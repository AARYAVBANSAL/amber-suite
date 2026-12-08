"""Hallucination guards. The model proposes; code verifies.

Rule: nothing is reported as a fact unless a verbatim quote from the source
document backs it. Unverifiable items are downgraded and routed to a human.
"""
from __future__ import annotations

import re

from .docs import Document
from .schemas import Source

UNVERIFIED_CAP = 0.3


def verify_source(doc: Document, doc_name: str, locator: str | None, quote: str | None) -> Source:
    """Build a Source whose `verified` flag and locator come from the document itself."""
    if quote:
        found = doc.find_quote(quote)
        if found:
            return Source(doc=doc_name, locator=found, quote=_trim(quote), verified=True)
    return Source(doc=doc_name, locator=locator or "unknown", quote=_trim(quote) if quote else None, verified=False)


def _trim(q: str, n: int = 300) -> str:
    q = " ".join(q.split())
    return q if len(q) <= n else q[: n - 1] + "…"


def number_in_text(value: float, text: str, tol: float = 0.005) -> bool:
    """True if a number equal to `value` (within tol relative) appears in `text`."""
    for m in re.finditer(r"(?<![\w.])\$?\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)", text):
        try:
            n = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        if value == 0 and n == 0:
            return True
        if value and abs(n - value) / abs(value) <= tol:
            return True
    return False


def cap_confidence(conf: float, sources: list[Source]) -> tuple[float, bool, str | None]:
    """Cap confidence when no cited quote could be verified."""
    if sources and any(s.verified for s in sources):
        return conf, False, None
    return min(conf, UNVERIFIED_CAP), True, "No cited quote could be verified verbatim in the source document"
