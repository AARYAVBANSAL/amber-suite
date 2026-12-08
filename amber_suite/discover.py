"""Point at a project folder; work out which file is which. No LLM, no wiring.

Classification uses file type, column headers (tables) and word statistics (documents).
Anything ambiguous is reported in `unclassified` and never guessed.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .core.docs import load_document
from .core.schemas import DocRef, PackageContext
from .core.tables import read_rows
from .pipeline import PackageInput

DOC_EXT = {".pdf", ".txt", ".md"}
TABLE_EXT = {".xlsx", ".xlsm", ".csv"}


@dataclass
class Discovery:
    input: PackageInput | None
    roles: dict[str, list[str]] = field(default_factory=dict)
    unclassified: list[tuple[str, str]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.input is not None


def _classify_table(path: Path) -> tuple[str | None, str]:
    ref = DocRef(path=str(path))
    for role, req in (("schedule", ("activity_id", "name", "start", "finish")), ("purchase_orders", ("po_id", "item", "promised"))):
        try:
            read_rows(ref, req)
            return role, f"columns match {role}"
        except ValueError:
            continue
        except Exception as e:  # noqa: BLE001
            return None, f"unreadable: {e}"
    try:
        read_rows(ref, ("vendor", "promised", "actual"))
        return "vendor_history", "vendor with promised and actual dates"
    except ValueError:
        pass
    return None, "columns not recognised as schedule, purchase orders or vendor history"


def _doc_scores(text: str, name: str) -> dict[str, float]:
    t = text.casefold()
    n = name.casefold()
    shall = len(re.findall(r"\bshall\b|\bmust\b", t))
    money = len(re.findall(r"(?:usd|\$|inr|₹)\s?\d[\d,]{2,}", t))
    sc = {
        "spec": shall * 1.0 + 4 * len(re.findall(r"\bpart [123]\b|\bsection \d{2} ?\d{2}", t)) + (6 if re.search(r"spec|section", n) else 0),
        "bid": money * 1.5 + 4 * len(re.findall(r"lump sum|quotation|proposal|exclu|validity|valid for|total price", t)) + (8 if re.search(r"bid|quote|proposal|tender|offer", n) else 0),
        "submittal": 6 * len(re.findall(r"submittal|product data|shop drawing|data ?sheet", t)) + (10 if re.search(r"submittal|product|datasheet", n) else 0),
        "rfq": 6 * len(re.findall(r"request for (?:quotation|proposal|bid)|\brfq\b|instructions to bidders|scope of work", t)) + (10 if re.search(r"rfq|rfp|invitation", n) else 0),
    }
    sc["bid"] -= 0.5 * shall
    sc["submittal"] -= 0.3 * shall * 0  # shall appears in some submittals; do not penalise
    return sc


def classify_document(path: Path) -> tuple[str | None, str]:
    try:
        doc = load_document(path)
    except Exception as e:  # noqa: BLE001
        return None, f"unreadable: {e}"
    sc = _doc_scores(doc.full_text(), path.name)
    ranked = sorted(sc.items(), key=lambda kv: -kv[1])
    (r1, s1), (_, s2) = ranked[0], ranked[1]
    if s1 < 6:
        return None, "no strong signals (looks like none of bid, spec, submittal or RFQ)"
    if s1 < 1.4 * max(s2, 1):
        return None, f"ambiguous between {ranked[0][0]} and {ranked[1][0]}"
    return r1, f"{r1} signals {s1:.0f} vs next {s2:.0f}"


def discover(folder: str | Path, *, need_by: date | None = None, order_by: date | None = None, budget_usd: float | None = None,
             as_of: date | None = None, package_name: str | None = None, scope: list[str] | None = None) -> Discovery:
    root = Path(folder)
    if not root.is_dir():
        raise FileNotFoundError(f"Folder not found: {root}")
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")))
    roles: dict[str, list[Path]] = {}
    unc: list[tuple[str, str]] = []
    notes: list[str] = []
    pkg_json: Path | None = None

    for p in files:
        ext = p.suffix.lower()
        if p.name.lower() in {"package.json", "package_context.json"}:
            pkg_json = p
            continue
        if ext in TABLE_EXT:
            role, why = _classify_table(p)
        elif ext in DOC_EXT:
            role, why = classify_document(p)
        else:
            continue  # ignore unrelated files silently (json, images, ...)
        if role is None:
            unc.append((p.name, why))
        else:
            roles.setdefault(role, []).append(p)

    d = Discovery(input=None, roles={k: [x.name for x in v] for k, v in roles.items()}, unclassified=unc, notes=notes)
    missing = [r for r in ("bid", "spec", "schedule", "purchase_orders") if r not in roles]
    if missing:
        notes.append("Missing required file type(s): " + ", ".join(missing))
        return d
    if len(roles["spec"]) > 1:
        notes.append(f"More than one spec found ({', '.join(x.name for x in roles['spec'])}); pass a folder with one spec per package")
        return d
    for r in ("schedule", "purchase_orders", "vendor_history"):
        if len(roles.get(r, [])) > 1:
            notes.append(f"More than one {r.replace('_', ' ')} file found ({', '.join(x.name for x in roles[r])}); keep one")
            return d
    if len(roles["bid"]) < 2:
        notes.append("Only one bid found; leveling needs at least two to price exclusions from peers")

    if pkg_json:
        pkg = PackageContext(**json.loads(pkg_json.read_text()))
        notes.append(f"Package context read from {pkg_json.name}")
    else:
        pkg = PackageContext(package_name=package_name or root.name)
        notes.append("No package.json: scope will be derived from the RFQ if there is one")
    updates = {k: v for k, v in dict(need_by_date=need_by, order_by_date=order_by, budget_usd=budget_usd, as_of=as_of).items() if v is not None}
    if package_name:
        updates["package_name"] = package_name
    pkg = pkg.model_copy(update=updates)
    pkg.as_of = pkg.as_of or date.today()
    if scope:
        from .core.schemas import ScopeItem

        pkg.scope_items = [ScopeItem(id=f"S{i}", description=t.strip()) for i, t in enumerate(scope, 1) if t.strip()]
        notes.append(f"Scope taken from the form ({len(pkg.scope_items)} items)")
    rfq = roles.get("rfq", [None])[0]
    if not pkg.scope_items and rfq is None:
        notes.append("No scope: add package.json with scope_items or an RFQ document")
        return d
    if not pkg.need_by_date:
        notes.append("No need-by date given: delivery risk will not be computed against a deadline")

    d.input = PackageInput(
        package=pkg, bids=[DocRef(path=str(p)) for p in roles["bid"]], spec=DocRef(path=str(roles["spec"][0])),
        submittals=[DocRef(path=str(p)) for p in roles.get("submittal", [])], schedule=DocRef(path=str(roles["schedule"][0])),
        purchase_orders=DocRef(path=str(roles["purchase_orders"][0])),
        vendor_history=DocRef(path=str(roles["vendor_history"][0])) if "vendor_history" in roles else None,
        rfq=DocRef(path=str(rfq)) if rfq else None)
    return d
