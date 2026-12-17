#!/usr/bin/env python3
"""Complete live prediction interface for the calibrated ForecastEdge B-FO engine.

Research only. NO BET. This interface reads a pregame snapshot, validates the
Wednesday 11:00 America/New_York evidence cutoff (or the standard cutoff when
requested), runs the exact calibrated Model B / B-FO / B-SO predictor used by
Research 2.1 and Research 2.3, and returns:

- game ID and game metadata
- signed margins for Model B, B-FO, and B-SO
- picks for Model B, B-FO, and B-SO
- all 13 individual factor contributions
- factor evidence states (nonzero, verified_zero, missing_fail_closed)
- source timestamps for every evidence family and factor
- the pinned Matchup & Rest Guard research selector preview

No production, frozen-pick, KILLA B, or official-pick state is read or written.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))
sys.path.insert(0, str(REPO_ROOT / "research" / "selective-cohort-2.1"))
sys.path.insert(0, str(REPO_ROOT / "research" / "causal-factor-attribution-2.3"))

import analyze_causal_attribution as r23  # noqa: E402
import analyze_selective_cohort as r21  # noqa: E402
import audit_first_order  # noqa: E402
import audit_spec  # noqa: E402
from audit_core import iso_z, parse_utc  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402
from audit_predict import predict_three_models  # noqa: E402

INTERFACE_VERSION = "ForecastEdge calibrated B-FO live prediction interface 1.0"
CUTOFF_MODES = ("wednesday_1100_et", "standard")
RULE_ID = "matchup_rest_guard"
RULE_THRESHOLD_POINTS = 1.5
RULE_DEFINITION = (
    "On B-FO disagreement games, use the B-FO pick only when abs(matchup contribution) "
    ">= 1.5 points, the matchup contribution sign matches the override direction, and "
    "the rest contribution is zero or matches the override direction; otherwise keep "
    "Model B. On games where B and B-FO agree, the pick is unchanged."
)
FACTOR_NAMES = [name for name, *_ in r23.FACTOR_CATALOG]


def clean_num(value: Any, digits: int = 4) -> float:
    x = round(float(value), digits)
    return 0.0 if abs(x) < 1e-12 else x


def sign(value: float) -> int:
    return 1 if value > 0 else -1 if value < 0 else 0


def wednesday_freeze_for_kickoff(kickoff_utc: Any) -> dt.datetime:
    """Return Wednesday 11:00 America/New_York of the game week as UTC."""
    kick = parse_utc(kickoff_utc) if isinstance(kickoff_utc, str) else kickoff_utc
    local_date = kick.astimezone(r21.ET).date()
    return r21.wednesday_freeze({"gameday": local_date.isoformat()})


def validate_snapshot(pregame: Dict[str, Any], cutoff_mode: str = "wednesday_1100_et") -> Dict[str, Any]:
    """Fail closed unless the snapshot has valid evidence timestamps and no outcome keys."""
    if cutoff_mode not in CUTOFF_MODES:
        raise ValueError(f"unsupported cutoff_mode: {cutoff_mode}")
    gid = pregame.get("game_id")
    forbidden = find_forbidden_keys(pregame)
    if forbidden:
        raise ValueError(f"{gid}: forbidden outcome or market keys present: {sorted(set(forbidden))}")
    ev = pregame.get("evidence_timestamps") or {}
    kick = parse_utc(str(pregame["date"]))
    if cutoff_mode == "wednesday_1100_et":
        r21.validate_wednesday_evidence(pregame)
        freeze = parse_utc(str(ev.get("wednesday_freeze_utc") or ""))
        expected = wednesday_freeze_for_kickoff(kick)
        if freeze != expected:
            raise ValueError(
                f"{gid}: wednesday_freeze_utc {iso_z(freeze)} does not equal "
                f"Wednesday 11:00 America/New_York {iso_z(expected)}"
            )
        local = freeze.astimezone(r21.ET)
        if local.weekday() != 2 or local.hour != 11 or local.minute != 0 or local.second != 0:
            raise ValueError(f"{gid}: freeze is not Wednesday 11:00 America/New_York")
        return {
            "cutoff_mode": cutoff_mode,
            "freeze_utc": iso_z(freeze),
            "freeze_local": local.isoformat(),
            "target_kickoff_utc": iso_z(kick),
            "all_evidence_before_freeze": bool(ev.get("all_evidence_before_cutoff")),
            "validation": "passed",
        }
    audit_spec.validate_pregame_evidence(pregame)
    cutoff = kick - dt.timedelta(minutes=audit_spec.COMPLETION_BUFFER_MINUTES)
    return {
        "cutoff_mode": cutoff_mode,
        "history_cutoff_utc": iso_z(cutoff),
        "target_kickoff_utc": iso_z(kick),
        "all_evidence_before_cutoff": bool(ev.get("all_evidence_before_cutoff")),
        "validation": "passed",
    }


def _factor_source_timestamps(name: str, ev: Dict[str, Any]) -> Dict[str, Any]:
    injury = {
        "evidence_timestamp": ev.get("max_injury_available_at_utc"),
        "source": "injury_rows_before_freeze",
    }
    prior = {
        "evidence_timestamp": ev.get("latest_prior_available_at_utc"),
        "latest_prior_kickoff_utc": ev.get("latest_prior_kickoff_utc"),
        "source": "prior_team_stats_and_matchup_before_freeze",
    }
    rest = {
        "latest_prior_kickoff_utc": ev.get("latest_prior_kickoff_utc"),
        "target_kickoff_utc": ev.get("target_kickoff_utc"),
        "source": "schedule_rest_before_freeze",
    }
    weather = {
        "available_at_utc": ev.get("weather_available_at_utc"),
        "valid_at_utc": ev.get("weather_valid_at_utc"),
        "lead_time_hours": ev.get("weather_lead_time_hours"),
        "source": "weather_forecast_before_freeze",
    }
    mapping = {
        "qb_availability": injury,
        "oline_injuries": injury,
        "receivers": injury,
        "defensive_disruption": prior,
        "rest": rest,
        "matchup": prior,
        "weather_total_penalty": weather,
        "qb_x_opp_disruption": {"injury": injury, "opponent_defensive_disruption": prior},
        "oline_x_opp_disruption": {"injury": injury, "opponent_defensive_disruption": prior},
        "receivers_x_qb": {"injury": injury},
        "weather_x_pass_matchup": {"weather": weather, "matchup": prior},
        "rest_x_oline": {"rest": rest, "injury": injury},
        "rest_x_matchup": {"rest": rest, "matchup": prior},
    }
    return json.loads(json.dumps(mapping[name]))


def pinned_matchup_rest_guard(
    baseline_pick: str,
    b_fo_pick: str,
    baseline_margin: float,
    b_fo_margin: float,
    matchup: float,
    rest: float,
) -> Dict[str, Any]:
    """Apply the pinned Matchup & Rest Guard research selector without retuning."""
    if baseline_pick == b_fo_pick:
        return {
            "rule_id": RULE_ID,
            "definition": RULE_DEFINITION,
            "threshold_points": RULE_THRESHOLD_POINTS,
            "disagreement": False,
            "uses_b_fo": False,
            "pick": baseline_pick,
            "reason": "Model B and B-FO agree; pick unchanged",
        }
    override_delta = float(b_fo_margin) - float(baseline_margin)
    direction = sign(override_delta)
    matchup_ok = abs(float(matchup)) >= RULE_THRESHOLD_POINTS - 1e-9 and sign(float(matchup)) == direction
    rest_opposes = abs(float(rest)) > 1e-12 and sign(float(rest)) == -direction
    use_b_fo = bool(matchup_ok and not rest_opposes)
    return {
        "rule_id": RULE_ID,
        "definition": RULE_DEFINITION,
        "threshold_points": RULE_THRESHOLD_POINTS,
        "disagreement": True,
        "override_direction": "home" if direction > 0 else "away",
        "matchup_contribution": clean_num(matchup),
        "rest_contribution": clean_num(rest),
        "matchup_filter_pass": bool(matchup_ok),
        "rest_opposes_override": bool(rest_opposes),
        "uses_b_fo": use_b_fo,
        "pick": b_fo_pick if use_b_fo else baseline_pick,
        "reason": "B-FO selected by pinned Matchup & Rest Guard" if use_b_fo else "Model B retained by pinned Matchup & Rest Guard",
    }


def predict_snapshot(pregame: Dict[str, Any], cutoff_mode: str = "wednesday_1100_et") -> Dict[str, Any]:
    """Validate one pregame snapshot and return a complete research-only prediction."""
    validation = validate_snapshot(pregame, cutoff_mode)
    original_validator = audit_first_order.validate_pregame_evidence
    audit_first_order.validate_pregame_evidence = (
        r21.validate_wednesday_evidence if cutoff_mode == "wednesday_1100_et"
        else audit_spec.validate_pregame_evidence
    )
    try:
        pred = predict_three_models(pregame)
    finally:
        audit_first_order.validate_pregame_evidence = original_validator

    if pred.get("status") != "PREDICTED":
        return {
            "interface": INTERFACE_VERSION,
            "status": pred.get("status"),
            "wager": "NO BET",
            "research_only": True,
            "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
            "cutoff_mode": cutoff_mode,
            "game_id": pred.get("game_id"),
            "season": pred.get("season"),
            "week": pred.get("week"),
            "home": pred.get("home"),
            "away": pred.get("away"),
            "validation": validation,
            "prediction": pred,
        }

    row = {
        "prediction": pred,
        "pregame_record": pregame,
        "home": pred["home"],
        "away": pred["away"],
        "game_id": pred["game_id"],
    }
    states = r23.feature_evidence_states(row)
    adj = pred["adjustments"]
    ev = pred.get("evidence_timestamps") or {}
    factor_contributions: List[Dict[str, Any]] = []
    factor_states: Dict[str, Dict[str, Any]] = {}
    factor_timestamps: Dict[str, Any] = {}
    for name, layer, label, source, _is_so in r23.FACTOR_CATALOG:
        if layer == "first_order":
            value = adj["first_order"][name]
        elif layer == "second_order":
            value = adj["second_order"][name]
        else:
            value = adj["weather_total_penalty"]
        st = states[name]
        meta = r23.FACTOR_META[name]
        factor_contributions.append({
            "factor": name,
            "label": label,
            "layer": layer,
            "contribution_points": clean_num(value),
            "evidence_state": st["state"],
            "missing_flags": st["missing_flags"],
            "evidence_source": source,
            "parent_factors": r23.PARENTS.get(name, ""),
            "enters_bf_margin": bool(meta["enters_bf_margin"]),
            "enters_bs_margin": bool(meta["enters_bs_margin"]),
            "enters_total": bool(meta["enters_total"]),
        })
        factor_states[name] = {"state": st["state"], "missing_flags": st["missing_flags"]}
        factor_timestamps[name] = _factor_source_timestamps(name, ev)

    baseline = pred["baseline"]
    b_fo = pred["b_fo"]
    b_so = pred["b_so"]
    selector = pinned_matchup_rest_guard(
        baseline["pick"], b_fo["pick"], baseline["predicted_margin"], b_fo["predicted_margin"],
        adj["first_order"]["matchup"], adj["first_order"]["rest"],
    )
    return {
        "interface": INTERFACE_VERSION,
        "status": "RESEARCH_ONLY",
        "wager": "NO BET",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cutoff_mode": cutoff_mode,
        "game_id": pred["game_id"],
        "season": pred["season"],
        "week": pred["week"],
        "kickoff_utc": pred["date"],
        "freeze_utc": validation.get("freeze_utc") or ev.get("history_cutoff_utc"),
        "home": pred["home"],
        "away": pred["away"],
        "roof": pregame.get("roof"),
        "signed_margins": {
            "model_b": clean_num(baseline["predicted_margin"]),
            "b_fo": clean_num(b_fo["predicted_margin"]),
            "b_so": clean_num(b_so["predicted_margin"]),
        },
        "signed_margin_definition": (
            "Points toward the home team: positive favors home, negative favors away. "
            "Model B margin is home expected points minus away expected points."
        ),
        "picks": {
            "model_b": baseline["pick"],
            "b_fo": b_fo["pick"],
            "b_so": b_so["pick"],
        },
        "predicted_totals": {
            "model_b": baseline["predicted_total"],
            "b_fo": b_fo["predicted_total"],
            "b_so": b_so["predicted_total"],
        },
        "adjustments": adj,
        "factor_contributions": factor_contributions,
        "factor_evidence_states": factor_states,
        "evidence_timestamps": ev,
        "factor_source_timestamps": factor_timestamps,
        "missing_flags": pred.get("missing") or [],
        "causal_audit": pred.get("causal_audit"),
        "research_selector": selector,
        "model_details": {"baseline": baseline, "b_fo": b_fo, "b_so": b_so},
        "team_evidence": pred["team_evidence"],
        "validation": validation,
    }


def predict_document(document: Any, cutoff_mode: str = "wednesday_1100_et") -> Dict[str, Any]:
    """Predict one snapshot or a document containing a list of snapshots."""
    if isinstance(document, dict) and isinstance(document.get("games"), list):
        snapshots = document["games"]
    elif isinstance(document, list):
        snapshots = document
    elif isinstance(document, dict):
        snapshots = [document]
    else:
        raise ValueError("snapshot input must be an object, a list, or an object with a games list")
    records = [predict_snapshot(snapshot, cutoff_mode) for snapshot in snapshots]
    return {
        "interface": INTERFACE_VERSION,
        "status": "RESEARCH_ONLY",
        "wager": "NO BET",
        "research_only": True,
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cutoff_mode": cutoff_mode,
        "count": len(records),
        "games": records,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshots", type=Path, required=True, help="JSON file with one snapshot, a list, or a games list")
    parser.add_argument("--cutoff-mode", choices=CUTOFF_MODES, default="wednesday_1100_et")
    parser.add_argument("--out", type=Path, default=None, help="Optional output JSON path")
    args = parser.parse_args(argv)
    document = json.loads(args.snapshots.read_text(encoding="utf-8"))
    result = predict_document(document, args.cutoff_mode)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(json.dumps({
            "out": str(args.out),
            "count": result["count"],
            "status": result["status"],
            "wager": result["wager"],
            "game_ids": [g["game_id"] for g in result["games"]],
        }, sort_keys=True))
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
