#!/usr/bin/env python3
"""Timestamped QB injury triage for ForecastEdge Injury Intelligence 1.1.

Research only. NO BET. The triage fails closed unless an official team source
has a valid publication timestamp strictly before the cutoff. It never changes
official Model B, frozen predictions, KILLA B, or any production state.
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Iterable

ALLOWED_STATUSES = {
    "concussion_protocol",
    "injury_dnp",
    "questionable",
    "doubtful",
    "out",
    "cleared",
    "confirmed_starter",
    "conditional_backup",
    "healthy_verified",
}
STARTER_STATUSES = {"confirmed_starter", "conditional_backup"}
HEALTH_STATUSES = ALLOWED_STATUSES - STARTER_STATUSES


def parse_utc(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.timezone.utc)


def assess(events: Iterable[dict[str, Any]], scope: dict[str, str], cutoff: str) -> dict[str, Any]:
    cutoff_dt = parse_utc(cutoff)
    if cutoff_dt is None:
        raise ValueError("invalid cutoff")
    game = str(scope.get("game", ""))
    team = str(scope.get("team", ""))
    player = str(scope.get("player", ""))
    eligible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for event in events:
        if (str(event.get("game", "")) != game or str(event.get("team", "")) != team
                or str(event.get("player", "")).casefold() != player.casefold()):
            continue
        published = parse_utc(event.get("published"))
        source = event.get("source")
        status = event.get("status")
        reason = None
        if event.get("official") is not True:
            reason = "NOT_OFFICIAL"
        elif not isinstance(source, str) or not source.startswith("https://"):
            reason = "INVALID_SOURCE"
        elif status not in ALLOWED_STATUSES:
            reason = "UNKNOWN_STATUS"
        elif published is None:
            reason = "INVALID_TIMESTAMP"
        elif published >= cutoff_dt:
            reason = "PUBLISHED_AT_OR_AFTER_CUTOFF"
        if reason:
            rejected.append({"reason": reason, "event": event})
            continue
        eligible.append({**event, "_published_dt": published})
    eligible.sort(key=lambda e: (e["_published_dt"], str(e.get("source", ""))))
    health = [e for e in eligible if e["status"] in HEALTH_STATUSES]
    starter_rows = [e for e in eligible if e["status"] in STARTER_STATUSES]
    last = health[-1] if health else None
    if last is None:
        status = "MISSING"
    elif last["status"] == "out":
        status = "INJURED"
    elif last["status"] in ("cleared", "healthy_verified"):
        status = "HEALTHY_VERIFIED"
    else:
        status = "UNCERTAIN"
    last_starter = starter_rows[-1] if starter_rows else None
    if last_starter is None:
        starter_status = "UNCONFIRMED"
    elif last_starter["status"] == "confirmed_starter":
        starter_status = "CONFIRMED"
    else:
        starter_status = "CONDITIONAL_ONLY"
    clean_evidence = [{k: v for k, v in e.items() if k != "_published_dt"} for e in eligible]
    return {
        "scope": {"game": game, "team": team, "player": player},
        "cutoff_utc": cutoff,
        "status": status,
        "starter_status": starter_status,
        "review": status != "HEALTHY_VERIFIED" or starter_status != "CONFIRMED",
        "official_starter_confirmed": starter_status == "CONFIRMED",
        "evidence": clean_evidence,
        "starter_evidence": [{k: v for k, v in e.items() if k != "_published_dt"} for e in starter_rows],
        "rejected_evidence": rejected,
        "rejected_late_count": sum(1 for r in rejected if r["reason"] == "PUBLISHED_AT_OR_AFTER_CUTOFF"),
        "points": None,
        "points_applied": 0.0,
        "bet": "NO BET",
        "wager": "NO BET",
        "research_only": True,
    }


def assess_team_qbs(events: Iterable[dict[str, Any]], game: str, team: str,
                    players: list[str], cutoff: str) -> dict[str, Any]:
    results = {player: assess(events, {"game": game, "team": team, "player": player}, cutoff)
               for player in players}
    if any(r["status"] == "INJURED" for r in results.values()):
        team_status = "INJURED"
    elif any(r["status"] == "UNCERTAIN" for r in results.values()):
        team_status = "UNCERTAIN"
    elif results and all(r["status"] == "HEALTHY_VERIFIED" for r in results.values()):
        team_status = "HEALTHY_VERIFIED"
    else:
        team_status = "MISSING"
    confirmed = [p for p, r in results.items() if r["official_starter_confirmed"]]
    return {
        "game": game,
        "team": team,
        "cutoff_utc": cutoff,
        "team_status": team_status,
        "review_required": True,
        "official_starter_confirmed": bool(confirmed),
        "confirmed_starter": confirmed[0] if confirmed else None,
        "players": results,
        "points": None,
        "points_applied": 0.0,
        "bet": "NO BET",
        "wager": "NO BET",
        "research_only": True,
        "policy": "Timestamped official team evidence only; no automatic point adjustment; no production write.",
    }
