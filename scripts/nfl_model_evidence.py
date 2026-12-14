#!/usr/bin/env python3
"""Walk-forward evidence for Model A vs Model B. Reports CIs and exact McNemar p.

Models A, C and C-QB are variants of the same baseline rule unless a sourced
adjustment applies, so this script compares the two independent rules only.
It does not invent probabilities, odds or prices.
"""
import argparse
import datetime as dt
import json
import math
from pathlib import Path

from model_c_engine import extract_history


def wilson(wins, losses, z=1.96):
    n = wins + losses
    if not n:
        return None
    p = wins / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return [round(max(0.0, centre - margin), 4), round(min(1.0, centre + margin), 4)]


def exact_mcnemar(b, c):
    n = b + c
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(b, c) + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def diff_ci(a_wins, b_wins, both_correct, both_wrong, n):
    if not n:
        return None
    b = a_wins - both_correct
    c = b_wins - both_correct
    diff = (b - c) / n
    variance = (b + c) / (n * n) - (b - c) ** 2 / (n ** 3)
    margin = 1.96 * math.sqrt(max(0.0, variance))
    return [round(100 * (diff - margin), 2), round(100 * (diff + margin), 2)]


def _team_diffs(prior, team):
    values = []
    for _, away, home, away_score, home_score in prior:
        if home == team:
            values.append(home_score - away_score)
        elif away == team:
            values.append(away_score - home_score)
    return values


def _pick(values, recent_weight, home):
    season = sum(values) / len(values)
    recent = sum(values[-3:]) / min(3, len(values))
    return (1 - recent_weight) * season + recent_weight * recent


def evaluate(games, season=None):
    rows = []
    ordered = sorted(
        [g for g in games if "winner" in g and str(g.get("winner", "")).upper() != "TIE"],
        key=lambda g: (g.get("date", ""), str(g.get("id", ""))),
    )
    for game in ordered:
        game_season = int(game.get("season", 0))
        if season is not None and game_season != season:
            continue
        try:
            kickoff = dt.datetime.fromisoformat(game["date"].replace("Z", "+00:00"))
            history = extract_history({"games": games}, kickoff, game_season)
        except (KeyError, ValueError, TypeError):
            continue
        home = _team_diffs(history, game["home"])
        away = _team_diffs(history, game["away"])
        actual = game["winner"]
        result = {"season": game_season, "week": game.get("week"), "id": str(game.get("id"))}
        if min(len(home), len(away)) < 2:
            result.update({"A": game["home"], "B": game["home"], "fallback": True,
                           "A_correct": game["home"] == actual, "B_correct": game["home"] == actual})
        else:
            a_edge = _pick(home, 0.3, game["home"]) - _pick(away, 0.3, game["away"]) + 1.5
            b_edge = _pick(home, 0.0, game["home"]) - _pick(away, 0.0, game["away"]) + 1.5
            a_pick = game["home"] if a_edge >= 0 else game["away"]
            b_pick = game["home"] if b_edge >= 0 else game["away"]
            result.update({"A": a_pick, "B": b_pick, "fallback": False,
                           "A_correct": a_pick == actual, "B_correct": b_pick == actual})
        rows.append(result)
    n = len(rows)
    a_wins = sum(1 for r in rows if r["A_correct"])
    b_wins = sum(1 for r in rows if r["B_correct"])
    both_correct = sum(1 for r in rows if r["A_correct"] and r["B_correct"])
    both_wrong = sum(1 for r in rows if not r["A_correct"] and not r["B_correct"])
    only_a = a_wins - both_correct
    only_b = b_wins - both_correct
    agreement = both_correct + both_wrong
    fallback = sum(1 for r in rows if r["fallback"])
    return {
        "graded": n,
        "fallbackHome": fallback,
        "A": {"wins": a_wins, "losses": n - a_wins,
              "accuracy": round(a_wins / n, 4) if n else None,
              "ci95": wilson(a_wins, n - a_wins)},
        "B": {"wins": b_wins, "losses": n - b_wins,
              "accuracy": round(b_wins / n, 4) if n else None,
              "ci95": wilson(b_wins, n - b_wins)},
        "agreement": {"games": agreement, "pct": round(100 * agreement / n, 2) if n else None},
        "A_only_correct": only_a,
        "B_only_correct": only_b,
        "differencePct": round(100 * (a_wins - b_wins) / n, 2) if n else None,
        "differenceCi95Pct": diff_ci(a_wins, b_wins, both_correct, both_wrong, n),
        "mcnemarExactTwoSidedP": round(exact_mcnemar(only_a, only_b), 4),
        "statisticallySignificantAt05": exact_mcnemar(only_a, only_b) < 0.05,
        "notComputable": {
            "brier": "Models publish binary winners only; no calibrated probability output exists.",
            "logLoss": "Models publish binary winners only; no calibrated probability output exists.",
            "roi": "No verified price or closing line history is stored.",
            "closingLine": "No book quote timestamps or closing lines are archived.",
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history", type=Path, default=Path("data/nfl-historical-results.json"))
    parser.add_argument("--season", type=int)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    history = json.loads(args.history.read_text())
    report = {
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": str(args.history),
        "sourceUpdatedAt": history.get("updatedAt"),
        "overall": evaluate(history["games"], args.season),
        "bySeason": {
            str(season): evaluate(history["games"], season)
            for season in sorted({int(g.get("season", 0)) for g in history["games"]})
            if args.season is None or int(season) == args.season
        },
        "conclusion": "A and B are two weightings of one baseline rule. Report agreement and the CI beside every accuracy claim. Do not call B strongest without a significant difference.",
    }
    raw = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(raw)
        print(f"Saved {args.output}")
    else:
        print(raw)


if __name__ == "__main__":
    main()
