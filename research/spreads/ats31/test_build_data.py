import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .build_data import ROOT, build, check_input, freeze_of, pick, quote_ok, read_dict, utc


class BuilderTests(unittest.TestCase):
    def test_cutoff_selection(self):
        t = datetime(2024, 9, 9, 15, 0, 0, tzinfo=timezone.utc)
        commits = [(t - timedelta(minutes=5), "a"), (t, "b"), (t + timedelta(seconds=1), "c")]
        times = [c[0] for c in commits]
        self.assertEqual(pick(commits, times, t)[1], "b")
        self.assertEqual(pick(commits, times, t + timedelta(seconds=1))[1], "c")
        with self.assertRaises(ValueError):
            pick(commits, times, t - timedelta(days=1))

    def test_freeze(self):
        f = freeze_of(2024, 1)
        self.assertEqual(f.isoformat(), "2024-09-04T11:00:00-04:00")
        # Wednesday November 6 2024 is EST.
        self.assertEqual(freeze_of(2024, 10).utcoffset(), timedelta(hours=-5))

    def test_quote_and_window(self):
        self.assertTrue(quote_ok("3", "-110", "-110"))
        self.assertFalse(quote_ok("", "-110", "-110"))
        with self.assertRaises(ValueError):
            quote_ok("2.25", "-110", "-110")
        inputs = read_dict(ROOT.parent / "ats3/inputs.csv", "game")
        sources = read_dict(ROOT.parent / "ats3/sources.csv", "week")
        r = inputs["2024_01_PIT_ATL"]
        kick, wed = check_input(r, sources["2024_01"])
        self.assertTrue(wed)
        bad = dict(sources["2024_01"], early_time=sources["2024_01"]["time"])
        with self.assertRaises(ValueError):
            check_input(r, bad)

    def test_monday_windows(self):
        from .build_data import read_rows
        from ats3.models import read as ats_read, utc as ats_utc
        sources = ats_read("sources", "week")
        for row in read_rows(ROOT / "manifest.csv"):
            if row["key"].endswith("_mon"):
                week = row["key"].rsplit("_", 1)[0]
                age = (ats_utc(sources[week]["early_time"]) - utc(row["time"])).total_seconds()
                self.assertTrue(0 < age < 36 * 3600)

    def test_integration_if_nfldata_present(self):
        nfldata = ROOT.parents[3] / "nfldata"
        if not nfldata.exists():
            self.skipTest("nfldata clone not present")
        result = build(nfldata)
        self.assertEqual(result["manifest_rows"], 167)
        self.assertEqual(result["monday_rows"], 1024)
        self.assertEqual(result["pregame_rows"], 542)
        self.assertEqual(result["missing_candidates"], ["2024_04_late"])
        self.assertEqual(result["ats3"]["cutoff_matches"], 136)
        self.assertEqual(result["ats3"]["prior_checks"], 8317)
        self.assertEqual(result["manifest_commits_not_changing_games"], 17)
        self.assertTrue(all(v["byte_match"] for v in result["matches"].values()))
