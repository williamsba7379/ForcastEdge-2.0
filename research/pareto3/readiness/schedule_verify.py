#!/usr/bin/env python3
"""Research-only independent verification of the 2026 Week 16 NFL slate.

Compares the approved ESPN schedule snapshot with the independent nflverse
schedule cache. Reads only; writes no production file.

NFLverse ``gameday`` and ``gametime`` are US Eastern wall-clock values for
2026 games. This module converts them with America/New_York before comparing
with the UTC timestamps in the ESPN schedule snapshot.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
from datetime import date, datetime, time, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SEASON = 2026
WEEK = 16
GAME_COUNT = 16
TEAM_COUNT = 32

TEAM_NAME_TO_ABBR = {
    "Arizona Cardinals": "ARI",
    "Atlanta Falcons": "ATL",
    "Baltimore Ravens": "BAL",
    "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR",
    "Chicago Bears": "CHI",
    "Cincinnati Bengals": "CIN",
    "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL",
    "Denver Broncos": "DEN",
    "Detroit Lions": "DET",
    "Green Bay Packers": "GB",
    "Houston Texans": "HOU",
    "Indianapolis Colts": "IND",
    "Jacksonville Jaguars": "JAX",
    "Kansas City Chiefs": "KC",
    "Las Vegas Raiders": "LV",
    "Los Angeles Chargers": "LAC",
    "Los Angeles Rams": "LA",
    "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN",
    "New England Patriots": "NE",
    "New Orleans Saints": "NO",
    "New York Giants": "NYG",
    "New York Jets": "NYJ",
    "Philadelphia Eagles": "PHI",
    "Pittsburgh Steelers": "PIT",
    "San Francisco 49ers": "SF",
    "Seattle Seahawks": "SEA",
    "Tampa Bay Buccaneers": "TB",
    "Tennessee Titans": "TEN",
    "Washington Commanders": "WAS",
}
TEAM_ABBRS = set(TEAM_NAME_TO_ABBR.values())


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_utc(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"invalid timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"timestamp requires a timezone: {value!r}")
    return parsed.astimezone(timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_espn_week(path: Path, season: int = SEASON, week: int = WEEK) -> Dict[str, Dict[str, Any]]:
    """Return the approved slate keyed by Pareto game ID."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if int(doc.get("season", -1)) != season:
        raise ValueError(f"ESPN schedule season mismatch: {doc.get('season')!r}")
    matches = [w for w in doc.get("weeks", []) if int(w.get("week", -1)) == week]
    if len(matches) != 1:
        raise ValueError(f"ESPN schedule must contain exactly one Week {week}")
    games = matches[0].get("games", [])
    if len(games) != GAME_COUNT:
        raise ValueError(f"ESPN Week {week} must have exactly {GAME_COUNT} games, got {len(games)}")
    out: Dict[str, Dict[str, Any]] = {}
    teams = set()
    numeric_ids = set()
    for game in games:
        for key in ("id", "date", "away", "home"):
            if key not in game or not isinstance(game[key], str) or not game[key].strip():
                raise ValueError(f"ESPN game missing {key}: {game!r}")
        numeric_id = str(game["id"]).strip()
        if not numeric_id.isdigit() or numeric_id in numeric_ids:
            raise ValueError(f"invalid or duplicate ESPN game ID: {numeric_id!r}")
        numeric_ids.add(numeric_id)
        away = TEAM_NAME_TO_ABBR.get(game["away"])
        home = TEAM_NAME_TO_ABBR.get(game["home"])
        if away is None or home is None:
            raise ValueError(f"unknown ESPN team name in game {numeric_id}")
        if away == home or away in teams or home in teams:
            raise ValueError(f"duplicate team in ESPN game {numeric_id}")
        teams.update([away, home])
        kickoff = parse_utc(game["date"])
        gid = f"{season}_{week:02d}_{away}_{home}"
        if gid in out:
            raise ValueError(f"duplicate Pareto game ID: {gid}")
        out[gid] = {
            "game_id": gid,
            "espn_id": numeric_id,
            "kickoff_utc": iso_z(kickoff),
            "kickoff": kickoff,
            "away": away,
            "home": home,
            "away_name": game["away"],
            "home_name": game["home"],
        }
    if teams != TEAM_ABBRS:
        missing = sorted(TEAM_ABBRS - teams)
        extra = sorted(teams - TEAM_ABBRS)
        raise ValueError(f"ESPN team set mismatch; missing={missing} extra={extra}")
    return out


def load_nflverse_week(path: Path, season: int = SEASON, week: int = WEEK) -> Dict[str, Dict[str, Any]]:
    """Return the independent schedule keyed by Pareto game ID."""
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8", errors="replace", newline="") as handle:
        rows = list(csv.DictReader(handle))
    selected = [
        row for row in rows
        if str(row.get("season")) == str(season)
        and str(row.get("week")) == str(week)
        and row.get("game_type") == "REG"
    ]
    if len(selected) != GAME_COUNT:
        raise ValueError(f"nflverse Week {week} must have exactly {GAME_COUNT} games, got {len(selected)}")
    out: Dict[str, Dict[str, Any]] = {}
    teams = set()
    for row in selected:
        away = str(row.get("away_team") or "").strip()
        home = str(row.get("home_team") or "").strip()
        gameday = str(row.get("gameday") or "").strip()
        gametime = str(row.get("gametime") or "").strip()
        if away not in TEAM_ABBRS or home not in TEAM_ABBRS or away == home:
            raise ValueError(f"invalid nflverse matchup: {away!r} @ {home!r}")
        pieces = gametime.split(":")
        if len(pieces) < 2:
            raise ValueError(f"invalid nflverse gametime: {gametime!r}")
        local = datetime.combine(
            date.fromisoformat(gameday),
            time(int(pieces[0]), int(pieces[1])),
            tzinfo=ET,
        )
        kickoff = local.astimezone(timezone.utc)
        gid = f"{season}_{week:02d}_{away}_{home}"
        row_gid = str(row.get("game_id") or gid)
        if row_gid != gid:
            raise ValueError(f"nflverse game_id {row_gid!r} does not match matchup {gid!r}")
        if gid in out:
            raise ValueError(f"duplicate nflverse game ID: {gid}")
        if away in teams or home in teams:
            raise ValueError(f"duplicate team in nflverse Week {week}: {gid}")
        teams.update([away, home])
        out[gid] = {
            "game_id": gid,
            "kickoff_utc": iso_z(kickoff),
            "kickoff": kickoff,
            "away": away,
            "home": home,
        }
    if teams != TEAM_ABBRS:
        raise ValueError("nflverse Week 16 team set does not contain all 32 teams exactly once")
    return out


def verify_schedule(espn_path: Path, nflverse_path: Path,
                    season: int = SEASON, week: int = WEEK) -> Dict[str, Any]:
    """Cross-check all 16 games, matchups, teams and kickoff instants."""
    espn = load_espn_week(Path(espn_path), season, week)
    nfl = load_nflverse_week(Path(nflverse_path), season, week)
    mismatches: List[Dict[str, Any]] = []
    if set(espn) != set(nfl):
        mismatches.append({
            "kind": "game_id_set",
            "missing_in_nflverse": sorted(set(espn) - set(nfl)),
            "extra_in_nflverse": sorted(set(nfl) - set(espn)),
        })
    for gid in sorted(set(espn) & set(nfl)):
        e, n = espn[gid], nfl[gid]
        if e["kickoff"] != n["kickoff"]:
            mismatches.append({
                "kind": "kickoff",
                "game_id": gid,
                "espn_kickoff_utc": e["kickoff_utc"],
                "nflverse_kickoff_utc": n["kickoff_utc"],
            })
    games = []
    for gid in sorted(espn):
        e = espn[gid]
        games.append({
            "game_id": gid,
            "espn_id": e["espn_id"],
            "kickoff_utc": e["kickoff_utc"],
            "away": e["away"],
            "home": e["home"],
            "away_name": e["away_name"],
            "home_name": e["home_name"],
        })
    return {
        "status": "VERIFIED" if not mismatches else "FAILED",
        "season": season,
        "week": week,
        "game_count": len(espn),
        "team_count": len(TEAM_ABBRS),
        "all_32_teams_once": True,
        "espn_schedule": str(espn_path),
        "espn_schedule_sha256": sha256_file(Path(espn_path)),
        "nflverse_schedule": str(nflverse_path),
        "nflverse_schedule_sha256": sha256_file(Path(nflverse_path)),
        "mismatches": mismatches,
        "games": games,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schedule", type=Path, required=True, help="Approved ESPN schedule JSON")
    parser.add_argument("--independent-schedule", type=Path, required=True,
                        help="Independent nflverse games.csv.gz")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--season", type=int, default=SEASON)
    parser.add_argument("--week", type=int, default=WEEK)
    args = parser.parse_args()
    result = verify_schedule(args.schedule, args.independent_schedule, args.season, args.week)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0 if result["status"] == "VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
