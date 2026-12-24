"""ATS 3.3 pre-registered research challengers (NO BET).

T1 defensive-disruption vs offensive-line interactions, T2 market-movement
vs football-matchup agreement, T3 situational analysis and T4 nested
calibration / selective prediction. All challengers fit only on earlier
seasons. No threshold or calibration parameter is chosen using the outer
evaluation season. Locked ATS 3.1 Path and 2027 protocol are unchanged.
"""
import csv
import json
import math
from pathlib import Path

import numpy as np

from ats2.quotes import breakeven, candidate
from ats3.models import fit as ats3_fit
from ats31.models import build as build_base

ROOT = Path(__file__).parent
MODEL_NAMES = (
    "movement",
    "market_disruption",
    "market_agreement_only",
    "market_agreement",
    "market_situation",
    "selective_movement",
    "calibrated_movement",
    "calibrated_verified",
)
T4_MODELS = ("selective_movement", "calibrated_movement", "calibrated_verified")
CALIBRATED_MODELS = ("calibrated_movement", "calibrated_verified")
THRESHOLDS = (0.55, 0.575, 0.60, 0.625, 0.65)
CALIBRATOR_ORDER = ("identity", "platt", "isotonic")
EPS = 1e-6

FEATURE_BLOCKS = {
    "rest": ("rest_diff", "home_short", "away_short", "home_bye", "away_bye",
             "neutral", "away_travel_miles_1000", "away_tz_diff"),
    "trenches": ("ol_sack_rate_diff", "ol_sack_yards_diff", "ol_pass_epa_diff",
                 "ol_rush_epa_diff", "ol_rush_yds_diff", "off_turnover_diff",
                 "def_pressure_diff", "def_sack_diff", "def_tfl_diff",
                 "def_takeaway_diff", "def_epa_diff"),
    "qb": ("qb_pass_epa_diff", "qb_comp_diff", "qb_sack_rate_diff",
           "qb_int_rate_diff", "qb_rush_epa_diff", "qb_changed_diff",
           "qb_missing_diff", "qb_known_diff"),
    "disruption": ("t1_pressure_sack", "t1_sack_yards", "t1_tfl_rush", "t1_def_pass"),
    "agreement": ("t2_move_trench", "t2_move_qb", "t2_move_rest",
                  "t2_juice_trench", "t2_move_joint"),
    "situation": ("division", "home_favorite", "home_underdog", "abs_line",
                  "key3", "key7", "key10", "rest_diff", "home_short", "away_short",
                  "home_bye", "away_bye", "neutral", "away_travel_miles_1000",
                  "away_tz_diff", "division_x_rest", "line_x_rest",
                  "away_short_x_travel"),
}
SPECS = {
    "movement": ("movement",),
    "market_disruption": ("movement", "disruption"),
    "market_agreement_only": ("movement", "agreement"),
    "market_agreement": ("movement", "rest", "trenches", "qb", "agreement"),
    "market_situation": ("movement", "situation"),
    "selective_movement": ("movement",),
    "calibrated_movement": ("movement",),
    "calibrated_verified": ("movement", "rest", "trenches", "qb"),
}
MODELS = MODEL_NAMES


def load_features(path=None):
    path = Path(path or (ROOT / "features33.csv"))
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    if len(rows) != len({r["game"] for r in rows}):
        raise ValueError("duplicate feature game")
    return {r["game"]: r for r in rows}


def attach(data, features):
    for r in data:
        g = r["game"]
        if g not in features:
            if r["season"] in (2024, 2025, 2026):
                raise ValueError("missing features " + g)
            continue
        x = r.get("x")
        if not x:
            continue
        f = features[g]
        for block, cols in FEATURE_BLOCKS.items():
            vals = []
            ok = True
            for c in cols:
                raw = f.get(c, "")
                try:
                    v = float(raw)
                    if not math.isfinite(v):
                        ok = False
                        break
                    vals.append(v)
                except (TypeError, ValueError):
                    ok = False
                    break
            if ok:
                x[block] = vals
            else:
                x.pop(block, None)
    return data


def has_blocks(r, spec):
    x = r.get("x")
    if not x:
        return False
    for k in ("core",) + spec:
        if k == "core":
            if not x.get("core"):
                return False
        elif k == "movement":
            if not x.get("movement"):
                return False
        else:
            v = x.get(k)
            if not v or not all(isinstance(a, (int, float)) and math.isfinite(a) for a in v):
                return False
    return True


def _sigmoid(x):
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _clip(p):
    return min(max(float(p), EPS), 1.0 - EPS)


def _logit(p):
    p = _clip(p)
    return math.log(p / (1.0 - p))


def fit_platt(ps, ys):
    """Unregularized two-parameter Platt fit on decided inner OOF rows."""
    ps = np.asarray(ps, dtype=float)
    ys = np.asarray(ys, dtype=float)
    if len(ps) < 2 or len(set(ys.tolist())) < 2:
        return None
    X = np.column_stack([np.ones(len(ps)), np.array([_logit(p) for p in ps])])
    beta = np.array([0.0, 1.0])
    try:
        for _ in range(100):
            mu = 1.0 / (1.0 + np.exp(-(X @ beta)))
            w = mu * (1.0 - mu)
            H = X.T @ (w[:, None] * X)
            g = X.T @ (mu - ys)
            step = np.linalg.solve(H, g)
            beta = beta - step
            if not np.all(np.isfinite(beta)):
                return None
            if np.linalg.norm(step) < 1e-10:
                return float(beta[0]), float(beta[1])
    except (np.linalg.LinAlgError, ValueError, FloatingPointError):
        return None
    return None


def fit_isotonic(ps, ys):
    """PAVA monotone least-squares fit; returns block-mean knots."""
    ps = np.asarray(ps, dtype=float)
    ys = np.asarray(ys, dtype=float)
    if len(ps) < 1:
        return None
    order = np.argsort(ps, kind="mergesort")
    blocks = []
    for i in order:
        blocks.append([float(ys[i]), 1.0, float(ps[i])])
        while len(blocks) >= 2 and (blocks[-2][0] / blocks[-2][1]
                                    > blocks[-1][0] / blocks[-1][1]):
            b = blocks.pop()
            a = blocks.pop()
            blocks.append([a[0] + b[0], a[1] + b[1], a[2] + b[2]])
    kx = [b[2] / b[1] for b in blocks]
    ky = [b[0] / b[1] for b in blocks]
    if any(kx[i] > kx[i + 1] for i in range(len(kx) - 1)):
        return None
    return kx, ky


def apply_calibrator(name, params, probs):
    probs = np.asarray(probs, dtype=float)
    if name == "identity" or params is None:
        return np.array([_clip(p) for p in probs])
    if name == "platt":
        a, b = params
        return np.array([_clip(_sigmoid(a + b * _logit(p))) for p in probs])
    if name == "isotonic":
        kx, ky = params
        return np.array([_clip(float(np.interp(_clip(p), kx, ky))) for p in probs])
    raise ValueError("unknown calibrator " + name)


def fit_calibrator(name, ps, ys):
    if name == "identity":
        return ("identity", None)
    if name == "platt":
        params = fit_platt(ps, ys)
        return None if params is None else ("platt", params)
    if name == "isotonic":
        params = fit_isotonic(ps, ys)
        return None if params is None else ("isotonic", params)
    raise ValueError("unknown calibrator " + name)


def _brier(ps, ys):
    if not len(ps):
        return None
    return float(np.mean((np.asarray(ps) - np.asarray(ys)) ** 2))


def price_filter(p, home_price, away_price, threshold):
    if p is None:
        return "PASS"
    try:
        if p > threshold and p > breakeven(home_price):
            return "HOME"
        if p < 1.0 - threshold and (1.0 - p) > breakeven(away_price):
            return "AWAY"
    except (TypeError, ValueError):
        return "PASS"
    return "PASS"


def grade_pick(side, q, cover):
    """Return (units, result, decided) for one pick using locked grading."""
    if side == "PASS" or q is None or cover is None:
        return 0.0, "pass", False
    _, hp, ap = q
    home = side == "HOME"
    price = hp if home else ap
    if not isinstance(price, (int, float)) and not str(price).lstrip("-").isdigit():
        return 0.0, "pass", False
    price = float(price)
    payout = 100.0 / abs(price) if price < 0 else price / 100.0
    delta = cover if home else -cover
    if delta == 0:
        return 0.0, "push", False
    if delta > 0:
        return payout, "win", True
    return -1.0, "loss", True


def select_threshold(oof, candidates=THRESHOLDS):
    """Choose a selective threshold only on inner chronological OOF rows."""
    table = {}
    for t in candidates:
        units = 0.0
        decided = 0
        picks = 0
        briers = []
        for r, p in oof:
            if p is None or r.get("q") is None:
                continue
            side = price_filter(p, r["q"][1], r["q"][2], t)
            if side == "PASS":
                continue
            picks += 1
            u, result, is_decided = grade_pick(side, r["q"], r["cover"])
            units += u
            if is_decided:
                decided += 1
                conf = p if side == "HOME" else 1.0 - p
                briers.append((conf - int(result == "win")) ** 2)
        table[t] = dict(picks=picks, decided=decided, units=units,
                        brier=(float(np.mean(briers)) if briers else None))
    eligible = [t for t in candidates if table[t]["decided"] >= 20]
    if not eligible:
        return dict(
            selected=0.55, fallback=True,
            inner_selected_picks=table[0.55]["picks"],
            inner_selected_decided=table[0.55]["decided"],
            inner_net_units=table[0.55]["units"],
            inner_brier_selected=table[0.55]["brier"],
            table=table,
        )
    def key(t):
        br = table[t]["brier"]
        return (-table[t]["units"], br if br is not None else float("inf"), t)
    best = sorted(eligible, key=key)[0]
    return dict(
        selected=best, fallback=False,
        inner_selected_picks=table[best]["picks"],
        inner_selected_decided=table[best]["decided"],
        inner_net_units=table[best]["units"],
        inner_brier_selected=table[best]["brier"],
        table=table,
    )


def _fit_outer(train, test, spec):
    if not train or not test:
        return {}
    rows = [r for r in train if r.get("cover")]
    if not rows:
        return {}
    vals = ats3_fit(train, test, spec)
    return {r["game"]: float(p) for r, p in zip(test, vals)}


def nested_validate(data, year, model, base_spec):
    """Chronological inner validation for one outer year and T4 model.

    The last training season S=year-1 is split into weeks 1-6, 7-12, 13-18.
    Every inner fit uses only rows strictly before its validation block.
    """
    valid = [r for r in data if r["season"] in (2023, 2024, 2025, 2026)
             and has_blocks(r, base_spec)]
    S = year - 1
    def wk(r):
        return int(r["game"][5:7])
    folds = [
        (0, 1, 6, [r for r in valid if r["season"] < S],
         [r for r in valid if r["season"] == S and 1 <= wk(r) <= 6]),
        (1, 7, 12, [r for r in valid if r["season"] < S
                    or (r["season"] == S and wk(r) <= 6)],
         [r for r in valid if r["season"] == S and 7 <= wk(r) <= 12]),
        (2, 13, 18, [r for r in valid if r["season"] < S
                     or (r["season"] == S and wk(r) <= 12)],
         [r for r in valid if r["season"] == S and 13 <= wk(r) <= 18]),
    ]
    oof = []
    used_blocks = []
    for block, w0, w1, train, test in folds:
        if not train or not test:
            continue
        preds = _fit_outer(train, test, base_spec)
        if not preds:
            continue
        used_blocks.append(block)
        for r in test:
            if r["game"] in preds:
                oof.append((block, r, preds[r["game"]]))
    nested = dict(
        outer_year=year, model=model, base_spec="+".join(base_spec),
        inner_folds_used=";".join(str(b) for b in used_blocks),
        inner_oof_rows=len(oof),
        inner_oof_decided=sum(1 for _, r, _ in oof if r.get("cover")),
        calibrator_selected="identity", calibrator_fallback=True,
        inner_brier_identity="", inner_brier_platt="", inner_brier_isotonic="",
        threshold_selected=0.55, threshold_fallback=True,
        inner_selected_picks=0, inner_selected_decided=0, inner_net_units=0.0,
        inner_brier_selected="",
    )
    decided_oof = [(b, r, p) for b, r, p in oof if r.get("cover")]
    cal_name = "identity"
    cal_params_all = None
    if model in CALIBRATED_MODELS and used_blocks:
        last = max(used_blocks)
        fit_rows = [(r, p) for b, r, p in decided_oof if b < last]
        val_rows = [(r, p) for b, r, p in decided_oof if b == last]
        fit_ps = [p for _, p in fit_rows]
        fit_ys = [int(r["cover"] > 0) for r, _ in fit_rows]
        val_ps = [p for _, p in val_rows]
        val_ys = [int(r["cover"] > 0) for r, _ in val_rows]
        enough = (len(fit_ps) >= 60 and len(val_ps) >= 40
                  and min(sum(fit_ys), len(fit_ys) - sum(fit_ys)) >= 10
                  and min(sum(val_ys), len(val_ys) - sum(val_ys)) >= 1)
        scores = {}
        if enough:
            for name in CALIBRATOR_ORDER:
                fitted = fit_calibrator(name, fit_ps, fit_ys)
                if fitted is None:
                    continue
                _, params = fitted
                pred = apply_calibrator(name, params, val_ps)
                scores[name] = _brier(pred, val_ys)
            nested.update(
                inner_brier_identity=("" if "identity" not in scores else scores["identity"]),
                inner_brier_platt=("" if "platt" not in scores else scores["platt"]),
                inner_brier_isotonic=("" if "isotonic" not in scores else scores["isotonic"]),
            )
        if enough and scores:
            best = sorted(scores, key=lambda n: (scores[n], CALIBRATOR_ORDER.index(n)))[0]
            cal_name = best
            nested["calibrator_selected"] = best
            nested["calibrator_fallback"] = False
        all_ps = [p for _, _, p in decided_oof]
        all_ys = [int(r["cover"] > 0) for _, r, _ in decided_oof]
        fitted_all = fit_calibrator(cal_name, all_ps, all_ys)
        if fitted_all is None:
            cal_name = "identity"
            cal_params_all = None
            nested["calibrator_selected"] = "identity"
            nested["calibrator_fallback"] = True
        else:
            _, cal_params_all = fitted_all
        nested["_cal_params_all"] = cal_params_all
    if model in CALIBRATED_MODELS and cal_name != "identity" and cal_params_all is not None:
        cal_oof = [(r, float(apply_calibrator(cal_name, cal_params_all, [p])[0]))
                   for _, r, p in oof]
    else:
        cal_oof = [(r, p) for _, r, p in oof]
    sel = select_threshold(cal_oof)
    nested.update(
        threshold_selected=sel["selected"],
        threshold_fallback=sel["fallback"],
        inner_selected_picks=sel["inner_selected_picks"],
        inner_selected_decided=sel["inner_selected_decided"],
        inner_net_units=sel["inner_net_units"],
        inner_brier_selected=("" if sel["inner_brier_selected"] is None
                               else sel["inner_brier_selected"]),
        inner_threshold_table_json=json.dumps(sel["table"], sort_keys=True),
        calibrator_params_json=("" if cal_params_all is None
                                else json.dumps(cal_params_all)),
        _threshold_detail=sel["table"],
        _cal_name=cal_name,
    )
    return nested


def run_replay(data=None, features=None):
    if data is None:
        data = build_base()
    if features is None:
        features = load_features()
    attach(data, features)
    decisions = []
    nested_rows = []
    for year in (2024, 2025, 2026):
        predictions = {}
        nested = {}
        for model in MODELS:
            base_spec = SPECS[model]
            valid = [r for r in data if r["season"] in (2023, 2024, 2025, 2026)
                     and has_blocks(r, base_spec)]
            train = [r for r in valid if r["season"] < year]
            test = [r for r in valid if r["season"] == year]
            preds = _fit_outer(train, test, base_spec)
            if model in T4_MODELS:
                row = nested_validate(data, year, model, base_spec)
                threshold = row["threshold_selected"]
                cal_name = row.get("_cal_name", "identity")
                cal_params = row.get("_cal_params_all")
                if model in CALIBRATED_MODELS and cal_name != "identity" and cal_params is not None and preds:
                    calibrated = apply_calibrator(cal_name, cal_params,
                                                  [preds[g] for g in preds])
                    preds = {g: float(p) for g, p in zip(list(preds), calibrated)}
                clean = {k: v for k, v in row.items()
                         if not k.startswith("_")}
                nested_rows.append(clean)
                nested[model] = threshold
            predictions[model] = preds
        for r in data:
            if r["season"] != year:
                continue
            g = r["game"]
            for model in MODELS:
                p = predictions[model].get(g)
                for mode in ("full", "select"):
                    side = "PASS"
                    if p is not None:
                        if mode == "full":
                            if p > 0.5:
                                side = "HOME"
                            elif p < 0.5:
                                side = "AWAY"
                        else:
                            if model in T4_MODELS:
                                if r.get("q") is not None:
                                    side = price_filter(p, r["q"][1], r["q"][2],
                                                        nested[model])
                            elif r.get("q") is not None:
                                side = candidate(p, r["q"][1], r["q"][2])
                    decisions.append(dict(game=g, model=model, mode=mode, p=p,
                                          side=side, status="NO BET"))
    return decisions, nested_rows


def replay(data=None, features=None):
    decisions, _ = run_replay(data, features)
    return decisions
