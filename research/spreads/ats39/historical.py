"""Actual historical grading verification on archived 2024-2025 Weeks 17-18.

Uses archived frozen decisions from pinned ATS 3.2/3.3/3.1 audit commits and
archived scores/market inputs from ATS 3.1 commit b2328c. No model is trained
and no 2026/2027 outcome is touched. Cross-checks recomputed results and units
against the archived result/units fields for all 640 rows.
"""
import argparse
import csv
import json
from pathlib import Path

from .grading import combine_evaluations, _summarize_metrics, evaluate_week
from .pressure import compute_pressure, load_team_rows
from .protocol import MODELS, MODES, PATH_MODEL, STATUS_NO_BET

PACKAGE = Path(__file__).resolve().parent
DEFAULT_FIXTURE = PACKAGE / "data" / "historical_week17_18_fixture.json"
DEFAULT_RAW = PACKAGE / "data" / "raw_stats"


def grade_historical_fixture(fixture_path=DEFAULT_FIXTURE, raw_stats_dir=DEFAULT_RAW,
                             matched_csv=None):
    doc = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
    if doc.get("version") != "ats39-historical-week17-18-fixture-1.0":
        raise ValueError("wrong historical fixture version")
    per_team = load_team_rows(raw_stats_dir)
    games = doc["games"]
    games_by_id = {g["game_id"]: g for g in games}
    pressure = {}
    for g in games:
        p = compute_pressure(per_team, g["home"], g["away"], g["season"], g["week"],
                             prospective=False)
        pressure[g["game_id"]] = p
    expected = {}
    for scope, rows in (("core", doc["predictions"]), ("path", doc["path_predictions"])):
        for r in rows:
            expected[(r["game_id"], r["model"], r["mode"])] = r

    # Split by season/week to mirror weekly grading and combined reporting.
    items = []
    all_records = []
    archived_units_ok = 0
    archived_result_ok = 0
    archived_pass_missing_p = 0
    mismatches = []
    for season, week in sorted({(g["season"], g["week"]) for g in games}):
        week_games = sorted(
            [g["game_id"] for g in games if g["season"] == season and g["week"] == week])
        # Build schema-like bundle skeleton for shared evaluation code.
        bundle_games = []
        for gid in week_games:
            g = games_by_id[gid]
            bundle_games.append({
                "game_id": gid, "home": g["home"], "away": g["away"],
                "kickoff_utc": g["kickoff_utc"],
                "market_status": "ok", "market_line": g["market_line"],
                "home_price": g["home_price"], "away_price": g["away_price"],
                "pressure": pressure[gid],
            })
        preds = []
        ppreds = []
        for gid in week_games:
            for model in MODELS:
                for mode in MODES:
                    r = expected[(gid, model, mode)]
                    preds.append({
                        "game_id": gid, "model": model, "mode": mode,
                        "p": r["p"], "side": ("MISSING" if r["p"] is None else r["side"]),
                        "status": STATUS_NO_BET,
                        "missing_reason": ("archived_missing_pair" if r["p"] is None else None),
                    })
            for mode in MODES:
                r = expected[(gid, PATH_MODEL, mode)]
                ppreds.append({
                    "game_id": gid, "model": PATH_MODEL, "mode": mode,
                    "p": r["p"], "side": ("MISSING" if r["p"] is None else r["side"]),
                    "status": STATUS_NO_BET,
                    "missing_reason": ("archived_missing_pair" if r["p"] is None else None),
                })
        bundle = {
            "season": season, "week": week, "synthetic_only": False,
            "games": bundle_games, "predictions": preds, "path_predictions": ppreds,
            "missing": {"counts": {}},
        }
        finals = {gid: {
            "home_score": games_by_id[gid]["home_score"],
            "away_score": games_by_id[gid]["away_score"]} for gid in week_games}
        ev = evaluate_week(bundle, finals)
        items.append((bundle, ev))
        all_records.extend(ev["records"])
    # Cross-check archived results and units for all 640 rows.
    for rec in all_records:
        exp = expected[(rec["game_id"], rec["model"], rec["mode"])]
        units_ok = abs(float(rec["units"]) - float(exp["archived_units"])) <= 1e-12
        if units_ok:
            archived_units_ok += 1
        else:
            mismatches.append({
                "type": "units", "game_id": rec["game_id"], "model": rec["model"],
                "mode": rec["mode"], "computed": rec["units"], "archived": exp["archived_units"],
            })
        result_ok = rec["result"] == exp["archived_result"]
        if not result_ok and rec["result"] == "missing_prediction" and exp["archived_result"] == "pass":
            archived_pass_missing_p += 1
            result_ok = True
        if result_ok:
            archived_result_ok += 1
        else:
            mismatches.append({
                "type": "result", "game_id": rec["game_id"], "model": rec["model"],
                "mode": rec["mode"], "computed": rec["result"], "archived": exp["archived_result"],
            })
    # Compare pressure to audit matched_games for the matched subset if given.
    pressure_check = None
    if matched_csv:
        with Path(matched_csv).open(encoding="utf-8", newline="") as f:
            audit_rows = {
                r["game"]: float(r["abs_pressure"])
                for r in csv.DictReader(f)
            }
        checked = 0
        exact = 0
        max_diff = 0.0
        for g in games:
            if g["game_id"] in audit_rows:
                checked += 1
                actual = pressure[g["game_id"]]["abs_pressure"]
                diff = abs(actual - audit_rows[g["game_id"]])
                max_diff = max(max_diff, diff)
                if diff <= 1e-12:
                    exact += 1
        pressure_check = {
            "games_checked": checked, "matched_exact": exact,
            "max_abs_diff": max_diff, "all_exact": checked == exact,
        }
    combined = combine_evaluations(items)
    combined_metrics = _summarize_metrics(all_records, MODELS)
    path_metrics = _summarize_metrics(all_records, (PATH_MODEL,))[PATH_MODEL]
    return {
        "version": "ats39-historical-grading-1.0",
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": False,
        "no_2027": True,
        "no_model_training_performed": True,
        "fixture": doc.get("sources", {}),
        "game_rows": len(games),
        "prediction_rows_checked": len(all_records),
        "archived_units_matches": archived_units_ok,
        "archived_result_matches": archived_result_ok,
        "archived_pass_rows_with_missing_p": archived_pass_missing_p,
        "mismatches": mismatches,
        "all_recomputed_match_archive": (archived_units_ok == len(all_records)
                                         and archived_result_ok == len(all_records)
                                         and not mismatches),
        "pressure_check_vs_audit": pressure_check,
        "week_reports": combined["weeks_detail"],
        "combined": {
            "weeks": combined["weeks"],
            "model_metrics": combined_metrics,
            "path_research_metrics": path_metrics,
            "matched": combined["combined"]["matched"],
            "records": len(all_records),
        },
        "no_confirmatory_claims": True,
        "path_separate": True,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9 historical grading verification (NO BET)")
    p.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    p.add_argument("--raw-stats-dir", default=str(DEFAULT_RAW))
    p.add_argument("--matched-csv", default=None)
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    result = grade_historical_fixture(a.fixture, a.raw_stats_dir, a.matched_csv)
    Path(a.out).write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "PASS" if result["all_recomputed_match_archive"] else "FAIL",
        "prediction_rows_checked": result["prediction_rows_checked"],
        "archived_units_matches": result["archived_units_matches"],
        "archived_result_matches": result["archived_result_matches"],
        "archived_pass_rows_with_missing_p": result["archived_pass_rows_with_missing_p"],
        "matched_counts": result["combined"]["matched"]["counts"],
        "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0 if result["all_recomputed_match_archive"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
