import datetime as dt
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nfl_defensive_disruption_research import ET, adjusted_rates, play_stats, replay, score_pair, weekly_cutoff


def game(key, week, day, home, away, margin):
    return dict(game_id=key, season=2026, week=week, home_team=home, away_team=away,
                margin=margin, home_score=str(30 + margin), away_score="30", kickoff=dt.datetime(2026, 9, day, 12, tzinfo=ET))


class DisruptionResearchTest(unittest.TestCase):
    def test_score_adjustment_preserves_winner_and_total(self):
        for total in (43.0, 43.1):
            for edge in (-7, 0, 7):
                for adjustment in (-100, -3, 0, 3, 100):
                    home, away = score_pair(total, edge, adjustment)
                    self.assertEqual(round(home + away, 1), total)
                    self.assertEqual(home > away, edge >= 0)
                    self.assertNotEqual(home, away)
                    self.assertGreaterEqual(min(home, away), 0)

    def test_wednesday_cutoff_and_early_kickoff(self):
        normal = dt.datetime(2026, 9, 24, 20, tzinfo=ET)
        early = dt.datetime(2026, 9, 23, 9, tzinfo=ET)
        self.assertEqual(weekly_cutoff(normal), dt.datetime(2026, 9, 23, 11, tzinfo=ET))
        self.assertEqual(weekly_cutoff(early), early)

    def test_sack_does_not_double_count_hit_or_tackle(self):
        play = dict(sack="1", qb_dropback="1", qb_hit="1", tackled_for_loss="1",
                    interception="0", fumbled_1_team="H", fumbled_2_team="",
                    fumble_lost="1", fumble_recovery_1_team="A", posteam="H", defteam="A")
        np.testing.assert_array_equal(play_stats(play), [[1, 0, 0, 1], [1, 0, 0, 1]])
        play["fumble_recovery_1_team"] = "H"
        self.assertEqual(play_stats(play)[0, -1], 0)

    def test_adjustment_excludes_all_head_to_head_encounters(self):
        slate = [game("x", 1, 6, "H", "A", 0), game("y", 2, 13, "B", "A", 0),
                 game("z", 3, 20, "H", "A", 0)]
        counts = {}
        for fixture in slate:
            for team in (fixture["home_team"], fixture["away_team"]):
                disrupted = 5 if team == "H" else 1
                counts[fixture["game_id"], team] = np.array([[disrupted] * 4, [10] * 4])
        rates = adjusted_rates(slate, counts)
        np.testing.assert_allclose(rates["off", "H"], [0.4] * 4)
        np.testing.assert_array_equal(rates["off", "A"], [0] * 4)

    def test_future_and_same_week_values_cannot_change_prediction(self):
        slate = [game("one", 1, 6, "H", "B", 7), game("two", 1, 6, "A", "C", 2),
                 game("three", 2, 13, "H", "C", 4), game("four", 2, 13, "B", "A", -3),
                 game("target", 3, 20, "H", "A", 1), game("same", 3, 20, "B", "C", 40),
                 game("future", 4, 27, "H", "A", 17)]
        games = {g["game_id"]: g for g in slate}
        counts = {(g["game_id"], team): np.array([[i] * 4, [20] * 4])
                  for i, g in enumerate(slate) for team in (g["home_team"], g["away_team"])}

        def target():
            return next(row for row in replay(games, counts) if row[1] == "target")

        initial = target()
        for key in ("target", "same", "future"):
            games[key]["margin"] = -200
            for team in (games[key]["home_team"], games[key]["away_team"]):
                counts[key, team][:] = 200
        revised = target()
        self.assertEqual(initial[3], revised[3])
        np.testing.assert_array_equal(initial[4], revised[4])


if __name__ == "__main__":
    unittest.main()
