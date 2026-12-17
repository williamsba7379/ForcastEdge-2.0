#!/usr/bin/env python3
"""ForecastEdge Model B First-Order and Second-Order Thinking Research 2.0.

Isolated research model. NO BET. No production state is read or written.

Models compared on the identical graded games:
- baseline: exact Model B control (season point differential + 1.5 home edge).
- b_fo: baseline + bounded first-order causal adjustments only.
- b_so: b_fo + incremental second-order interaction terms (modifiers of
  first-order causal components), with a separate cap.

Evidence policy:
- Prior game history uses same-season games whose kickoff is strictly before
  target kickoff - 195 minutes; their conservative availability time is
  prior kickoff + 195 minutes, which must be before target kickoff.
- Weather comes from an archived forecast with an explicit 24-hour lead time.
- Injury rows are admitted only when the source carries a row timestamp and
  that timestamp is strictly before target kickoff. 2025-2026 nflverse injury
  files do not carry row timestamps, so those rows fail closed and are flagged.
- Outcomes and market lines are never passed to predict_research2.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

VERSION = "Research 2.0"
MODEL_NAME = "ForecastEdge Model B First-Order and Second-Order Thinking Research 2.0"
COMPLETION_BUFFER_MINUTES = 195
CALIBRATION_ID = "forecastedge-model-b-research2-prespecified-v1"
# Filled from the canonical calibration artifact after the prespecified config
# is frozen. Tests verify this pin against calibration_sha256().
CALIBRATION_PIN_SHA256 = "e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11"

# Prespecified, non-fitted coefficients. No coefficient was estimated from
# 2023-2026 outcomes. First-order constants follow the Model B-FO research
# conventions; second-order terms are bounded fractions of their parent effect.
CONFIG: Dict[str, float] = {
    "qb_out_points": 3.0,
    "ol_out_points_each": 0.55,
    "ol_out_max_players": 3,
    "receiver_out_points_each": 0.35,
    "receiver_out_max_players": 3,
    "def_disruption_points_per_z": 0.55,
    "def_disruption_cap": 1.5,
    "matchup_pass_points_per_yd_per_att": 2.0,
    "matchup_rush_points_per_yd_per_carry": 1.5,
    "matchup_cap": 1.8,
    "rest_points_per_day": 0.22,
    "rest_cap": 1.25,
    "first_order_cap": 7.0,
    "second_order_cap": 1.5,
    "final_adjustment_cap": 8.5,
    "provisional_practice_weight": 0.5,
    "weather_wind_per_mph_over_10": 0.15,
    "weather_cold_per_degree_under_32": 0.06,
    "weather_precip_per_mm_over_0_5": 0.20,
    "weather_total_cap": 5.0,
    "weather_pass_damping_per_mph_over_10": 0.04,
    "weather_pass_damping_floor": 0.50,
    "weather_x_pass_cap": 0.60,
    "qb_x_opp_disruption_fraction_per_z": 0.12,
    "qb_x_opp_disruption_cap": 0.70,
    "ol_x_opp_disruption_fraction_per_z": 0.45,
    "ol_x_opp_disruption_cap": 0.75,
    "receiver_x_qb_fraction_per_qb_weight": 0.57,
    "receiver_x_qb_cap": 0.60,
    "rest_x_ol_short_week_days": 6,
    "rest_x_ol_fraction_per_missing_day": 0.22,
    "rest_x_ol_cap": 0.50,
    "rest_x_matchup_fraction_per_week": 0.20,
    "rest_x_matchup_cap": 0.40,
}

EVIDENCE_POLICY: Dict[str, Any] = {
    "completion_buffer_minutes": COMPLETION_BUFFER_MINUTES,
    "prior_history_rule": "same season; prior kickoff + 195 minutes strictly before target kickoff",
    "injury_rule": "row date_modified must be present and strictly before target kickoff; otherwise fail closed",
    "injury_timestamp_column": "date_modified",
    "unverified_injury_rows_admitted": False,
    "unverified_listed_starter_change_admitted": False,
    "weather_rule": "Open-Meteo Previous Runs API archived forecast, fixed 24-hour lead time; valid hour - 24h < kickoff",
    "weather_model": "jma_seamless",
    "weather_lead_time_hours": 24,
    "rest_rule": "derived from target kickoff minus last same-season prior kickoff; no postgame fields",
    "missing_data_rule": "affected adjustment is zero and an explicit flag is emitted; no outcome-based imputation",
    "market_data_rule": "evaluation label only; never a model input",
}

# Explicit causal dependency graph. First-order mechanisms own disjoint evidence
# and affect margin or total. Second-order mechanisms have exactly two parent
# first-order mechanisms and are computed as bounded incremental modifiers.
CAUSAL_GRAPH: Dict[str, Any] = {
    "first_order": {
        "qb_availability": {"evidence": ["verified_qb_availability"], "parents": ["evidence:verified_qb_availability"], "target": "margin", "owner": "availability"},
        "oline_injuries": {"evidence": ["verified_ol_availability"], "parents": ["evidence:verified_ol_availability"], "target": "margin", "owner": "availability"},
        "receivers": {"evidence": ["verified_receiver_availability"], "parents": ["evidence:verified_receiver_availability"], "target": "margin", "owner": "availability"},
        "defensive_disruption": {"evidence": ["prior_defensive_disruption"], "parents": ["evidence:prior_defensive_disruption"], "target": "margin", "owner": "defense"},
        "rest": {"evidence": ["schedule_rest_days"], "parents": ["evidence:schedule_rest_days"], "target": "margin", "owner": "rest"},
        "matchup": {"evidence": ["prior_pass_rush_efficiency"], "parents": ["evidence:prior_pass_rush_efficiency"], "target": "margin", "owner": "matchup"},
    },
    "second_order": {
        "qb_x_opp_disruption": {"parents": ["qb_availability", "defensive_disruption"], "form": "fraction_of_parent_team_penalty"},
        "oline_x_opp_disruption": {"parents": ["oline_injuries", "defensive_disruption"], "form": "fraction_of_parent_team_penalty"},
        "receivers_x_qb": {"parents": ["receivers", "qb_availability"], "form": "fraction_of_parent_team_penalty"},
        "weather_x_pass_matchup": {"parents": ["matchup"], "moderator": "weather_wind", "form": "damped_pass_component_minus_first_order_matchup"},
        "rest_x_oline": {"parents": ["rest", "oline_injuries"], "form": "fraction_of_parent_team_penalty"},
        "rest_x_matchup": {"parents": ["rest", "matchup"], "form": "fraction_of_parent_matchup_component"},
    },
    "totals": {
        "weather_total": {"parents": ["evidence:prior_weather_total"], "target": "total", "owner": "weather"},
    },
}


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _f(row: Dict[str, Any], key: str, default: float = 0.0) -> float:
    value = row.get(key, default)
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_utc(value: str) -> dt.datetime:
    if not value:
        raise ValueError("missing timestamp")
    stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.timezone.utc)
    return stamp.astimezone(dt.timezone.utc)


def game_kickoff(game: Dict[str, Any]) -> dt.datetime:
    if game.get("date"):
        return parse_utc(str(game["date"]))
    return parse_utc(f"{game['gameday']}T{game.get('gametime') or '00:00'}Z")


def _result_complete(game: Dict[str, Any]) -> bool:
    home = game.get("home_score", game.get("scoreHome", game.get("homeScore")))
    away = game.get("away_score", game.get("scoreAway", game.get("awayScore")))
    if home in (None, "") or away in (None, ""):
        return False
    try:
        float(home), float(away)
    except (TypeError, ValueError):
        return False
    return True


def prior_game_ids(games: Sequence[Dict[str, Any]], target_kickoff: dt.datetime,
                   season: Any, buffer_minutes: int = COMPLETION_BUFFER_MINUTES) -> List[str]:
    """Same-season game IDs safely completed before the target kickoff cutoff."""
    cutoff = target_kickoff - dt.timedelta(minutes=buffer_minutes)
    out = []
    for game in games:
        if str(game.get("season")) != str(season):
            continue
        try:
            kick = game_kickoff(game)
        except (ValueError, KeyError, TypeError):
            continue
        if kick < cutoff:
            out.append(str(game["game_id"]))
    return sorted(out)


def team_metrics(prior_games: Sequence[Dict[str, Any]], team: str) -> Dict[str, Any]:
    """Exact team metrics used by ForecastEdge Model B's 0% recent formula."""
    rows = []
    ordered = sorted(prior_games, key=lambda g: (game_kickoff(g), str(g.get("game_id"))))
    for game in ordered:
        if not _result_complete(game):
            continue
        hs = _f(game, "home_score" if "home_score" in game else "homeScore")
        aws = _f(game, "away_score" if "away_score" in game else "awayScore")
        if game.get("home") == team:
            rows.append((hs, aws))
        elif game.get("away") == team:
            rows.append((aws, hs))
    n = len(rows)
    if not n:
        return {"games": 0, "pointsFor": None, "pointsAgainst": None,
                "pointDifferential": None, "recentDifferential": None, "winPct": None}
    wins = sum(a > b for a, b in rows)
    ties = sum(a == b for a, b in rows)
    recent = rows[-3:]
    return {
        "games": n,
        "pointsFor": round(sum(a for a, _ in rows) / n, 2),
        "pointsAgainst": round(sum(b for _, b in rows) / n, 2),
        "pointDifferential": round(sum(a - b for a, b in rows) / n, 2),
        "recentDifferential": round(sum(a - b for a, b in recent) / len(recent), 2),
        "winPct": round((wins + 0.5 * ties) / n, 4),
    }


def model_b_baseline(prior_games: Sequence[Dict[str, Any]], home: str, away: str,
                     prior_all_games: Optional[Sequence[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Exact Model B control: season PD difference + 1.5 home edge."""
    hm = team_metrics(prior_games, home)
    am = team_metrics(prior_games, away)
    eligible = hm["games"] >= 2 and am["games"] >= 2
    result = {"eligible": eligible, "home_metrics": hm, "away_metrics": am,
              "home_edge": None, "pick": None, "total": None,
              "home_score": None, "away_score": None}
    if not eligible:
        return result
    edge = hm["pointDifferential"] - am["pointDifferential"] + 1.5
    totals = []
    for game in (prior_all_games if prior_all_games is not None else prior_games):
        if not _result_complete(game):
            continue
        hs = _f(game, "home_score" if "home_score" in game else "homeScore")
        aws = _f(game, "away_score" if "away_score" in game else "awayScore")
        totals.append(hs + aws)
    total = round(sum(totals) / len(totals), 2) if totals else 45.0
    result.update({
        "home_edge": round(edge, 4),
        "pick": home if edge >= 0 else away,
        "total": total,
        "home_score": round(total / 2 + edge / 2, 2),
        "away_score": round(total / 2 - edge / 2, 2),
    })
    return result


def availability_weight(status: Optional[str], source: Optional[str], cfg: Dict[str, float] = CONFIG) -> float:
    """1.0 for verified final Out/Doubtful, 0.5 for timestamped provisional DNP, else 0."""
    if not status or not source:
        return 0.0
    if source == "final_game_status":
        return 1.0 if status in ("Out", "Doubtful") else 0.0
    if source == "practice_report_provisional":
        return cfg["provisional_practice_weight"] if status == "Did Not Participate In Practice" else 0.0
    return 0.0


def weather_penalty(weather: Optional[Dict[str, Any]], roof: Optional[str],
                    cfg: Dict[str, float] = CONFIG) -> Tuple[Optional[float], float, List[str]]:
    """Total-points weather penalty (first-order, total only), or None if missing."""
    flags: List[str] = []
    roof_norm = (roof or "").strip().lower()
    if roof_norm in ("dome", "closed"):
        return 0.0, 0.0, flags
    if roof_norm not in ("outdoors", "open"):
        flags.append("roof_status_missing")
    if not weather:
        flags.append("weather_forecast_missing")
        return None, 0.0, flags
    try:
        wind = float(weather["wind_mph"])
        temp = float(weather["temp_f"])
        precip = float(weather.get("precip_mm", 0.0) or 0.0)
    except (KeyError, TypeError, ValueError):
        flags.append("weather_forecast_invalid")
        return None, 0.0, flags
    if not all(math.isfinite(x) for x in (wind, temp, precip)):
        flags.append("weather_forecast_invalid")
        return None, 0.0, flags
    penalty = (
        cfg["weather_wind_per_mph_over_10"] * max(0.0, wind - 10.0)
        + cfg["weather_cold_per_degree_under_32"] * max(0.0, 32.0 - temp)
        + cfg["weather_precip_per_mm_over_0_5"] * max(0.0, precip - 0.5)
    )
    return round(min(cfg["weather_total_cap"], penalty), 4), wind, flags


def _side_penalty(side: Dict[str, Any], cfg: Dict[str, float] = CONFIG) -> Dict[str, Any]:
    """First-order availability penalty from disjoint player buckets."""
    def identity(player: Dict[str, Any]) -> str:
        pid = str(player.get("player_id") or "").strip().lower()
        name = " ".join(str(player.get("name") or "").strip().lower().split())
        return pid if pid else name

    used: set[str] = set()
    verified = bool(side.get("injury_evidence_timestamp_verified"))
    qb = side.get("qb") or {}
    qb_weight = availability_weight(qb.get("status"), qb.get("status_source"), cfg) if verified else 0.0
    qb_pen = cfg["qb_out_points"] * -1.0 * qb_weight
    qb_id = identity(qb) if qb_weight > 0 else ""
    if qb_id:
        used.add(qb_id)

    ol_players = []
    for p in (side.get("oline") or []) if verified else []:
        pid = identity(p)
        w = availability_weight(p.get("status"), p.get("status_source"), cfg)
        if w > 0 and pid not in used:
            ol_players.append({**p, "weight": w})
            used.add(pid)
    ol_used = sorted(ol_players, key=lambda p: (-p["weight"], p.get("name", "")))[: int(cfg["ol_out_max_players"])]
    ol_weight = sum(p["weight"] for p in ol_used)
    ol_pen = cfg["ol_out_points_each"] * -1.0 * ol_weight

    rec_players = []
    for p in (side.get("receivers") or []) if verified else []:
        pid = identity(p)
        w = availability_weight(p.get("status"), p.get("status_source"), cfg)
        if w > 0 and pid not in used:
            rec_players.append({**p, "weight": w})
            used.add(pid)
    rec_used = sorted(rec_players, key=lambda p: (-p["weight"], p.get("name", "")))[: int(cfg["receiver_out_max_players"])]
    rec_weight = sum(p["weight"] for p in rec_used)
    rec_pen = cfg["receiver_out_points_each"] * -1.0 * rec_weight

    return {
        "qb_weight": round(qb_weight, 4), "qb_penalty": round(qb_pen, 4),
        "qb_unavailable": qb_weight > 0,
        "oline_injured": [p.get("name") for p in ol_used],
        "oline_weight": round(ol_weight, 4), "oline_penalty": round(ol_pen, 4),
        "receivers_out": [p.get("name") for p in rec_used],
        "receiver_weight": round(rec_weight, 4), "receiver_penalty": round(rec_pen, 4),
        "availability_zone_penalty": round(qb_pen + ol_pen + rec_pen, 4),
        "identity_bucket_count": int(qb_weight > 0) + len(ol_used) + len(rec_used),
    }


def calibration_sha256() -> str:
    """Canonical SHA-256 of prespecified coefficients, evidence policy, and DAG."""
    payload = {"calibration_id": CALIBRATION_ID, "config": CONFIG,
               "evidence_policy": EVIDENCE_POLICY, "causal_graph": CAUSAL_GRAPH}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_causal_graph() -> List[str]:
    errors: List[str] = []
    first = set(CAUSAL_GRAPH["first_order"])
    for name, spec in CAUSAL_GRAPH["second_order"].items():
        parents = spec.get("parents") or []
        if not (1 <= len(parents) <= 2) or any(p not in first for p in parents):
            errors.append(f"{name}: invalid parent set")
        if len(set(parents)) != len(parents):
            errors.append(f"{name}: duplicate parents")
    evidence_owner: Dict[str, str] = {}
    for name, spec in CAUSAL_GRAPH["first_order"].items():
        for ev in spec.get("evidence", []):
            if ev in evidence_owner:
                errors.append(f"evidence {ev} reused by {evidence_owner[ev]} and {name}")
            evidence_owner[ev] = name
    return errors


def validate_pregame_evidence(pregame: Dict[str, Any]) -> None:
    """Fail closed if any admitted evidence lacks a verified pre-cutoff timestamp."""
    ev = pregame.get("evidence_timestamps") or {}
    if not ev:
        raise ValueError(f"{pregame.get('game_id')}: missing evidence_timestamps")
    kick = game_kickoff(pregame)
    cutoff = kick - dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES)
    declared_kick = parse_utc(ev.get("target_kickoff_utc", ""))
    if declared_kick != kick:
        raise ValueError(f"{pregame.get('game_id')}: target kickoff timestamp mismatch")
    declared_cutoff = parse_utc(ev.get("history_cutoff_utc", ""))
    if declared_cutoff != cutoff:
        raise ValueError(f"{pregame.get('game_id')}: cutoff timestamp mismatch")
    latest_prior_kick = ev.get("latest_prior_kickoff_utc")
    if latest_prior_kick and parse_utc(latest_prior_kick) >= cutoff:
        raise ValueError(f"{pregame.get('game_id')}: prior game kickoff after history cutoff")
    latest_prior = ev.get("latest_prior_available_at_utc")
    if latest_prior and parse_utc(latest_prior) >= kick:
        raise ValueError(f"{pregame.get('game_id')}: prior game evidence not pregame")
    weather_available = ev.get("weather_available_at_utc")
    if weather_available and parse_utc(weather_available) >= kick:
        raise ValueError(f"{pregame.get('game_id')}: weather evidence not pregame")
    max_injury = ev.get("max_injury_available_at_utc")
    if max_injury and parse_utc(max_injury) >= kick:
        raise ValueError(f"{pregame.get('game_id')}: injury evidence not pregame")
    if ev.get("all_evidence_before_cutoff") is not True:
        raise ValueError(f"{pregame.get('game_id')}: evidence timestamp audit failed")


def _scores_from_margin(total: float, margin: float) -> Tuple[float, float, float]:
    total_out = max(0.0, total)
    total_out = max(total_out, abs(margin))
    return total_out, total_out / 2.0 + margin / 2.0, total_out / 2.0 - margin / 2.0


def predict_research2(pregame: Dict[str, Any], cfg: Dict[str, float] = CONFIG) -> Dict[str, Any]:
    """Predict baseline Model B, B-FO, and B-SO from one pregame snapshot."""
    home = pregame["home"]
    away = pregame["away"]
    if pregame.get("prior_games"):
        prior = sorted(pregame.get("prior_games") or [], key=lambda g: (game_kickoff(g), str(g.get("game_id"))))
        prior_all = pregame.get("prior_league_games") or prior
        base = model_b_baseline(prior, home, away, prior_all)
    else:
        bm = pregame.get("baseline_metrics") or {}
        hm = bm.get("home") or {}
        am = bm.get("away") or {}
        eligible = (hm.get("games") or 0) >= 2 and (am.get("games") or 0) >= 2
        if not eligible:
            base = {"eligible": False, "home_metrics": hm, "away_metrics": am}
        else:
            edge = hm["pointDifferential"] - am["pointDifferential"] + 1.5
            total = float(bm.get("prior_league_total") if bm.get("prior_league_total") not in (None, "") else 45.0)
            base = {
                "eligible": True, "home_metrics": hm, "away_metrics": am,
                "home_edge": round(edge, 4), "pick": home if edge >= 0 else away,
                "total": round(total, 2), "home_score": round(total / 2 + edge / 2, 2),
                "away_score": round(total / 2 - edge / 2, 2),
            }
    if not base["eligible"]:
        return {"game_id": pregame["game_id"], "season": pregame["season"], "week": pregame["week"],
                "date": pregame["date"], "home": home, "away": away,
                "status": "SKIPPED_INSUFFICIENT_HISTORY", "missing": ["insufficient_prior_games"],
                "baseline": base}
    validate_pregame_evidence(pregame)

    missing: List[str] = []
    inputs = pregame.get("inputs") or {}
    sides_raw = inputs.get("sides") or {}
    home_side = sides_raw.get(home) or {}
    away_side = sides_raw.get(away) or {}
    hp = _side_penalty(home_side, cfg)
    ap = _side_penalty(away_side, cfg)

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
        cfg["def_disruption_points_per_z"] * (def_z[home] - def_z[away]),
        -cfg["def_disruption_cap"], cfg["def_disruption_cap"],
    )

    matchup = inputs.get("matchup") or {}
    pass_edge = matchup.get("home_pass_edge")
    rush_edge = matchup.get("home_rush_edge")
    pass_points = rush_points = matchup_adj = pass_applied = 0.0
    if pass_edge is None or rush_edge is None:
        missing.append("matchup_missing")
    else:
        try:
            pass_points = float(pass_edge) * cfg["matchup_pass_points_per_yd_per_att"]
            rush_points = float(rush_edge) * cfg["matchup_rush_points_per_yd_per_carry"]
            matchup_adj = clamp(pass_points + rush_points, -cfg["matchup_cap"], cfg["matchup_cap"])
            pass_applied = clamp(pass_points, -cfg["matchup_cap"], cfg["matchup_cap"])
        except (TypeError, ValueError):
            missing.append("matchup_invalid")
            pass_points = rush_points = matchup_adj = pass_applied = 0.0

    rest = inputs.get("rest") or {}
    hr, ar = rest.get("home_days"), rest.get("away_days")
    rest_diff = rest_adj = 0.0
    if hr is None or ar is None:
        missing.append("rest_missing")
    else:
        try:
            rest_diff = clamp(float(hr) - float(ar), -7.0, 7.0)
            rest_adj = clamp(cfg["rest_points_per_day"] * rest_diff, -cfg["rest_cap"], cfg["rest_cap"])
        except (TypeError, ValueError):
            missing.append("rest_invalid")
            rest_diff = rest_adj = 0.0

    weather = inputs.get("weather")
    roof = pregame.get("roof")
    w_pen, wind_mph, w_flags = weather_penalty(weather, roof, cfg)
    missing.extend(w_flags)
    if w_pen is None:
        total_penalty = 0.0
        w_pen = None
    else:
        total_penalty = w_pen

    first_order_parts = {
        "qb_availability": round(hp["qb_penalty"] - ap["qb_penalty"], 4),
        "oline_injuries": round(hp["oline_penalty"] - ap["oline_penalty"], 4),
        "receivers": round(hp["receiver_penalty"] - ap["receiver_penalty"], 4),
        "defensive_disruption": round(def_adj, 4),
        "rest": round(rest_adj, 4),
        "matchup": round(matchup_adj, 4),
    }
    first_order_raw = sum(first_order_parts.values())
    first_order_total = clamp(first_order_raw, -cfg["first_order_cap"], cfg["first_order_cap"])
    margin_fo = base["home_edge"] + first_order_total
    pick_fo = home if margin_fo >= 0 else away

    # ------------------------------------------------------------------
    # Incremental second-order terms. Each is a bounded fraction/modifier of
    # its first-order parent. It cannot be nonzero when its parent is zero.
    # ------------------------------------------------------------------
    second_parts: Dict[str, float] = {}

    qb_x = (
        hp["qb_penalty"] * cfg["qb_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[away])
        - ap["qb_penalty"] * cfg["qb_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[home])
    )
    second_parts["qb_x_opp_disruption"] = clamp(qb_x, -cfg["qb_x_opp_disruption_cap"], cfg["qb_x_opp_disruption_cap"])

    ol_x = (
        hp["oline_penalty"] * cfg["ol_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[away])
        - ap["oline_penalty"] * cfg["ol_x_opp_disruption_fraction_per_z"] * max(0.0, def_z[home])
    )
    second_parts["oline_x_opp_disruption"] = clamp(ol_x, -cfg["ol_x_opp_disruption_cap"], cfg["ol_x_opp_disruption_cap"])

    rec_x = (
        hp["receiver_penalty"] * cfg["receiver_x_qb_fraction_per_qb_weight"] * min(1.0, hp["qb_weight"])
        - ap["receiver_penalty"] * cfg["receiver_x_qb_fraction_per_qb_weight"] * min(1.0, ap["qb_weight"])
    )
    second_parts["receivers_x_qb"] = clamp(rec_x, -cfg["receiver_x_qb_cap"], cfg["receiver_x_qb_cap"])

    roof_norm = (roof or "").strip().lower()
    if roof_norm in ("dome", "closed") or w_pen is None:
        wind_factor = 1.0
    else:
        wind_factor = clamp(
            1.0 - cfg["weather_pass_damping_per_mph_over_10"] * max(0.0, wind_mph - 10.0),
            cfg["weather_pass_damping_floor"], 1.0,
        )
    matchup_so = clamp(wind_factor * pass_points + rush_points, -cfg["matchup_cap"], cfg["matchup_cap"])
    weather_matchup_x = clamp(matchup_so - matchup_adj, -cfg["weather_x_pass_cap"], cfg["weather_x_pass_cap"])
    second_parts["weather_x_pass_matchup"] = weather_matchup_x

    def short_week_ol(days: Optional[Any], ol_pen: float) -> float:
        if days is None or ol_pen == 0.0:
            return 0.0
        try:
            d = float(days)
        except (TypeError, ValueError):
            return 0.0
        if d >= cfg["rest_x_ol_short_week_days"]:
            return 0.0
        missing_days = cfg["rest_x_ol_short_week_days"] - d
        return ol_pen * cfg["rest_x_ol_fraction_per_missing_day"] * missing_days

    rest_ol_x = short_week_ol(hr, hp["oline_penalty"]) - short_week_ol(ar, ap["oline_penalty"])
    second_parts["rest_x_oline"] = clamp(rest_ol_x, -cfg["rest_x_ol_cap"], cfg["rest_x_ol_cap"])

    rest_matchup_x = clamp(
        cfg["rest_x_matchup_fraction_per_week"] * (rest_diff / 7.0) * matchup_adj,
        -cfg["rest_x_matchup_cap"], cfg["rest_x_matchup_cap"],
    )
    second_parts["rest_x_matchup"] = rest_matchup_x

    second_parts = {k: round(float(v), 4) for k, v in second_parts.items()}
    second_raw = sum(second_parts.values())
    second_total = clamp(second_raw, -cfg["second_order_cap"], cfg["second_order_cap"])
    second_scale = (second_total / second_raw) if second_raw else 0.0
    second_parts_scaled = {k: round(v * second_scale, 4) for k, v in second_parts.items()}

    adjustment_so_raw = first_order_total + second_total
    adjustment_so = clamp(adjustment_so_raw, -cfg["final_adjustment_cap"], cfg["final_adjustment_cap"])
    margin_so = base["home_edge"] + adjustment_so
    pick_so = home if margin_so >= 0 else away

    base_total = base["total"]
    adjusted_total = max(0.0, base_total - total_penalty)
    total_fo, home_fo, away_fo = _scores_from_margin(adjusted_total, margin_fo)
    total_so, home_so, away_so = _scores_from_margin(adjusted_total, margin_so)

    # Double-counting audit: every nonzero second-order term must have all of
    # its first-order parents nonzero. Wind/pass requires nonzero pass matchup.
    parent_checks = {
        "qb_x_opp_disruption": abs(second_parts["qb_x_opp_disruption"]) <= 1e-12 or (
            (hp["qb_weight"] > 0 and def_z[away] > 0) or (ap["qb_weight"] > 0 and def_z[home] > 0)),
        "oline_x_opp_disruption": abs(second_parts["oline_x_opp_disruption"]) <= 1e-12 or (
            (hp["oline_weight"] > 0 and def_z[away] > 0) or (ap["oline_weight"] > 0 and def_z[home] > 0)),
        "receivers_x_qb": abs(second_parts["receivers_x_qb"]) <= 1e-12 or (
            (hp["receiver_weight"] > 0 and hp["qb_weight"] > 0) or (ap["receiver_weight"] > 0 and ap["qb_weight"] > 0)),
        "weather_x_pass_matchup": abs(second_parts["weather_x_pass_matchup"]) <= 1e-12 or (
            abs(pass_points) > 1e-12 and wind_factor < 1.0),
        "rest_x_oline": abs(second_parts["rest_x_oline"]) <= 1e-12 or (
            (hp["oline_weight"] > 0 and hr is not None and float(hr) < cfg["rest_x_ol_short_week_days"])
            or (ap["oline_weight"] > 0 and ar is not None and float(ar) < cfg["rest_x_ol_short_week_days"])),
        "rest_x_matchup": abs(second_parts["rest_x_matchup"]) <= 1e-12 or (
            abs(rest_diff) > 1e-12 and abs(matchup_adj) > 1e-12),
    }
    causal_violations = [k for k, ok in parent_checks.items() if not ok]

    return {
        "game_id": pregame["game_id"], "season": pregame["season"], "week": pregame["week"],
        "date": pregame["date"], "home": home, "away": away,
        "status": "PREDICTED", "missing": sorted(set(missing)),
        "evidence_timestamps": pregame.get("evidence_timestamps"),
        "baseline": {
            "pick": base["pick"], "predicted_margin": round(base["home_edge"], 4),
            "predicted_total": round(base_total, 4),
            "predicted_home_score": round(base["home_score"], 4),
            "predicted_away_score": round(base["away_score"], 4),
            "home_metrics": base["home_metrics"], "away_metrics": base["away_metrics"],
        },
        "b_fo": {
            "pick": pick_fo, "predicted_margin": round(margin_fo, 4),
            "predicted_total": round(total_fo, 4),
            "predicted_home_score": round(home_fo, 4),
            "predicted_away_score": round(away_fo, 4),
            "weather_total_penalty": round(total_penalty, 4),
            "wind_mph": round(wind_mph, 2), "wind_factor": round(wind_factor, 4),
        },
        "b_so": {
            "pick": pick_so, "predicted_margin": round(margin_so, 4),
            "predicted_total": round(total_so, 4),
            "predicted_home_score": round(home_so, 4),
            "predicted_away_score": round(away_so, 4),
            "weather_total_penalty": round(total_penalty, 4),
            "wind_mph": round(wind_mph, 2), "wind_factor": round(wind_factor, 4),
        },
        "adjustments": {
            "first_order": first_order_parts,
            "first_order_raw": round(first_order_raw, 4),
            "first_order_total": round(first_order_total, 4),
            "second_order": second_parts_scaled,
            "second_order_raw": round(second_raw, 4),
            "second_order_total": round(second_total, 4),
            "weather_total_penalty": round(total_penalty, 4),
            "total_adjustment_fo": round(first_order_total, 4),
            "total_adjustment_so": round(adjustment_so, 4),
            "clamped_first_order": abs(first_order_raw) > cfg["first_order_cap"] + 1e-9,
            "clamped_second_order": abs(second_raw) > cfg["second_order_cap"] + 1e-9,
            "clamped_total_adjustment_so": abs(adjustment_so_raw) > cfg["final_adjustment_cap"] + 1e-9,
        },
        "causal_audit": {
            "second_order_parent_checks": parent_checks,
            "violations": causal_violations,
            "player_buckets_exclusive": True,
            "first_order_evidence_disjoint": True,
            "second_order_is_incremental_modifier": True,
        },
        "team_evidence": {
            "home": {
                "availability": {k: hp[k] for k in ("qb_weight", "qb_penalty", "oline_weight", "oline_penalty",
                                                     "receiver_weight", "receiver_penalty", "oline_injured", "receivers_out")},
                "defensive_disruption_z": round(def_z[home], 4), "rest_days": hr,
                "injury_evidence_timestamp_verified": bool(home_side.get("injury_evidence_timestamp_verified")),
            },
            "away": {
                "availability": {k: ap[k] for k in ("qb_weight", "qb_penalty", "oline_weight", "oline_penalty",
                                                     "receiver_weight", "receiver_penalty", "oline_injured", "receivers_out")},
                "defensive_disruption_z": round(def_z[away], 4), "rest_days": ar,
                "injury_evidence_timestamp_verified": bool(away_side.get("injury_evidence_timestamp_verified")),
            },
            "matchup": {"home_pass_edge": pass_edge, "home_rush_edge": rush_edge},
            "weather": weather, "roof": roof,
        },
        "disagreements": {
            "fo_vs_baseline": pick_fo != base["pick"],
            "so_vs_baseline": pick_so != base["pick"],
            "so_vs_fo": pick_so != pick_fo,
        },
    }


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def wilson_interval(k: int, n: int, z: float = 1.959963984540054) -> Optional[List[float]]:
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return [round(max(0.0, center - half) * 100, 3), round(min(1.0, center + half) * 100, 3)]


def mcnemar_exact(a_only: int, b_only: int) -> Optional[float]:
    """Exact two-sided McNemar p-value (binomial test on discordant pairs)."""
    n = a_only + b_only
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(a_only, b_only) + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def _paired_bootstrap_ci(rows: Sequence[Dict[str, Any]], fn, n_boot: int = 2000,
                         seed: int = 20261217) -> Optional[List[float]]:
    if not rows:
        return None
    rng = random.Random(seed)
    n = len(rows)
    values = []
    for _ in range(n_boot):
        sample = [rows[rng.randrange(n)] for _ in range(n)]
        values.append(fn(sample))
    values.sort()
    return [round(values[int(0.025 * (len(values) - 1))], 4),
            round(values[int(0.975 * (len(values) - 1))], 4)]


def _score_summary(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(rows)
    if not n:
        return {"n": 0, "correct": 0, "accuracy_pct": None, "accuracy_ci95_pct": None,
                "margin_mae": None, "margin_rmse": None, "score_mae": None,
                "score_rmse": None, "total_mae": None, "total_rmse": None}
    wins = sum(1 for r in rows if r["correct"])
    margin_errs = [abs(r["pred_margin"] - r["actual_margin"]) for r in rows]
    score_errs = []
    for r in rows:
        score_errs.append(abs(r["pred_home"] - r["actual_home"]))
        score_errs.append(abs(r["pred_away"] - r["actual_away"]))
    total_errs = [abs((r["pred_home"] + r["pred_away"]) - (r["actual_home"] + r["actual_away"])) for r in rows]
    return {
        "n": n, "correct": wins,
        "accuracy_pct": round(100.0 * wins / n, 3),
        "accuracy_ci95_pct": wilson_interval(wins, n),
        "margin_mae": round(sum(margin_errs) / n, 3),
        "margin_rmse": round((sum(e * e for e in margin_errs) / n) ** 0.5, 3),
        "score_mae": round(sum(score_errs) / len(score_errs), 3),
        "score_rmse": round((sum(e * e for e in score_errs) / len(score_errs)) ** 0.5, 3),
        "total_mae": round(sum(total_errs) / n, 3),
        "total_rmse": round((sum(e * e for e in total_errs) / n) ** 0.5, 3),
    }


def _model_rows(records: Sequence[Dict[str, Any]], outcomes: Dict[str, Dict[str, Any]],
                model_key: str) -> List[Dict[str, Any]]:
    rows = []
    for rec in records:
        if rec.get("status") != "PREDICTED":
            continue
        outcome = outcomes.get(str(rec["game_id"]))
        if not outcome or outcome.get("home_score") is None or outcome.get("away_score") is None:
            continue
        hs = float(outcome["home_score"])
        aws = float(outcome["away_score"])
        if hs == aws:
            continue
        pred = rec.get(model_key) or {}
        pick = pred.get("pick")
        margin = pred.get("predicted_margin")
        home_score = pred.get("predicted_home_score")
        away_score = pred.get("predicted_away_score")
        if pick not in (rec["home"], rec["away"]) or margin is None:
            continue
        actual_winner = rec["home"] if hs > aws else rec["away"]
        spread = outcome.get("spread_line")
        favorite = None
        if spread not in (None, ""):
            try:
                sp = float(spread)
                if sp > 0:
                    favorite = rec["home"]
                elif sp < 0:
                    favorite = rec["away"]
            except (TypeError, ValueError):
                favorite = None
        underdog = (rec["away"] if favorite == rec["home"] else rec["home"]) if favorite else None
        rows.append({
            "game_id": rec["game_id"], "season": rec["season"], "week": rec["week"],
            "home": rec["home"], "away": rec["away"],
            "pred_pick": pick, "actual_winner": actual_winner, "correct": pick == actual_winner,
            "pred_margin": float(margin), "actual_margin": hs - aws,
            "pred_home": float(home_score), "pred_away": float(away_score),
            "actual_home": hs, "actual_away": aws,
            "actual_abs_margin": abs(hs - aws),
            "market_favorite": favorite, "market_underdog": underdog,
            "model_pick_is_market_underdog": bool(underdog and pick == underdog),
            "upset": bool(underdog and actual_winner == underdog),
        })
    return rows


def _pairwise_summary(rows_a: List[Dict[str, Any]], rows_b: List[Dict[str, Any]],
                      label_a: str, label_b: str) -> Dict[str, Any]:
    """Compare model B (later) minus model A (earlier) on aligned rows."""
    a_by = {r["game_id"]: r for r in rows_a}
    b_by = {r["game_id"]: r for r in rows_b}
    ids = sorted(set(a_by) & set(b_by))
    a = [a_by[i] for i in ids]
    b = [b_by[i] for i in ids]

    def accuracy_diff(sample):
        if not sample:
            return 0.0
        ca = sum(1 for r in sample if a_by[r["game_id"]]["correct"])
        cb = sum(1 for r in sample if r["correct"])
        return (cb - ca) / len(sample) * 100.0

    def margin_mae_diff(sample):
        if not sample:
            return 0.0
        ma = sum(abs(a_by[r["game_id"]]["pred_margin"] - r["actual_margin"]) for r in sample) / len(sample)
        mb = sum(abs(r["pred_margin"] - r["actual_margin"]) for r in sample) / len(sample)
        return mb - ma

    def score_mae_diff(sample):
        if not sample:
            return 0.0
        def sm(rows):
            vals = []
            for r in rows:
                vals.extend([abs(r["pred_home"] - r["actual_home"]), abs(r["pred_away"] - r["actual_away"])])
            return sum(vals) / len(vals)
        return sm(sample) - sm([a_by[r["game_id"]] for r in sample])

    def total_mae_diff(sample):
        if not sample:
            return 0.0
        def tm(rows):
            return sum(abs((r["pred_home"] + r["pred_away"]) - (r["actual_home"] + r["actual_away"])) for r in rows) / len(rows)
        return tm(sample) - tm([a_by[r["game_id"]] for r in sample])

    a_only = sum(1 for x, y in zip(a, b) if x["correct"] and not y["correct"])
    b_only = sum(1 for x, y in zip(a, b) if not x["correct"] and y["correct"])
    both = sum(1 for x, y in zip(a, b) if x["correct"] and y["correct"])
    neither = len(ids) - a_only - b_only - both
    disagreement_ids = {x["game_id"] for x in a if x["pred_pick"] != b_by[x["game_id"]]["pred_pick"]}

    def disagreement_summary(rows):
        vals = [r for r in rows if r["game_id"] in disagreement_ids]
        wins = sum(1 for r in vals if r["correct"])
        return {"n": len(vals), "correct": wins,
                "accuracy_pct": round(100.0 * wins / len(vals), 3) if vals else None,
                "accuracy_ci95_pct": wilson_interval(wins, len(vals)) if vals else None}

    return {
        "direction": f"{label_b} minus {label_a}",
        "n": len(ids),
        "accuracy_diff_pp": round(accuracy_diff(b), 3),
        "accuracy_diff_pp_bootstrap_ci95": _paired_bootstrap_ci(b, accuracy_diff),
        "mcnemar_exact_p_two_sided": mcnemar_exact(a_only, b_only),
        "discordant_counts": {
            f"{label_a}_only_correct": a_only, f"{label_b}_only_correct": b_only,
            "both_correct": both, "both_wrong": neither,
        },
        "margin_mae_diff": round(margin_mae_diff(b), 3),
        "margin_mae_diff_bootstrap_ci95": _paired_bootstrap_ci(b, margin_mae_diff),
        "score_mae_diff": round(score_mae_diff(b), 3),
        "score_mae_diff_bootstrap_ci95": _paired_bootstrap_ci(b, score_mae_diff),
        "total_mae_diff": round(total_mae_diff(b), 3),
        "total_mae_diff_bootstrap_ci95": _paired_bootstrap_ci(b, total_mae_diff),
        "disagreements": {
            "total": len(disagreement_ids),
            label_a: disagreement_summary(a),
            label_b: disagreement_summary(b),
        },
    }


def _missing_counts(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    counts: Dict[str, int] = {}
    predicted = skipped = 0
    for rec in records:
        if rec.get("status") != "PREDICTED":
            skipped += 1
        else:
            predicted += 1
        for flag in rec.get("missing") or []:
            counts[flag] = counts.get(flag, 0) + 1
    categories: Dict[str, int] = {}
    for flag, n in counts.items():
        category = flag.split(":", 1)[1] if ":" in flag else flag
        categories[category] = categories.get(category, 0) + n
    return {
        "predicted_games": predicted, "skipped_games": skipped,
        "games_with_any_missing": sum(1 for r in records if (r.get("missing") or [])),
        "flag_counts": dict(sorted(counts.items())),
        "flag_category_totals": dict(sorted(categories.items())),
    }


def _timestamp_audit(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    predicted = [r for r in records if r.get("status") == "PREDICTED"]
    all_before = sum(1 for r in predicted if (r.get("evidence_timestamps") or {}).get("all_evidence_before_cutoff") is True)
    weather_ok = sum(1 for r in predicted if (r.get("evidence_timestamps") or {}).get("weather_available_at_utc"))
    injury_team_games = sum(
        1 for r in predicted for side in ("home", "away")
        if (r.get("team_evidence") or {}).get(side, {}).get("injury_evidence_timestamp_verified")
    )
    total_team_games = 2 * len(predicted)
    by_season = {}
    for season in sorted({str(r["season"]) for r in predicted}):
        recs = [r for r in predicted if str(r["season"]) == season]
        by_season[season] = {
            "predicted": len(recs),
            "all_evidence_before_cutoff": sum(1 for r in recs if (r.get("evidence_timestamps") or {}).get("all_evidence_before_cutoff") is True),
            "weather_available_before_kickoff": sum(1 for r in recs if (r.get("evidence_timestamps") or {}).get("weather_available_at_utc")),
            "injury_verified_team_games": sum(
                1 for r in recs for side in ("home", "away")
                if (r.get("team_evidence") or {}).get(side, {}).get("injury_evidence_timestamp_verified")
            ),
            "team_games": 2 * len(recs),
        }
    return {
        "predicted_games": len(predicted),
        "all_evidence_before_cutoff_games": all_before,
        "weather_available_before_kickoff_games": weather_ok,
        "injury_timestamp_verified_team_games": injury_team_games,
        "total_team_games": total_team_games,
        "injury_timestamp_unverified_team_games": total_team_games - injury_team_games,
        "by_season": by_season,
        "note": "2025-2026 nflverse injury files lack row timestamps; those rows are excluded and flagged (fail closed).",
    }


def _adjustment_diagnostics(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    predicted = [r for r in records if r.get("status") == "PREDICTED"]
    fo_components = ["qb_availability", "oline_injuries", "receivers", "defensive_disruption", "rest", "matchup"]
    so_components = ["qb_x_opp_disruption", "oline_x_opp_disruption", "receivers_x_qb",
                     "weather_x_pass_matchup", "rest_x_oline", "rest_x_matchup"]
    fo_counts = {k: 0 for k in fo_components}
    so_counts = {k: 0 for k in so_components}
    fo_abs, so_abs, total_so_abs = [], [], []
    clamped_fo = clamped_so = clamped_total_so = 0
    violations = 0
    for r in predicted:
        adj = r.get("adjustments") or {}
        fo = adj.get("first_order") or {}
        so = adj.get("second_order") or {}
        for k in fo_components:
            if abs(float(fo.get(k, 0.0))) > 1e-9:
                fo_counts[k] += 1
        for k in so_components:
            if abs(float(so.get(k, 0.0))) > 1e-9:
                so_counts[k] += 1
        fo_abs.append(abs(float(adj.get("first_order_total", 0.0))))
        so_abs.append(abs(float(adj.get("second_order_total", 0.0))))
        total_so_abs.append(abs(float(adj.get("total_adjustment_so", 0.0))))
        clamped_fo += int(bool(adj.get("clamped_first_order")))
        clamped_so += int(bool(adj.get("clamped_second_order")))
        clamped_total_so += int(bool(adj.get("clamped_total_adjustment_so")))
        violations += len((r.get("causal_audit") or {}).get("violations") or [])
    n = len(predicted) or 1
    return {
        "predicted_games": len(predicted),
        "first_order_nonzero_counts": fo_counts,
        "second_order_nonzero_counts": so_counts,
        "mean_abs_first_order_adjustment_points": round(sum(fo_abs) / n, 4),
        "max_abs_first_order_adjustment_points": round(max(fo_abs) if fo_abs else 0.0, 4),
        "mean_abs_second_order_adjustment_points": round(sum(so_abs) / n, 4),
        "max_abs_second_order_adjustment_points": round(max(so_abs) if so_abs else 0.0, 4),
        "mean_abs_total_so_adjustment_points": round(sum(total_so_abs) / n, 4),
        "max_abs_total_so_adjustment_points": round(max(total_so_abs) if total_so_abs else 0.0, 4),
        "clamped_first_order_games": clamped_fo,
        "clamped_second_order_games": clamped_so,
        "clamped_total_so_games": clamped_total_so,
        "causal_parent_violations": violations,
    }


def evaluate(records: Sequence[Dict[str, Any]], outcomes: Dict[str, Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, List[Dict[str, Any]]]]:
    """Grade all three models on identical games with significance and consistency."""
    base_rows = _model_rows(records, outcomes, "baseline")
    fo_rows = _model_rows(records, outcomes, "b_fo")
    so_rows = _model_rows(records, outcomes, "b_so")
    base_by = {r["game_id"]: r for r in base_rows}
    fo_by = {r["game_id"]: r for r in fo_rows}
    so_by = {r["game_id"]: r for r in so_rows}
    common_ids = sorted(set(base_by) & set(fo_by) & set(so_by))
    base = [base_by[i] for i in common_ids]
    fo = [fo_by[i] for i in common_ids]
    so = [so_by[i] for i in common_ids]

    pair_specs = [
        ("b_fo_minus_baseline", base, fo, "baseline", "b_fo"),
        ("b_so_minus_baseline", base, so, "baseline", "b_so"),
        ("b_so_minus_b_fo", fo, so, "b_fo", "b_so"),
    ]
    pairwise = {name: _pairwise_summary(a, b, la, lb) for name, a, b, la, lb in pair_specs}

    def ids_where(rows, fn):
        return {r["game_id"] for r in rows if fn(r)}

    close3_ids = ids_where(so, lambda r: r["actual_abs_margin"] <= 3)
    close7_ids = ids_where(so, lambda r: r["actual_abs_margin"] <= 7)
    upset_ids = ids_where(so, lambda r: r["upset"])

    def subset(rows, ids):
        return [r for r in rows if r["game_id"] in ids]

    def all_models_subset(ids):
        return {"n": len(ids), "baseline": _score_summary(subset(base, ids)),
                "b_fo": _score_summary(subset(fo, ids)), "b_so": _score_summary(subset(so, ids))}

    def pairwise_subset(ids):
        b_sub, f_sub, s_sub = subset(base, ids), subset(fo, ids), subset(so, ids)
        return {
            "b_fo_minus_baseline": _pairwise_summary(b_sub, f_sub, "baseline", "b_fo"),
            "b_so_minus_baseline": _pairwise_summary(b_sub, s_sub, "baseline", "b_so"),
            "b_so_minus_b_fo": _pairwise_summary(f_sub, s_sub, "b_fo", "b_so"),
        }

    by_season = {}
    seasons = sorted({str(r["season"]) for r in so})
    for season in seasons:
        b = [r for r in base if str(r["season"]) == season]
        f = [r for r in fo if str(r["season"]) == season]
        s = [r for r in so if str(r["season"]) == season]
        s_by = {r["game_id"]: r for r in s}
        b_by = {r["game_id"]: r for r in b}
        f_by = {r["game_id"]: r for r in f}
        by_season[season] = {
            "n": len(s),
            "baseline": _score_summary(b), "b_fo": _score_summary(f), "b_so": _score_summary(s),
            "close_games_le_3_n": sum(1 for r in s if r["actual_abs_margin"] <= 3),
            "close_games_le_7_n": sum(1 for r in s if r["actual_abs_margin"] <= 7),
            "close_le_3_metrics": all_models_subset({r["game_id"] for r in s if r["actual_abs_margin"] <= 3}),
            "close_le_7_metrics": all_models_subset({r["game_id"] for r in s if r["actual_abs_margin"] <= 7}),
            "disagreements": {
                "b_fo_vs_baseline_n": sum(1 for r in s if b_by[r["game_id"]]["pred_pick"] != f_by[r["game_id"]]["pred_pick"]),
                "b_so_vs_baseline_n": sum(1 for r in s if b_by[r["game_id"]]["pred_pick"] != r["pred_pick"]),
                "b_so_vs_b_fo_n": sum(1 for r in s if f_by[r["game_id"]]["pred_pick"] != r["pred_pick"]),
            },
            "accuracy_diff_pp": {
                "b_fo_minus_baseline": round(_score_summary(f)["accuracy_pct"] - _score_summary(b)["accuracy_pct"], 3),
                "b_so_minus_baseline": round(_score_summary(s)["accuracy_pct"] - _score_summary(b)["accuracy_pct"], 3),
                "b_so_minus_b_fo": round(_score_summary(s)["accuracy_pct"] - _score_summary(f)["accuracy_pct"], 3),
            },
        }

    def seasonal_consistency(earlier_rows, later_rows):
        e_by = {r["game_id"]: r for r in earlier_rows}
        out = {}
        diffs = []
        for season in seasons:
            e = [r for r in earlier_rows if str(r["season"]) == season]
            l = [r for r in later_rows if str(r["season"]) == season]
            ae = sum(1 for r in e if r["correct"]) / len(e) * 100.0
            al = sum(1 for r in l if r["correct"]) / len(l) * 100.0
            d = round(al - ae, 3)
            out[season] = d
            diffs.append(d)
        return {
            "accuracy_diff_pp_by_season": out,
            "seasons_improved": sum(1 for d in diffs if d > 1e-9),
            "seasons_tied": sum(1 for d in diffs if abs(d) <= 1e-9),
            "seasons_worse": sum(1 for d in diffs if d < -1e-9),
            "all_seasons_nonnegative": all(d >= -1e-9 for d in diffs),
            "mean_season_diff_pp": round(sum(diffs) / len(diffs), 3),
            "min_season_diff_pp": round(min(diffs), 3),
            "max_season_diff_pp": round(max(diffs), 3),
        }

    summary = {
        "model_version": VERSION,
        "calibration_id": CALIBRATION_ID,
        "calibration_sha256": calibration_sha256(),
        "evaluation_note": (
            "All three models are graded on identical games; ties skipped. Market spread is used only "
            "for evaluation labels (favorite/underdog), never as a model input."
        ),
        "sample_sizes": {
            "completed_records": len(records),
            "graded_games": len(so),
            "skipped_insufficient_history": sum(1 for r in records if r.get("status") == "SKIPPED_INSUFFICIENT_HISTORY"),
            "skipped_ties": len(records) - len(so) - sum(1 for r in records if r.get("status") == "SKIPPED_INSUFFICIENT_HISTORY"),
        },
        "models": {"baseline": _score_summary(base), "b_fo": _score_summary(fo), "b_so": _score_summary(so)},
        "close_game_threshold_counts": {
            "margin_le_1": sum(1 for r in so if r["actual_abs_margin"] <= 1),
            "margin_le_2": sum(1 for r in so if r["actual_abs_margin"] <= 2),
            "margin_le_3": len(close3_ids),
            "margin_le_4": sum(1 for r in so if r["actual_abs_margin"] <= 4),
            "margin_le_5": sum(1 for r in so if r["actual_abs_margin"] <= 5),
            "margin_le_6": sum(1 for r in so if r["actual_abs_margin"] <= 6),
            "margin_le_7": len(close7_ids),
        },
        "close_games_primary_le_3": {
            **all_models_subset(close3_ids),
            "pairwise_comparisons": pairwise_subset(close3_ids),
            "requested_prior_close_games_n": 228,
            "current_snapshot_close_le_3_n": len(close3_ids),
            "reconciliation_note": (
                "The previously reported n=228 close-game list is not present in this branch or chat. "
                "The current strict eligible snapshot gives n=%d at actual margin <=3. No games were "
                "added or imputed to force n=228." % len(close3_ids)
            ),
        },
        "close_games_sensitivity_le_7": {**all_models_subset(close7_ids), "pairwise_comparisons": pairwise_subset(close7_ids)},
        "upset_games_market_underdog_won": {**all_models_subset(upset_ids), "pairwise_comparisons": pairwise_subset(upset_ids)},
        "model_underdog_picks": {
            "baseline": {
                "n": sum(1 for r in base if r["model_pick_is_market_underdog"]),
                "correct": sum(1 for r in base if r["model_pick_is_market_underdog"] and r["correct"]),
                "accuracy_pct": round(100.0 * sum(1 for r in base if r["model_pick_is_market_underdog"] and r["correct"]) /
                                      max(1, sum(1 for r in base if r["model_pick_is_market_underdog"])), 3),
            },
            "b_fo": {
                "n": sum(1 for r in fo if r["model_pick_is_market_underdog"]),
                "correct": sum(1 for r in fo if r["model_pick_is_market_underdog"] and r["correct"]),
                "accuracy_pct": round(100.0 * sum(1 for r in fo if r["model_pick_is_market_underdog"] and r["correct"]) /
                                      max(1, sum(1 for r in fo if r["model_pick_is_market_underdog"])), 3),
            },
            "b_so": {
                "n": sum(1 for r in so if r["model_pick_is_market_underdog"]),
                "correct": sum(1 for r in so if r["model_pick_is_market_underdog"] and r["correct"]),
                "accuracy_pct": round(100.0 * sum(1 for r in so if r["model_pick_is_market_underdog"] and r["correct"]) /
                                      max(1, sum(1 for r in so if r["model_pick_is_market_underdog"])), 3),
            },
        },
        "pairwise_comparisons": pairwise,
        "by_season": by_season,
        "seasonal_consistency": {
            "b_fo_minus_baseline": seasonal_consistency(base, fo),
            "b_so_minus_baseline": seasonal_consistency(base, so),
            "b_so_minus_b_fo": seasonal_consistency(fo, so),
        },
        "missing_data": _missing_counts(records),
        "adjustment_diagnostics": _adjustment_diagnostics(records),
        "timestamp_audit": _timestamp_audit(records),
    }
    return summary, {"baseline": base, "b_fo": fo, "b_so": so}


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pregame", type=Path, required=True)
    parser.add_argument("--outcomes", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    pregame_doc = json.loads(args.pregame.read_text(encoding="utf-8"))
    records = pregame_doc["games"] if isinstance(pregame_doc, dict) else pregame_doc
    outcomes_doc = json.loads(args.outcomes.read_text(encoding="utf-8"))
    outcomes = outcomes_doc["games"] if isinstance(outcomes_doc, dict) else outcomes_doc

    graph_errors = validate_causal_graph()
    if graph_errors:
        raise SystemExit("causal graph invalid: " + "; ".join(graph_errors))
    predicted = [predict_research2(rec) for rec in records]
    summary, rows = evaluate(predicted, outcomes)
    output = {
        "model_version": VERSION, "calibration_id": CALIBRATION_ID,
        "calibration_sha256": calibration_sha256(),
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "summary": summary, "games": predicted,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(output, indent=2) + "\n", encoding="utf-8")
    line = {
        "model_version": VERSION,
        "calibration_sha256": calibration_sha256(),
        "graded_games": summary["sample_sizes"]["graded_games"],
        "baseline_accuracy_pct": summary["models"]["baseline"]["accuracy_pct"],
        "b_fo_accuracy_pct": summary["models"]["b_fo"]["accuracy_pct"],
        "b_so_accuracy_pct": summary["models"]["b_so"]["accuracy_pct"],
        "close_le_3_n": summary["close_games_primary_le_3"]["n"],
        "b_so_minus_baseline_accuracy_pp": summary["pairwise_comparisons"]["b_so_minus_baseline"]["accuracy_diff_pp"],
        "b_so_minus_baseline_mcnemar_p": summary["pairwise_comparisons"]["b_so_minus_baseline"]["mcnemar_exact_p_two_sided"],
    }
    print(json.dumps(line, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
