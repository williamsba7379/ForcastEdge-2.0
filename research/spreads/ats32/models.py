"""ATS 3.2 exploratory challengers built only from pre-freeze evidence.

Locked ATS 3.1 Path and 2027 protocol are not modified. Every challenger adds
verified feature blocks to the locked Movement market baseline; predictions
for each season fit only on earlier seasons. Weather models start in 2025
because Open-Meteo GFS wind/precipitation previous runs are archived from 2024.
"""
import csv
import math
from pathlib import Path

from ats2.quotes import candidate
from ats3.models import fit
from ats31.models import build as build_base

ROOT = Path(__file__).parent
BLOCKS = ("rest", "trenches", "qb", "weather")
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
    "weather": ("weather_temp", "weather_wind", "weather_precip", "weather_bad"),
}
WEATHER_BLOCKS = FEATURE_BLOCKS["weather"]
SPECS = {
    "movement": ("movement",),
    "market_rest": ("movement", "rest"),
    "market_trenches": ("movement", "trenches"),
    "market_qb": ("movement", "qb"),
    "market_weather": ("movement", "weather"),
    "market_verified": ("movement", "rest", "trenches", "qb"),
    "market_verified_weather": ("movement", "rest", "trenches", "qb", "weather"),
    "fundamentals": ("rest", "trenches", "qb"),
}
MODELS = tuple(SPECS)


def load_features(path=None):
    path = Path(path or (ROOT / "features.csv"))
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


def replay(data=None, features=None):
    if data is None:
        data = build_base()
    if features is None:
        features = load_features()
    attach(data, features)
    for year in (2024, 2025, 2026):
        predictions = {}
        for model, spec in SPECS.items():
            valid = [r for r in data if r["season"] in (2023, 2024, 2025, 2026)
                     and has_blocks(r, spec)]
            train = [r for r in valid if r["season"] < year]
            test = [r for r in valid if r["season"] == year]
            if not train or not test:
                predictions[model] = {}
                continue
            values = fit(train, test, spec)
            predictions[model] = {r["game"]: float(p) for r, p in zip(test, values)}
        for r in data:
            if r["season"] != year:
                continue
            g = r["game"]
            for model in MODELS:
                p = predictions[model].get(g)
                for mode in ("full", "select"):
                    side = "PASS"
                    if p is not None:
                        if mode == "select":
                            side = candidate(p, *r["q"][1:])
                        elif p != 0.5:
                            side = "HOME" if p > 0.5 else "AWAY"
                    yield dict(game=g, model=model, mode=mode, p=p, side=side,
                               status="NO BET")
