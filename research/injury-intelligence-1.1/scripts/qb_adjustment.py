#!/usr/bin/env python3
"""Research-only cross-team QB adjustment and exact existing C-QB comparator.

New research adjustment:
- Uses all prior QB games across teams (cross-team), strictly before kickoff.
- Includes passing EPA, rushing EPA, sack rate, opponent defense, team offense,
  home field, and a team-change transfer interaction.
- Protects small samples with empirical-Bayes shrinkage and a minimum dropback gate.
- Caps each team adjustment at +/-3.0 points; never changes official Model B,
  frozen predictions, KILLA B, or NO BET.

Existing C-QB formula (unchanged comparator):
- Same-team only AYA = (passing_yards + 20*passing_tds - 45*interceptions) / attempts.
- Requires >=80 prior same-team attempts for both baseline and replacement.
- points = clamp(0.35 * (replacement_AYA - baseline_AYA), -3, +3).
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Any, Iterable

MIN_CQB_ATTEMPTS = 80.0
POINTS_PER_AYA = 0.35
MIN_ADJ_DROPBACKS = 24.0
MAX_ABS_POINTS = 3.0
K_PASS = 100.0
K_RUSH = 40.0
K_SACK = 100.0

CONTEXT_FEATURES = [
    "team_off_points_rel",
    "opp_def_points_rel",
    "opp_def_pass_epa_rel",
    "home",
]
QB_FEATURES = [
    "starter_pass_epa_shrunk",
    "starter_rush_epa_shrunk",
    "starter_sack_rate_shrunk",
    "starter_team_changed",
    "starter_pass_epa_x_changed",
]
BASELINE_QB_MAP = {
    "starter_pass_epa_shrunk": "baseline_pass_epa_shrunk",
    "starter_rush_epa_shrunk": "baseline_rush_epa_shrunk",
    "starter_sack_rate_shrunk": "baseline_sack_rate_shrunk",
    "starter_team_changed": "baseline_team_changed",
    "starter_pass_epa_x_changed": "baseline_pass_epa_x_changed",
}
ALL_FEATURES = CONTEXT_FEATURES + QB_FEATURES


def parse_utc(value: str) -> dt.datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing timestamp")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp requires timezone")
    return parsed.astimezone(dt.timezone.utc)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    n = len(vector)
    a = [row[:] + [vector[i]] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise ValueError("singular normal equations")
        a[col], a[pivot] = a[pivot], a[col]
        div = a[col][col]
        for j in range(col, n + 1):
            a[col][j] /= div
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if factor:
                for j in range(col, n + 1):
                    a[r][j] -= factor * a[col][j]
    return [a[i][n] for i in range(n)]


def _inverse(matrix: list[list[float]]) -> list[list[float]]:
    n = len(matrix)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(matrix)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[pivot][col]) < 1e-12:
            raise ValueError("singular normal equations")
        a[col], a[pivot] = a[pivot], a[col]
        div = a[col][col]
        for j in range(col, 2 * n):
            a[col][j] /= div
        for r in range(n):
            if r == col:
                continue
            factor = a[r][col]
            if factor:
                for j in range(col, 2 * n):
                    a[r][j] -= factor * a[col][j]
    return [row[n:] for row in a]


def fit_ols(rows: Iterable[dict], feature_names: list[str], target: str = "points_for") -> dict[str, Any]:
    rows = list(rows)
    x_rows = [[1.0] + [float(r[name]) for name in feature_names] for r in rows]
    y = [float(r[target]) for r in rows]
    n = len(rows)
    p = len(feature_names) + 1
    if n <= p:
        raise ValueError(f"not enough rows for OLS: n={n}, p={p}")
    xtx = [[sum(x[i] * x[j] for x in x_rows) for j in range(p)] for i in range(p)]
    # Tiny ridge only for numerical stability when an early walk-forward window has a
    # constant feature (for example team_changed is zero in the first season).
    for i in range(1, p):
        xtx[i][i] += 1e-6
    xty = [sum(x[i] * yi for x, yi in zip(x_rows, y)) for i in range(p)]
    beta = _solve(xtx, xty)
    inv = _inverse(xtx)
    preds = [sum(b * xi for b, xi in zip(beta, x)) for x in x_rows]
    residuals = [yi - pi for yi, pi in zip(y, preds)]
    sse = sum(e * e for e in residuals)
    mean_y = sum(y) / n
    sst = sum((yi - mean_y) ** 2 for yi in y)
    sigma2 = sse / (n - p)
    se = [math.sqrt(max(0.0, sigma2 * inv[i][i])) for i in range(p)]
    t_stats = [beta[i] / se[i] if se[i] > 0 else 0.0 for i in range(p)]
    p_values = [math.erfc(abs(t) / math.sqrt(2.0)) for t in t_stats]
    names = ["intercept"] + feature_names
    return {
        "n": n,
        "p": p,
        "features": feature_names,
        "names": names,
        "beta": beta,
        "se": se,
        "t": t_stats,
        "p_value_two_sided_normal_approx": p_values,
        "r2": 1.0 - sse / sst if sst > 0 else 0.0,
        "rmse_in_sample": math.sqrt(sse / n),
        "sigma": math.sqrt(sigma2),
        "residual_sum": sum(residuals),
    }


def predict_ols(model: dict[str, Any], row: dict[str, Any]) -> float:
    total = model["beta"][0]
    for i, name in enumerate(model["features"], start=1):
        total += model["beta"][i] * float(row[name])
    return total


def feature_row(row: dict[str, Any]) -> dict[str, float]:
    return {name: float(row[name]) for name in ALL_FEATURES}


def baseline_feature_row(row: dict[str, Any]) -> dict[str, float]:
    out = {name: float(row[name]) for name in CONTEXT_FEATURES}
    for name, base_name in BASELINE_QB_MAP.items():
        out[name] = float(row[base_name])
    return out


def new_adjustment_from_model(model: dict[str, Any], row: dict[str, Any]) -> dict[str, Any]:
    """Return the capped cross-team adjustment for an eligible QB change event."""
    if not int(row.get("new_eligible", 0)):
        return {"eligible": False, "raw_points": 0.0, "points": 0.0,
                "reason": "QB change not eligible or fewer than 24 prior dropbacks for one or both QBs"}
    starter = feature_row(row)
    baseline = baseline_feature_row(row)
    raw = 0.0
    contributions = {}
    for i, name in enumerate(model["features"], start=1):
        if name not in QB_FEATURES:
            continue
        c = model["beta"][i] * (starter[name] - baseline[name])
        contributions[name] = round(c, 6)
        raw += c
    capped = clamp(raw, -MAX_ABS_POINTS, MAX_ABS_POINTS)
    return {
        "eligible": True,
        "raw_points": round(raw, 6),
        "points": round(capped, 2),
        "capped": abs(raw) > MAX_ABS_POINTS,
        "contributions": contributions,
    }


def existing_cqb_adjustment(same_team_aya_baseline: float | None, baseline_attempts: float,
                            same_team_aya_replacement: float | None, replacement_attempts: float) -> dict[str, Any]:
    """Exact existing C-QB formula, including the same-team 80-attempt gate."""
    if (same_team_aya_baseline is None or same_team_aya_replacement is None
            or baseline_attempts < MIN_CQB_ATTEMPTS or replacement_attempts < MIN_CQB_ATTEMPTS):
        return {"eligible": False, "points": 0.0,
                "reason": "Fewer than 80 prior same-team passing attempts for baseline or replacement"}
    raw = POINTS_PER_AYA * (same_team_aya_replacement - same_team_aya_baseline)
    return {"eligible": True, "raw_points": round(raw, 6),
            "points": round(clamp(raw, -MAX_ABS_POINTS, MAX_ABS_POINTS), 2)}


def metrics(rows: list[dict], pred_key: str, actual_key: str = "points_for") -> dict[str, Any]:
    if not rows:
        return {"n": 0, "mae": None, "rmse": None, "bias": None}
    errors = [float(r[pred_key]) - float(r[actual_key]) for r in rows]
    n = len(errors)
    return {
        "n": n,
        "mae": round(sum(abs(e) for e in errors) / n, 4),
        "rmse": round(math.sqrt(sum(e * e for e in errors) / n), 4),
        "bias_pred_minus_actual": round(sum(errors) / n, 4),
    }
