"""Tabular readers with flexible headers, used by the schedule/PO specialist."""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

from .schemas import DocRef

ALIASES: dict[str, tuple[str, ...]] = {
    "activity_id": ("activityid", "actid", "taskid", "id", "activitycode", "wbs"),
    "name": ("activityname", "taskname", "name", "description", "activity", "task"),
    "start": ("start", "startdate", "plannedstart", "earlystart", "es", "baselinestart"),
    "finish": ("finish", "finishdate", "end", "enddate", "plannedfinish", "earlyfinish", "ef", "baselinefinish"),
    "predecessors": ("predecessors", "predecessor", "preds", "pred", "dependencies"),
    "po_id": ("poid", "ponumber", "po", "pono", "purchaseorder", "ponum"),
    "item": ("item", "itemdescription", "material", "equipment", "description", "scope", "product"),
    "vendor": ("vendor", "supplier", "manufacturer", "vendorname"),
    "order_date": ("orderdate", "ordered", "podate", "dateordered", "issued"),
    "promised": ("promiseddelivery", "promised", "promisedate", "deliverydate", "promisedeliverydate", "committeddate", "plandelivery", "expectedarrival"),
    "eta": ("eta", "currenteta", "revisedeta", "updatedeta", "forecastdelivery", "revised"),
    "actual": ("actualdelivery", "actual", "actualdate", "delivered", "receiveddate", "actualarrival"),
    "status": ("status", "postatus", "state"),
    "link_activity": ("activityid", "linkedactivity", "scheduleactivity", "actid", "activity", "linkedactivityid"),
    "submittal_status": ("submittalstatus", "submittal"),
    "quantity": ("quantity", "qty"),
    "slip_days": ("slipdays", "slip", "daysslip", "delaydays"),
}


def _norm(h: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(h).casefold())


def parse_date(v: Any) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%d-%b-%Y", "%d %b %Y", "%b %d, %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def read_rows(ref: DocRef, required: tuple[str, ...], fields: tuple[str, ...] | None = None) -> tuple[str, list[dict[str, Any]], dict[str, str]]:
    """Return (doc_name, rows, mapping). Each row has '_loc' (citation locator) and '_quote'.

    `mapping` maps canonical field -> original header. Raises ValueError listing
    missing canonical columns so the caller can hand off to a human.
    """
    if not ref.path:
        raise ValueError("Tables must be passed by path (csv or xlsx)")
    path = Path(ref.path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    name = ref.name or path.name
    raw: list[tuple[str, list[Any]]] = []
    if path.suffix.lower() == ".csv":
        with open(path, newline="", encoding="utf-8-sig") as f:
            raw = [(f"R{i}", r) for i, r in enumerate(csv.reader(f), 1)]
        sheets = [("", raw)]
    elif path.suffix.lower() in {".xlsx", ".xlsm"}:
        from openpyxl import load_workbook

        wb = load_workbook(str(path), data_only=True, read_only=True)
        sheets = [(ws.title, [(f"{ws.title}!R{i}", list(r)) for i, r in enumerate(ws.iter_rows(values_only=True), 1)]) for ws in wb.worksheets]
    else:
        raise ValueError(f"Unsupported table type: {path.suffix}")

    best_err = None
    for _, rows in sheets:
        if not rows:
            continue
        header = rows[0][1]
        norm = {_norm(h): str(h) for h in header if h is not None}
        mapping: dict[str, str] = {}
        for canon, al in ALIASES.items():
            if fields is not None and canon not in fields:
                continue
            for a in al:
                if a in norm and canon not in mapping:
                    # avoid mapping the same header to two canon fields: first come first served
                    if norm[a] not in mapping.values():
                        mapping[canon] = norm[a]
                    break
        missing = [c for c in required if c not in mapping]
        if missing:
            best_err = f"{name}: could not identify column(s) {missing}; headers seen: {[str(h) for h in header if h is not None]}"
            continue
        idx = {str(h): i for i, h in enumerate(header) if h is not None}
        out = []
        for loc, row in rows[1:]:
            if all(c in (None, "") for c in row):
                continue
            rec = {canon: (row[idx[orig]] if idx[orig] < len(row) else None) for canon, orig in mapping.items()}
            rec["_loc"] = loc
            rec["_quote"] = " | ".join(f"{h}={_cell(row[i])}" for h, i in idx.items() if i < len(row) and row[i] not in (None, ""))
            out.append(rec)
        return name, out, mapping
    raise ValueError(best_err or f"{name}: empty table")


def _cell(v: Any) -> str:
    d = parse_date(v) if isinstance(v, (date, datetime)) else None
    return d.isoformat() if d else str(v)
