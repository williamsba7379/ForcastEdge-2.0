"""Independent audit for ATS 3.2 challengers (does not import ats32.models).

Rebuilds market core/movement features directly from committed CSVs, refits all
8 ATS 3.2 models with its own Newton solver, regrades all decisions, checks
metrics/paired tables, and runs paired weekly bootstrap + selection-adjusted
permutation + feature/source audits.
"""
import csv
import gzip
import hashlib
import json
import math
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from scipy.special import expit

HERE = Path(__file__).resolve().parent
WS = HERE.parents[1]
REPO = WS / "forecastedge-ats32"
R = REPO / "research/spreads"
OUT = HERE / "results"
OUT.mkdir(parents=True, exist_ok=True)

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


def load(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def price(x):
    a = float(x)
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


def candidate(p, home, away):
    home, away = price(home), price(away)
    if p > .55 and p > breakeven(home):
        return "HOME"
    if p < .45 and p < 1 - breakeven(away):
        return "AWAY"
    return "PASS"


def build_independent_data():
    inputs = {r["game"]: r for r in load(R / "ats3/inputs.csv")}
    scores = {r["game"]: r for r in load(R / "ats3/scores.csv")}
    sources = {r["week"]: r for r in load(R / "ats3/sources.csv")}
    feats = {r["game"]: r for r in load(R / "ats32/features.csv")}
    et = ZoneInfo("America/New_York")
    start = {2023: 6, 2024: 4, 2025: 3, 2026: 9}
    data = []
    for g in sorted(inputs):
        if g[:4] not in ("2023", "2024", "2025", "2026"):
            continue
        r = inputs[g]
        now = quote(r["line"], r["hp"], r["ap"])
        line = now[0] if now else None
        y, w = int(g[:4]), int(g[5:7])
        freeze = datetime(y, 9, start[y], 11, tzinfo=et) + timedelta(weeks=w - 1)
        late = datetime.fromisoformat(sources[g[:7]]["time"].replace("Z", "+00:00"))
        kick = datetime.fromisoformat(r["date"] + "T" + r["kickoff"]).replace(tzinfo=et)
        sample = "Wednesday" if late.astimezone(et).date() == freeze.date() else "Tuesday"
        kick_s = kick.isoformat()
        x = {}
        if now is not None:
            hp, ap = now[1], now[2]
            x = {"core": [1.0, line / 7.0, tilt(hp, ap), float(abs(line) in (3, 7))]}
            early = quote(r["early"], r["ehp"], r["eap"])
            if early is not None:
                old, oh, oa = early
                crossed = sum(min(old, line) <= k <= max(old, line) and old != line
                              for k in (-7, -3, 3, 7))
                x["movement"] = [line - old, tilt(hp, ap) - tilt(oh, oa),
                                 (1.0 if line > old else -1.0 if line < old else 0.0) * crossed]
        f = feats[g]
        for block, cols in FEATURE_BLOCKS.items():
            vals = []
            ok = bool(now)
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
        margin = int(scores[g]["home"]) - int(scores[g]["away"])
        data.append(dict(game=g, season=y, q=now, x=x,
                         margin=margin, cover=(margin - line if now is not None else None),
                         kick=kick_s, sample=sample))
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
    rows = [r for r in train if r["cover"]]
    if not rows or not test:
        raise ValueError("empty fit")
    X, Z = matrix(rows), matrix(test)
    ridge = np.diag([0.0] + [10.0] * (X.shape[1] - 1))
    y = np.array([r["cover"] for r in rows])
    beta = np.zeros(X.shape[1])
    for _ in range(60):
        p = expit(X @ beta)
        step = np.linalg.solve(X.T @ ((p * (1 - p))[:, None] * X) + ridge,
                               X.T @ (p - (y > 0)) + ridge @ beta)
        beta -= step
        if np.linalg.norm(step) < 1e-9:
            return expit(Z @ beta)
    raise ArithmeticError("fit did not converge")


def replay_independent(data):
    preds = {}
    for year in (2024, 2025, 2026):
        for model, spec in SPECS.items():
            valid = [r for r in data if has_blocks(r, spec)]
            train = [r for r in valid if r["season"] < year]
            test = [r for r in valid if r["season"] == year]
            if not train or not test:
                preds[year, model] = {}
                continue
            vals = fit(train, test, spec)
            preds[year, model] = {r["game"]: float(p) for r, p in zip(test, vals)}
    rows = []
    for r in data:
        if r["season"] < 2024:
            continue
        q = r["q"]
        for model in SPECS:
            p = preds.get((r["season"], model), {}).get(r["game"]) if q is not None else None
            for mode in ("full", "select"):
                side = "PASS"
                if p is not None:
                    if mode == "select":
                        side = candidate(p, q[1], q[2])
                    elif p != 0.5:
                        side = "HOME" if p > 0.5 else "AWAY"
                rows.append(dict(game=r["game"], model=model, mode=mode,
                                 p=p, side=side, status="NO BET"))
    return rows


def grade_independent(d, r, scores):
    side, p = d["side"], d["p"]
    row = dict(d, season=str(r["season"]), kick=r.get("kick", ""),
               sample=r.get("sample", "Wednesday"), reason="missing pair" if p is None else
               "threshold/price" if side == "PASS" else "",
               result="pass", units=0.0, price=None, handicap=None, confidence=None)
    # sample from inputs date/freeze? decisions uses Wednesday/Tuesday based on kickoff date vs freeze;
    # recompute using locked dataset convention is not required for grading; copy from committed decisions
    # only for reference, so our comparison uses the committed sample field later if needed.
    if side != "PASS":
        line, hp, ap = r["q"]
        margin = int(scores[d["game"]]["home"]) - int(scores[d["game"]]["away"])
        home = side == "HOME"
        price_ = hp if home else ap
        payout = 100 / abs(price_) if price_ < 0 else price_ / 100
        delta = (margin - line) * (1 if home else -1)
        if delta == 0:
            result, units = "push", 0.0
        elif delta > 0:
            result, units = "win", payout
        else:
            result, units = "loss", -1.0
        row.update(result=result, units=units, price=price_,
                   handicap=(-line if home else line),
                   confidence=(p if home else 1 - p))
    return row


def stats_independent(rows):
    picks = [r for r in rows if r["side"] != "PASS"]
    w = sum(r["result"] == "win" for r in picks)
    l = sum(r["result"] == "loss" for r in picks)
    t = sum(r["result"] == "push" for r in picks)
    n, k = w + l, len(picks)
    total = 0.0
    peak = dd = 0.0
    streak = worst = 0
    for r in sorted(picks, key=lambda x: (x.get("kick", ""), x["game"])):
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
    return dict(games=len(rows), picks=k,
                coverage=round(100 * k / len(rows), 2) if rows else None,
                W=w, L=l, push=t, passes=len(rows) - k,
                pct=pct, low95=lo, high95=hi,
                avg_price=round(sum(float(r["price"]) for r in picks) / k, 2) if k else None,
                units=round(total, 3), roi=round(100 * total / k, 2) if k else None,
                drawdown=round(dd, 3), streak=worst,
                expected=round(sum(float(r["confidence"]) for r in decided) / n, 5) if n else None,
                brier=round(sum((float(r["confidence"]) - int(r["result"] == "win")) ** 2
                                for r in decided) / n, 6) if n else None, clv="NA")


def buckets(r):
    yield "all"
    yield str(r["season"])
    yield r["sample"]
    if r["side"] == "PASS":
        return
    h, c = float(r["handicap"]), float(r["confidence"])
    yield r["side"]
    yield "favorite" if h < 0 else "dog" if h > 0 else "even"
    yield "key" if abs(h) in (3, 7) else "other"
    yield "spread<3" if abs(h) < 3 else "spread3-7" if abs(h) <= 7 else "spread>7"
    yield "p<=55" if c <= .55 else "55<p<=60" if c <= .6 else "p>60"


def check_tables(decisions):
    # compare decisions to committed decisions first
    committed = load(R / "ats32/decisions.csv")
    key_c = {(r["model"], r["mode"], r["game"]): r for r in committed}
    dec_map = {(r["model"], r["mode"], r["game"]): r for r in decisions}
    misses = []
    max_diff = 0.0
    for k, r in dec_map.items():
        c = key_c.get(k)
        if c is None:
            misses.append(("missing", k))
            continue
        if r["p"] is None:
            if c["p"] != "":
                misses.append(("p none", k))
        else:
            max_diff = max(max_diff, abs(float(c["p"]) - r["p"]))
        if r["side"] != c["side"]:
            misses.append(("side", k, r["side"], c["side"]))
    # metrics rebuild
    groups = defaultdict(list)
    for r in decisions:
        for b in buckets(r):
            groups[r["model"], r["mode"], b].append(r)
    committed_metrics = load(R / "ats32/metrics.csv")
    for row in committed_metrics:
        key = (row["model"], row["mode"], row["split"])
        got = stats_independent(groups[key])
        for field, val in got.items():
            cv = row[field]
            if val is None:
                if cv != "":
                    misses.append(("metric-none", key, field, cv))
            elif field in ("pct", "low95", "high95", "avg_price", "units", "roi", "drawdown",
                           "expected", "brier", "coverage"):
                if cv == "" or abs(float(cv) - float(val)) > 1e-6:
                    misses.append(("metric", key, field, cv, val))
            else:
                if str(cv) != str(val):
                    misses.append(("metric-int", key, field, cv, val))
    # paired
    by_model = defaultdict(dict)
    for r in decisions:
        by_model[r["model"], r["mode"]][r["game"]] = r
    committed_paired = load(R / "ats32/paired.csv")
    for row in committed_paired:
        cand, mode, subset, model = row["candidate"], row["mode"], row["subset"], row["model"]
        group = by_model[cand, mode]
        base = by_model["movement", mode]
        ids = [g for g in group if group[g]["p"] is not None and base[g]["p"] is not None]
        if subset == "both":
            ids = [g for g in ids if "PASS" not in (group[g]["side"], base[g]["side"])]
        got = stats_independent([by_model[model, mode][g] for g in ids])
        for field, val in got.items():
            cv = row[field]
            if val is None:
                if cv != "":
                    misses.append(("paired-none", (cand, mode, subset, model), field, cv))
            elif field in ("pct", "low95", "high95", "avg_price", "units", "roi", "drawdown",
                           "expected", "brier", "coverage"):
                if cv == "" or abs(float(cv) - float(val)) > 1e-6:
                    misses.append(("paired", (cand, mode, subset, model), field, cv, val))
            else:
                if str(cv) != str(val):
                    misses.append(("paired-int", (cand, mode, subset, model), field, cv, val))
    return dict(decision_rows=len(decisions), committed_rows=len(committed),
                max_prob_diff=max_diff, mismatches=len(misses), sample=misses[:10],
                metric_rows=len(committed_metrics), paired_rows=len(committed_paired))


def run():
    checkout = {}
    checkout["head"] = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
    checkout["branch"] = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "--abbrev-ref", "HEAD"], text=True).strip()
    for base_sha, label in [("6334a525d74846ee421fa4037ccc26ca4dcad85e", "repair_base_is_ancestor_of_head"),
                            ("eaa1af2ca228662481790bebe46d9a8d173e039d", "audited_ats31_is_ancestor_of_head")]:
        rc = subprocess.run(["git", "-C", str(REPO), "merge-base", "--is-ancestor", base_sha, "HEAD"]).returncode
        checkout[label] = rc == 0
    for ref, key in [("origin/research/forecastedge-spreads-ats-3-2", "remote_branch_commit"),
                     ("origin/audit/ats31-independent", "remote_ats31_repair_commit")]:
        p = subprocess.run(["git", "-C", str(REPO), "rev-parse", ref], capture_output=True, text=True)
        checkout[key] = p.stdout.strip() if p.returncode == 0 else None

    data = build_independent_data()
    data_by_game = {r["game"]: r for r in data}
    decisions0 = replay_independent(data)
    # grade independent decisions
    inputs = {r["game"]: r for r in load(R / "ats3/inputs.csv")}
    scores = {r["game"]: r for r in load(R / "ats3/scores.csv")}
    decisions = []
    for d in decisions0:
        r = data_by_game[d["game"]]
        g = grade_independent(d, r, scores)
        decisions.append(g)

    table_check = check_tables(decisions)

    # Feature and source audits
    feats = load(R / "ats32/features.csv")
    manifest = json.loads((R / "ats32/source_manifest.json").read_text())
    feature_checks = dict(
        rows=len(feats), target_rows=sum(1 for r in feats if int(r["season"]) >= 2024),
        weather_ok=sum(1 for r in feats if r["weather_status"] == "ok"),
        weather_missing=sum(1 for r in feats if r["weather_status"] != "ok"),
        weather_missing_target=sum(1 for r in feats if r["weather_status"] != "ok" and int(r["season"]) >= 2024),
        weather_ok_target=sum(1 for r in feats if r["weather_status"] == "ok" and int(r["season"]) >= 2024),
        neutral_target=sum(1 for r in feats if r["location"] == "Neutral" and int(r["season"]) >= 2024),
        no_2027=not any(r["season"] == "2027" for r in feats),
        manifest_features_sha_match=manifest["features_sha256"] == sha(R / "ats32/features.csv"),
        manifest_weather_sha_match=manifest["weather"]["raw_sha256"] == sha(R / "ats32/weather_raw.jsonl.gz"),
        manifest_airports_sha_match=manifest["reference"]["airports_sha256"] == sha(R / "ats32/reference/airports.csv"),
    )
    weather_violations = []
    for r in feats:
        freeze = datetime.fromisoformat(r["freeze_utc"].replace("Z", "+00:00"))
        kick = datetime.fromisoformat(r["kick_utc"].replace("Z", "+00:00"))
        if not freeze < kick:
            weather_violations.append((r["game"], "freeze_not_before_kick"))
        if r["weather_status"] == "ok":
            issue = datetime.fromisoformat(r["weather_issue_utc"].replace("Z", "+00:00"))
            if not (1 <= int(r["weather_lead"]) <= 7 and issue <= freeze):
                weather_violations.append((r["game"], "weather_issue_after_freeze"))
        elif r["season"] == "2023":
            continue
        elif r["location"] != "Neutral":
            weather_violations.append((r["game"], "missing_non_neutral"))
    feature_checks["weather_violations"] = len(weather_violations)
    locked = {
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
    }
    locked_checks = {k: sha(R / k) == v for k, v in locked.items()}

    # Paired bootstrap per challenger/mode
    # build grade lookup
    gmap = {(r["model"], r["mode"], r["game"]): r for r in decisions}
    paired = {}
    for cand in SPECS:
        if cand == "movement":
            continue
        paired[cand] = {}
        for mode in ("full", "select"):
            ids = [g for g, r in data_by_game.items() if r["season"] >= 2024
                   and gmap[(cand, mode, g)]["p"] is not None
                   and gmap[("movement", mode, g)]["p"] is not None]
            if not ids:
                paired[cand][mode] = None
                continue
            seasons = sorted({g[:4] for g in ids})
            # week stats
            weeks_by_season = {}
            for s in seasons:
                wd = defaultdict(lambda: [0.0, 0.0, 0])
                for g in ids:
                    if g[:4] != s:
                        continue
                    a, b = gmap[(cand, mode, g)], gmap[("movement", mode, g)]
                    wd[g[:7]][0] += float(a["units"]) - float(b["units"])
                    r = data_by_game[g]
                    if r["cover"] != 0:
                        def err(x):
                            return (x["p"] - int(r["cover"] > 0)) ** 2
                        wd[g[:7]][1] += err(a) - err(b)
                        wd[g[:7]][2] += 1
                weeks_by_season[s] = list(wd.values())
            rng = np.random.default_rng(320)
            draws = 20000
            out = np.zeros((draws, 3))
            for s, stats_w in weeks_by_season.items():
                if not stats_w:
                    continue
                arr = np.array(stats_w)
                out += arr[rng.integers(len(stats_w), size=(draws, len(stats_w)))].sum(axis=1)
            brier_den = out[:, 2]
            paired[cand][mode] = dict(
                matched=len(ids), weeks=sum(len(v) for v in weeks_by_season.values()),
                delta_units_observed=float(sum(float(gmap[(cand, mode, g)]["units"])
                                               - float(gmap[("movement", mode, g)]["units"])
                                               for g in ids)),
                delta_brier_observed=float(sum(
                    ((gmap[(cand, mode, g)]["p"] - int(data_by_game[g]["cover"] > 0)) ** 2
                     - (gmap[("movement", mode, g)]["p"] - int(data_by_game[g]["cover"] > 0)) ** 2)
                    for g in ids if data_by_game[g]["cover"] != 0)
                    / max(1, sum(1 for g in ids if data_by_game[g]["cover"] != 0))),
                delta_units_ci=[float(np.percentile(out[:, 0], 2.5)),
                                float(np.percentile(out[:, 0], 97.5))],
                delta_brier_ci=[float(np.percentile(out[:, 1] / np.maximum(brier_den, 1), 2.5)),
                                float(np.percentile(out[:, 1] / np.maximum(brier_den, 1), 97.5))],
                prob_units_le_zero=float((out[:, 0] <= 0).mean()),
                prob_brier_ge_zero=float((out[:, 1] / np.maximum(brier_den, 1) >= 0).mean()),
            )

    # Selection-adjusted within-season permutation of cover residuals
    all_games = sorted(g for g in inputs if g[:4] in ("2024", "2025", "2026"))
    idx = {g: i for i, g in enumerate(all_games)}
    seasons = np.array([int(g[:4]) for g in all_games])
    covers = np.array([float(scores[g]["home"]) - float(scores[g]["away"])
                       - float(inputs[g]["line"]) if inputs[g]["line"] else 0.0 for g in all_games])
    cells = [(m, mode) for m in SPECS for mode in ("full", "select")]
    signs = np.zeros((len(cells), len(all_games)))
    payouts = np.zeros((len(cells), len(all_games)))
    active = np.zeros((len(cells), len(all_games)), dtype=bool)
    obs_units = np.zeros(len(cells))
    for ci, (m, mode) in enumerate(cells):
        tot = 0.0
        for g in all_games:
            d = gmap[(m, mode, g)]
            if d["side"] == "PASS" or d["p"] is None:
                continue
            q = quote(inputs[g]["line"], inputs[g]["hp"], inputs[g]["ap"])
            if q is None:
                continue
            line, hp, ap = q
            home = d["side"] == "HOME"
            pr = hp if home else ap
            pay = 100 / abs(pr) if pr < 0 else pr / 100
            signs[ci, idx[g]] = 1 if home else -1
            payouts[ci, idx[g]] = pay
            active[ci, idx[g]] = True
            tot += float(d["units"])
        obs_units[ci] = round(tot, 10)
    rng = np.random.default_rng(20261220)
    nperm = 20000
    null = np.zeros((nperm, len(cells)))
    season_idx = {y: np.where(seasons == y)[0] for y in (2024, 2025, 2026)}
    for it in range(nperm):
        cov = covers.copy()
        for arr in season_idx.values():
            cov[arr] = covers[rng.permutation(arr)]
        delta = cov[None, :] * signs
        val = np.where(active, np.where(delta == 0, 0.0, np.where(delta > 0, payouts, -1.0)), 0.0)
        null[it] = val.sum(axis=1)
    perm = {}
    for ci, cell in enumerate(cells):
        perm["|".join(cell)] = dict(
            observed_units=float(obs_units[ci]),
            p_raw=float((null[:, ci] >= obs_units[ci] - 1e-9).mean()))
    challenger_idx = [i for i, c in enumerate(cells) if c[0] != "movement"]
    summary = dict(
        permutations=nperm, seed=20261220, cells=len(cells),
        max_stat_all_cells_observed=float(obs_units.max()),
        max_stat_all_cells_p=float((null.max(axis=1) >= obs_units.max() - 1e-9).mean()),
        max_stat_challenger_cells_observed=float(obs_units[challenger_idx].max()),
        max_stat_challenger_cells_p=float((null[:, challenger_idx].max(axis=1)
                                           >= obs_units[challenger_idx].max() - 1e-9).mean()),
        null_max_challenger_median=float(np.median(null[:, challenger_idx].max(axis=1))),
        null_max_challenger_p95=float(np.percentile(null[:, challenger_idx].max(axis=1), 95)),
    )
    perm["_summary"] = summary

    # Comparative standings from committed tables
    metrics32 = load(R / "ats32/metrics.csv")
    metrics31 = load(R / "ats31/metrics.csv")
    standings = []
    for r in metrics31:
        if r["split"] == "all":
            standings.append(dict(version="ATS 3.1", model=r["model"], mode=r["mode"],
                                  picks=r["picks"], W=r["W"], L=r["L"], push=r["push"],
                                  units=r["units"], roi=r["roi"], brier=r["brier"],
                                  pct=r["pct"], low95=r["low95"], high95=r["high95"]))
    for r in metrics32:
        if r["split"] == "all":
            standings.append(dict(version="ATS 3.2", model=r["model"], mode=r["mode"],
                                  picks=r["picks"], W=r["W"], L=r["L"], push=r["push"],
                                  units=r["units"], roi=r["roi"], brier=r["brier"],
                                  pct=r["pct"], low95=r["low95"], high95=r["high95"]))
    with (OUT / "standings_comparative.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, list(standings[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(standings)

    # Summary table from challenger metrics
    summary_challengers = []
    for r in metrics32:
        if r["split"] == "all":
            summary_challengers.append({k: r[k] for k in ("model", "mode", "games", "picks",
                                                           "W", "L", "push", "passes", "units",
                                                           "roi", "brier", "pct", "low95", "high95")})

    report = dict(checkout=checkout, features=feature_checks,
                  locked_files=locked_checks,
                  tables=table_check,
                  paired=paired, permutation=perm,
                  challenger_metrics=summary_challengers,
                  injury_diagnostic=json.loads((R / "ats32/injury_diagnostic.json").read_text()),
                  artifact_sha256={str(p.relative_to(REPO)): sha(p) for p in [
                      R / "ats3/inputs.csv", R / "ats3/scores.csv", R / "ats3/sources.csv",
                      R / "ats31/manifest.csv", R / "ats31/monday.csv", R / "ats31/pregame.csv",
                      R / "ats31/metrics.csv", R / "ats31/paired.csv", R / "ats31/models.py",
                      R / "ats31/protocol_2027.md", R / "ats32/features.csv",
                      R / "ats32/source_manifest.json", R / "ats32/decisions.csv",
                      R / "ats32/metrics.csv", R / "ats32/paired.csv"]})
    (OUT / "independent_audit_results.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(dict(head=checkout["head"],
                          mismatches=table_check["mismatches"],
                          max_prob_diff=table_check["max_prob_diff"],
                          feature_violations=feature_checks["weather_violations"],
                          perm=summary), indent=2))


if __name__ == "__main__":
    run()
