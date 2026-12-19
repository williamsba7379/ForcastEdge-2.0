import json
import tempfile
import unittest
from pathlib import Path

import spread
from .quotes import breakeven, candidate, decide, record
from .report import games, calibration, breakdown


class Research(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = spread.load()
        cls.data = list(games(cls.rows))

    def setUp(self):
        self.q = dict(game="2026_15_AA_BB", source="test", home_handicap=-3,
                      home_price=-110, away_price=-110, captured_at="2026-12-16T16:00Z")
        self.event = dict(game=self.q["game"], freeze="2026-12-16T11:00-05:00",
                          kickoff="2026-12-20T18:00Z", features_at="2026-12-16T15:00Z",
                          quotes=[self.q], A_margin=3, B_margin=3)

    def check(self, **changes):
        return decide(dict(self.event, **changes), self.rows)

    def test_boundary(self):
        for p in (.45, .5, .55):
            self.assertEqual(candidate(p, 110, 110), "PASS")
        self.assertEqual(candidate(.56, -110, -110), "HOME")
        self.assertEqual(candidate(.44, -110, -110), "AWAY")

    def test_price(self):
        self.assertAlmostEqual(breakeven(120), 100/220)
        self.assertEqual(candidate(.56, -140, 110), "PASS")
        self.assertEqual(candidate(.44, 110, -140), "PASS")
        self.assertEqual(candidate(.6, -150, 120), "PASS")

    def test_cutoff(self):
        early = dict(self.q, captured_at="2026-12-15T12:00Z", home_handicap=-7)
        late = dict(self.q, captured_at="2026-12-16T16:01Z", home_handicap=-4)
        self.assertEqual(self.check(quotes=[late, self.q, early])["quote"], self.q)
        self.assertEqual(self.check(quotes=[late])["reason"], "no eligible quote")

    def test_invalid(self):
        for changes in [dict(quotes=[]), dict(quotes=[self.q, self.q]),
                        dict(freeze=self.event["kickoff"]), dict(freeze="2026-12-16T16:00"),
                        dict(features_at="2026-12-16T16:01Z"), dict(A_margin="nan")]:
            self.assertNotIn("score", self.check(**changes))
        for change in [dict(game="2026_15_BB_AA"), dict(away_price=None), dict(home_price=0),
                       dict(home_handicap=-3.25), dict(source=""), dict(captured_at=None)]:
            self.assertNotIn("score", self.check(quotes=[dict(self.q, **change)]))

    def test_latest_incomplete(self):
        newer = dict(self.q, away_price=None)
        older = dict(self.q, captured_at="2026-12-16T15:00Z")
        self.assertEqual(self.check(quotes=[older, newer])["side"], "PASS")

    def test_tie_can_cover(self):
        self.assertEqual(spread.grade(dict(self.q, final_margin=0), "AWAY")[0], "win")

    def test_no_future_labels(self):
        modified = [dict(r, final_margin=100) if r["season"] >= 2026 else r for r in self.rows]
        self.assertEqual(self.check(final_margin=-99), decide(dict(self.event, final_margin=-99), modified))
        self.assertEqual(self.check(), self.check(final_margin=99))

    def test_exclusive(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"entry.json"
            record(self.event, path)
            with self.assertRaises(FileExistsError):
                record(self.event, path)
            self.assertEqual(json.loads(path.read_text())["input"], self.event)

    def test_replay(self):
        self.assertEqual(len(self.data), 654)
        self.assertTrue(all(d["ATS selective"] == d["ATS 2 price"] for _, _, d in self.data))
        summary = list(breakdown(self.data))
        self.assertEqual([(r["w"], r["l"], r["push"]) for r in summary
                          if r["season"] == "all" and r["sample"] == "selected"],
                         [(64,72,1), (78,58,1), (78,58,1)])

    def test_calibration(self):
        all_games, away, mid, home = list(calibration(self.data))[:4]
        self.assertEqual([v["n"] for v in (all_games, away, mid, home)], [644,33,508,103])
        self.assertEqual(all_games["brier"], .25046)
