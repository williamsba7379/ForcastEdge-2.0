import datetime as dt
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from nfl_offensive_line_coverage import audit, available_at


class OffensiveLineCoverageTest(unittest.TestCase):
    def test_unverifiable_dates_are_excluded(self):
        cutoff = dt.datetime(2026, 9, 9, 15, tzinfo=dt.timezone.utc)
        for value in (None, "", "bad", "2026-09-09T14:59:00", "2026-09-09T15:00:00Z",
                      "2026-09-09T15:01:00Z"):
            self.assertFalse(available_at({"date_modified": value}, cutoff))
        self.assertTrue(available_at({"date_modified": "2026-09-09T14:59:00Z"}, cutoff))

    def test_current_week_usage_cannot_qualify_a_player(self):
        def game(week, day):
            return dict(game_id=str(week), week=week, home_team="H", away_team="A", margin=7,
                        kickoff=dt.datetime(2026, 9, day, 20, tzinfo=dt.timezone.utc))

        games = {str(i): game(i, day) for i, day in enumerate((6, 13, 20), 1)}
        injuries = [dict(week="3", team="H", report_status="Out", position="C",
                         date_modified="2026-09-16T14:59:00Z", full_name="Different Alias", gsis_id="g")]
        snaps = [dict(game_id=str(week), team="H", pfr_player_id="p", offense_pct="1")
                 for week in (1, 3)]
        result = audit(games, injuries, snaps, {"g": "p"})
        candidate, = result["line_players_listed_out_before_freeze"]
        self.assertEqual(candidate["prior_offensive_snap_shares"], {"1": 1, "2": None})
        self.assertFalse(candidate["qualifies_as_recent_regular"])


if __name__ == "__main__":
    unittest.main()
