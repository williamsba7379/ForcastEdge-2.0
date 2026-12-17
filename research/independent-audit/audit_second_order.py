"""Second-order stage and causal parent checks for the independent predictor."""
from __future__ import annotations

from typing import Any, Dict

from audit_core import clamp
from audit_parents import second_order_parent_checks
from audit_spec import CONFIG, scores_from_margin


def finish_prediction(pregame: Dict[str, Any], ctx: Dict[str, Any]) -> Dict[str, Any]:
    home, away = ctx["home"], ctx["away"]
    hp, ap, def_z = ctx["hp"], ctx["ap"], ctx["def_z"]
    base = ctx["base"]
    pass_points, matchup_adj = ctx["pass_points"], ctx["matchup_adj"]
    hr, ar, rest_diff = ctx["hr"], ctx["ar"], ctx["rest_diff"]
    roof, w_pen, wind_mph = ctx["roof"], ctx["w_pen"], ctx["wind_mph"]
    second: Dict[str, float] = {}
    qb_x = (hp["qb_penalty"] * CONFIG["qb_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[away])
            - ap["qb_penalty"] * CONFIG["qb_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[home]))
    second["qb_x_opp_disruption"] = clamp(qb_x, -CONFIG["qb_x_opp_disruption_cap"], CONFIG["qb_x_opp_disruption_cap"])
    ol_x = (hp["oline_penalty"] * CONFIG["ol_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[away])
            - ap["oline_penalty"] * CONFIG["ol_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[home]))
    second["oline_x_opp_disruption"] = clamp(ol_x, -CONFIG["ol_x_opp_disruption_cap"], CONFIG["ol_x_opp_disruption_cap"])
    rec_x = (hp["receiver_penalty"] * CONFIG["receiver_x_qb_fraction_per_qb_weight"] * min(1.0, hp["qb_weight"])
             - ap["receiver_penalty"] * CONFIG["receiver_x_qb_fraction_per_qb_weight"] * min(1.0, ap["qb_weight"]))
    second["receivers_x_qb"] = clamp(rec_x, -CONFIG["receiver_x_qb_cap"], CONFIG["receiver_x_qb_cap"])
    roof_norm = (roof or "").strip().lower()
    if roof_norm in ("dome", "closed") or w_pen is None:
        wind_factor = 1.0
    else:
        wind_factor = clamp(
            1.0 - CONFIG["weather_pass_damping_per_mph_over_10"] * max(0.0, wind_mph - 10.0),
            CONFIG["weather_pass_damping_floor"], 1.0)
    matchup_so = clamp(wind_factor * pass_points + ctx["rush_points"],
                       -CONFIG["matchup_cap"], CONFIG["matchup_cap"])
    second["weather_x_pass_matchup"] = clamp(
        matchup_so - matchup_adj, -CONFIG["weather_x_pass_cap"], CONFIG["weather_x_pass_cap"])

    def short_week_ol(days: Any, ol_pen: float) -> float:
        if days is None or ol_pen == 0.0:
            return 0.0
        try:
            d = float(days)
        except (TypeError, ValueError):
            return 0.0
        if d >= CONFIG["rest_x_ol_short_week_days"]:
            return 0.0
        return ol_pen * CONFIG["rest_x_ol_fraction_per_missing_day"] * (CONFIG["rest_x_ol_short_week_days"] - d)

    second["rest_x_oline"] = clamp(
        short_week_ol(hr, hp["oline_penalty"]) - short_week_ol(ar, ap["oline_penalty"]),
        -CONFIG["rest_x_ol_cap"], CONFIG["rest_x_ol_cap"])
    second["rest_x_matchup"] = clamp(
        CONFIG["rest_x_matchup_fraction_per_week"] * (rest_diff / 7.0) * matchup_adj,
        -CONFIG["rest_x_matchup_cap"], CONFIG["rest_x_matchup_cap"])
    second = {k: round(float(v), 4) for k, v in second.items()}
    second_raw = sum(second.values())
    second_total = clamp(second_raw, -CONFIG["second_order_cap"], CONFIG["second_order_cap"])
    second_scale = (second_total / second_raw) if second_raw else 0.0
    second_scaled = {k: round(v * second_scale, 4) for k, v in second.items()}
    adj_so_raw = ctx["first_order_total"] + second_total
    adj_so = clamp(adj_so_raw, -CONFIG["final_adjustment_cap"], CONFIG["final_adjustment_cap"])
    margin_so = base["home_edge"] + adj_so
    pick_so = home if margin_so >= 0 else away
    adjusted_total = max(0.0, base["total"] - ctx["total_penalty"])
    total_so, home_so, away_so = scores_from_margin(adjusted_total, margin_so)
    parent_checks = second_order_parent_checks(
        home, away, hp, ap, def_z, pass_points, matchup_adj, hr, ar, rest_diff, wind_factor, second)
    violations = [k for k, ok in parent_checks.items() if not ok]
    return {
        "game_id": pregame["game_id"], "season": pregame["season"], "week": pregame["week"],
        "date": pregame["date"], "home": home, "away": away, "status": "PREDICTED",
        "missing": sorted(set(ctx["missing"])),
        "evidence_timestamps": pregame.get("evidence_timestamps"),
        "baseline": {
            "pick": base["pick"], "predicted_margin": round(base["home_edge"], 4),
            "predicted_total": round(base["total"], 4),
            "predicted_home_score": round(base["home_score"], 4),
            "predicted_away_score": round(base["away_score"], 4),
            "home_metrics": base["home_metrics"], "away_metrics": base["away_metrics"],
        },
        "b_fo": {
            "pick": ctx["pick_fo"], "predicted_margin": round(ctx["margin_fo"], 4),
            "predicted_total": round(ctx["total_fo"], 4),
            "predicted_home_score": round(ctx["home_fo"], 4),
            "predicted_away_score": round(ctx["away_fo"], 4),
            "weather_total_penalty": round(ctx["total_penalty"], 4),
            "wind_mph": round(wind_mph, 2), "wind_factor": round(wind_factor, 4),
        },
        "b_so": {
            "pick": pick_so, "predicted_margin": round(margin_so, 4),
            "predicted_total": round(total_so, 4),
            "predicted_home_score": round(home_so, 4),
            "predicted_away_score": round(away_so, 4),
            "weather_total_penalty": round(ctx["total_penalty"], 4),
            "wind_mph": round(wind_mph, 2), "wind_factor": round(wind_factor, 4),
        },
        "adjustments": {
            "first_order": ctx["first_order_parts"],
            "first_order_raw": round(ctx["first_order_raw"], 4),
            "first_order_total": round(ctx["first_order_total"], 4),
            "second_order": second_scaled,
            "second_order_raw": round(second_raw, 4),
            "second_order_total": round(second_total, 4),
            "weather_total_penalty": round(ctx["total_penalty"], 4),
            "total_adjustment_fo": round(ctx["first_order_total"], 4),
            "total_adjustment_so": round(adj_so, 4),
            "clamped_first_order": abs(ctx["first_order_raw"]) > CONFIG["first_order_cap"] + 1e-9,
            "clamped_second_order": abs(second_raw) > CONFIG["second_order_cap"] + 1e-9,
            "clamped_total_adjustment_so": abs(adj_so_raw) > CONFIG["final_adjustment_cap"] + 1e-9,
        },
        "causal_audit": {
            "second_order_parent_checks": parent_checks, "violations": violations,
            "player_buckets_exclusive": True, "first_order_evidence_disjoint": True,
            "second_order_is_incremental_modifier": True,
        },
        "team_evidence": {
            "home": {
                "availability": {k: hp[k] for k in ("qb_weight", "qb_penalty", "oline_weight", "oline_penalty",
                                                     "receiver_weight", "receiver_penalty",
                                                     "oline_injured", "receivers_out")},
                "defensive_disruption_z": round(def_z[home], 4), "rest_days": hr,
                "injury_evidence_timestamp_verified": bool(ctx["home_side"].get("injury_evidence_timestamp_verified")),
            },
            "away": {
                "availability": {k: ap[k] for k in ("qb_weight", "qb_penalty", "oline_weight", "oline_penalty",
                                                     "receiver_weight", "receiver_penalty",
                                                     "oline_injured", "receivers_out")},
                "defensive_disruption_z": round(def_z[away], 4), "rest_days": ar,
                "injury_evidence_timestamp_verified": bool(ctx["away_side"].get("injury_evidence_timestamp_verified")),
            },
            "matchup": {"home_pass_edge": ctx["pass_edge"], "home_rush_edge": ctx["rush_edge"]},
            "weather": ctx["weather"], "roof": roof,
        },
        "disagreements": {
            "fo_vs_baseline": ctx["pick_fo"] != base["pick"],
            "so_vs_baseline": pick_so != base["pick"],
            "so_vs_fo": pick_so != ctx["pick_fo"],
        },
    }
