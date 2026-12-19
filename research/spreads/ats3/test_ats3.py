import unittest
from .models import (check, dataset, disruption, fit_disruption, quote, read, replay)
from .report import grade, stats


class Study(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.i, cls.s, cls.t = read("inputs"), read("scores"), read("sources","week")
        cls.data = list(dataset(cls.i,cls.s,cls.t))
        cls.index = {r["game"]:r for r in cls.data}
        cls.picks = list(replay(cls.data))
        cls.m = [grade(d,cls.index[d["game"]]) for d in cls.picks
                 if d["model"]=="movement" and d["mode"]=="select"]

    def test_schedule(self):
        self.assertEqual((len(self.data),len(self.t),sum(r["wed"] for r in self.data)),(1024,68,976))

    def test_season_guard(self):
        with self.assertRaises(ValueError):
            check(dict(self.i["2026_14_TB_BAL"], game="2026_15_TB_BAL"),{})

    def test_timezone(self):
        for key, late in [("2025_01","2025-09-03T15:00:01Z"),("2024_17","2024-12-25T16:00:01Z")]:
            r = next(r for g,r in self.i.items() if g.startswith(key))
            with self.assertRaises(ValueError):
                check(r, dict(self.t[key],time=late))
            check(r,dict(self.t[key],time=late.replace("01Z","00Z")))

    def test_kickoff(self):
        with self.assertRaises(ValueError):
            check(dict(self.i["2023_01_DET_KC"],date="2023-09-06",kickoff="11:00"),self.t["2023_01"])

    def test_conflicting_times(self):
        src = self.t["2023_01"]
        with self.assertRaises(ValueError):
            check(self.i["2023_01_DET_KC"],dict(src,early_time=src["time"]))

    def test_invalid_prices(self):
        self.assertIsNone(quote("3","","-110"))
        for v in [("-3.25","110","110"),("nan","110","110"),("3","99","110")]:
            with self.assertRaises(ValueError):
                quote(*v)

    def test_missing_input(self):
        with self.assertRaises(ValueError):
            list(dataset({},self.s,self.t))

    def test_same_week(self):
        s = {g:dict(r,home="77") if g[:7]>="2025_13" else r for g,r in self.s.items()}
        changed = list(replay(list(dataset(self.i,s,self.t))))
        for a,b in zip(changed,self.picks):
            if a["game"][:7]<="2025_13":
                self.assertEqual(a,b)

    def test_early_absence(self):
        self.assertEqual(sum(d["p"] is None for d in self.m),3)
        self.assertTrue(all(d["result"]=="pass" for d in self.m if d["p"] is None))

    def test_ties(self):
        ties = [r for r in self.data if r["margin"]==0]
        self.assertEqual([r["cover"] for r in ties],[7,-3.5])

    def test_disruption(self):
        t = dict(pressure=.25, sack=.07, hit=.11, takeaway=.08)
        self.assertIsNone(disruption(t,{}))
        self.assertIsNone(fit_disruption(self.data[:200],self.data[200:]))
        with self.assertRaises(ValueError):
            disruption(t,dict(t,hit=2))
        rows = [dict(x=dict(core=[1],disruption=disruption(dict(t,sack=v),t)),cover=y)
                for v,y in [(.09,1),(.03,-2),(.07,0)]]
        self.assertGreater(fit_disruption(rows,rows)[0],.5)

    def test_common_games(self):
        full = [d for d in self.picks if d["mode"]=="full"]
        self.assertEqual(len({d["model"] for d in full}),11)
        for name in {d["model"] for d in full}:
            self.assertEqual([d["game"] for d in full if d["model"]==name and d["side"]!="PASS"],
                             [d["game"] for d in self.m if d["p"] is not None])

    def test_results(self):
        out = stats(self.m)
        self.assertEqual([out[k] for k in ("W","L","push","passes","units","streak","drawdown")],
                         [70,52,1,629,10.885,5,5.02])

    def test_no_bet(self):
        self.assertEqual({r["status"] for r in self.picks},{"NO BET"})
