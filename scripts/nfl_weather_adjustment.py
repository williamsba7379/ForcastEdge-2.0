"""Replay ForecastEdge score projections with an experimental weather adjustment.

Usage: python nfl_weather_adjustment.py week13_weather_inputs.json week13_weather_rerun.csv
"""
import argparse
import csv
import json
from math import isfinite
from pathlib import Path

MODELS = ("A", "B", "C", "C-QB")


def weather_penalty(weather):
    """Return the expected reduction in combined points, capped at five."""
    venue, roof = weather["venue"], weather["roof"]
    if venue == "dome" or (venue == "retractable" and roof == "closed"):
        return 0.0
    if venue == "retractable" and roof != "open":
        raise ValueError("Retractable roof status is unconfirmed")
    if venue not in ("outdoor", "partially_covered", "retractable"):
        raise ValueError(f"Unsupported venue: {venue}")
    wind = 0.15 * max(0, weather["wind"] - 10)
    gust = 0.08 * max(0, weather["gust"] - 20)
    cold = 0.06 * max(0, 32 - weather["temperature"])
    probability = weather["precipitation"] / 100
    if not 0 <= probability <= 1:
        raise ValueError("Precipitation probability must be between 0 and 100 percent")
    precipitation = (
        {"rain": 1.25, "snow": 2.0, "none": 0.0}[weather["kind"]] * probability
        if probability >= 0.50 else 0.0
    )
    return round(min(5.0, wind + gust + cold + precipitation), 2)


def replay(games):
    for game in games:
        if set(game["models"]) != set(MODELS):
            raise ValueError(f"Incomplete model coverage for {game['id']}")
        weather = game["weather"]
        roof_unknown = weather["venue"] == "retractable" and weather["roof"] == "unknown"
        scenarios = ("open", "closed") if roof_unknown else (weather["roof"] or weather["venue"],)
        for scenario in scenarios:
            penalty = weather_penalty({**weather, "roof": scenario})
            for model in MODELS:
                row = game["models"][model]
                away, home = row["projectedAway"], row["projectedHome"]
                total = away + home
                winner = row["winnerPick"]
                base_winner = game["away"] if away > home else game["home"] if home > away else None
                if not all(isfinite(value) and value >= 0 for value in (away, home)):
                    raise ValueError(f"Invalid score in {game['id']}/{model}")
                if winner not in {game["away"], game["home"]}:
                    raise ValueError(f"Invalid pick in {game['id']}/{model}")
                scale = max(0, total - penalty) / total if total else 0
                adjusted_away, adjusted_home = round(away * scale, 2), round(home * scale, 2)
                adjusted_winner = (game["away"] if adjusted_away > adjusted_home
                                   else game["home"] if adjusted_home > adjusted_away else None)
                eligible = base_winner == winner == adjusted_winner
                if not eligible:
                    adjusted_away = adjusted_home = None
                adjusted_total = round(adjusted_away + adjusted_home, 2) if eligible else None
                line = row["marketTotal"]
                lean = None
                if adjusted_total is not None and line is not None:
                    lean = "OVER" if adjusted_total > line else "UNDER" if adjusted_total < line else "PUSH"
                yield {
                    "game_id": game["id"], "kickoff_utc": game["date"], "away": game["away"],
                    "home": game["home"], "venue": weather["venue"], "roof_scenario": scenario,
                    "roof_unconfirmed": roof_unknown, "model": model,
                    "archived_winner": row["winnerPick"], "base_away": away, "base_home": home,
                    "adjusted_away": adjusted_away, "adjusted_home": adjusted_home,
                    "base_total": round(total, 2), "adjusted_total": adjusted_total,
                    "weather_penalty": penalty, "archived_market_total": line,
                    "archived_total_lean": row["archivedTotalLean"],
                    "adjusted_total_lean": lean,
                    "status": ("RESEARCH ONLY - NO BET" if eligible
                               else "SCORE AND WINNER REQUIRE REVIEW - NO BET"),
                }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = list(replay(json.loads(args.input.read_text())["games"]))
    if not rows:
        parser.error("input contains no games")
    with args.output.open("w", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
