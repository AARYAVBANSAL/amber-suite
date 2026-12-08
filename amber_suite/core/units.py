"""Small, explicit unit table so numeric comparisons are done by code, not by the model."""
from __future__ import annotations

import re

# unit -> (dimension, factor to the dimension's base unit)
_UNITS: dict[str, tuple[str, float]] = {
    "a": ("current", 1), "ka": ("current", 1e3),
    "v": ("voltage", 1), "kv": ("voltage", 1e3),
    "va": ("apparent_power", 1), "kva": ("apparent_power", 1e3), "mva": ("apparent_power", 1e6),
    "w": ("power", 1), "kw": ("power", 1e3), "mw": ("power", 1e6),
    "mm": ("length", 1e-3), "cm": ("length", 1e-2), "m": ("length", 1), "in": ("length", 0.0254), "ft": ("length", 0.3048),
    "kg": ("mass", 1), "lb": ("mass", 0.45359237),
    "day": ("time", 1), "week": ("time", 7), "month": ("time", 30.4375), "year": ("time", 365.25),
    "hz": ("frequency", 1),
    "pct": ("ratio", 1),
    "cycle": ("cycles", 1),
}
_ALIASES = {
    "amp": "a", "amps": "a", "ampere": "a", "amperes": "a", "volt": "v", "volts": "v",
    "inch": "in", "inches": "in", "feet": "ft", "foot": "ft", "pound": "lb", "pounds": "lb", "lbs": "lb",
    "days": "day", "d": "day", "weeks": "week", "wk": "week", "wks": "week", "months": "month", "mo": "month",
    "years": "year", "yr": "year", "yrs": "year", "%": "pct", "percent": "pct", "cycles": "cycle",
    "kamps": "ka", "ka-rms": "ka", "karms": "ka", "ka rms": "ka", "kaic": "ka", "kair": "ka", "amps rms": "a",
}


def canon_unit(u: str | None) -> str | None:
    if u is None:
        return None
    s = u.strip().casefold().replace('"', "in").replace("’", "").replace(".", "")
    s = re.sub(r"\s+", " ", s)
    s = _ALIASES.get(s, s)
    s = _ALIASES.get(s.replace(" ", ""), s)
    return s or None


def to_base(value: float, unit: str | None) -> tuple[float, str] | None:
    """Return (value in base unit, dimension) or None if the unit is unknown."""
    c = canon_unit(unit)
    if c is None:
        return None
    if c in _UNITS:
        dim, factor = _UNITS[c]
        return value * factor, dim
    return None


def compare(op: str, provided: float, p_unit: str | None, required: float, r_unit: str | None) -> tuple[bool | None, str]:
    """Compare provided vs required. Returns (ok, note); ok=None when not comparable."""
    pu, ru = canon_unit(p_unit), canon_unit(r_unit)
    if pu is None and ru is None:
        pv, rv, note = provided, required, "unitless comparison"
    elif pu is None or ru is None:
        return None, f"unit missing on one side (provided='{p_unit}', required='{r_unit}')"
    else:
        a, b = to_base(provided, pu), to_base(required, ru)
        if a is None or b is None:
            if pu == ru:
                pv, rv, note = provided, required, f"same unit '{pu}'"
            else:
                return None, f"unknown unit(s): '{p_unit}' / '{r_unit}'"
        elif a[1] != b[1]:
            return None, f"incompatible dimensions: {a[1]} vs {b[1]}"
        else:
            pv, rv, note = a[0], b[0], f"normalised to {a[1]} base unit"
    eps = 1e-9 * max(1.0, abs(rv))
    ok = {">=": pv >= rv - eps, "<=": pv <= rv + eps, "==": abs(pv - rv) <= eps + 1e-6 * abs(rv)}.get(op)
    if ok is None:
        return None, f"unsupported operator '{op}'"
    return ok, note
