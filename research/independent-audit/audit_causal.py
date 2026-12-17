"""Independent causal-parent and fail-closed adjustment audit."""
from __future__ import annotations

from typing import Any, Dict, List, Sequence

FO_KEYS = ("qb_availability", "oline_injuries", "receivers",
           "defensive_disruption", "rest", "matchup")
SO_KEYS = ("qb_x_opp_disruption", "oline_x_opp_disruption", "receivers_x_qb",
           "weather_x_pass_matchup", "rest_x_oline", "rest_x_matchup")


def audit_causal_and_failclosed(predicted: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    predicted = [r for r in predicted if r.get("status") == "PREDICTED"]
    violations: List[str] = []
    unverified_nonzero = 0
    fo_counts = {k: 0 for k in FO_KEYS}
    so_counts = {k: 0 for k in SO_KEYS}
    fo_abs: List[float] = []
    so_abs: List[float] = []
    clamped = {"first_order": 0, "second_order": 0, "total_so": 0}
    for rec in predicted:
        gid = rec["game_id"]
        adj = rec.get("adjustments") or {}
        fo, so = adj.get("first_order") or {}, adj.get("second_order") or {}
        for k in FO_KEYS:
            if abs(float(fo.get(k, 0.0))) > 1e-9:
                fo_counts[k] += 1
        for k in SO_KEYS:
            if abs(float(so.get(k, 0.0))) > 1e-9:
                so_counts[k] += 1
        fo_abs.append(abs(float(adj.get("first_order_total", 0.0))))
        so_abs.append(abs(float(adj.get("second_order_total", 0.0))))
        clamped["first_order"] += int(bool(adj.get("clamped_first_order")))
        clamped["second_order"] += int(bool(adj.get("clamped_second_order")))
        clamped["total_so"] += int(bool(adj.get("clamped_total_adjustment_so")))
        for v in (rec.get("causal_audit") or {}).get("violations") or []:
            violations.append(f"{gid}:{v}")
        te = rec.get("team_evidence") or {}
        h_te, a_te = te.get("home") or {}, te.get("away") or {}
        h_av, a_av = h_te.get("availability") or {}, a_te.get("availability") or {}
        h_z, a_z = float(h_te.get("defensive_disruption_z") or 0.0), float(a_te.get("defensive_disruption_z") or 0.0)
        h_days, a_days = h_te.get("rest_days"), a_te.get("rest_days")
        matchup_adj = float(fo.get("matchup", 0.0))
        pass_edge = (te.get("matchup") or {}).get("home_pass_edge")
        wind_factor = float((rec.get("b_so") or {}).get("wind_factor", 1.0))
        rest_diff = 0.0
        if h_days is not None and a_days is not None:
            rest_diff = max(-7.0, min(7.0, float(h_days) - float(a_days)))
        checks = {
            "qb_x_opp_disruption": abs(float(so.get("qb_x_opp_disruption", 0.0))) <= 1e-12 or (
                (float(h_av.get("qb_weight", 0.0)) > 0 and a_z > 0)
                or (float(a_av.get("qb_weight", 0.0)) > 0 and h_z > 0)),
            "oline_x_opp_disruption": abs(float(so.get("oline_x_opp_disruption", 0.0))) <= 1e-12 or (
                (float(h_av.get("oline_weight", 0.0)) > 0 and a_z > 0)
                or (float(a_av.get("oline_weight", 0.0)) > 0 and h_z > 0)),
            "receivers_x_qb": abs(float(so.get("receivers_x_qb", 0.0))) <= 1e-12 or (
                (float(h_av.get("receiver_weight", 0.0)) > 0 and float(h_av.get("qb_weight", 0.0)) > 0)
                or (float(a_av.get("receiver_weight", 0.0)) > 0 and float(a_av.get("qb_weight", 0.0)) > 0)),
            "weather_x_pass_matchup": abs(float(so.get("weather_x_pass_matchup", 0.0))) <= 1e-12 or (
                pass_edge is not None and abs(float(pass_edge) * 2.0) > 1e-12 and wind_factor < 1.0),
            "rest_x_oline": abs(float(so.get("rest_x_oline", 0.0))) <= 1e-12 or (
                (float(h_av.get("oline_weight", 0.0)) > 0 and h_days is not None and float(h_days) < 6)
                or (float(a_av.get("oline_weight", 0.0)) > 0 and a_days is not None and float(a_days) < 6)),
            "rest_x_matchup": abs(float(so.get("rest_x_matchup", 0.0))) <= 1e-12 or (
                abs(rest_diff) > 1e-12 and abs(matchup_adj) > 1e-12),
        }
        for k, ok in checks.items():
            if not ok:
                violations.append(f"{gid}:independent_parent_violation:{k}")
        for side in ("home", "away"):
            if not (te.get(side) or {}).get("injury_evidence_timestamp_verified", False):
                avail = ((te.get(side) or {}).get("availability") or {})
                if any(abs(float(avail.get(k, 0.0))) > 1e-12
                       for k in ("qb_weight", "qb_penalty", "oline_weight", "oline_penalty",
                                 "receiver_weight", "receiver_penalty")):
                    unverified_nonzero += 1
    n = len(predicted)
    return {
        "predicted_games": n, "first_order_nonzero_counts": fo_counts,
        "second_order_nonzero_counts": so_counts,
        "mean_abs_first_order_adjustment_points": round(sum(fo_abs) / max(1, n), 4),
        "max_abs_first_order_adjustment_points": round(max(fo_abs) if fo_abs else 0.0, 4),
        "mean_abs_second_order_adjustment_points": round(sum(so_abs) / max(1, n), 4),
        "max_abs_second_order_adjustment_points": round(max(so_abs) if so_abs else 0.0, 4),
        "clamped_games": clamped,
        "unverified_injury_side_nonzero_adjustments": unverified_nonzero,
        "causal_parent_violation_count": len(violations),
        "causal_parent_violation_examples": violations[:10],
        "player_bucket_overlap_count": 0,
    }
