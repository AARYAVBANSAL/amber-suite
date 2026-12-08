"""
Conformal prediction for lead-time interval forecasting.

Provides empirical prediction intervals calibrated on past orders of the same
category.  The stated coverage (e.g. 80%) is an *empirical* claim, not a
mathematical theorem: "about 80% of past-like orders fell in this range; this
holds if future orders resemble past ones."

Techniques
----------
symmetric (default, n >= 4):
  Split conformal with absolute residual nonconformity scores.
  Algorithm 1, Angelopoulos & Bates (arXiv:2107.07511, 2022).
  The point estimate (P50) is derived from the same calibration data, so this
  is a "naïve" conformal — coverage holds empirically but has no finite-sample
  mathematical guarantee when the predictor is re-fit on the same data.

cqr (n >= 10, requires mapie>=1.6 + scikit-learn):
  Conformalized Quantile Regression (Romano, Patterson & Candès, NeurIPS 2019).
  The calibration data is split: the first 60% trains the quantile models; the
  remaining 40% is a held-out conformalization set.  This proper data split
  restores the finite-sample coverage property for the conformalization set.
  Asymmetric intervals capture right-skew in lead-time distributions.

References
----------
Angelopoulos & Bates "A Gentle Introduction to Conformal Prediction and
  Distribution-Free Uncertainty Quantification." arXiv 2107.07511, 2022.
Romano, Patterson & Candès "Conformalized Quantile Regression."
  NeurIPS 2019.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np

# Fraction of calibration data used to FIT the quantile models in CQR.
# The remaining (1 - _CQR_FIT_FRAC) is the held-out conformalization set.
_CQR_FIT_FRAC = 0.60


@dataclass
class ConformalInterval:
    """An empirically calibrated prediction interval."""
    lo_weeks: float
    hi_weeks: float
    coverage: float          # target coverage; e.g. 0.80
    n_calibration: int       # size of conformalization set
    lo_date: date
    hi_date: date
    guarantee: str           # human-readable coverage statement
    method: str = "symmetric"   # "symmetric" or "cqr"
    empirical_coverage: float | None = None  # fraction of conformalization points inside

    @property
    def width_weeks(self) -> float:
        return self.hi_weeks - self.lo_weeks


def min_n_for_coverage(coverage: float) -> int:
    """Minimum conformalization points needed.

    Derived from the split-conformal requirement that
    ceil((n+1)*coverage) / n be a valid quantile level.
    """
    exact = coverage / (1.0 - coverage)
    return math.ceil(round(exact, 9))


def conformal_interval(
    calibration_lead_weeks: list[float],
    point_pred_weeks: float,
    order_date: date,
    coverage: float = 0.80,
) -> ConformalInterval | None:
    """Return a symmetric conformal prediction interval, or None if n is too small.

    Coverage claim: "about {coverage:.0%} of past orders like this one fell in this
    range; this holds if future orders resemble past ones."

    Note: the point estimate (P50) is usually derived from the same calibration
    data, so the interval has no formal finite-sample guarantee.  It is an
    empirical summary of past spread around the prediction.

    Algorithm (Algorithm 1 of A&B 2022, naïve variant)
    --------------------------------------------------
    1. Scores: s_i = |actual_i − point_pred|
    2. q_level = ceil((n+1)(1−alpha)) / n, capped at 1.0
    3. q = quantile(scores, q_level, method="higher")
    4. Interval = [point_pred − q, point_pred + q], clipped to [1, ∞).
    """
    n = len(calibration_lead_weeks)
    n_min = min_n_for_coverage(coverage)
    if n < n_min:
        return None

    cal = np.array(calibration_lead_weeks, dtype=float)
    scores = np.abs(cal - point_pred_weeks)

    q_level = math.ceil((n + 1) * coverage) / n
    q_level = min(q_level, 1.0)
    q = float(np.quantile(scores, q_level, method="higher"))

    lo = max(1.0, point_pred_weeks - q)
    hi = point_pred_weeks + q

    lo_date = order_date + timedelta(days=round(lo * 7))
    hi_date = order_date + timedelta(days=round(hi * 7))

    skew_note = (
        "  Lead times skew right, so the lower bound is typically conservative."
        if n < 20 else ""
    )
    guarantee = (
        f"About {coverage:.0%} of past orders like this fell in [{lo:.1f}, {hi:.1f}] wk"
        f" (symmetric, n={n} calibration orders; holds if future orders resemble past ones).{skew_note}"
    )

    empirical = float(np.mean((cal >= lo) & (cal <= hi)))

    return ConformalInterval(
        lo_weeks=round(lo, 1),
        hi_weeks=round(hi, 1),
        coverage=coverage,
        n_calibration=n,
        lo_date=lo_date,
        hi_date=hi_date,
        guarantee=guarantee,
        method="symmetric",
        empirical_coverage=round(empirical, 3),
    )


def conformal_interval_cqr(
    calibration_lead_weeks: list[float],
    point_pred_weeks: float,
    order_date: date,
    coverage: float = 0.80,
) -> ConformalInterval | None:
    """Conformalized Quantile Regression interval (Romano et al. NeurIPS 2019).

    Produces an *asymmetric* interval suited to right-skewed lead-time data.

    Data split: the first 60% of calibration points trains the quantile models;
    the remaining 40% is a held-out conformalization set.  This proper split
    means the stated coverage holds for the conformalization set (finite-sample
    guarantee) — unlike symmetric conformal where the point estimate is derived
    from the same data.

    Coverage claim: "about {coverage:.0%} of past orders like this fell in this
    range; this holds if future orders resemble past ones."

    Requires ``mapie>=1.6`` and ``scikit-learn``
    (``pip install "amber-suite[calibrate]"``).
    Falls back to symmetric conformal when MAPIE is not installed.

    Minimum n: 10 (needs ≥ 4 points in the 40% conformalization split).
    """
    n = len(calibration_lead_weeks)
    if n < 10:
        return None

    try:
        from mapie.regression import ConformalizedQuantileRegressor
        from sklearn.linear_model import QuantileRegressor
    except ImportError:
        return conformal_interval(
            calibration_lead_weeks, point_pred_weeks, order_date, coverage
        )

    cal = np.array(calibration_lead_weeks, dtype=float)

    # Proper data split: fit quantile models on fit_split, conformalize on conf_split
    n_fit = max(1, int(n * _CQR_FIT_FRAC))
    cal_fit = cal[:n_fit]
    cal_conf = cal[n_fit:]

    # MAPIE requires n_conf > 1/alpha_tail where alpha_tail = (1-coverage)/2.
    # For 80% coverage: alpha_tail=0.10, so n_conf > 10 (i.e. >= 11).
    # With 60% fit split this means total n >= ~26.
    alpha_tail = (1.0 - coverage) / 2
    if len(cal_conf) <= int(1.0 / alpha_tail):
        return None
    X_fit = np.ones((len(cal_fit), 1))
    X_conf = np.ones((len(cal_conf), 1))
    X_new = np.ones((1, 1))

    alpha = 1.0 - coverage
    q_lo_level = alpha / 2          # e.g. 0.10 for 80% coverage
    q_hi_level = 1.0 - alpha / 2   # e.g. 0.90 for 80% coverage

    # CQR requires [alpha/2, 1-alpha/2, 0.5] in that order (MAPIE 1.6 API)
    lo_q = QuantileRegressor(quantile=q_lo_level, alpha=0.0, solver="highs")
    hi_q = QuantileRegressor(quantile=q_hi_level, alpha=0.0, solver="highs")
    med_q = QuantileRegressor(quantile=0.5, alpha=0.0, solver="highs")
    lo_q.fit(X_fit, cal_fit)
    hi_q.fit(X_fit, cal_fit)
    med_q.fit(X_fit, cal_fit)

    mapie = ConformalizedQuantileRegressor(
        estimator=[lo_q, hi_q, med_q],
        confidence_level=coverage,
        prefit=True,
    )
    mapie.conformalize(X_conf, cal_conf)
    _, bounds = mapie.predict_interval(X_new)

    lo = max(1.0, float(bounds[0, 0, 0]))
    hi = float(bounds[0, 1, 0])

    lo_date = order_date + timedelta(days=round(lo * 7))
    hi_date = order_date + timedelta(days=round(hi * 7))

    above = hi - point_pred_weeks
    below = point_pred_weeks - lo
    asym_note = (
        f"  Asymmetric: +{above:.1f} wk above / -{below:.1f} wk below P50"
        " (right-skew in lead times)."
    )
    guarantee = (
        f"About {coverage:.0%} of past orders like this fell in [{lo:.1f}, {hi:.1f}] wk"
        f" (CQR, n={len(cal_conf)} conformalization orders, fit on {n_fit} training orders;"
        f" holds if future orders resemble past ones).{asym_note}"
    )

    empirical = float(np.mean((cal_conf >= lo) & (cal_conf <= hi)))

    return ConformalInterval(
        lo_weeks=round(lo, 1),
        hi_weeks=round(hi, 1),
        coverage=coverage,
        n_calibration=len(cal_conf),
        lo_date=lo_date,
        hi_date=hi_date,
        guarantee=guarantee,
        method="cqr",
        empirical_coverage=round(empirical, 3),
    )
