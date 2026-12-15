#!/usr/bin/env python3
"""Regression: projected scores never contradict frozen picks or show a tie.

Covers the Week 15 staging conflicts:
- A and B used half of the scoring differential, which inverted the projected
  winner when the full differential was between -3 and -1.5.
- C and C-QB could display a projected tie when the margin was zero or when
  tenth-point rounding collapsed a very small margin.
"""
import copy
import datetime as dt
import json
import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from nfl_four_model_totals_research import build, display_scores  # noqa: E402

MODELS = ("A", "B", "C", "C-QB")
FROZEN_AT = "2026-10-20T12:00:00Z"
KICKOFF = "2026-10-29T20:15:00Z"


def team_history(team, home, scored, allowed, prefix):
    rows = []
    for index in range(6):
        score = scored[index] if isinstance(scored, list) else scored
        give = allowed[index] if isinstance(allowed, list) else allowed
        if home:
            game = {"season": 2026, "id": f"{prefix}-{index}", "date": f"2026-09-{index + 1:02d}T12:00:00Z",
                    "home": team, "away": "Other " + prefix, "homeScore": score, "awayScore": give, "status": "FINAL"}
        else:
            game = {"season": 2026, "id": f"{prefix}-{index}", "date": f"2026-09-{index + 1:02d}T12:00:00Z",
                    "home": "Other " + prefix, "away": team, "homeScore": give, "awayScore": score, "status": "FINAL"}
        rows.append(game)
    return rows


def weighted_diffs(history, team, weight):
    values = []
    for game in history:
        if game["home"] == team:
            values.append(game["homeScore"] - game["awayScore"])
        elif game["away"] == team:
            values.append(game["awayScore"] - game["homeScore"])
    season = sum(values) / len(values)
    recent = sum(values[-3:]) / min(3, len(values))
    return (1 - weight) * season + weight * recent


def pick_margin(history, home, away, weight):
    return weighted_diffs(history, home, weight) - weighted_diffs(history, away, weight) + 1.5


class ProjectionConsistencyTests(unittest.TestCase):
    def test_display_scores_never_ties_and_matches_pick(self):
        for total in (0.0, 0.1, 1.0, 20.0, 41.0, 44.3, 55.5):
            for margin in (-9.9, -2.0, -0.11, -0.05, -0.01, 0.0, 0.01, 0.05, 0.11, 2.0, 9.9):
                for pick_home in (True, False):
                    home, away, shown_total, shown_margin = display_scores(
                        (total + margin) / 2, (total - margin) / 2, pick_home)
                    with self.subTest(total=total, margin=margin, pick_home=pick_home):
                        self.assertGreaterEqual(home, 0.0)
                        self.assertGreaterEqual(away, 0.0)
                        self.assertNotEqual(home, away, "Projected tie")
                        if pick_home:
                            self.assertGreater(home, away)
                        else:
                            self.assertGreater(away, home)
                        self.assertAlmostEqual(home + away, shown_total, places=6)
                        self.assertAlmostEqual(home - away, shown_margin, places=6)
                        for value in (home, away):
                            self.assertAlmostEqual(value * 10, round(value * 10), places=6)

    def test_ab_old_contradiction_is_fixed(self):
        # Home differential 0, Away differential +2. Margin = 0 - 2 + 1.5 = -0.5.
        # Old A/B split produced a home projected win from half the differential.
        history = team_history("Home", True, 20, 20, "h") + team_history("Away", False, 22, 20, "a")
        margin = pick_margin(history, "Home", "Away", 0.3)
        self.assertLess(margin, 0.0)
        self.assertGreater(margin / 2 + 1.5, 0.0, "fixture must reproduce old contradiction")
        card = {"season": 2026, "week": 8, "frozenAt": FROZEN_AT, "games": [{
            "id": "g1", "date": KICKOFF, "home": "Home", "away": "Away",
            "picks": {m: "Away" for m in MODELS},
            "modelCHomeEdgePoints": -0.5, "qbHomeEdgeAdjustment": 0.0}]}
        original = copy.deepcopy(card)
        result = build(card, history)["games"][0]["models"]
        self.assertEqual(card, original, "Frozen input changed")
        for model in MODELS:
            row = result[model]
            self.assertGreater(row["projectedAway"], row["projectedHome"], model)
            self.assertEqual(row["winnerPick"], "Away", model)
            self.assertAlmostEqual(row["projectedHome"] + row["projectedAway"], row["projectedTotal"], places=6)

    def test_sweep_all_models_match_picks_and_old_total_preserved(self):
        # Build many games with different team differentials, including the
        # old contradiction window and exact zero C margins.
        history = []
        games = []
        for index, diff in enumerate([-6.0, -3.0, -2.0, -1.6, -1.5, -1.0, -0.5, 0.0, 0.5, 1.5, 2.0, 3.0, 6.0]):
            home_scored = [20, 18, 22, 21, 19, 20]
            home_allowed = [20, 18, 22, 21, 19, 20]
            # Away differential equals diff. Use varied scores so A and B differ.
            away_scored = [22, 24, 20, 23, 21, 25]
            away_allowed = [s - diff for s in away_scored]
            home = f"Home {index}"
            away = f"Away {index}"
            history.extend(team_history(home, True, home_scored, home_allowed, "h" + str(index)))
            history.extend(team_history(away, False, away_scored, away_allowed, "a" + str(index)))
            expected = {}
            for model, weight in (("A", .3), ("B", 0.0)):
                expected[model] = home if pick_margin(history, home, away, weight) >= 0 else away
            c_margin = ((sum(home_scored) - sum(home_allowed)) / 6
                        - (sum(away_scored) - sum(away_allowed)) / 6) + 1.5
            # Use exact zero margin for the 0.0 differential case to test ties.
            if diff == 0.0:
                c_margin = 0.0
            expected["C"] = home if c_margin >= 0 else away
            qb_margin = c_margin
            expected["C-QB"] = home if qb_margin >= 0 else away
            games.append({"id": f"g{index}", "date": KICKOFF, "home": home, "away": away,
                          "picks": expected, "modelCHomeEdgePoints": c_margin,
                          "qbHomeEdgeAdjustment": 0.0})
        card = {"season": 2026, "week": 8, "frozenAt": FROZEN_AT, "games": games}
        result = build(card, history)
        self.assertEqual(len(result["games"]), len(games))
        for source, projected in zip(games, result["games"]):
            for model in MODELS:
                row = projected["models"][model]
                pick = source["picks"][model]
                self.assertEqual(row["winnerPick"], pick)
                self.assertNotEqual(row["projectedHome"], row["projectedAway"], (source["id"], model))
                if pick == source["home"]:
                    self.assertGreater(row["projectedHome"], row["projectedAway"], (source["id"], model))
                else:
                    self.assertGreater(row["projectedAway"], row["projectedHome"], (source["id"], model))
                self.assertAlmostEqual(row["projectedHome"] + row["projectedAway"],
                                       row["projectedTotal"], places=6)

    def test_ab_total_formula_unchanged(self):
        history = team_history("Home", True, 24, 17, "h") + team_history("Away", False, 21, 20, "a")
        card = {"season": 2026, "week": 8, "frozenAt": FROZEN_AT, "games": [{
            "id": "g1", "date": KICKOFF, "home": "Home", "away": "Away",
            "picks": {m: "Home" for m in MODELS}, "modelCHomeEdgePoints": 2.0}]}
        result = build(card, history)["games"][0]["models"]
        old_total = ((24 + 20) + (21 + 17)) / 2
        for model in MODELS:
            self.assertAlmostEqual(result[model]["projectedTotal"], old_total, places=1)

    def test_c_qb_zero_and_tiny_margin_are_not_ties(self):
        history = team_history("Home", True, 21, 21, "h") + team_history("Away", False, 21, 21, "a")
        for margin in (0.0, 0.01, -0.01, 0.04, -0.04):
            pick = "Home" if margin >= 0 else "Away"
            card = {"season": 2026, "week": 8, "frozenAt": FROZEN_AT, "games": [{
                "id": "g1", "date": KICKOFF, "home": "Home", "away": "Away",
                "picks": {m: pick for m in MODELS}, "modelCHomeEdgePoints": margin,
                "qbHomeEdgeAdjustment": 0.0}]}
            row = build(card, history)["games"][0]["models"]["C-QB"]
            self.assertNotEqual(row["projectedHome"], row["projectedAway"], margin)
            if pick == "Home":
                self.assertGreater(row["projectedHome"], row["projectedAway"], margin)
            else:
                self.assertGreater(row["projectedAway"], row["projectedHome"], margin)
            self.assertAlmostEqual(row["projectedHome"] + row["projectedAway"], row["projectedTotal"], places=6)

    def test_frozen_week8_card_has_no_projection_conflict(self):
        card_path = ROOT / "data/four-model-head-to-head/2026-week-8.json"
        history_path = ROOT / "data/nfl-historical-results.json"
        if not card_path.exists() or not history_path.exists():
            self.skipTest("Week 8 fixture not present")
        card = json.loads(card_path.read_text())
        history = json.loads(history_path.read_text())["games"]
        result = build(card, history)
        checked = 0
        for source, projected in zip(card["games"], result["games"]):
            for model in MODELS:
                row = projected["models"][model]
                pick = source["picks"][model]
                if not isinstance(row.get("projectedHome"), (int, float)) or not isinstance(row.get("projectedAway"), (int, float)):
                    continue
                checked += 1
                self.assertNotEqual(row["projectedHome"], row["projectedAway"], (source["id"], model))
                if pick == source["home"]:
                    self.assertGreater(row["projectedHome"], row["projectedAway"], (source["id"], model))
                else:
                    self.assertGreater(row["projectedAway"], row["projectedHome"], (source["id"], model))
        self.assertGreater(checked, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
