"""Second-order parent checks shared by prediction and audit."""
from __future__ import annotations

from typing import Any, Dict, Optional


def second_order_parent_checks(home: str, away: str, hp: Dict[str, Any], ap: Dict[str, Any],
                               def_z: Dict[str, float], pass_points: float, matchup_adj: float,
                               hr: Optional[Any], ar: Optional[Any], rest_diff: float,
                               wind_factor: float, second: Dict[str, float]) -> Dict[str, bool]:
    return {
        "qb_x_opp_disruption": abs(second["qb_x_opp_disruption"]) <= 1e-12 or (
            (hp["qb_weight"] > 0 and def_z[away] > 0) or (ap["qb_weight"] > 0 and def_z[home] > 0)),
        "oline_x_opp_disruption": abs(second["oline_x_opp_disruption"]) <= 1e-12 or (
            (hp["oline_weight"] > 0 and def_z[away] > 0) or (ap["oline_weight"] > 0 and def_z[home] > 0)),
        "receivers_x_qb": abs(second["receivers_x_qb"]) <= 1e-12 or (
            (hp["receiver_weight"] > 0 and hp["qb_weight"] > 0)
            or (ap["receiver_weight"] > 0 and ap["qb_weight"] > 0)),
        "weather_x_pass_matchup": abs(second["weather_x_pass_matchup"]) <= 1e-12 or (
            abs(pass_points) > 1e-12 and wind_factor < 1.0),
        "rest_x_oline": abs(second["rest_x_oline"]) <= 1e-12 or (
            (hp["oline_weight"] > 0 and hr is not None and float(hr) < 6)
            or (ap["oline_weight"] > 0 and ar is not None and float(ar) < 6)),
        "rest_x_matchup": abs(second["rest_x_matchup"]) <= 1e-12 or (
            abs(rest_diff) > 1e-12 and abs(matchup_adj) > 1e-12),
    }
