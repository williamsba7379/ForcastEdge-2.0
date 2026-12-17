#!/usr/bin/env python3
"""Independently reproduce the 578/894 B-FO Select result with the pinned rule.

Research only. NO BET. No production, frozen-pick, KILLA B, or official-pick
state is read or written.

This script rebuilds the Wednesday 11:00 America/New_York graded cohort from
raw cached nflverse inputs and the archived Wednesday weather cache. It derives
the 894-game graded cohort directly from raw game scores and prior-game
eligibility, runs the exact calibrated B-FO engine, and applies the pinned
Matchup & Rest Guard rule directly from the first-order matchup and rest
contributions. It does not read the Research 2.3 candidate-rule code or the
Research 2.1 result summary to compute the result.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))
sys.path.insert(0, str(REPO_ROOT / "research" / "selective-cohort-2.1"))

import analyze_selective_cohort as r21  # noqa: E402
import audit_first_order  # noqa: E402
import audit_spec  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
from audit_core import parse_utc  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402
from audit_predict import predict_three_models  # noqa: E402
from model_b_research2 import COMPLETION_BUFFER_MINUTES, game_kickoff  # noqa: E402

RULE_ID = "matchup_rest_guard"
RULE_THRESHOLD_POINTS = 1.5
RULE_DEFINITION = (
    "On B-FO disagreement games, use the B-FO pick only when abs(matchup contribution) "
    ">= 1.5 points, the matchup contribution sign matches the override direction, and "
    "the rest contribution is zero or matches the override direction; otherwise keep "
    "Model B. On games where B and B-FO agree, the pick is unchanged."
)
DEV_SEASONS = (2023, 2024, 2025)
LATER_SEASON = 2026


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def derive_graded_cohort(games: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Derive the 894-game graded cohort from raw games without Research 2.0 outputs."""
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    by_season: Dict[int, List[Dict[str, Any]]] = collections.defaultdict(list)
    for game in completed:
        by_season[int(game["season"])].append(game)
    graded: List[Dict[str, Any]] = []
    skipped = ties = 0
    for game in completed:
        kickoff = game_kickoff(game)
        cutoff = kickoff - dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES)
        prior = [g for g in by_season[int(game["season"])] if game_kickoff(g) < cutoff]
        home_prior = sum(1 for g in prior if game["home"] in (g["home"], g["away"]))
        away_prior = sum(1 for g in prior if game["away"] in (g["home"], g["away"]))
        if home_prior < 2 or away_prior < 2:
            skipped += 1
            continue
        if float(game["home_score"]) == float(game["away_score"]):
            ties += 1
            continue
        graded.append(game)
    graded.sort(key=lambda g: (int(g["season"]), int(g["week"]), g["date"], str(g["game_id"])))
    return graded, {
        "completed_games": len(completed),
        "skipped_insufficient_history": skipped,
        "ties_excluded": ties,
        "graded_games": len(graded),
    }


def apply_pinned_rule(
    baseline_pick: str,
    b_fo_pick: str,
    baseline_margin: float,
    b_fo_margin: float,
    matchup: float,
    rest: float,
) -> Tuple[str, bool]:
    """Return (selected pick, used_b_fo) under the pinned Matchup & Rest Guard."""
    if baseline_pick == b_fo_pick:
        return baseline_pick, False
    override_delta = float(b_fo_margin) - float(baseline_margin)
    direction = sign(override_delta)
    matchup_ok = abs(float(matchup)) >= RULE_THRESHOLD_POINTS - 1e-9 and sign(float(matchup)) == direction
    rest_opposes = abs(float(rest)) > 1e-12 and sign(float(rest)) == -direction
    use_b_fo = bool(matchup_ok and not rest_opposes)
    return (b_fo_pick if use_b_fo else baseline_pick), use_b_fo


def evaluate(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    baseline_correct = rule_correct = b_fo_correct = 0
    disagreements = overrides = beneficial = harmful = 0
    for row in rows:
        baseline_correct += int(row["baseline_pick"] == row["actual_winner"])
        b_fo_correct += int(row["b_fo_pick"] == row["actual_winner"])
        rule_correct += int(row["rule_pick"] == row["actual_winner"])
        if row["disagreement"]:
            disagreements += 1
            if row["used_b_fo"]:
                overrides += 1
                beneficial += int(row["b_fo_pick"] == row["actual_winner"])
                harmful += int(row["baseline_pick"] == row["actual_winner"])
    n = len(rows)
    return {
        "graded": n,
        "baseline_correct": baseline_correct,
        "baseline_accuracy_pct": round(100.0 * baseline_correct / n, 3) if n else None,
        "b_fo_correct": b_fo_correct,
        "b_fo_accuracy_pct": round(100.0 * b_fo_correct / n, 3) if n else None,
        "rule_correct": rule_correct,
        "rule_accuracy_pct": round(100.0 * rule_correct / n, 3) if n else None,
        "delta_correct": rule_correct - baseline_correct,
        "disagreements": disagreements,
        "overrides_selected": overrides,
        "beneficial_selected": beneficial,
        "harmful_selected": harmful,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=REPO_ROOT.parent / "modelb_work" / "cache_r2")
    parser.add_argument("--weather-cache", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)

    cache_dir = args.cache_dir.resolve()
    weather_path = (args.weather_cache or (cache_dir / "weather_wednesday_1100et.json")).resolve()
    calibration_path = REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json"
    audit_spec.load_calibration(calibration_path)
    audit_first_order.validate_pregame_evidence = r21.validate_wednesday_evidence

    games = r21.load_research_games(cache_dir)
    graded_games, cohort_counts = derive_graded_cohort(games)
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    weather_doc = json.loads(weather_path.read_text(encoding="utf-8"))
    team_stats = prep.load_team_stats(cache_dir, r21.SEASONS)
    player_stats = prep.load_player_stats(cache_dir, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, r21.SEASONS)
    injuries = prep.load_injuries(cache_dir, r21.SEASONS)

    rows: List[Dict[str, Any]] = []
    timestamp_errors: List[str] = []
    causal_violations = 0
    forbidden_keys = 0
    for game in graded_games:
        rec = r21.build_wednesday_features(
            game, completed, weather_doc, team_stats, player_stats, snap_counts, injuries
        )
        forbidden_keys += len(find_forbidden_keys(rec))
        try:
            r21.validate_wednesday_evidence(rec)
        except Exception as exc:  # fail closed and report
            timestamp_errors.append(str(exc))
        pred = predict_three_models(rec)
        if pred.get("status") != "PREDICTED":
            raise RuntimeError(f"{game['game_id']}: prediction status {pred.get('status')}")
        causal_violations += len((pred.get("causal_audit") or {}).get("violations") or [])
        hs, as_ = float(game["home_score"]), float(game["away_score"])
        actual_winner = game["home"] if hs > as_ else game["away"]
        baseline = pred["baseline"]
        b_fo = pred["b_fo"]
        fo = pred["adjustments"]["first_order"]
        rule_pick, used_b_fo = apply_pinned_rule(
            baseline["pick"], b_fo["pick"], baseline["predicted_margin"], b_fo["predicted_margin"],
            fo["matchup"], fo["rest"],
        )
        rows.append({
            "game_id": str(game["game_id"]),
            "season": int(game["season"]),
            "week": int(game["week"]),
            "kickoff_utc": game["date"],
            "home": game["home"],
            "away": game["away"],
            "actual_winner": actual_winner,
            "baseline_margin": float(baseline["predicted_margin"]),
            "baseline_pick": baseline["pick"],
            "b_fo_margin": float(b_fo["predicted_margin"]),
            "b_fo_pick": b_fo["pick"],
            "matchup_contribution": float(fo["matchup"]),
            "rest_contribution": float(fo["rest"]),
            "disagreement": baseline["pick"] != b_fo["pick"],
            "rule_pick": rule_pick,
            "used_b_fo": used_b_fo,
        })

    all_result = evaluate(rows)
    dev_rows = [r for r in rows if r["season"] in DEV_SEASONS]
    later_rows = [r for r in rows if r["season"] == LATER_SEASON]
    by_season = {}
    for season in sorted({r["season"] for r in rows}):
        season_rows = [r for r in rows if r["season"] == season]
        by_season[str(season)] = evaluate(season_rows)

    checks = {
        "graded_games_894": all_result["graded"] == 894,
        "baseline_568": all_result["baseline_correct"] == 568,
        "rule_578": all_result["rule_correct"] == 578,
        "delta_plus_10": all_result["delta_correct"] == 10,
        "disagreements_60": all_result["disagreements"] == 60,
        "overrides_40": all_result["overrides_selected"] == 40,
        "beneficial_25": all_result["beneficial_selected"] == 25,
        "harmful_15": all_result["harmful_selected"] == 15,
        "development_2023_2025_459_of_719": (
            len(dev_rows) == 719 and evaluate(dev_rows)["baseline_correct"] == 453
            and evaluate(dev_rows)["rule_correct"] == 459
            and evaluate(dev_rows)["delta_correct"] == 6
            and evaluate(dev_rows)["overrides_selected"] == 34
            and evaluate(dev_rows)["beneficial_selected"] == 20
            and evaluate(dev_rows)["harmful_selected"] == 14
        ),
        "later_2026_119_of_175": (
            len(later_rows) == 175 and evaluate(later_rows)["baseline_correct"] == 115
            and evaluate(later_rows)["rule_correct"] == 119
            and evaluate(later_rows)["delta_correct"] == 4
            and evaluate(later_rows)["overrides_selected"] == 6
            and evaluate(later_rows)["beneficial_selected"] == 5
            and evaluate(later_rows)["harmful_selected"] == 1
        ),
        "timestamp_errors_0": len(timestamp_errors) == 0,
        "causal_violations_0": causal_violations == 0,
        "forbidden_outcome_or_market_keys_0": forbidden_keys == 0,
        "rule_not_retuned": RULE_ID == "matchup_rest_guard" and RULE_THRESHOLD_POINTS == 1.5,
    }
    published_cross_check: Dict[str, Any] = {"checked": False}
    r21_results_path = REPO_ROOT / "research" / "selective-cohort-2.1" / "selective_cohort_results.json"
    r23_summary_path = REPO_ROOT / "research" / "causal-factor-attribution-2.3" / "summary.json"
    if r21_results_path.exists() and r23_summary_path.exists():
        r21_results = json.loads(r21_results_path.read_text(encoding="utf-8"))
        r23_summary = json.loads(r23_summary_path.read_text(encoding="utf-8"))
        published_rule = next(
            (r for r in r23_summary.get("candidate_rules", {}).get("rules", []) if r.get("rule_id") == RULE_ID),
            None,
        )
        published_cross_check = {
            "checked": True,
            "r21_baseline_correct": r21_results["standard"]["full"]["b"]["correct"],
            "r21_baseline_n": r21_results["standard"]["full"]["b"]["n"],
            "r23_rule_correct": published_rule["all_894"]["rule_correct"] if published_rule else None,
            "r23_rule_graded": published_rule["all_894"]["graded"] if published_rule else None,
            "matches": bool(
                published_rule
                and r21_results["standard"]["full"]["b"]["correct"] == all_result["baseline_correct"]
                and r21_results["standard"]["full"]["b"]["n"] == all_result["graded"]
                and published_rule["all_894"]["rule_correct"] == all_result["rule_correct"]
                and published_rule["all_894"]["graded"] == all_result["graded"]
            ),
        }
        checks["published_cross_check_matches"] = published_cross_check["matches"]

    result = {
        "analysis": "Independent reproduction of B-FO Select 578/894 with pinned Matchup & Rest Guard",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule_id": RULE_ID,
        "rule_definition": RULE_DEFINITION,
        "threshold_points": RULE_THRESHOLD_POINTS,
        "cohort": cohort_counts,
        "results": all_result,
        "development_2023_2025": evaluate(dev_rows),
        "later_2026_check": evaluate(later_rows),
        "by_season": by_season,
        "checks": checks,
        "all_checks_passed": all(checks.values()),
        "published_cross_check": published_cross_check,
        "provenance": {
            "calibration_pin_sha256": audit_spec.CALIBRATION_PIN_SHA256,
            "calibration_verified": True,
            "input_manifest_sha256": sha256_file(cache_dir / "input_manifest.json"),
            "weather_cache_sha256": sha256_file(weather_path),
            "weather_model": r21.WEATHER_MODEL,
            "source_script": str(Path(__file__).resolve().relative_to(REPO_ROOT)),
            "cohort_derivation": "raw games.csv.gz scores and standard prior-game eligibility; no Research 2.0 output files read",
        },
    }
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "rule_id": RULE_ID,
        "threshold_points": RULE_THRESHOLD_POINTS,
        "cohort": cohort_counts,
        "baseline_correct": all_result["baseline_correct"],
        "rule_correct": all_result["rule_correct"],
        "delta_correct": all_result["delta_correct"],
        "graded": all_result["graded"],
        "disagreements": all_result["disagreements"],
        "overrides_selected": all_result["overrides_selected"],
        "beneficial_selected": all_result["beneficial_selected"],
        "harmful_selected": all_result["harmful_selected"],
        "development_2023_2025": {
            "graded": len(dev_rows), "baseline_correct": evaluate(dev_rows)["baseline_correct"],
            "rule_correct": evaluate(dev_rows)["rule_correct"], "delta_correct": evaluate(dev_rows)["delta_correct"],
        },
        "later_2026_check": {
            "graded": len(later_rows), "baseline_correct": evaluate(later_rows)["baseline_correct"],
            "rule_correct": evaluate(later_rows)["rule_correct"], "delta_correct": evaluate(later_rows)["delta_correct"],
        },
        "all_checks_passed": all(checks.values()),
        "failed_checks": [k for k, v in checks.items() if not v],
    }, indent=2, sort_keys=True))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
