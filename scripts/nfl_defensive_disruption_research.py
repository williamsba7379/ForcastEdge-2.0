"""Offline NFL disruption experiment. Run with a directory of nflverse CSV files.

The schedule and play-by-play are retrospective. The replay excludes the
target week and applies a conservative game completion buffer. It does not
establish when a provider first published or corrected an individual stat.
"""
import argparse
from collections import defaultdict
import csv
from datetime import datetime, time, timedelta
import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from nfl_four_model_head_to_head import ab_edge

ET = ZoneInfo("America/New_York")
TRAIN = (2023, 2024, 2025)
HOLDOUT = 2026
FEATURES = ("sack", "non_sack_qb_hit", "non_sack_tfl", "scrimmage_takeaway")
WEIGHTS = {"A": 0.3, "B": 0.0}


def read_games(path):
    games = {}
    with path.open(newline="") as source:
        for row in csv.DictReader(source):
            if int(row["season"]) not in (*TRAIN, HOLDOUT) or row["game_type"] != "REG":
                continue
            key = row["game_id"]
            if key in games:
                raise ValueError(f"Duplicate schedule game: {key}")
            scores = row["home_score"], row["away_score"]
            row.update(
                season=int(row["season"]),
                week=int(row["week"]),
                kickoff=datetime.fromisoformat(f'{row["gameday"]}T{row["gametime"]}').replace(tzinfo=ET),
                margin=int(float(scores[0])) - int(float(scores[1])) if all(scores) else None,
            )
            games[key] = row
    return games


def weekly_cutoff(earliest):
    wednesday = earliest.date() - timedelta(days=(earliest.weekday() - 2) % 7)
    return min(datetime.combine(wednesday, time(11), ET), earliest)


def play_stats(play):
    sack = play["sack"] == "1"
    dropback = play["qb_dropback"] == "1"
    hit = play["qb_hit"] == "1" and not sack and dropback
    tfl = play["tackled_for_loss"] == "1" and not sack
    # Count changes of possession to the defense on scrimmage plays. Exclude
    # unusual multi-fumble plays, whose matching recovery can be ambiguous.
    loose_balls = [i for i in (1, 2) if play[f"fumbled_{i}_team"]]
    recovery = False
    if len(loose_balls) == 1:
        index = loose_balls[0]
        recovery = (
            play["fumble_lost"] == "1"
            and play[f"fumbled_{index}_team"] == play["posteam"]
            and play[f"fumble_recovery_{index}_team"] == play["defteam"]
        )
    return np.array([[sack, hit, tfl, play["interception"] == "1" or recovery],
                     [dropback, dropback and not sack, not sack, 1]], dtype=int)


def play_counts(path, games):
    counts = defaultdict(lambda: np.zeros((2, len(FEATURES)), dtype=int))
    seen = set()
    with gzip.open(path, "rt", newline="") as stream:
        for play in csv.DictReader(stream):
            key = play["game_id"]
            if key not in games or games[key]["margin"] is None:
                continue
            if (play["play_type"] not in ("run", "pass") or play["play_deleted"] == "1"
                    or play["two_point_attempt"] == "1"):
                continue
            game = games[key]
            offense, defense = play["posteam"], play["defteam"]
            if {offense, defense} != {game["home_team"], game["away_team"]}:
                raise ValueError(f"Unexpected teams on play in {key}")
            identity = (key, play["play_id"])
            if identity in seen:
                raise ValueError(f"Duplicate play: {identity}")
            seen.add(identity)
            counts[key, offense] += play_stats(play)
    for key, game in games.items():
        if game["margin"] is not None:
            for team in (game["home_team"], game["away_team"]):
                if counts[key, team][1, -1] < 20:
                    raise ValueError(f"Incomplete scrimmage data: {key}, {team}")
    return counts


def adjusted_rates(prior, counts):
    # Compare each offense/defense with what its opponents allowed/created
    # against OTHER teams in this same pre-freeze sample. Weight by exposure.
    observations = defaultdict(list)
    totals = defaultdict(lambda: np.zeros((2, len(FEATURES)), dtype=int))
    meetings = defaultdict(lambda: np.zeros((2, len(FEATURES)), dtype=int))
    for game in prior:
        home, away = game["home_team"], game["away_team"]
        for offense, defense in ((home, away), (away, home)):
            stats = counts[game["game_id"], offense]
            for side, team, other, opponent in (
                ("off", offense, "def", defense), ("def", defense, "off", offense)
            ):
                key, opposing = (side, team), (other, opponent)
                totals[key] += stats
                meetings[key, opponent] += stats
                observations[key].append((opposing, stats))
    adjusted = {}
    for key, samples in observations.items():
        excess = np.zeros(len(FEATURES))
        exposure = np.zeros(len(FEATURES))
        for opponent, stats in samples:
            reference = totals[opponent] - meetings[opponent, key[1]]
            covered = reference[1] > 0
            rate = np.divide(reference[0], reference[1], out=np.zeros(len(FEATURES)), where=covered)
            excess += np.where(covered, stats[0] - rate * stats[1], 0)
            exposure += np.where(covered, stats[1], 0)
        adjusted[key] = np.divide(excess, exposure, out=np.zeros(len(FEATURES)), where=exposure > 0)
    return adjusted


def replay(games, counts):
    completed = sorted(
        (game for game in games.values() if game["margin"] is not None),
        key=lambda game: game["kickoff"],
    )
    weeks = defaultdict(list)
    for game in games.values():
        weeks[game["season"], game["week"]].append(game)
    for (season, week), slate in sorted(weeks.items()):
        if not any(game["margin"] is not None for game in slate):
            continue
        cutoff = weekly_cutoff(min(game["kickoff"] for game in slate))
        prior = [g for g in completed if g["season"] == season and g["week"] < week
                 and g["kickoff"] + timedelta(hours=6) < cutoff]
        diffs = defaultdict(list)
        for game in prior:
            diffs[game["home_team"]].append(game["margin"])
            diffs[game["away_team"]].append(-game["margin"])
        adjusted = adjusted_rates(prior, counts)
        for game in slate:
            home, away = game["home_team"], game["away_team"]
            if game["margin"] is None or min(len(diffs[home]), len(diffs[away])) < 2:
                continue
            features = 100 * (
                adjusted["def", home] + adjusted["off", away]
                - adjusted["def", away] - adjusted["off", home]
            ) / 2
            baselines = {name: ab_edge(diffs[home], diffs[away], weight)
                         for name, weight in WEIGHTS.items()}
            yield season, game["game_id"], game["margin"], baselines, features


def evaluate(rows):
    train = [row for row in rows if row[0] in TRAIN]
    test = [row for row in rows if row[0] == HOLDOUT]
    if not train or not test:
        raise ValueError("Training and holdout must both contain games")
    observed = np.array([row[2] for row in test])
    decided = observed != 0

    def metrics(picks, baseline):
        return {
            "winners_correct": int(np.count_nonzero(((picks >= 0) == (observed > 0)) & decided)),
            "margin_mae": round(float(np.mean(abs(picks - observed))), 3),
            "picks_changed": int(np.count_nonzero((picks >= 0) != (baseline >= 0))),
        }

    results = {}
    for model in WEIGHTS:
        base = np.array([row[3][model] for row in test])
        residual = np.array([row[2] - row[3][model] for row in train])
        x_train = np.array([row[4] for row in train])
        x_test = np.array([row[4] for row in test])
        coefficients = np.linalg.lstsq(x_train, residual, rcond=None)[0]
        results[model] = {
            "baseline": metrics(base, base),
            "with_disruption": metrics(base + x_test @ coefficients, base),
            "coefficients": dict(zip(FEATURES, coefficients.tolist(), strict=True)),
        }
    return {
        "training_seasons": TRAIN, "training_games": len(train), "holdout_season": HOLDOUT,
        "holdout_games": len(test), "holdout_non_ties": int(decided.sum()), "models": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path)
    args = parser.parse_args()
    games = read_games(args.data / "games.csv")
    counts = {}
    for season in (*TRAIN, HOLDOUT):
        schedule = {key: game for key, game in games.items() if game["season"] == season}
        counts.update(play_counts(args.data / f"{season}.csv.gz", schedule))
    print(json.dumps(evaluate(list(replay(games, counts))), indent=2))


if __name__ == "__main__":
    main()
