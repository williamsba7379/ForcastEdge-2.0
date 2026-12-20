"""Independent audit for ATS 3.3 challengers (does not import ats33.models).

Rebuilds T1/T2/T3 features from raw nflverse team files and locked schedule,
refits all 8 models with its own Newton solver, reproduces nested chronological
calibration and threshold selection, regrades all 12,032 decisions, checks
metrics/paired/nested/bootstrap/multiplicity tables, verifies source hashes,
leakage rules, preregistration ordering and remote refs.
"""
import csv
import gzip
import hashlib
import json
import math
import os
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

HERE = Path(__file__).resolve().parent
WS = HERE.parents[1]
REPO = Path(os.environ.get("ATS33_REPO", WS / "forecastedge-ats33"))
if not (REPO / "research/spreads/ats33").exists() and (WS / "research/spreads/ats33").exists():
    REPO = WS
R = REPO / "research/spreads"
OUT = HERE / "results"
OUT.mkdir(parents=True, exist_ok=True)
RAW = Path(os.environ.get("ATS33_RAW", WS / "scratch/ats32_sources"))
if not RAW.exists():
    RAW = HERE / "sources"
if not RAW.exists():
    RAW = WS / "audit/ats32/sources"

ET = ZoneInfo("America/New_York")
START = {2023: 6, 2024: 4, 2025: 3, 2026: 9}
BASE_PRED = "4a28ff251fceef3dfee47ac62ca179d25c5b2245"
PREREG_COMMIT = "07ba08fbedd1dda51083464d3b9d10873a331910"
DEV_BRANCH = "research/forecastedge-spreads-ats-3-3"
EPS = 1e-6
THRESHOLDS = (0.55, 0.575, 0.60, 0.625, 0.65)
CALIBRATOR_ORDER = ("identity", "platt", "isotonic")
MODELS = ("movement", "market_disruption", "market_agreement_only",
          "market_agreement", "market_situation", "selective_movement",
          "calibrated_movement", "calibrated_verified")
T4_MODELS = ("selective_movement", "calibrated_movement", "calibrated_verified")
CALIBRATED_MODELS = ("calibrated_movement", "calibrated_verified")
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
LOCKED = {
    "ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
    "ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
    "ats32/features.csv": "f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889",
    "ats32/source_manifest.json": "b6aaebf873b02af7c7e7bce1774acd901d1d953696e8f1a7301a88f83f85de4d",
}


def load(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def num(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def price(value):
    a = float(value)
    if not a.is_integer() or abs(a) < 100:
        raise ValueError("invalid price")
    return a


def quote(line, hp, ap):
    if not all((line, hp, ap)):
        return None
    line = float(line)
    if not (2 * line).is_integer():
        raise ValueError("handicap")
    return line, price(hp), price(ap)


def breakeven(a):
    return -a / (100 - a) if a < 0 else 100 / (100 + a)


def tilt(h, a):
    p, q = breakeven(h), breakeven(a)
    return (p / (p + q) - 0.5) * 20


def candidate(p, hp, ap):
    hp, ap = price(hp), price(ap)
    if p > .55 and p > breakeven(hp):
        return "HOME"
    if p < .45 and p < 1 - breakeven(ap):
        return "AWAY"
    return "PASS"


def sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x)) if x >= 0 else math.exp(x) / (1.0 + math.exp(x))


def clip(p):
    return min(max(float(p), EPS), 1 - EPS)


def logit(p):
    p = clip(p)
    return math.log(p / (1 - p))


def load_team_rates(raw):
    years = (2022, 2023, 2024, 2025, 2026)
    rows = []
    for y in years:
        p = raw / f"stats_team_week_{y}.csv.gz"
        if not p.exists():
            raise ValueError("missing raw " + str(p))
        with gzip.open(p, "rt", encoding="utf-8-sig", newline="") as f:
            rows.extend(r for r in csv.DictReader(f)
                        if r.get("season_type") in (None, "", "REG"))
    by_key = {(r["season"], r["week"], r["team"]): r for r in rows}
    rates = {}
    for r in rows:
        opp = by_key.get((r["season"], r["week"], r.get("opponent_team")))
        if not opp:
            continue
        att, sacks = num(opp.get("attempts")), num(opp.get("sacks_suffered"))
        opp_db = att + sacks
        opp_plays = opp_db + num(opp.get("carries"))
        db = num(r.get("attempts")) + num(r.get("sacks_suffered"))
        plays = db + num(r.get("carries"))
        carries = num(r.get("carries"))
        if db <= 0 or opp_db <= 0 or opp_plays <= 0 or plays <= 0:
            continue
        rates[(r["season"], r["week"], r["team"])] = dict(
            off_sack_rate=num(r.get("sacks_suffered")) / db,
            off_sack_yards=abs(num(r.get("sack_yards_lost"))) / db,
            off_pass_epa=num(r.get("passing_epa")) / db,
            off_rush_epa=num(r.get("rushing_epa")) / carries if carries > 0 else 0.0,
            off_rush_yds=num(r.get("rushing_yards")) / carries if carries > 0 else 0.0,
            off_turnover=(num(r.get("passing_interceptions"))
                          + num(r.get("rushing_fumbles_lost"))
                          + num(r.get("receiving_fumbles_lost"))) / plays,
            def_pressure=(num(r.get("def_sacks")) + num(r.get("def_qb_hits"))) / opp_db,
            def_sack=num(r.get("def_sacks")) / opp_db,
            def_tfl=num(r.get("def_tackles_for_loss")) / opp_plays,
            def_takeaway=(num(r.get("def_interceptions"))
                          + num(r.get("def_fumbles_forced"))) / opp_plays,
            def_epa=-(num(opp.get("passing_epa")) + num(opp.get("rushing_epa"))) / opp_plays,
        )
    per = defaultdict(list)
    for (s, w, t), v in rates.items():
        per[t].append((int(s), int(w), v))
    for t in per:
        per[t].sort(key=lambda x: (x[0], x[1]))
    return per


def prior_mean(per, team, year, week):
    rows = [(s, w, v) for s, w, v in per.get(team, [])
            if s < year or (s == year and w < week)]
    rows = rows[-16:]
    keys = ("off_sack_rate", "off_sack_yards", "off_pass_epa", "off_rush_epa",
            "off_rush_yds", "off_turnover", "def_pressure", "def_sack",
            "def_tfl", "def_takeaway", "def_epa")
    if not rows:
        return {k: 0.0 for k in keys}
    return {k: sum(v[k] for _, _, v in rows) / len(rows) for k in keys}


def build_features_independent(raw):
    base_rows = load(R / "ats32/features.csv")
    inputs = {r["game"]: r for r in load(R / "ats3/inputs.csv")}
    per = load_team_rates(raw)
    out = {}
    for b in base_rows:
        g = b["game"]
        y, w = int(b["season"]), int(b["week"])
        h, a = b["home"], b["away"]
        inp = inputs[g]
        H = prior_mean(per, h, y, w)
        A = prior_mean(per, a, y, w)
        f = dict(
            t1_pressure_sack=(H["def_pressure"] * A["off_sack_rate"]
                              - A["def_pressure"] * H["off_sack_rate"]) * 100.0,
            t1_sack_yards=(H["def_sack"] * A["off_sack_yards"]
                           - A["def_sack"] * H["off_sack_yards"]) * 100.0,
            t1_tfl_rush=(H["def_tfl"] * (-A["off_rush_epa"])
                         - A["def_tfl"] * (-H["off_rush_epa"])) * 10.0,
            t1_def_pass=(H["def_epa"] * (-A["off_pass_epa"])
                         - A["def_epa"] * (-H["off_pass_epa"])) * 10.0,
        )
        now = quote(inp["line"], inp["hp"], inp["ap"])
        early = quote(inp["early"], inp["ehp"], inp["eap"])
        t2 = {k: None for k in FEATURE_BLOCKS["agreement"]}
        if now is not None and early is not None:
            line, hp, ap = now
            old, oh, oa = early
            shift = line - old
            juice = tilt(hp, ap) - tilt(oh, oa)
            trench = (num(b["ol_pass_epa_diff"]) + num(b["ol_rush_epa_diff"])
                      + num(b["def_epa_diff"])) / 3.0
            qb = num(b["qb_pass_epa_diff"])
            rest = num(b["rest_diff"])
            t2 = dict(t2_move_trench=shift * trench, t2_move_qb=shift * qb,
                      t2_move_rest=shift * rest, t2_juice_trench=juice * trench,
                      t2_move_joint=shift * (trench + qb + rest) / 3.0)
        line = now[0] if now is not None else None
        rest_diff = num(b["rest_diff"])
        away_short = num(b["away_short"])
        travel = num(b["away_travel_miles_1000"])
        div = float(inp["division"])
        t3 = dict(
            division=div,
            home_favorite=float(line > 0) if line is not None else None,
            home_underdog=float(line < 0) if line is not None else None,
            abs_line=abs(line) / 7.0 if line is not None else None,
            key3=float(abs(line) == 3) if line is not None else None,
            key7=float(abs(line) == 7) if line is not None else None,
            key10=float(abs(line) == 10) if line is not None else None,
            division_x_rest=div * rest_diff,
            line_x_rest=(line / 7.0) * rest_diff if line is not None else None,
            away_short_x_travel=away_short * travel,
        )
        f.update(t2)
        f.update(t3)
        out[g] = f
    return out, per


def build_data(features_ind):
    inputs = {r["game"]: r for r in load(R / "ats3/inputs.csv")}
    scores = {r["game"]: r for r in load(R / "ats3/scores.csv")}
    sources = {r["week"]: r for r in load(R / "ats3/sources.csv")}
    base = {r["game"]: r for r in load(R / "ats32/features.csv")}
    data = []
    for g in sorted(inputs):
        if g[:4] not in ("2023", "2024", "2025", "2026"):
            continue
        r = inputs[g]
        y, w = int(g[:4]), int(g[5:7])
        now = quote(r["line"], r["hp"], r["ap"])
        freeze = datetime(y, 9, START[y], 11, tzinfo=ET) + timedelta(weeks=w - 1)
        late = datetime.fromisoformat(sources[g[:7]]["time"].replace("Z", "+00:00"))
        kick = datetime.fromisoformat(r["date"] + "T" + r["kickoff"]).replace(tzinfo=ET)
        if not (freeze < kick):
            raise ValueError("freeze not before kick " + g)
        x = {}
        if now is not None:
            line, hp, ap = now
            x["core"] = [1.0, line / 7.0, tilt(hp, ap), float(abs(line) in (3, 7))]
            early = quote(r["early"], r["ehp"], r["eap"])
            if early is not None:
                old, oh, oa = early
                crossed = sum(min(old, line) <= k <= max(old, line) and old != line
                              for k in (-7, -3, 3, 7))
                x["movement"] = [line - old, tilt(hp, ap) - tilt(oh, oa),
                                 (1.0 if line > old else -1.0 if line < old else 0.0) * crossed]
            fbase = base[g]
            find = features_ind[g]
            for block, cols in FEATURE_BLOCKS.items():
                vals = []
                ok = True
                for c in cols:
                    if c in fbase and c not in find:
                        rawv = fbase.get(c, "")
                    else:
                        rawv = find.get(c, "")
                    try:
                        v = float(rawv)
                        if not math.isfinite(v):
                            ok = False
                            break
                        vals.append(v)
                    except (TypeError, ValueError):
                        ok = False
                        break
                if ok:
                    x[block] = vals
        margin = int(scores[g]["home"]) - int(scores[g]["away"])
        data.append(dict(game=g, season=y, q=now, x=x, margin=margin,
                         cover=(margin - now[0] if now is not None else None),
                         kick=kick.isoformat(),
                         sample=("Wednesday" if late.astimezone(ET).date() == freeze.date()
                                 else "Tuesday")))
    return data


def has_blocks(r, spec):
    x = r["x"]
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


def fit(train, test, spec):
    def matrix(group):
        return np.array([sum((r["x"][k] for k in ("core",) + spec), []) for r in group])
    rows = [r for r in train if r.get("cover")]
    if not rows or not test:
        return {}
    X, Z = matrix(rows), matrix(test)
    ridge = np.diag([0.0] + [10.0] * (X.shape[1] - 1))
    y = np.array([r["cover"] for r in rows])
    beta = np.zeros(X.shape[1])
    for _ in range(60):
        p = 1.0 / (1.0 + np.exp(-(X @ beta)))
        step = np.linalg.solve(X.T @ ((p * (1 - p))[:, None] * X) + ridge,
                               X.T @ (p - (y > 0)) + ridge @ beta)
        beta -= step
        if np.linalg.norm(step) < 1e-9:
            return {r["game"]: float(v) for r, v in zip(test, 1.0 / (1.0 + np.exp(-(Z @ beta))))}
    raise ArithmeticError("fit did not converge")


def brier(ps, ys):
    if not len(ps):
        return None
    return float(np.mean((np.asarray(ps) - np.asarray(ys)) ** 2))


def fit_platt(ps, ys):
    if len(ps) < 2 or len(set(ys)) < 2:
        return None
    X = np.column_stack([np.ones(len(ps)), np.array([logit(p) for p in ps])])
    beta = np.array([0.0, 1.0])
    try:
        for _ in range(100):
            mu = 1.0 / (1.0 + np.exp(-(X @ beta)))
            step = np.linalg.solve(X.T @ ((mu * (1 - mu))[:, None] * X),
                                   X.T @ (mu - np.asarray(ys)))
            beta = beta - step
            if not np.all(np.isfinite(beta)):
                return None
            if np.linalg.norm(step) < 1e-10:
                return float(beta[0]), float(beta[1])
    except (np.linalg.LinAlgError, ValueError, FloatingPointError):
        return None
    return None


def fit_isotonic(ps, ys):
    if len(ps) < 1:
        return None
    order = np.argsort(np.asarray(ps), kind="mergesort")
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


def apply_cal(name, params, ps):
    if name == "identity" or params is None:
        return [clip(p) for p in ps]
    if name == "platt":
        a, b = params
        return [clip(sigmoid(a + b * logit(p))) for p in ps]
    if name == "isotonic":
        kx, ky = params
        return [clip(float(np.interp(clip(p), kx, ky))) for p in ps]
    raise ValueError("cal")


def fit_cal(name, ps, ys):
    if name == "identity":
        return ("identity", None)
    if name == "platt":
        p = fit_platt(ps, ys)
        return None if p is None else ("platt", p)
    if name == "isotonic":
        p = fit_isotonic(ps, ys)
        return None if p is None else ("isotonic", p)
    raise ValueError("cal")


def price_filter(p, hp, ap, threshold):
    if p is None:
        return "PASS"
    try:
        if p > threshold and p > breakeven(hp):
            return "HOME"
        if p < 1 - threshold and (1 - p) > breakeven(ap):
            return "AWAY"
    except (TypeError, ValueError):
        return "PASS"
    return "PASS"


def grade_pick(side, q, cover):
    if side == "PASS" or q is None or cover is None:
        return 0.0, "pass", False
    _, hp, ap = q
    home = side == "HOME"
    pr = hp if home else ap
    pay = 100 / abs(pr) if pr < 0 else pr / 100
    delta = cover if home else -cover
    if delta == 0:
        return 0.0, "push", False
    if delta > 0:
        return pay, "win", True
    return -1.0, "loss", True


def select_threshold(oof):
    table = {}
    for t in THRESHOLDS:
        units = 0.0
        picks = decided = 0
        briers = []
        for r, p in oof:
            if p is None or r.get("q") is None:
                continue
            side = price_filter(p, r["q"][1], r["q"][2], t)
            if side == "PASS":
                continue
            picks += 1
            u, result, is_dec = grade_pick(side, r["q"], r["cover"])
            units += u
            if is_dec:
                decided += 1
                conf = p if side == "HOME" else 1 - p
                briers.append((conf - int(result == "win")) ** 2)
        table[t] = dict(picks=picks, decided=decided, units=units,
                        brier=float(np.mean(briers)) if briers else None)
    eligible = [t for t in THRESHOLDS if table[t]["decided"] >= 20]
    if not eligible:
        return dict(selected=0.55, fallback=True, inner_selected_picks=table[0.55]["picks"],
                    inner_selected_decided=table[0.55]["decided"],
                    inner_net_units=table[0.55]["units"],
                    inner_brier_selected=table[0.55]["brier"])
    best = sorted(eligible, key=lambda t: (
        -table[t]["units"],
        table[t]["brier"] if table[t]["brier"] is not None else float("inf"), t))[0]
    return dict(selected=best, fallback=False, inner_selected_picks=table[best]["picks"],
                inner_selected_decided=table[best]["decided"],
                inner_net_units=table[best]["units"],
                inner_brier_selected=table[best]["brier"])


def nested(data, year, model, base_spec):
    valid = [r for r in data if r["season"] in (2023, 2024, 2025, 2026)
             and has_blocks(r, base_spec)]
    S = year - 1
    wk = lambda r: int(r["game"][5:7])
    folds = [
        (0, [r for r in valid if r["season"] < S],
         [r for r in valid if r["season"] == S and 1 <= wk(r) <= 6]),
        (1, [r for r in valid if r["season"] < S or (r["season"] == S and wk(r) <= 6)],
         [r for r in valid if r["season"] == S and 7 <= wk(r) <= 12]),
        (2, [r for r in valid if r["season"] < S or (r["season"] == S and wk(r) <= 12)],
         [r for r in valid if r["season"] == S and 13 <= wk(r) <= 18]),
    ]
    oof = []
    used = []
    for block, train, test in folds:
        if not train or not test:
            continue
        preds = fit(train, test, base_spec)
        if not preds:
            continue
        used.append(block)
        for r in test:
            if r["game"] in preds:
                oof.append((block, r, preds[r["game"]]))
    rec = dict(outer_year=year, model=model, base_spec="+".join(base_spec),
               inner_folds_used=";".join(str(b) for b in used),
               inner_oof_rows=len(oof),
               inner_oof_decided=sum(1 for _, r, _ in oof if r.get("cover")),
               calibrator_selected="identity", calibrator_fallback=True,
               inner_brier_identity="", inner_brier_platt="", inner_brier_isotonic="",
               threshold_selected=0.55, threshold_fallback=True,
               inner_selected_picks=0, inner_selected_decided=0,
               inner_net_units=0.0, inner_brier_selected="")
    decided = [(b, r, p) for b, r, p in oof if r.get("cover")]
    cal_name, cal_params_all = "identity", None
    if model in CALIBRATED_MODELS and used:
        last = max(used)
        fit_ps = [p for b, r, p in decided if b < last]
        fit_ys = [int(r["cover"] > 0) for b, r, p in decided if b < last]
        val_ps = [p for b, r, p in decided if b == last]
        val_ys = [int(r["cover"] > 0) for b, r, p in decided if b == last]
        enough = (len(fit_ps) >= 60 and len(val_ps) >= 40
                  and min(sum(fit_ys), len(fit_ys) - sum(fit_ys)) >= 10
                  and min(sum(val_ys), len(val_ys) - sum(val_ys)) >= 1)
        scores = {}
        if enough:
            for name in CALIBRATOR_ORDER:
                fitted = fit_cal(name, fit_ps, fit_ys)
                if fitted is None:
                    continue
                scores[name] = brier(apply_cal(name, fitted[1], val_ps), val_ys)
            rec.update(inner_brier_identity=("" if "identity" not in scores else scores["identity"]),
                       inner_brier_platt=("" if "platt" not in scores else scores["platt"]),
                       inner_brier_isotonic=("" if "isotonic" not in scores else scores["isotonic"]))
        if enough and scores:
            cal_name = sorted(scores, key=lambda n: (scores[n],
                                                     CALIBRATOR_ORDER.index(n)))[0]
            rec["calibrator_selected"] = cal_name
            rec["calibrator_fallback"] = False
        all_ps = [p for _, _, p in decided]
        all_ys = [int(r["cover"] > 0) for _, r, _ in decided]
        fitted_all = fit_cal(cal_name, all_ps, all_ys)
        if fitted_all is None:
            cal_name, cal_params_all = "identity", None
            rec["calibrator_selected"] = "identity"
            rec["calibrator_fallback"] = True
        else:
            cal_params_all = fitted_all[1]
    if model in CALIBRATED_MODELS and cal_name != "identity" and cal_params_all is not None:
        cal_oof = [(r, float(apply_cal(cal_name, cal_params_all, [p])[0]))
                   for _, r, p in oof]
    else:
        cal_oof = [(r, p) for _, r, p in oof]
    sel = select_threshold(cal_oof)
    rec.update(threshold_selected=sel["selected"], threshold_fallback=sel["fallback"],
               inner_selected_picks=sel["inner_selected_picks"],
               inner_selected_decided=sel["inner_selected_decided"],
               inner_net_units=sel["inner_net_units"],
               inner_brier_selected=("" if sel["inner_brier_selected"] is None
                                     else sel["inner_brier_selected"]))
    return rec, dict(cal_name=cal_name, cal_params=cal_params_all)


def replay_independent(data):
    decisions = []
    nested_rows = []
    for year in (2024, 2025, 2026):
        preds_all = {}
        thresholds = {}
        for model in MODELS:
            spec = SPECS[model]
            valid = [r for r in data if r["season"] in (2023, 2024, 2025, 2026)
                     and has_blocks(r, spec)]
            train = [r for r in valid if r["season"] < year]
            test = [r for r in valid if r["season"] == year]
            preds = fit(train, test, spec)
            if model in T4_MODELS:
                rec, meta = nested(data, year, model, spec)
                nested_rows.append(rec)
                thresholds[model] = rec["threshold_selected"]
                if (model in CALIBRATED_MODELS and meta["cal_name"] != "identity"
                        and meta["cal_params"] is not None and preds):
                    keys = list(preds)
                    vals = apply_cal(meta["cal_name"], meta["cal_params"],
                                     [preds[g] for g in keys])
                    preds = {g: float(v) for g, v in zip(keys, vals)}
            preds_all[model] = preds
        for r in data:
            if r["season"] != year:
                continue
            for model in MODELS:
                p = preds_all[model].get(r["game"])
                for mode in ("full", "select"):
                    side = "PASS"
                    if p is not None:
                        if mode == "full":
                            side = "HOME" if p > 0.5 else "AWAY" if p < 0.5 else "PASS"
                        elif model in T4_MODELS:
                            if r["q"] is not None:
                                side = price_filter(p, r["q"][1], r["q"][2],
                                                    thresholds[model])
                        elif r["q"] is not None:
                            side = candidate(p, r["q"][1], r["q"][2])
                    decisions.append(dict(game=r["game"], model=model, mode=mode,
                                          p=p, side=side, status="NO BET"))
    return decisions, nested_rows


def grade_ind(d, r):
    side, p = d["side"], d["p"]
    row = dict(d, season=str(r["season"]), kick=r["kick"], sample=r["sample"],
               reason="missing pair" if p is None else "threshold/price" if side == "PASS" else "",
               result="pass", units=0.0, price=None, handicap=None, confidence=None)
    if side != "PASS":
        line, hp, ap = r["q"]
        home = side == "HOME"
        pr = hp if home else ap
        pay = 100 / abs(pr) if pr < 0 else pr / 100
        delta = r["cover"] if home else -r["cover"]
        if delta == 0:
            result, units = "push", 0.0
        elif delta > 0:
            result, units = "win", pay
        else:
            result, units = "loss", -1.0
        row.update(result=result, units=units, price=pr,
                   handicap=(-line if home else line),
                   confidence=(p if home else 1 - p))
    return row


def stats_ind(rows):
    rows = sorted(rows, key=lambda d: (d["kick"], d["game"]))
    picks = [r for r in rows if r["side"] != "PASS"]
    w, l, t = [sum(r["result"] == v for r in picks) for v in ("win", "loss", "push")]
    n, k = w + l, len(picks)
    total = peak = dd = 0.0
    streak = worst = 0
    for r in picks:
        total += float(r["units"])
        peak = max(peak, total)
        dd = max(dd, peak - total)
        if r["result"] != "push":
            streak = streak + 1 if r["result"] == "loss" else 0
            worst = max(streak, worst)
    if n:
        z = 1.96
        center = (w + z * z / 2) / (n + z * z)
        radius = z * math.sqrt(w * l / n + z * z / 4) / (n + z * z)
        pct, lo, hi = [round(100 * x, 2) for x in (w / n, center - radius, center + radius)]
    else:
        pct = lo = hi = None
    decided = [r for r in picks if r["result"] != "push"]
    return dict(
        games=len(rows), picks=k, coverage=round(100 * k / len(rows), 2) if rows else None,
        W=w, L=l, push=t, passes=len(rows) - k, pct=pct, low95=lo, high95=hi,
        avg_price=round(float(np.mean([r["price"] for r in picks])), 2) if k else None,
        units=round(total, 3), roi=round(100 * total / k, 2) if k else None,
        drawdown=round(dd, 3), streak=worst,
        expected=round(float(np.mean([r["confidence"] for r in decided])), 5) if n else None,
        brier=round(float(np.mean([(r["confidence"] - int(r["result"] == "win")) ** 2
                                   for r in decided])), 6) if n else None,
        clv="NA",
    )


def buckets(r):
    yield "all"
    yield str(r["season"])
    yield r["sample"]
    if r["side"] == "PASS":
        return
    h, c = r["handicap"], r["confidence"]
    yield r["side"]
    yield "favorite" if h < 0 else "dog" if h > 0 else "even"
    yield "key" if abs(h) in (3, 7) else "other"
    yield "spread<3" if abs(h) < 3 else "spread3-7" if abs(h) <= 7 else "spread>7"
    yield "p<=55" if c <= .55 else "55<p<=60" if c <= .6 else "p>60"


def compare_tables(decisions, data_by_game):
    # metrics
    metrics_rows = []
    groups = defaultdict(list)
    for d in decisions:
        for b in buckets(d):
            groups[d["model"], d["mode"], b].append(d)
    for key, ds in sorted(groups.items()):
        metrics_rows.append(dict(model=key[0], mode=key[1], split=key[2], **stats_ind(ds)))
    committed_metrics = load(R / "ats33/metrics.csv")
    misses = []
    committed_map = {(r["model"], r["mode"], r["split"]): r for r in committed_metrics}
    if set(committed_map) != {(r["model"], r["mode"], r["split"]) for r in metrics_rows}:
        misses.append(("metrics-keys", len(committed_map), len(metrics_rows)))
    float_fields = {"pct", "low95", "high95", "avg_price", "units", "roi",
                    "drawdown", "expected", "brier", "coverage"}
    for got in metrics_rows:
        key = (got["model"], got["mode"], got["split"])
        ref = committed_map.get(key)
        if not ref:
            misses.append(("metric-missing", key))
            continue
        for field, val in got.items():
            if field in ("model", "mode", "split"):
                continue
            cv = ref.get(field, "")
            if val is None:
                if cv != "":
                    misses.append(("metric-none", key, field, cv))
            elif field in float_fields:
                if cv == "" or abs(float(cv) - float(val)) > 1e-6:
                    misses.append(("metric-float", key, field, cv, val))
            else:
                if str(cv) != str(val):
                    misses.append(("metric-int", key, field, cv, val))
    # paired
    by_model = defaultdict(dict)
    for d in decisions:
        by_model[d["model"], d["mode"]][d["game"]] = d
    paired_rows = []
    for name in MODELS:
        if name == "movement":
            continue
        for mode in ("full", "select"):
            group = by_model[name, mode]
            base = by_model["movement", mode]
            ids = [g for g in group if group[g]["p"] is not None and base[g]["p"] is not None]
            for label, subset in [("eligible", ids),
                                  ("both", [g for g in ids
                                            if "PASS" not in (group[g]["side"],
                                                              base[g]["side"])])]:
                for model in ("movement", name):
                    paired_rows.append(dict(candidate=name, mode=mode, subset=label,
                                            model=model,
                                            **stats_ind([by_model[model, mode][g] for g in subset])))
    committed_paired = load(R / "ats33/paired.csv")
    if len(committed_paired) != len(paired_rows):
        misses.append(("paired-len", len(committed_paired), len(paired_rows)))
    for got, ref in zip(paired_rows, committed_paired):
        for field in ("candidate", "mode", "subset", "model"):
            if got[field] != ref[field]:
                misses.append(("paired-key", field, got[field], ref[field]))
        for field, val in got.items():
            if field in ("candidate", "mode", "subset", "model"):
                continue
            cv = ref.get(field, "")
            if val is None:
                if cv != "":
                    misses.append(("paired-none", field, cv))
            elif field in float_fields:
                if cv == "" or abs(float(cv) - float(val)) > 1e-6:
                    misses.append(("paired-float", field, cv, val))
            else:
                if str(cv) != str(val):
                    misses.append(("paired-int", field, cv, val))
    return misses, len(metrics_rows), len(paired_rows)


def compare_decisions(decisions_ind, committed):
    c_map = {(r["model"], r["mode"], r["game"]): r for r in committed}
    i_map = {(r["model"], r["mode"], r["game"]): r for r in decisions_ind}
    if set(c_map) != set(i_map):
        return dict(mismatches=1, error="decision key mismatch", max_prob_diff=None)
    max_diff = 0.0
    misses = []
    for k, ind in i_map.items():
        ref = c_map[k]
        p1, p2 = ind["p"], (None if ref["p"] == "" else float(ref["p"]))
        if p1 is None or p2 is None:
            if p1 is not p2:
                misses.append(("p-none", k, ref["p"], p1))
        else:
            max_diff = max(max_diff, abs(float(p1) - p2))
        if ind["side"] != ref["side"] or ind["status"] != ref["status"]:
            misses.append(("side", k, ref["side"], ind["side"]))
    return dict(decisions=len(decisions_ind), committed=len(committed),
                max_prob_diff=max_diff, mismatches=len(misses), sample=misses[:10])


def compare_nested(nested_ind):
    committed = load(R / "ats33/nested_selection.csv")
    c_map = {(int(r["outer_year"]), r["model"]): r for r in committed}
    misses = []
    float_fields = ("inner_net_units", "inner_brier_identity", "inner_brier_platt",
                    "inner_brier_isotonic", "inner_brier_selected")
    for got in nested_ind:
        key = (got["outer_year"], got["model"])
        ref = c_map.get(key)
        if not ref:
            misses.append(("nested-missing", key))
            continue
        for field, val in got.items():
            if field in ("outer_year", "model"):
                continue
            cv = ref.get(field, "")
            if field in float_fields:
                if val == "" or val is None:
                    if cv != "":
                        misses.append(("nested-none", key, field, cv))
                elif cv == "" or abs(float(cv) - float(val)) > 1e-6:
                    misses.append(("nested-float", key, field, cv, val))
            elif field == "threshold_selected":
                if abs(float(cv) - float(val)) > 1e-9:
                    misses.append(("nested-threshold", key, cv, val))
            else:
                if str(cv) != str(val):
                    misses.append(("nested-value", key, field, cv, val))
    if len(committed) != len(nested_ind):
        misses.append(("nested-len", len(committed), len(nested_ind)))
    return dict(rows=len(nested_ind), mismatches=len(misses), sample=misses[:10])


def bootstrap_ind(decisions, data_by_game):
    lookup = defaultdict(dict)
    for d in decisions:
        lookup[d["model"], d["mode"]][d["game"]] = d
    out = {}
    for cand in MODELS:
        if cand == "movement":
            continue
        for mode in ("full", "select"):
            group = lookup[cand, mode]
            base = lookup["movement", mode]
            ids = sorted(g for g in group if group[g]["p"] is not None
                         and base[g]["p"] is not None)
            weeks = defaultdict(lambda: [0.0, 0.0, 0])
            obs_du = 0.0
            obs_brier = 0.0
            obs_dec = 0
            for g in ids:
                a, b = group[g], base[g]
                du = float(a["units"]) - float(b["units"])
                obs_du += du
                weeks[g[:7]][0] += du
                r = data_by_game[g]
                if r["cover"] is not None and r["cover"] != 0:
                    y = 1 if r["cover"] > 0 else 0
                    diff = (float(a["p"]) - y) ** 2 - (float(b["p"]) - y) ** 2
                    weeks[g[:7]][1] += diff
                    weeks[g[:7]][2] += 1
                    obs_brier += diff
                    obs_dec += 1
            seasons = defaultdict(list)
            for wk, vals in weeks.items():
                seasons[wk[:4]].append(vals)
            rng = np.random.default_rng(330)
            acc = np.zeros((20000, 3))
            for season, arr in sorted(seasons.items()):
                if not arr:
                    continue
                arr = np.asarray(arr, dtype=float)
                idx = rng.integers(len(arr), size=(20000, len(arr)))
                acc += arr[idx].sum(axis=1)
            u = acc[:, 0]
            denom = acc[:, 2]
            br = np.divide(acc[:, 1], denom, out=np.full(20000, np.nan), where=denom > 0)
            out[f"{cand}|{mode}"] = dict(
                matched_games=len(ids), matched_weeks=len(weeks),
                delta_units_observed=round(obs_du, 6),
                units_ci_low=round(float(np.percentile(u, 2.5)), 6),
                units_ci_high=round(float(np.percentile(u, 97.5)), 6),
                p_delta_units_le_0=float((u <= 0).mean()),
                delta_brier_observed=(round(obs_brier / obs_dec, 8) if obs_dec else ""),
                brier_ci_low=(round(float(np.nanpercentile(br, 2.5)), 8) if obs_dec else ""),
                brier_ci_high=(round(float(np.nanpercentile(br, 97.5)), 8) if obs_dec else ""),
            )
    return out


def multiplicity_ind(data, decisions):
    games_all = [r for r in data if r["season"] >= 2024 and r["q"] is not None]
    games = np.array([r["game"] for r in games_all])
    covers = np.asarray([float(r["cover"]) for r in games_all])
    idx = {g: i for i, g in enumerate(games)}
    cells = [(m, mode) for m in MODELS for mode in ("full", "select")]
    signs = np.zeros((len(cells), len(games)))
    payouts = np.zeros((len(cells), len(games)))
    active = np.zeros((len(cells), len(games)), dtype=bool)
    obs = np.zeros(len(cells))
    rows_by = {(r["model"], r["mode"], r["game"]): r for r in decisions}
    q_by = {r["game"]: r["q"] for r in games_all}
    for ci, (m, mode) in enumerate(cells):
        tot = 0.0
        for g in games:
            r = rows_by[m, mode, g]
            if r["side"] == "PASS" or r.get("p") is None:
                continue
            q = q_by.get(g)
            if q is None:
                continue
            _, hp, ap = q
            home = r["side"] == "HOME"
            pr = hp if home else ap
            pay = 100 / abs(pr) if pr < 0 else pr / 100
            signs[ci, idx[g]] = 1.0 if home else -1.0
            payouts[ci, idx[g]] = pay
            active[ci, idx[g]] = True
            tot += float(r["units"])
        obs[ci] = round(tot, 10)
    seasons = np.array([g[:4] for g in games])
    season_idx = [np.where(seasons == y)[0] for y in ("2024", "2025", "2026")]
    rng = np.random.default_rng(330)
    null = np.zeros((20000, len(cells)))
    for it in range(20000):
        cov = covers.copy()
        for arr in season_idx:
            cov[arr] = covers[rng.permutation(arr)]
        delta = cov[None, :] * signs
        val = np.where(active, np.where(delta == 0, 0.0,
                                       np.where(delta > 0, payouts, -1.0)), 0.0)
        null[it] = val.sum(axis=1)
    p_raw = np.array([float((null[:, ci] >= obs[ci] - 1e-9).mean())
                      for ci in range(len(cells))])
    chall = [i for i, c in enumerate(cells) if c[0] != "movement"]
    raw_ch = p_raw[chall]
    order = np.argsort(raw_ch)
    m = len(raw_ch)
    holm = np.empty(m)
    run = 0.0
    for rank, pos in enumerate(order):
        run = max(run, (m - rank) * raw_ch[pos])
        holm[pos] = min(1.0, run)
    bh = np.empty(m)
    run = 1.0
    for rank in range(m - 1, -1, -1):
        pos = order[rank]
        run = min(run, (m / (rank + 1)) * raw_ch[pos])
        bh[pos] = min(1.0, run)
    per_cell = {}
    for ci, (mname, mode) in enumerate(cells):
        rec = dict(observed_units=round(float(obs[ci]), 6),
                   p_raw=round(float(p_raw[ci]), 6))
        if mname != "movement":
            j = chall.index(ci)
            rec["p_holm"] = round(float(holm[j]), 6)
            rec["p_bh"] = round(float(bh[j]), 6)
        per_cell[f"{mname}|{mode}"] = rec
    null_ch = null[:, chall].max(axis=1)
    null_all = null.max(axis=1)
    summary = dict(
        permutations=20000, seed=330, cells=len(cells), challenger_cells=len(chall),
        games=len(games),
        max_stat_challenger_observed=round(float(obs[chall].max()), 6),
        max_stat_challenger_p=float((null_ch >= obs[chall].max() - 1e-9).mean()),
        max_stat_all_cells_observed=round(float(obs.max()), 6),
        max_stat_all_cells_p=float((null_all >= obs.max() - 1e-9).mean()),
        null_max_challenger_median=round(float(np.median(null_ch)), 6),
        null_max_challenger_p95=round(float(np.percentile(null_ch, 95)), 6),
        holm_min=round(float(holm.min()), 6), bh_min=round(float(bh.min()), 6),
    )
    return per_cell, summary


def build_standings():
    rows = []
    for label, path in (("ATS 3.1", R / "ats31/metrics.csv"),
                        ("ATS 3.2", R / "ats32/metrics.csv"),
                        ("ATS 3.3", R / "ats33/metrics.csv")):
        for r in load(path):
            if r["split"] != "all":
                continue
            rows.append(dict(version=label, model=r["model"], mode=r["mode"],
                             picks=r["picks"], W=r["W"], L=r["L"], push=r["push"],
                             units=r["units"], roi=r["roi"], brier=r["brier"],
                             pct=r["pct"], low95=r["low95"], high95=r["high95"]))
    with (OUT / "standings_comparative.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return len(rows)


def verify_collector_smoke():
    store = WS / "scratch/ats33_collector_smoke"
    manifest = store / "captures.jsonl"
    if not manifest.exists():
        return dict(present=False)
    records = [json.loads(x) for x in manifest.read_text().splitlines() if x.strip()]
    prev = "0" * 64
    for i, rec in enumerate(records, 1):
        if rec["seq"] != i or rec["prev_record_sha256"] != prev:
            raise ValueError("smoke chain sequence mismatch")
        body = {k: v for k, v in rec.items() if k != "record_sha256"}
        h = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        if h != rec["record_sha256"]:
            raise ValueError("smoke record hash mismatch")
        snap = store / rec["snapshot_path"]
        if sha(snap) != rec["sha256"]:
            raise ValueError("smoke snapshot hash mismatch")
        prev = rec["record_sha256"]
    return dict(present=True, records=len(records), head_sha256=prev,
                sources=[r["source_id"] for r in records])


def git_info():
    def run(args, cwd=REPO):
        try:
            return subprocess.check_output(["git", "-C", str(cwd), *args],
                                           text=True, stderr=subprocess.DEVNULL).strip()
        except Exception:
            return None
    head = run(["rev-parse", "HEAD"])
    branch = run(["rev-parse", "--abbrev-ref", "HEAD"])
    def ancestor(commit):
        try:
            return subprocess.run(["git", "-C", str(REPO), "merge-base", "--is-ancestor",
                                   commit, "HEAD"]).returncode == 0
        except Exception:
            return None
    diff_files = run(["diff", "--name-only", f"{BASE_PRED}..HEAD"])
    diff_list = diff_files.splitlines() if diff_files else []
    local_remote = run(["rev-parse", f"origin/{DEV_BRANCH}"]) if run(
        ["rev-parse", "--verify", f"origin/{DEV_BRANCH}"]) else None
    ls_remote = None
    try:
        out = subprocess.check_output(
            ["git", "-C", str(REPO), "ls-remote", "origin", f"refs/heads/{DEV_BRANCH}"],
            text=True, stderr=subprocess.DEVNULL, timeout=30).strip()
        ls_remote = out.split()[0] if out else None
    except Exception:
        pass
    log = run(["log", "--format=%H %cI", f"{BASE_PRED}..HEAD"])
    return dict(
        head=head, branch=branch,
        base_pred_is_ancestor=ancestor(BASE_PRED),
        prereg_commit_is_ancestor=ancestor(PREREG_COMMIT),
        log_lines=log.splitlines() if log else [],
        diff_only_ats33=bool(diff_list) and all(x.startswith("research/spreads/ats33/")
                                                for x in diff_list),
        diff_files=diff_list,
        remote_branch_commit=ls_remote or local_remote,
        remote_branch_matches_head=(ls_remote == head) if ls_remote else None,
    )


def run():
    checkout = git_info()
    # Source hashes and raw asset verification.
    am = json.loads((R / "ats32/source_manifest.json").read_text())
    raw_checks = {}
    for name, meta in sorted(am["nflverse_assets"].items()):
        p = RAW / name
        raw_checks[name] = (p.exists() and sha(p) == meta["sha256"])
    feature_checks_manifest = {}
    sm = json.loads((R / "ats33/source_manifest.json").read_text())
    feature_checks_manifest["features_sha_match"] = sm["features_sha256"] == sha(R / "ats33/features33.csv")
    feature_checks_manifest["prereg_sha_match"] = (
        sm["preregistration"]["sha256"] == sha(R / "ats33/PREREGISTRATION.md"))
    feature_checks_manifest["locked_hashes_match"] = {
        k: (sha(R / k) == v) for k, v in sm["locked_hashes"].items()}
    locked_checks = {k: sha(R / k) == v for k, v in LOCKED.items()}
    # Independent feature rebuild.
    feats_ind, per = build_features_independent(RAW)
    committed_feats = {r["game"]: r for r in load(R / "ats33/features33.csv")}
    col_max = {}
    col_missing_mismatch = 0
    for g, c in committed_feats.items():
        for col in ("t1_pressure_sack", "t1_sack_yards", "t1_tfl_rush", "t1_def_pass",
                    "t2_move_trench", "t2_move_qb", "t2_move_rest", "t2_juice_trench",
                    "t2_move_joint", "division", "home_favorite", "home_underdog",
                    "abs_line", "key3", "key7", "key10", "division_x_rest",
                    "line_x_rest", "away_short_x_travel"):
            rawv = c.get(col, "")
            ind = feats_ind[g].get(col)
            if rawv == "":
                if ind is not None:
                    col_missing_mismatch += 1
                continue
            if ind is None:
                col_missing_mismatch += 1
                continue
            diff = abs(float(rawv) - float(ind))
            col_max[col] = max(col_max.get(col, 0.0), diff)
    feature_checks = dict(
        rows=len(committed_feats), target_rows=sum(1 for r in committed_feats.values()
                                                   if int(r["season"]) >= 2024),
        no_2027=not any(r["season"] == "2027" for r in committed_feats.values()),
        max_abs_diff_columns={k: v for k, v in sorted(col_max.items())},
        max_abs_diff_overall=max(col_max.values()) if col_max else None,
        missing_mismatch=col_missing_mismatch,
        freeze_before_kick=all(
            datetime.fromisoformat(r["freeze_utc"].replace("Z", "+00:00"))
            < datetime.fromisoformat(r["kick_utc"].replace("Z", "+00:00"))
            for r in committed_feats.values()),
        prereg_commit_before_results=(
            checkout.get("prereg_commit_is_ancestor") is True
            and len(checkout.get("log_lines", [])) >= 2),
    )
    data = build_data(feats_ind)
    data_by_game = {r["game"]: r for r in data}
    decisions_ind_raw, nested_ind = replay_independent(data)
    decisions_ind = [grade_ind(d, data_by_game[d["game"]]) for d in decisions_ind_raw]
    committed_decisions = load(R / "ats33/decisions.csv")
    dec_check = compare_decisions(decisions_ind_raw, committed_decisions)
    table_misses, n_metrics, n_paired = compare_tables(decisions_ind, data_by_game)
    nested_check = compare_nested(nested_ind)
    boot_ind = bootstrap_ind(decisions_ind, data_by_game)
    committed_boot = {f"{r['candidate']}|{r['mode']}": r for r in load(R / "ats33/bootstrap.csv")}
    boot_misses = []
    for key, got in boot_ind.items():
        ref = committed_boot.get(key)
        if not ref:
            boot_misses.append(("missing", key))
            continue
        for field, val in got.items():
            cv = ref.get(field, "")
            if isinstance(val, float):
                if cv == "" or abs(float(cv) - val) > 1e-5:
                    boot_misses.append((key, field, cv, val))
            elif isinstance(val, int):
                if int(cv) != val:
                    boot_misses.append((key, field, cv, val))
            elif str(cv) != str(val):
                boot_misses.append((key, field, cv, val))
    mult_ind, mult_summary_ind = multiplicity_ind(data, decisions_ind)
    committed_mult = {f"{r['model']}|{r['mode']}": r for r in load(R / "ats33/multiplicity.csv")}
    mult_misses = []
    for key, got in mult_ind.items():
        ref = committed_mult.get(key)
        if not ref:
            mult_misses.append(("missing", key))
            continue
        for field, val in got.items():
            cv = ref.get(field, "")
            if cv == "" or abs(float(cv) - float(val)) > 1e-5:
                mult_misses.append((key, field, cv, val))
    committed_summary = json.loads((R / "ats33/multiplicity_summary.json").read_text())
    for field in ("max_stat_challenger_observed", "max_stat_challenger_p",
                  "max_stat_all_cells_observed", "max_stat_all_cells_p",
                  "null_max_challenger_median", "null_max_challenger_p95",
                  "holm_min", "bh_min"):
        if abs(float(committed_summary[field]) - float(mult_summary_ind[field])) > 1e-6:
            mult_misses.append(("summary", field, committed_summary[field],
                                mult_summary_ind[field]))
    # Locked benchmark and 2027 protocol checks.
    path_sel = next(r for r in load(R / "ats31/metrics.csv")
                    if r["model"] == "path" and r["mode"] == "select" and r["split"] == "all")
    path_full = next(r for r in load(R / "ats31/metrics.csv")
                     if r["model"] == "path" and r["mode"] == "full" and r["split"] == "all")
    mov33 = load(R / "ats33/metrics.csv")
    mov_sel = next(r for r in mov33 if r["model"] == "movement"
                   and r["mode"] == "select" and r["split"] == "all")
    mov_full = next(r for r in mov33 if r["model"] == "movement"
                    and r["mode"] == "full" and r["split"] == "all")
    benchmark = dict(
        path_select=path_sel, path_full=path_full,
        movement_select=mov_sel, movement_full=mov_full,
        path_select_exact=(int(path_sel["picks"]) == 169 and int(path_sel["W"]) == 104
                           and int(path_sel["L"]) == 63 and int(path_sel["push"]) == 2
                           and abs(float(path_sel["units"]) - 30.993) < 1e-6
                           and abs(float(path_sel["brier"]) - 0.239482) < 1e-6),
        movement_select_exact=(int(mov_sel["picks"]) == 123 and int(mov_sel["W"]) == 70
                               and int(mov_sel["L"]) == 52 and int(mov_sel["push"]) == 1
                               and abs(float(mov_sel["units"]) - 10.885) < 1e-3
                               and abs(float(mov_sel["brier"]) - 0.243329) < 1e-6),
    )
    # Leakage test: mutating outer-season outcomes leaves inner selection unchanged.
    mut = [dict(r) for r in data]
    for r in mut:
        if r["season"] >= 2024:
            r["cover"] = (r["cover"] or 0) - 13
            r["margin"] = (r["margin"] or 0) - 13
    rec_before, _ = nested(data, 2024, "calibrated_movement", ("movement",))
    rec_after, _ = nested(mut, 2024, "calibrated_movement", ("movement",))
    leakage = dict(
        outer_outcome_mutation_unchanged=(rec_before["threshold_selected"] == rec_after["threshold_selected"]
                                          and rec_before["calibrator_selected"] == rec_after["calibrator_selected"]
                                          and abs(rec_before["inner_net_units"] - rec_after["inner_net_units"]) < 1e-12),
        feature_missing_mismatch=col_missing_mismatch,
        max_feature_diff=feature_checks["max_abs_diff_overall"],
        raw_assets_verified=all(raw_checks.values()),
        raw_asset_count=len(raw_checks),
    )
    standings_rows = build_standings()
    collector_info = verify_collector_smoke()
    report = dict(
        checkout=checkout,
        locked_checks=locked_checks,
        feature_manifest_checks=feature_checks_manifest,
        feature_checks=feature_checks,
        raw_asset_checks=raw_checks,
        decisions=dec_check,
        tables=dict(mismatches=len(table_misses), sample=table_misses[:10],
                    metric_rows=n_metrics, paired_rows=n_paired),
        nested=nested_check,
        bootstrap_mismatches=len(boot_misses),
        bootstrap_sample=boot_misses[:10],
        bootstrap_rows=len(boot_ind),
        multiplicity_mismatches=len(mult_misses),
        multiplicity_sample=mult_misses[:10],
        multiplicity_summary_independent=mult_summary_ind,
        benchmark=benchmark,
        leakage=leakage,
        standings_rows=standings_rows,
        collector_smoke=collector_info,
        artifact_sha256={
            str(p.relative_to(REPO)): sha(p) for p in [
                R / "ats33/PREREGISTRATION.md", R / "ats33/features33.csv",
                R / "ats33/models.py", R / "ats33/report.py",
                R / "ats33/decisions.csv", R / "ats33/metrics.csv",
                R / "ats33/paired.csv", R / "ats33/bootstrap.csv",
                R / "ats33/multiplicity.csv", R / "ats33/nested_selection.csv",
                R / "ats33/calibration.csv", R / "ats33/source_manifest.json",
                R / "ats33/source_assets.json", R / "ats33/collector.py",
                R / "ats33/test_ats33.py", R / "ats33/README.md",
                R / "ats33/PROSPECTIVE_DATA.md",
            ]
        },
    )
    (OUT / "independent_audit_results.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(
        head=checkout.get("head"),
        remote=checkout.get("remote_branch_commit"),
        decisions_mismatches=dec_check["mismatches"],
        max_prob_diff=dec_check["max_prob_diff"],
        table_mismatches=len(table_misses),
        nested_mismatches=nested_check["mismatches"],
        bootstrap_mismatches=len(boot_misses),
        multiplicity_mismatches=len(mult_misses),
        feature_max_diff=feature_checks["max_abs_diff_overall"],
        feature_missing_mismatch=col_missing_mismatch,
        benchmark_path_exact=benchmark["path_select_exact"],
        benchmark_movement_exact=benchmark["movement_select_exact"],
        leakage=leakage,
        max_stat_p=mult_summary_ind["max_stat_challenger_p"],
        collector=collector_info,
    ), indent=2, sort_keys=True))


if __name__ == "__main__":
    run()
