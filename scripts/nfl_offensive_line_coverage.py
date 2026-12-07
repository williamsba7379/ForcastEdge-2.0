"""Audit whether injury data can support a Wednesday-freeze backtest.

Usage: python scripts/nfl_offensive_line_coverage.py games.csv DATA_DIR
DATA_DIR contains nflverse injury, snap-count, and players CSV.gz files.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, timedelta
import gzip
import json
from pathlib import Path

from nfl_defensive_disruption_research import HOLDOUT, TRAIN, read_games, weekly_cutoff

POSITIONS = {"C", "T", "OT", "LT", "RT", "G", "OG", "LG", "RG", "OL"}


def read_rows(path):
    with gzip.open(path, "rt", newline="") as file:
        yield from csv.DictReader(file)


def available_at(row, cutoff):
    timestamp = row.get("date_modified")
    if not timestamp:
        return False
    try:
        recorded = datetime.fromisoformat(timestamp)
    except ValueError:
        return False
    return recorded.utcoffset() is not None and recorded < cutoff


def audit(games, injuries, snaps, player_ids):
    weeks = defaultdict(list)
    for game in games.values():
        weeks[game["week"]].append(game)
    cutoffs = {week: weekly_cutoff(min(game["kickoff"] for game in slate))
               for week, slate in weeks.items()}
    team_weeks = {(team, game["week"]): game for game in games.values()
                  for team in (game["home_team"], game["away_team"])}
    snap_index = defaultdict(list)
    for row in snaps:
        if row["game_id"] in games:
            snap_index[row["game_id"], row["team"], row["pfr_player_id"]].append(row)
    eligible_reports = []
    eligible_team_weeks = set()
    candidate_absences = []
    for row in injuries:
        week, team = int(row["week"]), row["team"]
        if (team, week) not in team_weeks or not available_at(row, cutoffs[week]):
            continue
        eligible_reports.append(row)
        eligible_team_weeks.add((team, week))
        if row["report_status"] != "Out" or row["position"] not in POSITIONS:
            continue
        prior = sorted(
            (game for game in games.values() if game["week"] < week
             and game["margin"] is not None and team in (game["home_team"], game["away_team"])
             and game["kickoff"] + timedelta(hours=6) < cutoffs[week]),
            key=lambda game: game["kickoff"],
        )[-4:]
        key = player_ids.get(row["gsis_id"])
        prior_workloads = {}
        for game in prior:
            records = snap_index[game["game_id"], team, key]
            prior_workloads[game["game_id"]] = (
                float(records[0]["offense_pct"]) if len(records) == 1 else None
            )
        high_workload_games = sum(pct is not None and pct >= 0.70
                                  for pct in prior_workloads.values())
        candidate_absences.append({
            "week": week, "team": team, "player": row["full_name"],
            "position": row["position"], "recorded_at": row["date_modified"],
            "prior_offensive_snap_shares": prior_workloads,
            "qualifies_as_recent_regular": high_workload_games >= 2,
        })
    return {
        "scheduled_team_weeks": len(team_weeks),
        "injury_rows": len(injuries),
        "rows_with_timestamp_field_value": sum(bool(row.get("date_modified")) for row in injuries),
        "before_freeze_rows": len(eligible_reports),
        "team_weeks_with_any_before_freeze_row": len(eligible_team_weeks),
        "line_players_listed_out_before_freeze": candidate_absences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("games", type=Path)
    parser.add_argument("data", type=Path)
    args = parser.parse_args()
    games = read_games(args.games)
    player_ids = {row["gsis_id"]: row["pfr_id"] for row in read_rows(args.data / "players.csv.gz")
                  if row["gsis_id"] and row["pfr_id"]}
    report = {}
    for season in (*TRAIN, HOLDOUT):
        schedule = {key: game for key, game in games.items() if game["season"] == season}
        weeks = {game["week"] for game in schedule.values() if game["margin"] is not None}
        schedule = {key: game for key, game in schedule.items() if game["week"] in weeks}
        injuries = [row for row in read_rows(args.data / f"injuries_{season}.csv.gz")
                    if row["game_type"] == "REG" and int(row["week"]) in weeks]
        report[season] = audit(schedule, injuries, read_rows(args.data / f"snap_counts_{season}.csv.gz"),
                               player_ids)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
