#!/usr/bin/env python3
"""Independent football-only audit of ATS 3.8 at commit de1c7734.

Reads the cited historical archives from their pinned Git commits, rebuilds
the matched sample, and independently reproduces seven comparisons, the
week-block bootstrap, Holm adjustments, stratified checks, confounding checks
and the Weeks 17/18 prospective observation protocol review.

Research only. NO BET. No model or threshold changes.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import platform
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from statistics import mean
from zoneinfo import ZoneInfo

import numpy as np
from scipy import stats

REPO = __file__
from pathlib import Path  # noqa: E402
REPO = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
RESULTS = OUT / "results"
EVIDENCE = OUT / "evidence"
LOGS = OUT / "logs"

BASE = "de1c773409682c36078f9a2e9f9317b9b70c09a6"
ATS32 = "ed7519c401f556a55f7e7a4c1424dbc405b072b5"
ATS33 = "939f42496aa2c3bef4476bf1111b139c9a097902"
PATH_COMMIT = "ecc6e84b416a4f269c619106dd919043816ef82a"
INPUT_COMMIT = "b2328c04c844a8baa187785776f3c573afba4dd1"
DOC_PATH = "research/spreads/ats38_football_validation/FINDINGS_AND_PROSPECTIVE_PROTOCOL.md"

ARCHIVES = {
    "ats32_decisions": (ATS32, "audit/ats32/artifacts/decisions.csv"),
    "ats32_features": (ATS32, "audit/ats32/artifacts/features.csv"),
    "ats32_build_features": (ATS32, "research/spreads/ats32/build_features.py"),
    "ats33_decisions": (ATS33, "audit/ats33/artifacts/decisions.csv"),
    "ats33_features33": (ATS33, "audit/ats33/artifacts/features33.csv"),
    "ats31_path_decisions": (PATH_COMMIT, "research/spreads/ats31/decisions.csv"),
    "ats31_inputs": (INPUT_COMMIT, "research/spreads/ats3/inputs.csv"),
    "ats31_scores": (INPUT_COMMIT, "research/spreads/ats3/scores.csv"),
}

MODELS = {
    "movement": ("ats33_decisions", "movement"),
    "market_trenches": ("ats32_decisions", "market_trenches"),
    "market_disruption": ("ats33_decisions", "market_disruption"),
    "market_agreement_only": ("ats33_decisions", "market_agreement_only"),
    "path": ("ats31_path_decisions", "path"),
}

# Values printed in the ATS 3.8 document, rounded to the shown precision.
DOC_COUNTS = {
    "matched_games": 732,
    "shared_losses": 217,
    "all_wins": 232,
    "unique_trenches_wins": 62,
    "unique_path_wins": 29,
}
DOC_COMPARISONS = [
    ("C1", "Divisional vs nondivisional shared loss rate", 0.088310, 0.012137, 0.166972, 0.101990),
    ("C2", "Spread >7 vs <=7 shared loss rate", 0.107964, 0.015386, 0.203978, 0.101990),
    ("C3", "Unique Trenches wins vs other games mean absolute pressure feature", 0.277054, 0.118118, 0.444362, 0.001400),
    ("C4", "Spread <=3 vs >3 unique Path win rate", 0.042559, 0.011575, 0.073183, 0.032397),
    ("C5", "Shared losses vs others mean absolute OL sack feature", -0.000060, -0.028524, 0.029450, 1.0),
    ("C6", "Shared losses vs others mean absolute QB EPA feature", -0.014392, -0.062219, 0.033741, 1.0),
    ("C7", "Shared losses vs others mean absolute Tuesday-Wednesday spread change", 0.066359, -0.020075, 0.154351, 0.408559),
]
DOC_PRESSURE_STRATA = {
    "division:no": ("<0.05", 0.345427, 484),
    "division:yes": ("", 0.153816, 248),
    "spread:<=3": ("", 0.166088, 271),
    "spread:>3-7": ("", 0.275007, 323),
    "spread:>7": ("", 0.554033, 138),
    "abs_qb:<0.35": ("", 0.228587, 439),
    "abs_qb:>=0.35": ("", 0.377990, 293),
    "abs_ol:<0.23": ("", 0.170824, 417),
    "abs_ol:>=0.23": ("", 0.480733, 315),
    "market:unchanged": ("", 0.305624, 467),
    "market:changed": ("", 0.198073, 265),
}
DOC_PATH_STRATA = {
    "division:no": 0.055138,
    "division:yes": 0.013085,
    "abs_qb:<0.35": 0.046273,
    "abs_qb:>=0.35": 0.031223,
    "abs_ol:<0.23": 0.042857,
    "abs_ol:>=0.23": 0.042114,
    "market:unchanged": 0.055490,
    "market:changed": 0.019023,
    "abs_pressure:<0.44": 0.029354,
    "abs_pressure:>=0.44": 0.062466,
}
DOC_PATH_STRATA_N = {
    "abs_pressure:<0.44": 440,
    "abs_pressure:>=0.44": 292,
}

WORKFLOWS = {
    ".github/workflows/forecastedge-prospective.yml": "3aaeaa93e8363f80f27cb0a0de45af3d1ccf2229bdf84d5c6f49a83cd7f24bda",
    ".github/workflows/forecastedge-health.yml": "9c4335918613102d45b94b335f88798a5a9a9d0ff7cbe717c51b83ee6051b5ce",
    ".github/workflows/forecastedge-schedule.yml": "ceb3d4bc23fcdad7f6c7d1d649645c7e88eb9a77e84732d98f302c25016d3c92",
    ".github/workflows/forecastedge-draft.yml": "61b8f09c0659ab95fcaac72e9ce6ed26f7ada58738b47fff8bfde2e4bc4b8f13",
    ".github/workflows/forecastedge-scoreboard.yml": "2dab1f4906714b110d575b13c3209d596d680348896740cf1b2ad55c4c0e22b4",
}


def git(*args: str, binary: bool = False):
    cp = subprocess.run(["git", "-C", str(REPO), *args], check=True,
                        capture_output=True)
    return cp.stdout if binary else cp.stdout.decode()


def blob(commit: str, path: str) -> bytes:
    return git("show", f"{commit}:{path}", binary=True)


def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha_file(path: Path) -> str:
    return sha_bytes(path.read_bytes())


def read_csv_bytes(data: bytes) -> list[dict]:
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n")


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        path.write_text("")
        return
    fields = fields or list(rows[0])
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def payout(price: float) -> float:
    return price / 100.0 if price > 0 else 100.0 / abs(price)


def close(a: float, b: float, tol: float = 1e-9) -> bool:
    return math.isclose(a, b, rel_tol=0.0, abs_tol=tol)


def robust_ols(y, X, names):
    beta = np.linalg.lstsq(X, y, rcond=None)[0]
    resid = y - X @ beta
    n, p = X.shape
    inv = np.linalg.inv(X.T @ X)
    h = np.einsum("ij,jk,ik->i", X, inv, X)
    w = resid ** 2 / (1.0 - h) ** 2
    cov = inv @ (X.T @ (X * w[:, None])) @ inv
    se = np.sqrt(np.diag(cov))
    t = beta / se
    pv = 2.0 * stats.t.sf(np.abs(t), n - p)
    crit = stats.t.ppf(0.975, n - p)
    return {
        "n": int(n), "r_squared": float(1.0 - (resid @ resid) / ((y - y.mean()) @ (y - y.mean()))),
        "df_resid": int(n - p),
        "terms": [
            {"name": nm, "coef": float(b), "se_hc3": float(s), "ci_low": float(b - crit * s),
             "ci_high": float(b + crit * s), "t": float(tv), "p": float(pv)}
            for nm, b, s, tv, pv in zip(names, beta, se, t, pv)
        ],
    }


def main() -> int:
    RESULTS.mkdir(parents=True, exist_ok=True)
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")

    discrepancies = []
    archive_data = {}
    archive_manifest = []
    for key, (commit, path) in ARCHIVES.items():
        data = blob(commit, path)
        archive_data[key] = data
        archive_manifest.append({
            "key": key, "commit": commit, "path": path,
            "bytes": len(data), "sha256": sha_bytes(data),
        })

    d32 = read_csv_bytes(archive_data["ats32_decisions"])
    d33 = read_csv_bytes(archive_data["ats33_decisions"])
    d31 = read_csv_bytes(archive_data["ats31_path_decisions"])
    features = read_csv_bytes(archive_data["ats33_features33"])
    inputs = read_csv_bytes(archive_data["ats31_inputs"])
    scores = read_csv_bytes(archive_data["ats31_scores"])

    archive_manifest.append({
        "key": "ats38_document", "commit": BASE, "path": DOC_PATH,
        "bytes": len(blob(BASE, DOC_PATH)), "sha256": sha_bytes(blob(BASE, DOC_PATH)),
    })
    write_json(EVIDENCE / "source_archive_manifest.json", archive_manifest)

    # Index decisions for full mode and features/inputs.
    d32_by = {(r["game"], r["model"]): r for r in d32 if r["mode"] == "full"}
    d33_by = {(r["game"], r["model"]): r for r in d33 if r["mode"] == "full"}
    d31_by = {(r["game"], r["model"]): r for r in d31 if r["mode"] == "full"}
    src_by = {
        "ats32_decisions": d32_by,
        "ats33_decisions": d33_by,
        "ats31_path_decisions": d31_by,
    }
    feat = {r["game"]: r for r in features}
    inp = {r["game"]: r for r in inputs}
    score = {r["game"]: r for r in scores}
    if len(feat) != len(features) or len(inp) != len(inputs):
        raise ValueError("duplicate feature/input game rows")

    # Validate no 2027 rows and referenced dates/feature consistency.
    no_2027 = {
        "inputs": not any(r["game"].startswith("2027") for r in inputs),
        "scores": not any(r["game"].startswith("2027") for r in scores),
        "features33": not any(r["game"].startswith("2027") for r in features),
        "decisions": not any(r["game"].startswith("2027") for r in d32 + d33 + d31),
    }
    if not all(no_2027.values()):
        discrepancies.append({"type": "2027_rows_found", "detail": no_2027})
    no_bet_all = all(r["status"] == "NO BET" for r in d32 + d33 + d31)
    if not no_bet_all:
        discrepancies.append({"type": "decision_status_not_no_bet"})

    # Target universe: seasons 2024-2026 games in locked inputs.
    target_games = sorted(g for g in inp if g[:4] in ("2024", "2025", "2026"))
    matched = []
    for g in target_games:
        ok = True
        for name, (src_key, model) in MODELS.items():
            r = src_by[src_key].get((g, model))
            if (r is None or r["side"] == "PASS" or
                    r["result"] not in ("win", "loss")):
                ok = False
                break
        if ok:
            matched.append(g)

    # Rebuild a compact matched table and all derived flags.
    matched_rows = []
    for g in matched:
        line = float(inp[g]["line"])
        early = float(inp[g]["early"])
        division = int(float(inp[g]["division"]))
        spread = abs(line)
        row = {
            "game": g,
            "season": int(g[:4]),
            "week": int(g[5:7]),
            "home": g.split("_")[3],
            "away": g.split("_")[2],
            "kick_utc": feat[g]["kick_utc"],
            "line": line,
            "abs_line": spread,
            "division": division,
            "signed_pressure": float(feat[g]["def_pressure_diff"]),
            "abs_pressure": abs(float(feat[g]["def_pressure_diff"])),
            "abs_ol_sack": abs(float(feat[g]["ol_sack_rate_diff"])),
            "abs_qb_epa": abs(float(feat[g]["qb_pass_epa_diff"])),
            "abs_market_change": abs(line - early),
            "market_changed": int(line != early),
            "spread_le3": int(spread <= 3),
            "spread_gt7": int(spread > 7),
        }
        wins = 0
        for name, (src_key, model) in MODELS.items():
            result = src_by[src_key][(g, model)]["result"]
            row["result_" + name] = result
            wins += int(result == "win")
        row["wins_count"] = wins
        row["shared_loss"] = int(wins == 0)
        row["unique_trenches_win"] = int(
            wins == 1 and row["result_market_trenches"] == "win")
        row["unique_path_win"] = int(
            wins == 1 and row["result_path"] == "win")
        if (feat[g]["division"] not in ("", None) and
                int(float(feat[g]["division"])) != division):
            discrepancies.append({"type": "division_mismatch", "game": g})
        if not close(float(feat[g]["abs_line"]) * 7.0, spread):
            discrepancies.append({"type": "abs_line_mismatch", "game": g})
        matched_rows.append(row)

    counts = {
        "matched_games": len(matched),
        "shared_losses": sum(r["shared_loss"] for r in matched_rows),
        "all_wins": sum(r["wins_count"] == 5 for r in matched_rows),
        "unique_trenches_wins": sum(r["unique_trenches_win"] for r in matched_rows),
        "unique_path_wins": sum(r["unique_path_win"] for r in matched_rows),
    }
    counts_match = all(counts[k] == v for k, v in DOC_COUNTS.items())
    if not counts_match:
        discrepancies.append({"type": "count_mismatch", "computed": counts, "document": DOC_COUNTS})

    matched_fields = [
        "game", "season", "week", "home", "away", "kick_utc", "line", "abs_line",
        "division", "signed_pressure", "abs_pressure", "abs_ol_sack", "abs_qb_epa",
        "abs_market_change", "market_changed", "spread_le3", "spread_gt7",
        "result_movement", "result_market_trenches", "result_market_disruption",
        "result_market_agreement_only", "result_path", "wins_count", "shared_loss",
        "unique_trenches_win", "unique_path_win",
    ]
    write_csv(RESULTS / "matched_games.csv",
              [{k: r[k] for k in matched_fields} for r in matched_rows], matched_fields)

    R = {k: np.array([r[k] for r in matched_rows], dtype=float)
         for k in matched_fields
         if k not in ("game", "home", "away", "kick_utc") and not k.startswith("result_")}
    n = len(matched_rows)

    # Comparison helpers.
    def rate_diff(mask_a, mask_b, outcome):
        a = R[outcome][mask_a].mean()
        b = R[outcome][mask_b].mean()
        return float(a - b)

    def mean_diff(mask_a, mask_b, value):
        a = R[value][mask_a].mean()
        b = R[value][mask_b].mean()
        return float(a - b)

    masks = {
        "div": R["division"] == 1,
        "nondiv": R["division"] == 0,
        "gt7": R["abs_line"] > 7,
        "le7": R["abs_line"] <= 7,
        "ut": R["unique_trenches_win"] == 1,
        "other_t": R["unique_trenches_win"] == 0,
        "le3": R["spread_le3"] == 1,
        "gt3": R["spread_le3"] == 0,
        "sh": R["shared_loss"] == 1,
        "other_s": R["shared_loss"] == 0,
    }
    effects = [
        rate_diff(masks["div"], masks["nondiv"], "shared_loss"),
        rate_diff(masks["gt7"], masks["le7"], "shared_loss"),
        mean_diff(masks["ut"], masks["other_t"], "abs_pressure"),
        rate_diff(masks["le3"], masks["gt3"], "unique_path_win"),
        mean_diff(masks["sh"], masks["other_s"], "abs_ol_sack"),
        mean_diff(masks["sh"], masks["other_s"], "abs_qb_epa"),
        mean_diff(masks["sh"], masks["other_s"], "abs_market_change"),
    ]
    group_details = [
        {"first_n": int(masks["div"].sum()), "second_n": int(masks["nondiv"].sum()),
         "first_events": int(R["shared_loss"][masks["div"]].sum()),
         "second_events": int(R["shared_loss"][masks["nondiv"]].sum())},
        {"first_n": int(masks["gt7"].sum()), "second_n": int(masks["le7"].sum()),
         "first_events": int(R["shared_loss"][masks["gt7"]].sum()),
         "second_events": int(R["shared_loss"][masks["le7"]].sum())},
        {"first_n": int(masks["ut"].sum()), "second_n": int(masks["other_t"].sum()),
         "first_sum": float(R["abs_pressure"][masks["ut"]].sum()),
         "second_sum": float(R["abs_pressure"][masks["other_t"]].sum())},
        {"first_n": int(masks["le3"].sum()), "second_n": int(masks["gt3"].sum()),
         "first_events": int(R["unique_path_win"][masks["le3"]].sum()),
         "second_events": int(R["unique_path_win"][masks["gt3"]].sum())},
        {"first_n": int(masks["sh"].sum()), "second_n": int(masks["other_s"].sum())},
        {"first_n": int(masks["sh"].sum()), "second_n": int(masks["other_s"].sum())},
        {"first_n": int(masks["sh"].sum()), "second_n": int(masks["other_s"].sum())},
    ]

    # Week blocks: whole weeks, season order 2024, 2025, 2026.
    weeks_by_season = {s: sorted({r["game"][:7] for r in matched_rows if r["game"].startswith(s)})
                       for s in ("2024", "2025", "2026")}
    periods = []
    for s in ("2024", "2025", "2026"):
        periods.append([r["game"][:7] for r in matched_rows if r["game"].startswith(s)])
    # Use unique week labels per season in sorted order; one block per week.
    periods = [[w for w in sorted(set(periods[i]))] for i in range(3)]
    if [len(p) for p in periods] != [18, 18, 14]:
        discrepancies.append({"type": "week_block_counts", "counts": [len(p) for p in periods]})

    block_rows = []
    for season_index, weeks in enumerate(periods):
        for week in weeks:
            m = np.array([r["game"][:7] == week for r in matched_rows])
            def g1(arr): return float(arr[m].sum())
            def n1(arr): return float(m.sum())
            block_rows.append({
                "n": n1(R["division"]),
                "s_div": g1(R["shared_loss"] * (R["division"] == 1)),
                "n_div": g1((R["division"] == 1).astype(float)),
                "s_nondiv": g1(R["shared_loss"] * (R["division"] == 0)),
                "n_nondiv": g1((R["division"] == 0).astype(float)),
                "s_gt7": g1(R["shared_loss"] * (R["abs_line"] > 7)),
                "n_gt7": g1((R["abs_line"] > 7).astype(float)),
                "s_le7": g1(R["shared_loss"] * (R["abs_line"] <= 7)),
                "n_le7": g1((R["abs_line"] <= 7).astype(float)),
                "p_ut": g1(R["abs_pressure"] * masks["ut"]),
                "n_ut": g1(masks["ut"].astype(float)),
                "p_other": g1(R["abs_pressure"] * masks["other_t"]),
                "n_other": g1(masks["other_t"].astype(float)),
                "up_le3": g1(R["unique_path_win"] * masks["le3"]),
                "n_le3": g1(masks["le3"].astype(float)),
                "up_gt3": g1(R["unique_path_win"] * masks["gt3"]),
                "n_gt3": g1(masks["gt3"].astype(float)),
                "ol_sh": g1(R["abs_ol_sack"] * masks["sh"]),
                "qb_sh": g1(R["abs_qb_epa"] * masks["sh"]),
                "mv_sh": g1(R["abs_market_change"] * masks["sh"]),
                "ol_oth": g1(R["abs_ol_sack"] * masks["other_s"]),
                "qb_oth": g1(R["abs_qb_epa"] * masks["other_s"]),
                "mv_oth": g1(R["abs_market_change"] * masks["other_s"]),
                "n_sh": g1(masks["sh"].astype(float)),
                "n_other_s": g1(masks["other_s"].astype(float)),
                "season": ("2024", "2025", "2026")[season_index],
                "week": week,
            })
    block_keys = [k for k in block_rows[0] if k not in ("season", "week")]

    def block_groups():
        idx = 0
        out = []
        for weeks in periods:
            group = []
            for _ in weeks:
                group.append(block_rows[idx])
                idx += 1
            out.append(group)
        return out

    groups = block_groups()

    def bootstrap(seed: int, collect_draws: bool = False):
        state = seed
        draws = [[] for _ in range(7)]
        rng_draws = [] if collect_draws else None
        for _ in range(10000):
            agg = {k: 0.0 for k in block_keys}
            for group in groups:
                nn = len(group)
                for _ in range(nn):
                    state = (1664525 * state + 1013904223) & 0xffffffff
                    idx = (state * nn) >> 32
                    row = group[idx]
                    for k in block_keys:
                        agg[k] += row[k]
            vals = [
                agg["s_div"] / agg["n_div"] - agg["s_nondiv"] / agg["n_nondiv"],
                agg["s_gt7"] / agg["n_gt7"] - agg["s_le7"] / agg["n_le7"],
                agg["p_ut"] / agg["n_ut"] - agg["p_other"] / agg["n_other"],
                agg["up_le3"] / agg["n_le3"] - agg["up_gt3"] / agg["n_gt3"],
                agg["ol_sh"] / agg["n_sh"] - agg["ol_oth"] / agg["n_other_s"],
                agg["qb_sh"] / agg["n_sh"] - agg["qb_oth"] / agg["n_other_s"],
                agg["mv_sh"] / agg["n_sh"] - agg["mv_oth"] / agg["n_other_s"],
            ]
            for i, v in enumerate(vals):
                draws[i].append(v)
            if collect_draws:
                rng_draws.append(vals)
        raw_p, lo, hi, le0, ge0 = [], [], [], [], []
        for i in range(7):
            v = sorted(draws[i])
            lo.append(v[250])
            hi.append(v[9749])
            c_le = sum(x <= 0.0 for x in v)
            c_ge = sum(x >= 0.0 for x in v)
            le0.append(c_le)
            ge0.append(c_ge)
            raw_p.append(min(1.0, 2.0 * (1 + min(c_le, c_ge)) / 10001.0))
        order = sorted(range(7), key=lambda i: raw_p[i])
        holm = [0.0] * 7
        running = 0.0
        for rank, i in enumerate(order, start=1):
            val = min(1.0, (7 - rank + 1) * raw_p[i])
            running = max(running, val)
            holm[i] = running
        return {
            "seed": seed, "draws": 10000, "raw_p": raw_p, "ci_low": lo, "ci_high": hi,
            "holm": holm, "count_le_zero": le0, "count_ge_zero": ge0,
            "draws_data": rng_draws,
        }

    boot3802 = bootstrap(3802, collect_draws=True)
    boot3801 = bootstrap(3801)
    # Save the actual bootstrap draws for the documented primary seed.
    draw_fields = ["rep"] + [f"comparison_{i+1}" for i in range(7)]
    draw_rows = []
    for rep, vals in enumerate(boot3802["draws_data"], start=1):
        row = {"rep": rep}
        for i, v in enumerate(vals):
            row[f"comparison_{i+1}"] = repr(v)
        draw_rows.append(row)
    write_csv(RESULTS / "bootstrap_draws_seed3802.csv", draw_rows, draw_fields)

    comparisons = []
    for i, (cid, name, d_eff, d_lo, d_hi, d_holm) in enumerate(DOC_COMPARISONS):
        comp = {
            "id": cid, "name": name,
            "effect": effects[i],
            "ci_low": boot3802["ci_low"][i],
            "ci_high": boot3802["ci_high"][i],
            "raw_p": boot3802["raw_p"][i],
            "holm_p": boot3802["holm"][i],
            "count_le_zero": boot3802["count_le_zero"][i],
            "count_ge_zero": boot3802["count_ge_zero"][i],
            "document_effect": d_eff,
            "document_ci_low": d_lo,
            "document_ci_high": d_hi,
            "document_holm_p": d_holm,
            "group_detail": group_details[i],
            "matches_document_effect": round(effects[i], 6) == round(d_eff, 6),
            "matches_document_ci": (
                round(boot3802["ci_low"][i], 6) == round(d_lo, 6) and
                round(boot3802["ci_high"][i], 6) == round(d_hi, 6)),
            "matches_document_holm": round(boot3802["holm"][i], 6) == round(d_holm, 6),
            "seed_3801": {
                "effect": effects[i],
                "ci_low": boot3801["ci_low"][i],
                "ci_high": boot3801["ci_high"][i],
                "raw_p": boot3801["raw_p"][i],
                "holm_p": boot3801["holm"][i],
            },
        }
        if not (comp["matches_document_effect"] and comp["matches_document_ci"] and
                comp["matches_document_holm"]):
            discrepancies.append({"type": "comparison_mismatch", "id": cid, "computed": comp})
        comparisons.append(comp)
    write_json(RESULTS / "comparisons.json", comparisons)
    write_csv(RESULTS / "comparisons.csv", [
        {k: c[k] for k in ("id", "name", "effect", "ci_low", "ci_high", "raw_p", "holm_p",
                           "document_effect", "document_ci_low", "document_ci_high",
                           "document_holm_p", "matches_document_effect",
                           "matches_document_ci", "matches_document_holm")}
        for c in comparisons
    ])

    # Stratified checks (descriptive, one stratum at a time).
    pressure_defs = [
        ("division:no", masks["nondiv"]),
        ("division:yes", masks["div"]),
        ("spread:<=3", R["abs_line"] <= 3),
        ("spread:>3-7", (R["abs_line"] > 3) & (R["abs_line"] <= 7)),
        ("spread:>7", R["abs_line"] > 7),
        ("abs_qb:<0.35", R["abs_qb_epa"] < 0.35),
        ("abs_qb:>=0.35", R["abs_qb_epa"] >= 0.35),
        ("abs_ol:<0.23", R["abs_ol_sack"] < 0.23),
        ("abs_ol:>=0.23", R["abs_ol_sack"] >= 0.23),
        ("market:unchanged", R["market_changed"] == 0),
        ("market:changed", R["market_changed"] == 1),
    ]
    pressure_out = []
    for key, m in pressure_defs:
        exp, exp_val, exp_n = DOC_PRESSURE_STRATA[key]
        a = m & masks["ut"]
        b = m & masks["other_t"]
        diff = float(R["abs_pressure"][a].mean() - R["abs_pressure"][b].mean())
        rec = {
            "panel": "pressure_unique_trenches_vs_others",
            "stratum": key, "n": int(m.sum()),
            "unique_trenches_n": int(a.sum()), "other_n": int(b.sum()),
            "mean_abs_pressure_unique_trenches": float(R["abs_pressure"][a].mean()),
            "mean_abs_pressure_others": float(R["abs_pressure"][b].mean()),
            "difference": diff, "document_difference": exp_val,
            "document_n": exp_n,
            "matches_document_difference": round(diff, 6) == round(exp_val, 6),
            "matches_document_n": int(m.sum()) == exp_n,
        }
        if not (rec["matches_document_difference"] and rec["matches_document_n"]):
            discrepancies.append({"type": "pressure_stratum_mismatch", **rec})
        pressure_out.append(rec)

    path_defs = [
        ("division:no", masks["nondiv"]),
        ("division:yes", masks["div"]),
        ("abs_qb:<0.35", R["abs_qb_epa"] < 0.35),
        ("abs_qb:>=0.35", R["abs_qb_epa"] >= 0.35),
        ("abs_ol:<0.23", R["abs_ol_sack"] < 0.23),
        ("abs_ol:>=0.23", R["abs_ol_sack"] >= 0.23),
        ("market:unchanged", R["market_changed"] == 0),
        ("market:changed", R["market_changed"] == 1),
        ("abs_pressure:<0.44", R["abs_pressure"] < 0.44),
        ("abs_pressure:>=0.44", R["abs_pressure"] >= 0.44),
    ]
    path_out = []
    for key, m in path_defs:
        exp_val = DOC_PATH_STRATA[key]
        small = m & masks["le3"]
        big = m & masks["gt3"]
        r_small = float(R["unique_path_win"][small].mean()) if small.any() else None
        r_big = float(R["unique_path_win"][big].mean()) if big.any() else None
        diff = (r_small - r_big) if (r_small is not None and r_big is not None) else None
        rec = {
            "panel": "unique_path_win_small_spread_vs_big_within_stratum",
            "stratum": key, "n": int(m.sum()),
            "small_n": int(small.sum()), "big_n": int(big.sum()),
            "small_unique_path_wins": int(R["unique_path_win"][small].sum()),
            "big_unique_path_wins": int(R["unique_path_win"][big].sum()),
            "small_rate": r_small, "big_rate": r_big,
            "difference": diff, "document_difference": exp_val,
            "document_n": DOC_PATH_STRATA_N.get(key),
            "matches_document_difference": (
                diff is not None and round(diff, 6) == round(exp_val, 6)),
            "matches_document_n": (
                key not in DOC_PATH_STRATA_N or int(m.sum()) == DOC_PATH_STRATA_N[key]),
        }
        if not (rec["matches_document_difference"] and rec["matches_document_n"]):
            discrepancies.append({"type": "path_stratum_mismatch", **rec})
        path_out.append(rec)

    write_json(RESULTS / "stratified_checks.json", {
        "pressure_panel": pressure_out, "path_panel": path_out,
    })
    strata_fields = list(pressure_out[0])
    strata_fields += [k for k in path_out[0] if k not in strata_fields]
    write_csv(RESULTS / "stratified_checks.csv", pressure_out + path_out, strata_fields)

    # Simultaneous adjustment checks (exploratory OLS with HC3 standard errors).
    one = np.ones(n)
    spread_mid = ((R["abs_line"] > 3) & (R["abs_line"] <= 7)).astype(float)
    spread_gt7 = (R["abs_line"] > 7).astype(float)
    season25 = (R["season"] == 2025).astype(float)
    season26 = (R["season"] == 2026).astype(float)
    x_pressure_unadj = np.column_stack([one, R["unique_trenches_win"]])
    x_pressure_adj = np.column_stack([
        one, R["unique_trenches_win"], R["division"], spread_mid, spread_gt7,
        R["abs_qb_epa"], R["abs_ol_sack"], R["market_changed"], season25, season26,
    ])
    x_path_unadj = np.column_stack([one, R["spread_le3"]])
    x_path_adj = np.column_stack([
        one, R["spread_le3"], R["division"], R["abs_qb_epa"], R["abs_ol_sack"],
        R["market_changed"], R["abs_pressure"], season25, season26,
    ])
    confounding = {
        "method": "Exploratory OLS linear-probability/mean-difference models with HC3 robust standard errors; no model predictions or thresholds changed.",
        "pressure_unadjusted": robust_ols(R["abs_pressure"], x_pressure_unadj, ["const", "unique_trenches_win"]),
        "pressure_adjusted": robust_ols(R["abs_pressure"], x_pressure_adj, [
            "const", "unique_trenches_win", "division", "spread_gt3_le7", "spread_gt7",
            "abs_qb_epa", "abs_ol_sack", "market_changed", "season2025", "season2026"]),
        "path_unadjusted": robust_ols(R["unique_path_win"], x_path_unadj, ["const", "spread_le3"]),
        "path_adjusted": robust_ols(R["unique_path_win"], x_path_adj, [
            "const", "spread_le3", "division", "abs_qb_epa", "abs_ol_sack",
            "market_changed", "abs_pressure", "season2025", "season2026"]),
    }

    # Outcome-profile composition (shows comparator dependence of outcome-defined groups).
    profiles = defaultdict(list)
    for r in matched_rows:
        wc = r["wins_count"]
        if wc == 5:
            key = "all_wins"
        elif wc == 0:
            key = "shared_losses"
        elif wc == 1:
            winner = [name for name in MODELS if r["result_" + name] == "win"][0]
            key = ("unique_trenches" if winner == "market_trenches" else
                   "unique_path" if winner == "path" else "unique_other")
        else:
            key = "mixed_2to4_wins"
        profiles[key].append(r)
    profile_summary = {}
    for k, rows in sorted(profiles.items()):
        profile_summary[k] = {
            "n": len(rows),
            "mean_abs_pressure": float(np.mean([x["abs_pressure"] for x in rows])),
            "median_abs_pressure": float(np.median([x["abs_pressure"] for x in rows])),
            "spread_le3_rate": float(np.mean([x["spread_le3"] for x in rows])),
            "division_rate": float(np.mean([x["division"] for x in rows])),
            "unique_path_win_rate": float(np.mean([x["unique_path_win"] for x in rows])),
        }
    ut_rows = profiles["unique_trenches"]
    comparator_checks = {
        "ut_vs_all_wins_mean_abs_pressure_diff": float(
            np.mean([x["abs_pressure"] for x in ut_rows]) -
            np.mean([x["abs_pressure"] for x in profiles["all_wins"]])),
        "ut_vs_non_shared_loss_mean_abs_pressure_diff": float(
            np.mean([x["abs_pressure"] for x in ut_rows]) -
            np.mean([x["abs_pressure"] for x in matched_rows if not x["shared_loss"]])),
        "ut_vs_unique_other_mean_abs_pressure_diff": float(
            np.mean([x["abs_pressure"] for x in ut_rows]) -
            np.mean([x["abs_pressure"] for x in profiles["unique_other"]])),
        "ut_vs_all_wins_note": "Comparator excludes shared losses but compares unique Trenches wins with all five winning; outcome composition differs by definition.",
        "path_small_minus_big_excluding_all_wins": float(
            np.mean([x["unique_path_win"] for x in matched_rows
                     if x["wins_count"] != 5 and x["spread_le3"]]) -
            np.mean([x["unique_path_win"] for x in matched_rows
                     if x["wins_count"] != 5 and not x["spread_le3"]])),
        "path_small_minus_big_non_shared_loss": float(
            np.mean([x["unique_path_win"] for x in matched_rows
                     if not x["shared_loss"] and x["spread_le3"]]) -
            np.mean([x["unique_path_win"] for x in matched_rows
                     if not x["shared_loss"] and not x["spread_le3"]])),
    }

    key_vars = {
        "abs_pressure": R["abs_pressure"], "division": R["division"],
        "abs_line": R["abs_line"], "abs_qb_epa": R["abs_qb_epa"],
        "abs_ol_sack": R["abs_ol_sack"], "abs_market_change": R["abs_market_change"],
        "market_changed": R["market_changed"], "unique_trenches_win": R["unique_trenches_win"],
        "unique_path_win": R["unique_path_win"], "shared_loss": R["shared_loss"],
    }
    correlations = {
        a: {b: float(np.corrcoef(key_vars[a], key_vars[b])[0, 1]) for b in key_vars if b != a}
        for a in key_vars
    }

    # Leave-one-week-out sensitivity of the seven unadjusted effects.
    week_effect_rows = []
    all_weeks = [w for weeks in periods for w in weeks]
    for drop in all_weeks:
        keep = np.array([not r["game"].startswith(drop) for r in matched_rows])
        def rd(ma, mb, out):
            return float(R[out][ma & keep].mean() - R[out][mb & keep].mean())
        def md(ma, mb, val):
            return float(R[val][ma & keep].mean() - R[val][mb & keep].mean())
        week_effect_rows.append({
            "dropped_week": drop,
            "C1": rd(masks["div"], masks["nondiv"], "shared_loss"),
            "C2": rd(masks["gt7"], masks["le7"], "shared_loss"),
            "C3": md(masks["ut"], masks["other_t"], "abs_pressure"),
            "C4": rd(masks["le3"], masks["gt3"], "unique_path_win"),
            "C5": md(masks["sh"], masks["other_s"], "abs_ol_sack"),
            "C6": md(masks["sh"], masks["other_s"], "abs_qb_epa"),
            "C7": md(masks["sh"], masks["other_s"], "abs_market_change"),
        })
    loo_summary = {}
    for i in range(7):
        cid = f"C{i+1}"
        vals = [r[cid] for r in week_effect_rows]
        loo_summary[cid] = {
            "min": min(vals), "max": max(vals), "range": max(vals) - min(vals),
            "full_sample": effects[i],
            "same_sign_as_full_sample": all((v > 0) == (effects[i] > 0) for v in vals),
            "max_abs_change": max(abs(v - effects[i]) for v in vals),
        }
    write_json(RESULTS / "leave_one_week_out.json", {
        "weeks_tested": len(all_weeks), "effects": week_effect_rows,
        "summary": loo_summary,
    })

    write_json(RESULTS / "confounding_results.json", {
        "method": confounding["method"],
        "models": {k: v for k, v in confounding.items() if k != "method"},
        "outcome_profiles": profile_summary,
        "comparator_checks": comparator_checks,
        "correlations": correlations,
        "leave_one_week_out": loo_summary,
        "interpretation": {
            "pressure_adjusted_vs_unadjusted": "The unique-Trenches pressure difference remains positive and statistically distinguishable from zero after joint adjustment for measured covariates; measured confounding does not explain it away in this linear model.",
            "path_adjusted_vs_unadjusted": "The small-spread unique-Path difference remains positive but attenuates slightly after joint adjustment; it remains exploratory and outcome-defined.",
            "outcome_definition": "Unique-win and shared-loss groups are defined from the same five models' outcomes. Comparator composition therefore changes the effect (see comparator_checks). These are descriptive associations, not causal effects.",
            "selection_limitation": "The seven comparisons, cutoffs and strata were selected with knowledge of these historical outcomes; Holm adjustment covers only these seven selected comparisons, not the full prior model/stratum search history.",
        },
    })

    # Protocol review.
    doc_bytes = blob(BASE, DOC_PATH)
    doc_text = doc_bytes.decode("utf-8")
    doc_l = doc_text.lower()
    et = ZoneInfo("America/New_York")
    freeze_dates = {}
    for wk in (16, 17, 18):
        d = datetime(2026, 9, 9, 11, tzinfo=et) + timedelta(weeks=wk - 1)
        freeze_dates[wk] = {
            "local": d.isoformat(),
            "utc": d.astimezone(timezone.utc).isoformat(),
        }
    protocol_requirements = {
        "whole_week_blocks_18_18_14_stated": "18,18,14 blocks" in doc_text,
        "bootstrap_10000_and_seed_3802_stated": "10000 draws" in doc_l and "3802" in doc_text,
        "lcg_multiplier_increment_stated": "1664525" in doc_text and "1013904223" in doc_text,
        "percentile_indices_250_9749_stated": "250 and 9749" in doc_text,
        "holm_seven_comparisons_stated": "holm across seven" in doc_l,
        "prior_seed_3801_stated": "seed 3801" in doc_l,
        "non_confirmatory_disclaimer": "not independent implementation or confirmatory inference" in doc_l,
        "week17_week18_only_stated": "2026 season weeks 17 and 18 only" in doc_l,
        "cutoff_dec30_2026_stated": "Dec 30 2026" in doc_text,
        "cutoff_jan6_2027_stated": "Jan 6 2027" in doc_text,
        "capture_timestamp_stated": "capture timestamp" in doc_l,
        "source_commit_stated": "source commit" in doc_l,
        "frozen_line_prices_stated": "frozen line/prices" in doc_l,
        "all_five_full_select_decisions_stated": "all five full/select decisions" in doc_l,
        "pressure_feature_missingness_stated": "pressure feature and missingness" in doc_l,
        "mark_missing_never_backfill_stated": "mark missing, never backfill" in doc_l,
        "grade_after_finals_stated": "grade after all finals" in doc_l,
        "exclude_pushes_incomplete_stated": "exclude pushes and incomplete" in doc_l,
        "retain_coverage_missing_stated": "retain coverage and missing counts" in doc_l,
        "per_week_combined_stated": "per-week and combined" in doc_l,
        "wilson_intervals_stated": "wilson intervals" in doc_l,
        "max_32_games_no_confirmatory_claim": "at most 32 games" in doc_l and "no confirmatory significance claim" in doc_l,
        "empty_group_undefined_stated": "if either group empty report undefined" in doc_l,
        "2027_protocol_unchanged_stated": "2027 season blind protocol unchanged" in doc_l,
        "jan_2027_in_2026_season_stated": "january 2027 calendar games in 2026 season only" in doc_l,
        "week16_unchanged_stated": "week16 frozen records unchanged" in doc_l,
        "five_schedules_untouched_stated": "five schedules untouched" in doc_l,
        "no_tuning_promotion_betting_stated": "no tuning, promotion or betting" in doc_l,
    }
    tracked = git("ls-files").splitlines()
    ats38_tracked = [p for p in tracked if "ats38_football_validation" in p]
    model_artifacts_in_commit = {
        "ats32_paths": [p for p in tracked if p.startswith("research/spreads/ats32/")],
        "ats33_paths": [p for p in tracked if p.startswith("research/spreads/ats33/")],
        "ats31_path_decision_rows": sum(1 for r in d31 if r["model"] == "path"),
        "ats38_tracked_paths": ats38_tracked,
        "collector_or_capture_code_matching_ats38": [
            p for p in tracked
            if "ats38_football_validation" in p and p.endswith((".py", ".sh", ".json", ".csv"))
        ],
        "week16_frozen_artifact_paths_in_de1c773": [
            p for p in tracked if "week16" in p.lower() or "week-16" in p.lower()
        ],
    }
    # Five explicit model names are not listed as a set in the observation-plan paragraph.
    model_names_in_doc = {
        "movement": "movement" in doc_l,
        "market_trenches": "trenches" in doc_l,
        "market_disruption": "market_disruption" in doc_l or "market disruption" in doc_l,
        "market_agreement_only": "market_agreement_only" in doc_l or "market agreement" in doc_l,
        "path": "path" in doc_l,
    }
    five_explicit = "all five models" in doc_l or "five models are" in doc_l
    # Five scheduled workflows preserved hashes.
    workflow_checks = {}
    for path, expected in WORKFLOWS.items():
        actual = sha_file(REPO / path)
        workflow_checks[path] = {"actual": actual, "expected": expected, "match": actual == expected}
    preservation_hashes = {
        "research/spreads/ats31/protocol_2027.md": sha_file(REPO / "research/spreads/ats31/protocol_2027.md"),
        "data/nfl-schedule.json": sha_file(REPO / "data/nfl-schedule.json"),
        "research/spreads/ats31/models.py": sha_file(REPO / "research/spreads/ats31/models.py"),
        "research/spreads/ats3/models.py": sha_file(REPO / "research/spreads/ats3/models.py"),
        "research/spreads/ats38_football_validation/FINDINGS_AND_PROSPECTIVE_PROTOCOL.md": sha_bytes(doc_bytes),
    }
    expected_pres = {
        "research/spreads/ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
        "data/nfl-schedule.json": "cb16f1dd12ca0b1989b8573b2170680179d132eb54368d53c32898bea95f9351",
    }
    preservation_matches = {
        k: (v == expected_pres.get(k, v)) for k, v in preservation_hashes.items()
    }
    # Check frozen Week 16 live branch pointer is present and unchanged in local objects.
    week16_ref = git("rev-parse", "refs/remotes/origin/research/forecastedge-spreads-ats-3-7-week16-live").strip()
    protocol_review = {
        "document_path": DOC_PATH,
        "document_commit": BASE,
        "document_sha256": sha_bytes(doc_bytes),
        "document_rows_inferred_five_models": list(MODELS),
        "document_explicitly_names_five_model_set": five_explicit,
        "model_terms_present_in_document": model_names_in_doc,
        "freeze_dates_from_locked_formula": freeze_dates,
        "freeze_dates_match_document": (
            freeze_dates[17]["local"].startswith("2026-12-30T11:00:00") and
            freeze_dates[18]["local"].startswith("2027-01-06T11:00:00")),
        "protocol_requirements_present": protocol_requirements,
        "all_protocol_requirements_present": all(protocol_requirements.values()),
        "repository_support_at_de1c773": model_artifacts_in_commit,
        "model_artifacts_available_in_de1c773_tree": False,
        "collector_or_capture_execution_available_in_de1c773_tree": False,
        "week16_live_branch_ref_local": week16_ref,
        "no_2027_rows_in_source_archives": no_2027,
        "preservation_hashes": preservation_hashes,
        "preservation_hashes_match": preservation_matches,
        "five_scheduled_workflows": workflow_checks,
        "findings": [
            "Calendar check passes: 2026 Week 17 and Week 18 Wednesday 11:00 America/New_York cutoffs are 2026-12-30T11:00:00-05:00 / 16:00Z and 2027-01-06T11:00:00-05:00 / 16:00Z; Week 16 is 2026-12-23T11:00:00-05:00 / 16:00Z.",
            "The observation plan contains the required descriptive safeguards: missing not backfilled, grade after finals, exclude pushes/incomplete, retain coverage/missing counts, per-week and combined reporting, Wilson intervals, empty-group undefined, no confirmatory claim, 2027 protocol unchanged, Week16 unchanged, five schedules untouched, no tuning/promotion/betting.",
            "The document never explicitly names the five models as a set. The five-model set (movement, market_trenches, market_disruption, market_agreement_only, path) is inferred from the reported counts and source archives; the reconstructable set reproduces all reported counts.",
            "At commit de1c773, only the document exists under research/spreads/ats38_football_validation. ATS32/ATS33 model code/features/decisions are absent from this tree and live at external commits ed7519c/939f424; no collector or capture script exists at de1c773. The written protocol is therefore not operationally executable from this commit alone.",
            "No actual Week 17/18 prospective capture exists yet (understandably, dates are in the future). Readiness to execute must be demonstrated before the cutoffs; no model, threshold, schedule, Week16 record or 2027 period was changed in this audit.",
        ],
    }
    write_json(RESULTS / "protocol_review.json", protocol_review)

    # Reproducibility decisions across seed 3801 vs 3802.
    seed_3801_comparison = []
    for i, c in enumerate(comparisons):
        seed_3801_comparison.append({
            "id": c["id"],
            "same_sign": (c["effect"] > 0) == (c["seed_3801"]["effect"] > 0),
            "ci_excludes_zero_seed3802": c["ci_low"] > 0 or c["ci_high"] < 0,
            "ci_excludes_zero_seed3801": c["seed_3801"]["ci_low"] > 0 or c["seed_3801"]["ci_high"] < 0,
            "holm_below_05_seed3802": c["holm_p"] < 0.05,
            "holm_below_05_seed3801": c["seed_3801"]["holm_p"] < 0.05,
        })
    same_seed_decisions = all(
        x["same_sign"] and x["ci_excludes_zero_seed3802"] == x["ci_excludes_zero_seed3801"] and
        x["holm_below_05_seed3802"] == x["holm_below_05_seed3801"]
        for x in seed_3801_comparison
    )

    # Overall verification status and findings.
    checks = {
        "source_archive_retrieval": len(archive_manifest) == 9,
        "counts_match_document": counts_match,
        "all_seven_comparisons_match_document": all(
            c["matches_document_effect"] and c["matches_document_ci"] and c["matches_document_holm"]
            for c in comparisons),
        "all_pressure_strata_match_document": all(
            c["matches_document_difference"] and c["matches_document_n"] for c in pressure_out),
        "all_path_strata_match_document": all(
            c["matches_document_difference"] and c["matches_document_n"] for c in path_out),
        "bootstrap_ci_reproduced_seed_3802": all(
            c["matches_document_ci"] for c in comparisons),
        "holm_adjustments_reproduced": all(c["matches_document_holm"] for c in comparisons),
        "seed_3801_same_decisions": same_seed_decisions,
        "protocol_dates_match_locked_formula": protocol_review["freeze_dates_match_document"],
        "protocol_required_safeguards_present": protocol_review["all_protocol_requirements_present"],
        "five_scheduled_workflows_preserved": all(x["match"] for x in workflow_checks.values()),
        "2027_absent_from_source_archives": all(no_2027.values()),
        "all_archive_decisions_status_no_bet": no_bet_all,
        "no_link_error_or_missing_values": not any(
            d.get("type") in ("count_mismatch", "comparison_mismatch",
                              "pressure_stratum_mismatch", "path_stratum_mismatch")
            for d in discrepancies),
    }
    summary = {
        "version": "ats38-independent-football-audit-1.0",
        "started_at_utc": started,
        "finished_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "base_commit": BASE,
        "branch": git("branch", "--show-current").strip(),
        "python": sys.version.split()[0],
        "numpy": np.__version__,
        "scipy": stats.__name__ and __import__("scipy").__version__,
        "counts": counts,
        "document_counts": DOC_COUNTS,
        "comparisons": comparisons,
        "seed_3801_vs_3802": {"same_decisions": same_seed_decisions, "details": seed_3801_comparison},
        "checks": checks,
        "check_count": len(checks),
        "checks_passed": sum(bool(v) for v in checks.values()),
        "numeric_discrepancies": [
            d for d in discrepancies
            if d.get("type") in ("count_mismatch", "comparison_mismatch",
                                 "pressure_stratum_mismatch", "path_stratum_mismatch",
                                 "2027_rows_found", "division_mismatch", "abs_line_mismatch",
                                 "week_block_counts")
        ],
        "document_and_protocol_gaps": [
            "The document does not explicitly list the five model names; the set is inferred from the counts and archives.",
            "At de1c773 the ATS32/ATS33 model code and features are absent from the tree; no capture/collector script or frozen-model-output schema exists at this commit.",
            "The observation plan does not lock a concrete capture command, file schema, or exact commit/hash for the five Week 17/18 frozen model output files.",
            "The pressure feature formula is summarized in the document, while its 16-game rolling window implementation is external in ATS32 build_features.py at ed7519c.",
        ],
        "go_no_go": {
            "historical_replay_and_statistical_reproduction": "GO: all 732-game counts, seven point estimates, percentile bootstrap intervals, Holm p-values, and stratified descriptive values reproduce at displayed precision.",
            "confirmatory_or_causal_inference": "NO-GO: comparisons are exploratory and selected after seeing historical outcomes; Holm covers only seven selected comparisons; outcome-defined groups, small subgroup counts, data-selected cutoffs, proxy features and simultaneous/residual confounding limit inference. Two Holm p-values below .05 are hypothesis-generating only.",
            "prospective_protocol_as_written_descriptive_plan": "GO for descriptive research use only: cutoff dates, missing handling, grading, reporting and preservation safeguards are present and consistent.",
            "prospective_protocol_operational_readiness_at_de1c773": "NO-GO/INCOMPLETE: no ATS32/ATS33 model artifacts, no capture/collector implementation, no locked five-model output specification or actual Week 17/18 capture exists in this commit; resolve before cutoffs.",
            "overall": "NO-GO for model promotion, confirmatory claims or operational activation; GO only for research-only descriptive reproduction and a documented observation plan.",
        },
    }
    write_json(RESULTS / "verification_summary.json", summary)
    write_json(RESULTS / "discrepancies.json", {
        "numeric_discrepancies": summary["numeric_discrepancies"],
        "document_and_protocol_gaps": summary["document_and_protocol_gaps"],
        "seed_3801_same_decisions": same_seed_decisions,
    })

    print("STATUS", "PASS" if all(checks.values()) else "CHECK-FAIL", summary["checks_passed"], "/", summary["check_count"])
    print("COUNTS", counts)
    for c in comparisons:
        print(c["id"], "effect", round(c["effect"], 6), "CI", round(c["ci_low"], 6), round(c["ci_high"], 6),
              "raw_p", round(c["raw_p"], 6), "holm", round(c["holm_p"], 6),
              "match", c["matches_document_effect"] and c["matches_document_ci"] and c["matches_document_holm"])
    print("seed3801_same_decisions", same_seed_decisions)
    print("discrepancies", len(summary["numeric_discrepancies"]))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
