import unittest

from scripts.nfl_model_e_backtest import backtest
from scripts.nfl_weather_adjustment import replay


class ModelImprovementResearchTests(unittest.TestCase):
    def test_model_e_uses_prior_training_only_and_excludes_stale_cards(self):
        def game(game_id, kickoff):
            return {"id": game_id, "date": kickoff, "home": "H", "away": "A",
                    "picks": {"A": "A", "B": "H", "C": "A", "C-QB": "A"}}

        def card(week, freeze, *games):
            return {"season": 2026, "week": week, "frozenAt": freeze, "games": games}

        cards = [
            card(1, "2026-09-09T15:00Z", game("1", "2026-09-10T23:00Z")),
            card(2, "2026-09-16T15:00Z",
                 game("2", "2026-09-17T23:00Z"), game("3", "2026-09-16T12:00Z")),
        ]
        finals = [{"season": 2026, "week": week, "id": str(game_id), "home": "H", "away": "A",
                   "homeScore": home, "awayScore": away}
                  for game_id, week, home, away in ((1, 1, 21, 10), (2, 2, 10, 21), (3, 2, 21, 10))]
        report = backtest(cards, finals, {1})
        self.assertEqual(report["training"]["E"], 1)
        self.assertEqual(report["holdout"]["E"], 0)
        self.assertEqual(report["excluded"], {"post_kickoff_card": 1})

    def test_unknown_roof_and_inconsistent_score_are_explicit(self):
        models = {model: {"projectedAway": 20, "projectedHome": 24, "marketTotal": 43,
                          "winnerPick": "Home", "archivedTotalLean": "OVER"}
                  for model in ("A", "B", "C", "C-QB")}
        models["B"]["winnerPick"] = "Away"
        game = {"id": "1", "date": "2026-12-06T18:00Z", "away": "Away", "home": "Home",
                "models": models, "weather": {"venue": "retractable", "roof": "unknown",
                                              "wind": 20, "gust": 30, "temperature": 25,
                                              "precipitation": 50, "kind": "snow"}}
        adjusted = {(row["model"], row["roof_scenario"]): row for row in replay([game])}
        self.assertEqual(adjusted["A", "closed"]["adjusted_total"], 44)
        self.assertLess(adjusted["A", "open"]["adjusted_total"], 44)
        self.assertIsNone(adjusted["B", "open"]["adjusted_total"])
        self.assertTrue(all(row["status"].endswith("NO BET") for row in adjusted.values()))
