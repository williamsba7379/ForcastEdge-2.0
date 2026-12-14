#!/usr/bin/env python3
"""Transparent NFL team-strength baseline and chronological walk-forward evaluation.

Only completed games are used. Every prediction is computed from games
strictly earlier than its kickoff, avoiding look-ahead leakage.
Weeks with fewer than two prior games per team are graded explicitly as a
home-team fallback instead of being silently excluded.
Not a trained or calibrated probability model.
"""
import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

SOURCE = Path("data/nfl-historical-results.json")
OUTPUT = Path("data/nfl-team-strength.json")


def kickoff(game):
    return datetime.fromisoformat(game["date"].replace("Z", "+00:00"))


def team_metrics(prior_games, team):
    rows = []
    for game in prior_games:
        if game["home"] == team:
            rows.append((game["homeScore"], game["awayScore"]))
        elif game["away"] == team:
            rows.append((game["awayScore"], game["homeScore"]))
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


def strength(metrics):
    if metrics["games"] == 0:
        return 0.0
    # A deliberately simple baseline score, NOT a win probability.
    return 0.7 * metrics["pointDifferential"] + 0.3 * metrics["recentDifferential"]


def evaluate(dataset):
    games = sorted(dataset["games"], key=lambda g: (kickoff(g), str(g["id"])))
    teams = sorted({g[side] for g in games for side in ("home", "away")})
    graded = []
    ties = 0
    early_fallback = 0
    by_id = {str(g["id"]): g for g in games}
    for game in games:
        if str(game.get("winner", "")).upper() == "TIE" or game.get("homeScore") == game.get("awayScore"):
            ties += 1
            continue
        season = game.get("season", dataset["season"])
        # Strictly earlier kickoff prevents same-time games from leaking.
        prior = [g for g in games if g.get("season", dataset["season"]) == season and kickoff(g) < kickoff(game)]
        home = team_metrics(prior, game["home"])
        away = team_metrics(prior, game["away"])
        if home["games"] < 2 or away["games"] < 2:
            early_fallback += 1
            predicted = game["home"]
            home_edge = 1.5
            method = "fallback_home_insufficient_history"
        else:
            home_edge = strength(home) - strength(away) + 1.5  # points, assumed HFA
            predicted = game["home"] if home_edge >= 0 else game["away"]
            method = "differential_plus_home_advantage"
        graded.append({"season": season, "id": game["id"], "week": game["week"],
                       "predictedWinner": predicted, "actualWinner": game["winner"],
                       "correct": predicted == game["winner"], "method": method,
                       "earlySeasonFallback": method.startswith("fallback"),
                       "homeEdgePoints": round(home_edge, 2)})
    wins = sum(r["correct"] for r in graded)
    home_wins = sum(r["actualWinner"] == by_id[str(r["id"])]["home"] for r in graded)
    by_season = {}
    for season in sorted({r["season"] for r in graded}):
        rows = [r for r in graded if r["season"] == season]
        by_season[str(season)] = {
            "graded": len(rows),
            "modelCorrect": sum(r["correct"] for r in rows),
            "homeBaselineCorrect": sum(r["actualWinner"] == by_id[str(r["id"])]["home"] for r in rows),
            "earlySeasonFallback": sum(r["earlySeasonFallback"] for r in rows),
        }
    non_fallback = [r for r in graded if not r["earlySeasonFallback"]]
    return {
        "graded": len(graded), "correct": wins, "incorrect": len(graded) - wins,
        "skipped": 0, "tiesExcluded": ties,
        "excludedGames": 0,
        "coverage": round(len(graded) / len(games), 4) if games else None,
        "accuracy": round(wins / len(graded), 4) if graded else None,
        "accuracyCi95": _wilson(wins, len(graded) - wins),
        "homeBaselineCorrect": home_wins,
        "homeBaselineAccuracy": round(home_wins / len(graded), 4) if graded else None,
        "earlySeasonFallback": early_fallback,
        "accuracyExcludingEarlyFallback": round(
            sum(r["correct"] for r in non_fallback) / len(non_fallback), 4) if non_fallback else None,
        "accuracyExcludingEarlyFallbackCi95": _wilson(
            sum(r["correct"] for r in non_fallback), len(non_fallback) - sum(r["correct"] for r in non_fallback)) if non_fallback else None,
        "bySeason": by_season,
        "predictions": graded,
    }, teams


def _wilson(wins, losses, z=1.96):
    import math
    n = wins + losses
    if not n:
        return None
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def build(dataset):
    walk, teams = evaluate(dataset)
    games = sorted(dataset["games"], key=lambda g: (kickoff(g), str(g["id"])))
    latest = [g for g in games if g.get("season", dataset["season"]) == dataset["season"]]
    table = [{"team": team, **team_metrics(latest, team),
              "strengthScore": round(strength(team_metrics(latest, team)), 2)}
             for team in teams]
    return {
        "season": dataset["season"],
        "source": "Completed NFL final scores only; no injuries, odds, or advanced statistics",
        "method": "70% season average point differential + 30% last-three differential; +1.5 home points; early-season (<2 prior games) uses marked home fallback",
        "caution": "Exploratory in-season walk-forward baseline, not out-of-sample validation; scores are not probabilities.",
        "gamesAvailable": len(games),
        "tiesExcluded": walk["tiesExcluded"],
        "walkForward": walk,
        "teams": table,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="Exit 1 when committed output disagrees with committed data")
    args = parser.parse_args()
    dataset = json.loads(args.source.read_text())
    output = build(dataset)
    raw = json.dumps(output, indent=2) + "\n"
    if args.check:
        if not args.output.exists():
            print("MISSING_TEAM_STRENGTH_OUTPUT")
            return 1
        if args.output.read_text() != raw:
            print("STALE_TEAM_STRENGTH_OUTPUT: committed artifact disagrees with committed historical data")
            return 1
        print(f"TEAM_STRENGTH_CURRENT: {output['walkForward']['graded']}/{output['gamesAvailable']} games graded")
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(raw)
    walk = output["walkForward"]
    print(f"Saved {len(output['teams'])} teams; walk-forward {walk['correct']}/{walk['graded']} correct "
          f"({walk['coverage'] * 100:.1f}% coverage), early fallback {walk['earlySeasonFallback']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
