#!/usr/bin/env python3
"""Chronological walk-forward regression and Lawrence-vs-Ewers scenarios.

Research only. NO BET. Preserves official Model B, frozen predictions, KILLA B,
and all production state. Free, authenticated 2023-2026 data only.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import math
from collections import defaultdict
from pathlib import Path

from injury_triage import assess, assess_team_qbs
from qb_adjustment import (
    ALL_FEATURES,
    CONTEXT_FEATURES,
    MIN_ADJ_DROPBACKS,
    QB_FEATURES,
    baseline_feature_row,
    clamp,
    existing_cqb_adjustment,
    feature_row,
    fit_ols,
    metrics,
    new_adjustment_from_model,
    parse_utc,
    predict_ols,
)

PKG = Path(__file__).resolve().parents[1]
DATA = PKG / "data"
LOGS = PKG / "logs"
FREEZE = dt.datetime(2026, 12, 16, 16, 0, tzinfo=dt.timezone.utc)
GAME_ID = "2026_15_JAX_HOU"
JAX = "JAX"
HOU = "HOU"
LAWRENCE_ID = "00-0036971"
EWERS_ID = "00-0040234"
LAWRENCE = "Trevor Lawrence"
EWERS = "Quinn Ewers"
K_PASS = 100.0
K_RUSH = 40.0
K_SACK = 100.0


def load_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def as_float(row: dict, key: str) -> float:
    value = row.get(key, "")
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def prepare_numeric(rows: list[dict]) -> list[dict]:
    numeric = set(ALL_FEATURES + ["points_for", "points_against", "margin", "home", "qb_changed",
                                  "new_eligible", "c_qb_eligible", "c_qb_adjustment",
                                  "baseline_pass_epa_shrunk", "baseline_rush_epa_shrunk",
                                  "baseline_sack_rate_shrunk", "baseline_team_changed",
                                  "baseline_pass_epa_x_changed"])
    out = []
    for r in rows:
        item = dict(r)
        for k in numeric:
            if k in item:
                item[k] = as_float(item, k)
        item["kickoff"] = parse_utc(item["kickoff_utc"])
        item["season"] = int(item["season"])
        item["week"] = int(item["week"])
        out.append(item)
    out.sort(key=lambda r: (r["kickoff"], r["game_id"], r["team"]))
    return out


def fit_and_log(rows: list[dict], feature_names: list[str], target: str = "points_for") -> dict:
    return fit_ols(rows, feature_names, target)


def clean_model(model: dict) -> dict:
    return {
        "n": model["n"],
        "p": model["p"],
        "r2": round(model["r2"], 6),
        "rmse_in_sample": round(model["rmse_in_sample"], 6),
        "sigma": round(model["sigma"], 6),
        "coefficients": [
            {
                "term": model["names"][i],
                "coefficient": round(model["beta"][i], 6),
                "std_error": round(model["se"][i], 6),
                "t_stat": round(model["t"][i], 4),
                "p_normal_approx": round(model["p_value_two_sided_normal_approx"][i], 6),
            }
            for i in range(len(model["names"]))
        ],
    }


def walk_forward(rows: list[dict]) -> tuple[dict, list[dict], dict, dict]:
    # Out-of-sample starts in 2024 Week 1; every fit uses only earlier weeks strictly before target week.
    groups: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["season"], r["week"])].append(r)
    oos_rows: list[dict] = []
    weekly_models: list[dict] = []
    for key in sorted(groups):
        season, week = key
        if season < 2024:
            continue
        target_rows = groups[key]
        week_start = min(r["kickoff"] for r in target_rows)
        train_rows = [r for r in rows if r["kickoff"] < week_start]
        if len(train_rows) < 60:
            continue
        context_model = fit_and_log(train_rows, CONTEXT_FEATURES)
        full_model = fit_and_log(train_rows, ALL_FEATURES)
        weekly_models.append({
            "season": season,
            "week": week,
            "week_start_utc": week_start.isoformat().replace("+00:00", "Z"),
            "train_rows": len(train_rows),
            "context_model": clean_model(context_model),
            "full_model": clean_model(full_model),
        })
        for r in target_rows:
            base_pred = predict_ols(context_model, r)
            full_pred = predict_ols(full_model, r)
            new_adj_info = new_adjustment_from_model(full_model, r)
            new_adj = new_adj_info["points"] if int(r["qb_changed"]) else 0.0
            c_adj = float(r["c_qb_adjustment"]) if int(r["qb_changed"]) and int(r["c_qb_eligible"]) else 0.0
            # If the model is eligible but not a QB change, force zero adjustment.
            if not int(r["qb_changed"]):
                new_adj = 0.0
                c_adj = 0.0
            oos_rows.append({
                "season": season,
                "week": week,
                "game_id": r["game_id"],
                "team": r["team"],
                "opponent": r["opponent"],
                "kickoff_utc": r["kickoff_utc"],
                "points_for": r["points_for"],
                "qb_changed": int(r["qb_changed"]),
                "new_eligible": int(r["new_eligible"]) if int(r["qb_changed"]) else 0,
                "c_qb_eligible": int(r["c_qb_eligible"]) if int(r["qb_changed"]) else 0,
                "context_pred": round(base_pred, 6),
                "full_model_pred": round(full_pred, 6),
                "baseline_pred": round(base_pred, 6),
                "new_adjustment_raw": new_adj_info["raw_points"],
                "new_adjustment": new_adj,
                "c_qb_adjustment": c_adj,
                "new_pred": round(base_pred + new_adj, 6),
                "c_qb_pred": round(base_pred + c_adj, 6),
                "new_error": round(base_pred + new_adj - float(r["points_for"]), 6),
                "c_qb_error": round(base_pred + c_adj - float(r["points_for"]), 6),
                "base_error": round(base_pred - float(r["points_for"]), 6),
            })

    events = [r for r in oos_rows if r["qb_changed"]]
    common = [r for r in events if r["new_eligible"] and r["c_qb_eligible"]]
    new_eligible_events = [r for r in events if r["new_eligible"]]
    c_eligible_events = [r for r in events if r["c_qb_eligible"]]

    def summarize(rows_: list[dict], label: str) -> dict:
        return {
            "label": label,
            "n": len(rows_),
            "base_context": metrics(rows_, "context_pred"),
            "existing_c_qb": metrics(rows_, "c_qb_pred"),
            "new_cross_team_adjustment": metrics(rows_, "new_pred"),
            "mean_new_adjustment": round(sum(r["new_adjustment"] for r in rows_) / len(rows_), 4) if rows_ else None,
            "mean_c_qb_adjustment": round(sum(r["c_qb_adjustment"] for r in rows_) / len(rows_), 4) if rows_ else None,
            "mean_residual_actual_minus_base": round(sum(float(r["points_for"]) - r["context_pred"] for r in rows_) / len(rows_), 4) if rows_ else None,
        }

    by_season = []
    for season in (2024, 2025, 2026):
        season_events = [r for r in events if r["season"] == season]
        season_common = [r for r in common if r["season"] == season]
        by_season.append({
            "season": season,
            "all_team_games": summarize([r for r in oos_rows if r["season"] == season], f"{season} all team-games"),
            "qb_change_events": summarize(season_events, f"{season} QB change events"),
            "common_eligible_events": summarize(season_common, f"{season} common eligible events"),
        })

    backtest = {
        "status": "CHRONOLOGICAL_WALK_FORWARD_COMPLETE",
        "research_only": True,
        "wager": "NO BET",
        "design": {
            "train": "Expanding window of all completed team-games strictly before the target week's first kickoff.",
            "out_of_sample": "2024 Week 1 through 2026 Week 14; weekly refit with no future data.",
            "target": "Team points scored in the game.",
            "context_model_features": CONTEXT_FEATURES,
            "new_model_features": ALL_FEATURES,
            "new_adjustment": "Difference in predicted team points between the replacement QB and the team's baseline QB, using prior cross-team QB history shrunk toward league mean; capped at +/-3 points; zero unless the starter changed and both QBs have >=24 prior dropbacks.",
            "existing_c_qb_formula": "Same-team prior AYA difference * 0.35, 80 same-team attempt minimum for both QBs, capped +/-3; exact existing formula.",
            "event_definition": "Listed game starter differs from the team's previous game starter (or prior-season mode starter in Week 1).",
        },
        "coverage": {
            "out_of_sample_team_games": len(oos_rows),
            "qb_change_team_game_events": len(events),
            "new_model_eligible_events": len(new_eligible_events),
            "existing_c_qb_eligible_events": len(c_eligible_events),
            "common_eligible_events": len(common),
            "new_model_coverage_pct_of_events": round(100 * len(new_eligible_events) / len(events), 2) if events else None,
            "existing_c_qb_coverage_pct_of_events": round(100 * len(c_eligible_events) / len(events), 2) if events else None,
        },
        "metrics": {
            "all_out_of_sample_team_games": summarize(oos_rows, "all out-of-sample team-games"),
            "all_qb_change_events": summarize(events, "all QB change events (ineligible methods receive zero adjustment)"),
            "new_model_eligible_events": summarize(new_eligible_events, "new model eligible QB change events"),
            "existing_c_qb_eligible_events": summarize(c_eligible_events, "existing C-QB eligible QB change events"),
            "common_eligible_events": summarize(common, "common eligible QB change events"),
        },
        "by_season": by_season,
        "limitations": [
            "Observational backtest; QB changes are not randomized and can correlate with injuries, opponent, and roster context.",
            "Team points regression is a research model, not a calibrated betting model; no market line or win probability is inferred.",
            "The existing C-QB comparison uses its exact 80 same-team attempt gate; cross-team backups are more often blocked by that gate.",
            "Sample sizes for common eligible events are modest; report uncertainty and do not promote to production.",
        ],
    }
    return backtest, oos_rows, {"weekly_models": weekly_models}, {"events": all_rows_for_output(events)}


def all_rows_for_output(rows: list[dict]) -> list[dict]:
    keys = ["season", "week", "game_id", "team", "opponent", "kickoff_utc", "points_for",
            "qb_changed", "new_eligible", "c_qb_eligible", "context_pred", "new_adjustment",
            "c_qb_adjustment", "new_pred", "c_qb_pred", "base_error", "new_error", "c_qb_error"]
    return [{k: r.get(k) for k in keys} for r in rows]


def profile_at_freeze(qb_rows: list[dict], player_id: str, team: str, kickoff: dt.datetime) -> dict:
    """Recompute pregame QB features at freeze from committed QB game-level CSV."""
    prior_all = [r for r in qb_rows if parse_utc(r["kickoff_utc"]) < kickoff]
    # League baseline from all prior QB rows.
    db_all = sum(int(r["attempts"]) + int(r["sacks_suffered"]) for r in prior_all)
    carries_all = sum(int(r["carries"]) for r in prior_all)
    league_pass = sum(float(r["passing_epa"]) for r in prior_all) / db_all if db_all else 0.0
    league_rush = sum(float(r["rushing_epa"]) for r in prior_all) / carries_all if carries_all else 0.0
    league_sack = sum(int(r["sacks_suffered"]) for r in prior_all) / db_all if db_all else 0.0
    prior = [r for r in prior_all if r["player_id"] == player_id]
    db = sum(int(r["attempts"]) + int(r["sacks_suffered"]) for r in prior)
    attempts = sum(int(r["attempts"]) for r in prior)
    carries = sum(int(r["carries"]) for r in prior)
    sacks = sum(int(r["sacks_suffered"]) for r in prior)
    pass_epa = sum(float(r["passing_epa"]) for r in prior)
    rush_epa = sum(float(r["rushing_epa"]) for r in prior)
    current_season = max((int(r["season"]) for r in prior), default=2026)
    prev_season_teams = {r["team"] for r in prior if int(r["season"]) < current_season}
    if prev_season_teams:
        changed = 1 if team not in prev_season_teams else 0
    else:
        changed = 1 if prior and prior[-1]["team"] != team else 0
    pass_shrunk = (pass_epa + K_PASS * league_pass) / (db + K_PASS)
    rush_shrunk = (rush_epa + K_RUSH * league_rush) / (carries + K_RUSH)
    sack_shrunk = (sacks + K_SACK * league_sack) / (db + K_SACK)
    same_team = [r for r in prior if r["team"] == team]
    same_att = sum(int(r["attempts"]) for r in same_team)
    if same_att:
        aya = sum(int(r["passing_yards"]) + 20 * int(r["passing_tds"]) - 45 * int(r["passing_interceptions"])
                  for r in same_team) / same_att
    else:
        aya = None
    all_att = sum(int(r["attempts"]) for r in prior)
    if all_att:
        cross_aya = sum(int(r["passing_yards"]) + 20 * int(r["passing_tds"]) - 45 * int(r["passing_interceptions"])
                        for r in prior) / all_att
    else:
        cross_aya = None
    return {
        "player_id": player_id,
        "prior_games": len(prior),
        "prior_dropbacks": float(db),
        "prior_attempts": float(attempts),
        "prior_carries": float(carries),
        "prior_sacks": float(sacks),
        "prior_passing_epa": round(pass_epa, 6),
        "prior_rushing_epa": round(rush_epa, 6),
        "pass_epa_raw_per_db": round(pass_epa / db, 6) if db else None,
        "rush_epa_raw_per_carry": round(rush_epa / carries, 6) if carries else None,
        "pass_epa_pdb_shrunk": round(pass_shrunk, 6),
        "rush_epa_pc_shrunk": round(rush_shrunk, 6),
        "sack_rate_shrunk": round(sack_shrunk, 6),
        "team_changed": changed,
        "prior_teams": sorted({r["team"] for r in prior}),
        "same_team_attempts": float(same_att),
        "same_team_aya": round(aya, 6) if aya is not None else None,
        "cross_team_attempts": float(all_att),
        "cross_team_aya": round(cross_aya, 6) if cross_aya is not None else None,
        "league_pass_epa_pdb": round(league_pass, 6),
        "league_rush_epa_pc": round(league_rush, 6),
        "league_sack_rate": round(league_sack, 6),
    }


def build_scenario_row(player_id: str, prof: dict, row: dict, prefix: str) -> dict:
    return {
        f"{prefix}_pass_epa_shrunk": prof["pass_epa_pdb_shrunk"],
        f"{prefix}_rush_epa_shrunk": prof["rush_epa_pc_shrunk"],
        f"{prefix}_sack_rate_shrunk": prof["sack_rate_shrunk"],
        f"{prefix}_team_changed": prof["team_changed"],
        f"{prefix}_pass_epa_x_changed": round(prof["pass_epa_pdb_shrunk"] * prof["team_changed"], 6),
    }


def scenarios(team_rows: list[dict], qb_rows: list[dict], final_model: dict) -> dict:
    # Target context for JAX @ HOU from historical data before freeze (no future data).
    prior_tg = [r for r in team_rows if r["kickoff"] < FREEZE]
    # JAX team offense prior points relative and HOU defense prior points relative from all prior team-games.
    jax_rows = [r for r in prior_tg if r["team"] == JAX]
    hou_def_rows = [r for r in prior_tg if r["opponent"] == HOU]
    league_avg = sum(float(r["points_for"]) for r in prior_tg) / len(prior_tg)
    team_off = (sum(float(r["points_for"]) for r in jax_rows) / len(jax_rows) - league_avg) if jax_rows else 0.0
    opp_def = (sum(float(r["points_against"]) for r in hou_def_rows) / len(hou_def_rows) - league_avg) if hou_def_rows else 0.0
    # Opponent pass EPA allowed relative from prior QB rows facing HOU.
    hou_qb_faced = [r for r in qb_rows if r["opponent"] == HOU and parse_utc(r["kickoff_utc"]) < FREEZE]
    db = sum(int(r["attempts"]) + int(r["sacks_suffered"]) for r in hou_qb_faced)
    epa = sum(float(r["passing_epa"]) for r in hou_qb_faced)
    league_pass = sum(float(r["passing_epa"]) for r in qb_rows if parse_utc(r["kickoff_utc"]) < FREEZE) / max(
        1, sum(int(r["attempts"]) + int(r["sacks_suffered"]) for r in qb_rows if parse_utc(r["kickoff_utc"]) < FREEZE))
    opp_pass_rel = ((epa + 100 * league_pass) / (db + 100) - league_pass) if db else 0.0
    context = {
        "team_off_points_rel": round(team_off, 6),
        "opp_def_points_rel": round(opp_def, 6),
        "opp_def_pass_epa_rel": round(opp_pass_rel, 6),
        "home": 0.0,
    }
    law = profile_at_freeze(qb_rows, LAWRENCE_ID, JAX, FREEZE)
    ew = profile_at_freeze(qb_rows, EWERS_ID, JAX, FREEZE)

    def pred_for(profile: dict) -> tuple[float, dict]:
        row = dict(context)
        row.update(build_scenario_row(profile["player_id"], profile, row, "starter"))
        return predict_ols(final_model, row), row

    law_pred, law_features = pred_for(law)
    ew_pred, ew_features = pred_for(ew)
    # Build a pseudo event row for scenario new adjustment.
    pseudo = dict(context)
    pseudo.update(build_scenario_row(EWERS_ID, ew, pseudo, "starter"))
    pseudo.update(build_scenario_row(LAWRENCE_ID, law, pseudo, "baseline"))
    pseudo["new_eligible"] = 1 if (law["prior_dropbacks"] >= MIN_ADJ_DROPBACKS and ew["prior_dropbacks"] >= MIN_ADJ_DROPBACKS) else 0
    new_adj = new_adjustment_from_model(final_model, pseudo)
    cqb_exact = existing_cqb_adjustment(law["same_team_aya"], law["same_team_attempts"],
                                        ew["same_team_aya"], ew["same_team_attempts"])
    # Sensitivity only: existing AYA formula if the 80 same-team gate allowed cross-team history.
    cqb_cross_note = None
    if law["cross_team_aya"] is not None and ew["cross_team_aya"] is not None:
        raw = 0.35 * (ew["cross_team_aya"] - law["cross_team_aya"])
        cqb_cross_note = {
            "label": "sensitivity_only_not_existing_C_QB",
            "cross_team_AYA_baseline_Lawrence": law["cross_team_aya"],
            "cross_team_AYA_replacement_Ewers": ew["cross_team_aya"],
            "raw_points": round(raw, 6),
            "capped_points": round(clamp(raw, -3.0, 3.0), 2),
            "note": "Descriptive sensitivity only; existing C-QB formula requires same-team 80-attempt samples and returns no adjustment here.",
        }
    # Predicted JAX team points baseline (Lawrence) and replacement (Ewers) without cap applied to context.
    law_adjusted = round(clamp(law_pred, 0, 80), 2)
    ew_adjusted = round(clamp(law_pred + new_adj["points"], 0, 80), 2)
    evidence_doc = json.loads((DATA / "week15_official_evidence.json").read_text(encoding="utf-8"))
    events = evidence_doc["events"]
    freeze_text = "2026-12-16T16:00:00Z"
    law_tri = assess(events, {"game": GAME_ID, "team": JAX, "player": LAWRENCE}, freeze_text)
    ew_tri = assess(events, {"game": GAME_ID, "team": JAX, "player": EWERS}, freeze_text)
    team_tri = assess_team_qbs(events, GAME_ID, JAX, [LAWRENCE, EWERS], freeze_text)
    return {
        "game_id": GAME_ID,
        "matchup": "Jacksonville Jaguars at Houston Texans",
        "kickoff_utc": "2026-12-20T18:00:00Z",
        "wednesday_freeze_utc": "2026-12-16T16:00:00Z",
        "research_only": True,
        "wager": "NO BET",
        "preserved": {
            "official_model_b_changed": False,
            "frozen_predictions_changed": False,
            "killa_b_changed": False,
            "no_bet_preserved": True,
            "production_deployed": False,
        },
        "context_at_freeze": context,
        "profiles": {
            "Trevor Lawrence": law,
            "Quinn Ewers": ew,
        },
        "model_prediction_team_points_JAX": {
            "context_with_Lawrence_baseline": round(law_pred, 4),
            "context_with_Ewers_replacement": round(ew_pred, 4),
            "new_cross_team_adjustment_points": new_adj,
            "Lawrence_scenario_JAX_points": law_adjusted,
            "Ewers_scenario_JAX_points": ew_adjusted,
            "note": "Team-points prediction is research context only; not a win probability or wager.",
        },
        "existing_c_qb_formula": {
            **cqb_exact,
            "baseline_same_team_attempts": law["same_team_attempts"],
            "replacement_same_team_attempts": ew["same_team_attempts"],
            "note": "Exact existing C-QB formula requires >=80 same-team attempts for both quarterbacks. Ewers has only 3 JAX attempts in 2026, so no adjustment is produced.",
        },
        "cross_team_AYA_sensitivity": cqb_cross_note,
        "injury_triage": {
            "cutoff_utc": freeze_text,
            "team_status": team_tri["team_status"],
            "official_starter_confirmed": team_tri["official_starter_confirmed"],
            "review_required": team_tri["review_required"],
            "Lawrence": {
                "health_status": law_tri["status"], "starter_status": law_tri["starter_status"],
                "evidence_count": len(law_tri["evidence"]),
                "rejected_late_count": law_tri["rejected_late_count"],
                "points": law_tri["points"], "wager": law_tri["wager"],
            },
            "Ewers": {
                "health_status": ew_tri["status"], "starter_status": ew_tri["starter_status"],
                "evidence_count": len(ew_tri["evidence"]),
                "rejected_late_count": ew_tri["rejected_late_count"],
                "points": ew_tri["points"], "wager": ew_tri["wager"],
            },
            "policy": "Official team evidence before the Wednesday 11:00 America/New_York freeze only; no starter confirmed; NO BET.",
        },
        "scenarios": [
            {
                "name": "LAWRENCE_CLEARED_AND_STARTS",
                "starter": "Trevor Lawrence",
                "condition": "Conditional on Lawrence clearing concussion protocol before kickoff. No pre-freeze evidence confirms clearance or a start.",
                "injury_triage_status_pre_freeze": law_tri["status"],
                "starter_status_pre_freeze": law_tri["starter_status"],
                "baseline_qb": "Trevor Lawrence",
                "replacement_qb": None,
                "new_cross_team_adjustment_points": 0.0,
                "existing_c_qb_adjustment_points": 0.0,
                "conditional_JAX_team_points": law_adjusted,
                "wager": "NO BET",
                "note": "Lawrence is the baseline starter, so no QB replacement adjustment applies. No starter confirmation exists before the freeze.",
            },
            {
                "name": "LAWRENCE_NOT_CLEARED_EWERS_STARTS",
                "starter": "Quinn Ewers",
                "condition": "Conditional on Lawrence not clearing protocol; official team article says Ewers will start if Lawrence cannot play. Not a pre-freeze confirmed starter.",
                "injury_triage_status_pre_freeze": team_tri["team_status"],
                "health_status_pre_freeze": ew_tri["status"],
                "starter_status_pre_freeze": ew_tri["starter_status"],
                "baseline_qb": "Trevor Lawrence",
                "replacement_qb": "Quinn Ewers",
                "new_cross_team_adjustment_points": new_adj["points"],
                "new_cross_team_adjustment_raw_points": new_adj["raw_points"],
                "existing_c_qb_adjustment_points": cqb_exact["points"],
                "conditional_JAX_team_points": ew_adjusted,
                "wager": "NO BET",
                "note": "Research scenario only. The replacement has 86 cross-team attempts (2025 MIA plus 2026 JAX) and 24+ prior dropbacks, so the cross-team model uses shrunk evidence; the existing same-team C-QB formula blocks the adjustment.",
            },
        ],
        "no_production_action": "No confirmed starter exists at the pre-freeze cutoff. Staging and B-FO inputs receive timestamped triage metadata only; official picks, Model B, frozen predictions, KILLA B, and NO BET are unchanged.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--logs", type=Path, default=LOGS)
    args = parser.parse_args()
    args.logs.mkdir(parents=True, exist_ok=True)
    team_rows = prepare_numeric(load_csv(args.data / "team_game_level_2023_2026.csv"))
    raw_team_rows = load_csv(args.data / "team_game_level_2023_2026.csv")
    qb_rows = load_csv(args.data / "qb_game_level_2023_2026.csv")

    backtest, oos_rows, weekly, events_doc = walk_forward(team_rows)

    # Final model fitted only on games completed strictly before the Wednesday freeze.
    train_freeze = [r for r in team_rows if r["kickoff"] < FREEZE]
    final_model = fit_and_log(train_freeze, ALL_FEATURES)
    context_model = fit_and_log(train_freeze, CONTEXT_FEATURES)
    scenario_doc = scenarios(team_rows, qb_rows, final_model)

    coeff_doc = {
        "status": "FINAL_MODEL_FIT_BEFORE_WEDNESDAY_FREEZE",
        "freeze_utc": "2026-12-16T16:00:00Z",
        "training_rows": len(train_freeze),
        "seasons": [2023, 2024, 2025, 2026],
        "target": "points_for (team points scored)",
        "new_model": clean_model(final_model),
        "context_model": clean_model(context_model),
        "leakage_controls": [
            "All QB features use only QB game rows with kickoff strictly before the target kickoff.",
            "League means and shrinkage baselines use only prior QB rows.",
            "Team and opponent scoring/defense features use only completed games strictly before kickoff.",
            "Team-change flag uses prior-season team identity only; no future roster or outcome data.",
            "Final scenario profiles use only games strictly before 2026-12-16T16:00:00Z.",
        ],
        "small_sample_protection": {
            "pass_epa_shrinkage_dropbacks": K_PASS,
            "rush_epa_shrinkage_carries": K_RUSH,
            "sack_rate_shrinkage_dropbacks": K_SACK,
            "minimum_prior_dropbacks_for_adjustment": MIN_ADJ_DROPBACKS,
            "max_abs_team_points": 3.0,
            "note": "Empirical-Bayes-style shrinkage toward prior league means plus a minimum sample gate and safety cap.",
        },
    }

    (args.logs / "03_backtest_results.json").write_text(json.dumps(backtest, indent=2) + "\n", encoding="utf-8")
    (args.logs / "04_regression_coefficients.json").write_text(json.dumps(coeff_doc, indent=2) + "\n", encoding="utf-8")
    (args.logs / "05_scenarios_lawrence_ewers.json").write_text(json.dumps(scenario_doc, indent=2) + "\n", encoding="utf-8")
    (args.logs / "06_weekly_models.json").write_text(json.dumps(weekly, indent=2) + "\n", encoding="utf-8")
    (args.logs / "07_oos_predictions.json").write_text(json.dumps({
        "status": "OUT_OF_SAMPLE_CHRONOLOGICAL_PREDICTIONS",
        "rows": all_rows_for_output(oos_rows),
    }, indent=2) + "\n", encoding="utf-8")

    # Human-readable regression log.
    lines = [
        "ForecastEdge NFL Injury Intelligence 1.1 — chronological regression log",
        "Research only. NO BET. No production deployment.",
        "",
        f"Completed games processed: {len({r['game_id'] for r in team_rows})}",
        f"Team-games: {len(team_rows)}",
        f"QB game rows: {len(qb_rows)}",
        f"Out-of-sample team-games: {backtest['coverage']['out_of_sample_team_games']}",
        f"QB change events: {backtest['coverage']['qb_change_team_game_events']}",
        f"New model eligible events: {backtest['coverage']['new_model_eligible_events']} ({backtest['coverage']['new_model_coverage_pct_of_events']}%)",
        f"Existing C-QB eligible events: {backtest['coverage']['existing_c_qb_eligible_events']} ({backtest['coverage']['existing_c_qb_coverage_pct_of_events']}%)",
        f"Common eligible events: {backtest['coverage']['common_eligible_events']}",
        "",
        "Backtest metrics by slice:",
    ]
    for name, slice_ in backtest["metrics"].items():
        lines.append(f"  {name}: n={slice_['n']}")
        for label in ("base_context", "existing_c_qb", "new_cross_team_adjustment"):
            m = slice_[label]
            lines.append(f"    {label}: MAE={m['mae']} RMSE={m['rmse']} bias={m['bias_pred_minus_actual']}")
    lines += ["", "Final model before freeze (train rows=" + str(len(train_freeze)) + "):"]
    for c in coeff_doc["new_model"]["coefficients"]:
        lines.append(f"  {c['term']}: coef={c['coefficient']} se={c['std_error']} t={c['t_stat']} p~{c['p_normal_approx']}")
    lines += [
        f"  In-sample R2={coeff_doc['new_model']['r2']} RMSE={coeff_doc['new_model']['rmse_in_sample']}",
        "",
        "Lawrence vs Ewers scenarios:",
        f"  New cross-team adjustment (Ewers replaces Lawrence): {scenario_doc['model_prediction_team_points_JAX']['new_cross_team_adjustment_points']['points']} points",
        f"  Existing C-QB exact adjustment: {scenario_doc['existing_c_qb_formula']['points']} ({scenario_doc['existing_c_qb_formula']['reason']})",
        f"  Lawrence pre-freeze status: {scenario_doc['scenarios'][0]['injury_triage_status_pre_freeze']}",
        f"  Ewers conditional pre-freeze status: {scenario_doc['scenarios'][1]['injury_triage_status_pre_freeze']}",
        "  Both scenarios remain RESEARCH_ONLY and NO BET.",
        "",
        "All metrics are observational research evidence, not a calibrated betting claim.",
    ]
    (args.logs / "03_regression.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
