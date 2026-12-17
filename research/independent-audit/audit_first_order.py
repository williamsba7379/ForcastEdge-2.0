"""First-order stage of the independent B-FO/B-SO predictor."""
from __future__ import annotations

from typing import Any, Dict, List

from audit_core import clamp
from audit_spec import (
    CONFIG, scores_from_margin, side_penalty, validate_pregame_evidence, weather_penalty,
)


def first_order_context(pregame: Dict[str, Any]) -> Dict[str, Any]:
    home, away = pregame["home"], pregame["away"]
    bm = pregame.get("baseline_metrics") or {}
    hm, am = bm.get("home") or {}, bm.get("away") or {}
    eligible = (hm.get("games") or 0) >= 2 and (am.get("games") or 0) >= 2
    if not eligible:
        return {
            "skipped": {
                "game_id": pregame["game_id"], "season": pregame["season"],
                "week": pregame["week"], "date": pregame["date"],
                "home": home, "away": away,
                "status": "SKIPPED_INSUFFICIENT_HISTORY", "missing": ["insufficient_prior_games"],
                "baseline": {"eligible": False, "home_metrics": hm, "away_metrics": am},
            }
        }
    validate_pregame_evidence(pregame)
    edge = hm["pointDifferential"] - am["pointDifferential"] + 1.5
    prior_total = bm.get("prior_league_total")
    base_total = float(prior_total if prior_total not in (None, "") else 45.0)
    base = {
        "eligible": True, "home_metrics": hm, "away_metrics": am,
        "home_edge": round(edge, 4), "pick": home if edge >= 0 else away,
        "total": round(base_total, 2),
        "home_score": round(base_total / 2 + edge / 2, 2),
        "away_score": round(base_total / 2 - edge / 2, 2),
    }
    missing: List[str] = []
    inputs = pregame.get("inputs") or {}
    sides_raw = inputs.get("sides") or {}
    home_side, away_side = sides_raw.get(home) or {}, sides_raw.get(away) or {}
    hp, ap = side_penalty(home_side), side_penalty(away_side)
    for team, side in ((home, home_side), (away, away_side)):
        if not side.get("qb_known"):
            missing.append(f"{team}:qb_primary_unknown")
        if not side.get("injury_report_present"):
            missing.append(f"{team}:injury_report_missing")
        if side.get("injury_report_present") and not side.get("injury_evidence_timestamp_verified", False):
            missing.append(f"{team}:injury_timestamp_unavailable")
        if side.get("injury_evidence_timestamp_verified") and side.get("injury_status_provisional"):
            missing.append(f"{team}:injury_final_status_pending_practice_used")
        if not side.get("oline_known"):
            missing.append(f"{team}:oline_snap_starters_missing")
        if not side.get("receivers_known"):
            missing.append(f"{team}:receiver_targets_missing")
        if side.get("def_disruption_z") is None:
            missing.append(f"{team}:defensive_disruption_missing")
    def_z: Dict[str, float] = {}
    for team, side in ((home, home_side), (away, away_side)):
        z = side.get("def_disruption_z")
        if z is None:
            def_z[team] = 0.0
            continue
        try:
            def_z[team] = clamp(float(z), -2.0, 2.0)
        except (TypeError, ValueError):
            def_z[team] = 0.0
            missing.append(f"{team}:defensive_disruption_invalid")
    def_adj = clamp(
        CONFIG["def_disruption_points_per_z"] * (def_z[home] - def_z[away]),
        -CONFIG["def_disruption_cap"], CONFIG["def_disruption_cap"])
    matchup = inputs.get("matchup") or {}
    pass_edge, rush_edge = matchup.get("home_pass_edge"), matchup.get("home_rush_edge")
    pass_points = rush_points = matchup_adj = 0.0
    if pass_edge is None or rush_edge is None:
        missing.append("matchup_missing")
    else:
        try:
            pass_points = float(pass_edge) * CONFIG["matchup_pass_points_per_yd_per_att"]
            rush_points = float(rush_edge) * CONFIG["matchup_rush_points_per_yd_per_carry"]
            matchup_adj = clamp(pass_points + rush_points, -CONFIG["matchup_cap"], CONFIG["matchup_cap"])
        except (TypeError, ValueError):
            missing.append("matchup_invalid")
            pass_points = rush_points = matchup_adj = 0.0
    rest = inputs.get("rest") or {}
    hr, ar = rest.get("home_days"), rest.get("away_days")
    rest_diff = rest_adj = 0.0
    if hr is None or ar is None:
        missing.append("rest_missing")
    else:
        try:
            rest_diff = clamp(float(hr) - float(ar), -7.0, 7.0)
            rest_adj = clamp(CONFIG["rest_points_per_day"] * rest_diff, -CONFIG["rest_cap"], CONFIG["rest_cap"])
        except (TypeError, ValueError):
            missing.append("rest_invalid")
            rest_diff = rest_adj = 0.0
    weather = inputs.get("weather")
    roof = pregame.get("roof")
    w_pen, wind_mph, w_flags = weather_penalty(weather, roof)
    missing.extend(w_flags)
    total_penalty = 0.0 if w_pen is None else w_pen
    first_order_parts = {
        "qb_availability": round(hp["qb_penalty"] - ap["qb_penalty"], 4),
        "oline_injuries": round(hp["oline_penalty"] - ap["oline_penalty"], 4),
        "receivers": round(hp["receiver_penalty"] - ap["receiver_penalty"], 4),
        "defensive_disruption": round(def_adj, 4),
        "rest": round(rest_adj, 4),
        "matchup": round(matchup_adj, 4),
    }
    fo_raw = sum(first_order_parts.values())
    fo_total = clamp(fo_raw, -CONFIG["first_order_cap"], CONFIG["first_order_cap"])
    margin_fo = base["home_edge"] + fo_total
    pick_fo = home if margin_fo >= 0 else away
    adjusted_total = max(0.0, base["total"] - total_penalty)
    total_fo, home_fo, away_fo = scores_from_margin(adjusted_total, margin_fo)
    return {
        "skipped": None, "home": home, "away": away, "base": base, "hp": hp, "ap": ap,
        "home_side": home_side, "away_side": away_side, "missing": missing,
        "def_z": def_z, "def_adj": def_adj,
        "pass_edge": pass_edge, "rush_edge": rush_edge, "pass_points": pass_points,
        "rush_points": rush_points, "matchup_adj": matchup_adj,
        "hr": hr, "ar": ar, "rest_diff": rest_diff, "rest_adj": rest_adj,
        "weather": weather, "roof": roof, "w_pen": w_pen, "wind_mph": wind_mph,
        "total_penalty": total_penalty,
        "first_order_parts": first_order_parts, "first_order_raw": fo_raw,
        "first_order_total": fo_total, "margin_fo": margin_fo, "pick_fo": pick_fo,
        "total_fo": total_fo, "home_fo": home_fo, "away_fo": away_fo,
    }
