#!/usr/bin/env python3
"""Grade only frozen pre-kickoff NFL winner picks for A/B/C on identical games.
Never backfill picks from post-kickoff automated drafts.

This script grades historical Week 7 games. It must not depend on the current
scoreboard week. It uses committed final scores from nfl-historical-results.json,
keeps any already verified winner from the existing comparison file when a
source has no final, and refuses conflicting finals.
"""
import datetime as dt
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def load(name, data_dir=None):
    return json.loads(((data_dir or DATA) / name).read_text())


def timestamp(value):
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def history_winner(history, game):
    if not isinstance(history, dict):
        return None
    lookup = {str(g.get("id")): g for g in history.get("games", [])}
    row = lookup.get(str(game["id"]))
    if not row:
        return None
    if row.get("home") != game["home"] or row.get("away") != game["away"]:
        return None
    status = str(row.get("status", "")).strip().upper()
    if row.get("completed") is False or row.get("isFinal") is False:
        return None
    if status and status not in ("FINAL", "STATUS_FINAL", "COMPLETED"):
        return None
    winner = row.get("winner")
    home_score = row.get("homeScore", row.get("scoreHome"))
    away_score = row.get("awayScore", row.get("scoreAway"))
    score_winner = None
    if type(home_score) in (int, float) and type(away_score) in (int, float) and home_score != away_score:
        score_winner = game["home"] if home_score > away_score else game["away"]
    if winner in (game["home"], game["away"]):
        if score_winner is not None and score_winner != winner:
            raise ValueError("Conflicting final winner for " + str(game["id"]))
        return winner
    return score_winner if score_winner is not None else None


def scoreboard_winner(board, game):
    if not isinstance(board, dict):
        return None
    season = board.get("season", {})
    week = board.get("week", {})
    if season.get("year") != 2026 or week.get("number") != 7:
        return None
    events = {str(e.get("id")): e for e in board.get("events", [])}
    event = events.get(str(game["id"]))
    if not event:
        return None
    if event.get("status", {}).get("type", {}).get("completed") is not True:
        return None
    competitors = event.get("competitions", [{}])[0].get("competitors", [])
    winners = [x.get("team", {}).get("displayName") for x in competitors if x.get("winner") is True]
    if len(winners) == 1 and winners[0] in (game["home"], game["away"]):
        return winners[0]
    return None


def grade_week7(data_dir=None):
    data_dir = pathlib.Path(data_dir or DATA)
    ab = load("prospective-head-to-head/2026-10-22.json", data_dir)
    c = load("model-c-week7-2026.json", data_dir)
    board = load("nfl-scoreboard.json", data_dir)
    history_path = data_dir / "nfl-historical-results.json"
    history = json.loads(history_path.read_text()) if history_path.exists() else {"games": []}
    assert ab["season"] == c["season"] == 2026
    target = data_dir / "model-comparison-week7-2026.json"
    existing = json.loads(target.read_text()) if target.exists() else {}
    existing_by_id = {str(g["id"]): g for g in existing.get("games", [])}
    c_by_id = {str(g["id"]): g for g in c["games"]}
    rows = []
    for game in ab["games"]:
        key = str(game["id"])
        pilot = c_by_id.get(key)
        if not pilot:
            continue
        kickoff = timestamp(game["date"])
        frozen = timestamp(ab["frozenAt"])
        # C has date-only metadata; require creation day to precede game day.
        c_day = dt.date.fromisoformat(c["createdAt"])
        eligible = frozen < kickoff and c_day < kickoff.date()
        if not eligible:
            continue
        picks = {"A": game["baseline30Pick"], "B": game["experimental0Pick"], "C": pilot["pick"]}
        assert all(p in (game["home"], game["away"]) for p in picks.values())
        previous = existing_by_id.get(key, {})
        previous_winner = previous.get("winner")
        if previous_winner not in (game["home"], game["away"]):
            previous_winner = None
        winner = history_winner(history, game)
        if winner is None:
            winner = scoreboard_winner(board, game)
        if winner is None:
            winner = previous_winner
        elif previous_winner is not None and previous_winner != winner:
            raise ValueError("Conflicting frozen result for " + key)
        rows.append({"id": key, "date": game["date"], "away": game["away"], "home": game["home"],
          "winner": winner, "picks": picks, "conditionalC": bool(pilot.get("conditional")),
          "correct": {model: (pick == winner if winner else None) for model, pick in picks.items()}})
    assert len(rows) == len(ab["games"]) == len(c["games"]), "Model matchup coverage differs; refusing misleading comparison"
    summary = {}
    for model in ("A", "B", "C"):
        wins = sum(r["correct"][model] is True for r in rows)
        losses = sum(r["correct"][model] is False for r in rows)
        summary[model] = {"wins": wins, "losses": losses, "pending": len(rows) - wins - losses,
          "accuracyPct": round(100 * wins / (wins + losses), 2) if wins + losses else None}
    output = {"season": ab["season"], "week": c["week"], "status": "FROZEN_PREKICKOFF_COMPARISON",
      "models": {"A": "30% recent form", "B": "0% recent form", "C": "analyst-adjusted Week 7 pilot, NOT automated engine"},
      "frozenABAt": ab["frozenAt"], "pilotCCreatedAt": c["createdAt"],
      "limitations": ["Model C has date-only creation metadata, not a precise timestamp.",
       "Model C conditional selections are graded as frozen picks without assuming conditions were met.",
       "Automated Model C Week 8 review draft is excluded; no same-game frozen A/B Week 8 baseline.",
       "No betting results, spread, total, or confidence scores are inferred.",
       "Grading uses committed historical finals first and never requires the current scoreboard week to be Week 7."],
      "summary": summary, "games": rows}
    # Keep the committed historical comparison as a read-only reference.
    derived = data_dir / "four-model-grades" / "week7"
    derived.mkdir(parents=True,exist_ok=True)
    (derived / target.name).write_text(json.dumps(output, indent=2) + "\n")
    print("Model A/B/C Week 7:", summary)
    return output


def main():
    grade_week7()


if __name__ == "__main__":
    main()
