"""Backtest a research-only weighted vote using archival NFL picks and finals."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from itertools import product
import json
from pathlib import Path

MODELS = ("A", "B", "C", "C-QB")
EQUAL_WEIGHTS = (4, 4, 4, 4)


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.utcoffset() is None:
        raise ValueError(f"timestamp needs an offset: {value}")
    return result


def vote(picks, weights):
    score = sum(weight * pick for weight, pick in zip(weights, picks, strict=True))
    return (1 if score > 0 else -1) if score else picks[0]


def correct(rows, weights):
    return sum(vote(picks, weights) == actual for _, picks, actual in rows)


def backtest(cards, history, train_weeks):
    finals = {(game["season"], str(game["id"])): game for game in history}
    training, holdout, exclusions = [], defaultdict(list), Counter()
    holdout_cutoff = min(timestamp(card["frozenAt"]) for card in cards
                         if card["week"] not in train_weeks)
    seen = set()
    for card in cards:
        freeze = timestamp(card["frozenAt"])
        for game in card["games"]:
            key = card["season"], str(game["id"])
            if key in seen:
                raise ValueError(f"duplicate game: {key}")
            seen.add(key)
            kickoff = timestamp(game["date"])
            final = finals.get(key)
            teams = game["away"], game["home"]
            if not freeze < kickoff:
                exclusions["post_kickoff_card"] += 1
            elif not final or final["week"] != card["week"] or (final["away"], final["home"]) != teams:
                exclusions["missing_or_mismatched_final"] += 1
            elif final["homeScore"] == final["awayScore"]:
                exclusions["tie"] += 1
            elif any(game["picks"].get(model) not in teams for model in MODELS):
                exclusions["missing_pick"] += 1
            else:
                picks = tuple(1 if game["picks"][model] == game["home"] else -1 for model in MODELS)
                actual = 1 if final["homeScore"] > final["awayScore"] else -1
                row = kickoff, picks, actual
                if card["week"] not in train_weeks:
                    holdout[card["week"]].append(row)
                    continue
                # Older archives lack final receipt timestamps. Use a 24-hour
                # buffer and disclose that this is inferred availability.
                final_at = (timestamp(final["final_at_utc"]) if final.get("final_at_utc")
                            else kickoff + timedelta(hours=24))
                if freeze < holdout_cutoff and final_at < holdout_cutoff:
                    training.append(row)
                else:
                    exclusions["training_result_unavailable"] += 1
    if not training or not holdout:
        raise ValueError("eligible training and holdout games are required")

    # C and C-QB were identical in the archival calibration sample. Use
    # equal weights for the pair so training cannot arbitrarily favor one.
    candidates = ((a, b, c, c) for a, b, c in product(range(17), repeat=3)
                  if a + b + 2 * c == 16)
    weights = max(candidates, key=lambda w: (
        correct(training, w), -sum((a - b) ** 2 for a, b in zip(w, EQUAL_WEIGHTS)), w,
    ))

    def results(rows):
        baseline = {model: sum(votes[i] == actual for _, votes, actual in rows)
                    for i, model in enumerate(MODELS)}
        return {"games": len(rows), **baseline, "equal_vote": correct(rows, EQUAL_WEIGHTS),
                "E": correct(rows, weights)}

    return {
        "weights": dict(zip(MODELS, weights)), "training": results(training),
        "holdout_by_week": {week: results(rows) for week, rows in sorted(holdout.items())},
        "holdout": results([row for rows in holdout.values() for row in rows]),
        "excluded": dict(exclusions),
        "historical_final_availability": "Actual timestamps where provided, otherwise kickoff plus 24 hours",
        "status": "EXPERIMENTAL — NO BET",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-week", type=int, action="append", required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("cards", type=Path, nargs="+")
    args = parser.parse_args()
    cards = [json.loads(path.read_text(encoding="utf-8")) for path in args.cards]
    history = json.loads(args.history.read_text(encoding="utf-8"))["games"]
    print(json.dumps(backtest(cards, history, set(args.train_week)), indent=2))


if __name__ == "__main__":
    main()
