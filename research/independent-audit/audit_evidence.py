"""Timestamp, leakage, bucket, and missing-evidence checks."""
from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional, Sequence

from audit_core import (
    COMPLETION_BUFFER_MINUTES, FORBIDDEN_PREGAME_KEYS, SEASONS, iso_z, parse_utc,
)


def find_forbidden_keys(obj: Any, found: Optional[List[str]] = None) -> List[str]:
    if found is None:
        found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN_PREGAME_KEYS:
                found.append(key)
            find_forbidden_keys(value, found)
    elif isinstance(obj, list):
        for item in obj:
            find_forbidden_keys(item, found)
    return found


def audit_pregame_leakage(prepared_records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    violations = 0
    examples = []
    for rec in prepared_records:
        found = find_forbidden_keys(rec)
        if found:
            violations += len(found)
            if len(examples) < 5:
                examples.append({"game_id": rec.get("game_id"), "keys": sorted(set(found))})
    return {"pregame_records_checked": len(prepared_records),
            "forbidden_outcome_or_market_keys": violations, "examples": examples}


def audit_timestamps(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    errors: List[str] = []
    counts = {"predicted": 0, "all_before": 0, "weather_ok": 0, "lead_ok": 0,
              "exact_lead": 0, "cutoff_ok": 0, "injury_verified": 0, "team_games": 0}
    by_season = {s: {"predicted": 0, "injury_verified_team_games": 0, "team_games": 0} for s in SEASONS}
    for rec in records:
        ev = rec.get("evidence_timestamps") or {}
        bm = rec.get("baseline_metrics") or {}
        eligible = ((bm.get("home") or {}).get("games", 0) >= 2
                    and (bm.get("away") or {}).get("games", 0) >= 2)
        if not eligible:
            continue
        counts["predicted"] += 1
        season = str(rec["season"])
        by_season[season]["predicted"] += 1
        by_season[season]["team_games"] += 2
        counts["team_games"] += 2
        kick = parse_utc(rec["date"])
        cutoff = kick - dt.timedelta(minutes=COMPLETION_BUFFER_MINUTES)
        if ev.get("history_cutoff_utc") == iso_z(cutoff) and ev.get("target_kickoff_utc") == rec["date"]:
            counts["cutoff_ok"] += 1
        else:
            errors.append(f"{rec['game_id']}: cutoff/target timestamp mismatch")
        if ev.get("latest_prior_kickoff_utc") and parse_utc(ev["latest_prior_kickoff_utc"]) >= cutoff:
            errors.append(f"{rec['game_id']}: prior kickoff after cutoff")
        if ev.get("latest_prior_available_at_utc") and parse_utc(ev["latest_prior_available_at_utc"]) >= kick:
            errors.append(f"{rec['game_id']}: prior evidence not pregame")
        if ev.get("weather_lead_time_hours") == 24:
            counts["lead_ok"] += 1
        if ev.get("weather_available_at_utc") and ev.get("weather_valid_at_utc"):
            avail, valid = parse_utc(ev["weather_available_at_utc"]), parse_utc(ev["weather_valid_at_utc"])
            if avail < kick:
                counts["weather_ok"] += 1
            else:
                errors.append(f"{rec['game_id']}: weather available after kickoff")
            if avail == valid - dt.timedelta(hours=24):
                counts["exact_lead"] += 1
        else:
            errors.append(f"{rec['game_id']}: missing weather timestamps")
        if ev.get("max_injury_available_at_utc") and parse_utc(ev["max_injury_available_at_utc"]) >= kick:
            errors.append(f"{rec['game_id']}: injury timestamp not before kickoff")
        if ev.get("all_evidence_before_cutoff") is not True:
            errors.append(f"{rec['game_id']}: all_evidence_before_cutoff is not true")
        else:
            counts["all_before"] += 1
        sides = (rec.get("inputs") or {}).get("sides") or {}
        for team in (rec["home"], rec["away"]):
            side = sides.get(team) or {}
            if side.get("injury_evidence_timestamp_verified"):
                counts["injury_verified"] += 1
                by_season[season]["injury_verified_team_games"] += 1
    return {
        "predicted_games": counts["predicted"],
        "history_cutoff_matches_target_minus_195m": counts["cutoff_ok"],
        "all_evidence_before_cutoff_games": counts["all_before"],
        "weather_available_before_kickoff_games": counts["weather_ok"],
        "weather_lead_time_24h_games": counts["lead_ok"],
        "weather_available_equals_valid_minus_24h_games": counts["exact_lead"],
        "injury_timestamp_verified_team_games": counts["injury_verified"],
        "total_team_games": counts["team_games"],
        "injury_timestamp_unverified_team_games": counts["team_games"] - counts["injury_verified"],
        "by_season": {s: v for s, v in by_season.items() if v["predicted"] > 0},
        "timestamp_errors": errors[:20], "timestamp_error_count": len(errors),
    }


def player_identity(player: Dict[str, Any]) -> str:
    pid = str(player.get("player_id") or "").strip().lower()
    name = " ".join(str(player.get("name") or "").strip().lower().split())
    return pid if pid else name


def verify_player_bucket_exclusivity(prepared_records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    overlaps = checked_sides = 0
    examples = []
    for rec in prepared_records:
        sides = (rec.get("inputs") or {}).get("sides") or {}
        for team in (rec["home"], rec["away"]):
            side = sides.get(team) or {}
            groups = {
                "qb": [side.get("qb")] if isinstance(side.get("qb"), dict) else [],
                "oline": side.get("oline") or [],
                "receivers": side.get("receivers") or [],
            }
            seen: Dict[str, str] = {}
            checked_sides += 1
            for group, players in groups.items():
                for player in players:
                    ident = player_identity(player)
                    if not ident:
                        continue
                    if ident in seen and seen[ident] != group:
                        overlaps += 1
                        if len(examples) < 5:
                            examples.append({"game_id": rec.get("game_id"), "team": team,
                                             "identity": ident, "groups": [seen[ident], group]})
                    else:
                        seen[ident] = group
    return {"team_sides_checked": checked_sides, "cross_bucket_overlaps": overlaps,
            "overlap_examples": examples}


def audit_missing_coverage(predicted: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    categories: Dict[str, int] = {}
    games_with_any = 0
    for rec in predicted:
        flags = rec.get("missing") or []
        games_with_any += int(bool(flags))
        for flag in flags:
            category = flag.split(":", 1)[1] if ":" in flag else flag
            categories[category] = categories.get(category, 0) + 1
    return {
        "predicted_games": sum(1 for r in predicted if r.get("status") == "PREDICTED"),
        "skipped_insufficient_history": sum(1 for r in predicted if r.get("status") != "PREDICTED"),
        "games_with_any_missing_flag": games_with_any,
        "flag_category_totals": dict(sorted(categories.items())),
    }
