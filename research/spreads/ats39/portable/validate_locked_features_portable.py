"""Portable ATS 3.9 reproduction check: locked features vs Week 13-14 rows.

Research only. NO BET. Uses package-relative raw stats and an explicit locked
code repository path; no cwd workspace dependency.
"""
import argparse
import csv
import json
import math
import sys
from datetime import date
from pathlib import Path


def close(a, b):
    return math.isclose(float(a), float(b), rel_tol=1e-12, abs_tol=1e-12)


def main():
    p = argparse.ArgumentParser(description="Portable 29-game feature reproduction (NO BET)")
    p.add_argument("--package-root", default=None)
    p.add_argument("--spreads-dir", required=True)
    p.add_argument("--raw-stats", default=None)
    p.add_argument("--out", required=True)
    args = p.parse_args()

    package_root = (Path(args.package_root).resolve() if args.package_root
                    else Path(__file__).resolve().parents[2])
    raw = (Path(args.raw_stats) if args.raw_stats
           else package_root / "artifacts/provenance/raw_stats")
    spreads = Path(args.spreads_dir).resolve()
    if not spreads.is_dir():
        raise SystemExit("--spreads-dir does not exist: " + str(spreads))
    sys.path.insert(0, str(spreads))
    from ats3.models import quote, tilt  # noqa: E402
    from ats32.build_features import (  # noqa: E402
        load_qb_rows, load_team_rows, mean_block, qb_prior, team_prior,
    )
    from ats33.build_features import T1_KEYS, t1_features  # noqa: E402
    from ats33.models import FEATURE_BLOCKS  # noqa: E402

    per_team = load_team_rows(raw)
    per_qb = load_qb_rows(raw)
    with (spreads / "ats3/inputs.csv").open(encoding="utf-8-sig", newline="") as f:
        schedule = list(csv.DictReader(f))
    inputs = {r["game"]: r for r in schedule}
    with (spreads / "ats31/monday.csv").open(encoding="utf-8-sig", newline="") as f:
        monday = {r["game"]: r for r in csv.DictReader(f)}
    with (spreads / "ats33/features33.csv").open(encoding="utf-8-sig", newline="") as f:
        features = {r["game"]: r for r in csv.DictReader(f)}
    last_date = {}
    for row in schedule:
        gid = row["game"]
        y, w, aw, hm = gid.split("_")
        w = int(w)
        if y != "2026" or w >= 14:
            continue
        d = date.fromisoformat(row["date"])
        last_date[hm] = max(last_date.get(hm, d), d)
        last_date[aw] = max(last_date.get(aw, d), d)
    games = sorted(g for g in inputs if g.startswith("2026_14_"))
    checkpoint = sorted(g for g in inputs if g.startswith("2026_13_"))
    checks = {}
    per_game = {}
    for g in games + checkpoint:
        r = inputs[g]
        f = features[g]
        mon = monday[g]
        _, _, away, home = g.split("_")
        week_num = 13 if g.startswith("2026_13_") else 14
        H = mean_block(team_prior(per_team, home, 2026, week_num), T1_KEYS)
        A = mean_block(team_prior(per_team, away, 2026, week_num), T1_KEYS)
        trench = dict(
            ol_sack_rate_diff=(A["off_sack_rate"] - H["off_sack_rate"]) * 10.0,
            ol_sack_yards_diff=(A["off_sack_yards"] - H["off_sack_yards"]),
            ol_pass_epa_diff=(H["off_pass_epa"] - A["off_pass_epa"]) * 2.0,
            ol_rush_epa_diff=(H["off_rush_epa"] - A["off_rush_epa"]) * 2.0,
            ol_rush_yds_diff=(H["off_rush_yds"] - A["off_rush_yds"]) / 2.0,
            off_turnover_diff=(A["off_turnover"] - H["off_turnover"]) * 5.0,
            def_pressure_diff=(H["def_pressure"] - A["def_pressure"]) * 10.0,
            def_sack_diff=(H["def_sack"] - A["def_sack"]) * 10.0,
            def_tfl_diff=(H["def_tfl"] - A["def_tfl"]) * 5.0,
            def_takeaway_diff=(H["def_takeaway"] - A["def_takeaway"]) * 10.0,
            def_epa_diff=(H["def_epa"] - A["def_epa"]) * 5.0,
        )
        t1 = t1_features(H, A)
        qbh = qb_prior(per_qb, mon["hq"], 2026, week_num)
        qba = qb_prior(per_qb, mon["aq"], 2026, week_num)
        qb_pass = (qbh["pass_epa"] - qba["pass_epa"]) * 2.0
        gd = date.fromisoformat(r["date"])
        if g.startswith("2026_13_"):
            prev = {}
            for row in schedule:
                yy, ww, aw2, hm2 = row["game"].split("_")
                if yy != "2026" or int(ww) >= 13:
                    continue
                dd = date.fromisoformat(row["date"])
                prev[hm2] = max(prev.get(hm2, dd), dd)
                prev[aw2] = max(prev.get(aw2, dd), dd)
            rest_diff = ((gd - prev[home]).days - (gd - prev[away]).days) / 7.0
        else:
            rest_diff = ((gd - last_date[home]).days - (gd - last_date[away]).days) / 7.0
        line, hp, ap = quote(r["line"], r["hp"], r["ap"])
        old, oh, oa = quote(r["early"], r["ehp"], r["eap"])
        shift = line - old
        juice = tilt(hp, ap) - tilt(oh, oa)
        trench_avg = (trench["ol_pass_epa_diff"] + trench["ol_rush_epa_diff"]
                      + trench["def_epa_diff"]) / 3.0
        t2 = dict(
            t2_move_trench=shift * trench_avg,
            t2_move_qb=shift * qb_pass,
            t2_move_rest=shift * rest_diff,
            t2_juice_trench=juice * trench_avg,
            t2_move_joint=shift * (trench_avg + qb_pass + rest_diff) / 3.0,
        )
        passed = dict(
            trenches=all(close(trench[k], f[k]) for k in FEATURE_BLOCKS["trenches"]),
            disruption=all(close(t1[k], f[k]) for k in FEATURE_BLOCKS["disruption"]),
            agreement=all(close(t2[k], f[k]) for k in FEATURE_BLOCKS["agreement"]),
            rest_diff=close(rest_diff, f["rest_diff"]),
            qb_pass_epa_diff=close(qb_pass, f["qb_pass_epa_diff"]),
        )
        per_game[g] = passed
        for k, v in passed.items():
            checks.setdefault(k, []).append(v)
    out = dict(
        version="ats37-week14-locked-feature-reproduction-1.0",
        warning="Reproduction check only. Research only. NO BET.",
        weeks=["2026_13", "2026_14"], game_count=len(games) + len(checkpoint),
        weeks_game_counts={"2026_13": len(checkpoint), "2026_14": len(games)},
        checks={k: all(v) for k, v in checks.items()},
        games=per_game,
        all_passed=all(all(v) for v in checks.values()) and len(games) + len(checkpoint) > 0,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("weeks", "weeks_game_counts", "game_count", "checks", "all_passed")},
                     indent=2, sort_keys=True))
    if not out["all_passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
