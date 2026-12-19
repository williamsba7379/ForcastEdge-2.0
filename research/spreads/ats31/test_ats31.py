import unittest
from .models import build, replay, read, index, blocks, stress
from .report import mark


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = build()
        cls.rows = list(replay(cls.data))
        cls.p = [r for r in cls.rows if r["model"]=="path" and r["mode"]=="select"]
        cls.i = read("inputs")
        cls.src = read("sources","week")
        cls.m = index("monday")
        cls.man = index("manifest","key")
        cls.late = index("pregame")

    def test_universe(self):
        self.assertEqual(len(self.rows),18048)
        self.assertEqual(len(self.p),752)
        self.assertEqual({d["season"] for d in self.data},{2023,2024,2025,2026})
        self.assertEqual(max(d["game"][:7] for d in self.data),"2026_14")

    def test_unchanged(self):
        from ats3.models import replay as original
        a = [(d["game"],d["p"],d["side"]) for d in original(self.data) if d["model"]=="movement"]
        b = [(d["game"],d["p"],d["side"]) for d in self.rows if d["model"]=="movement"]
        self.assertEqual(a,b)

    def test_no_future_outcomes(self):
        changed = [dict(d,cover=66,margin=66) if d["season"]>=2025 else d for d in self.data]
        self.assertEqual([d for d in replay(changed) if d["game"][:4]=="2025"],
                         [d for d in self.rows if d["game"][:4]=="2025"])

    def test_missing(self):
        self.assertEqual(sum(r["p"] is None for r in self.p),4)
        self.assertTrue(all(r["side"]=="PASS" for r in self.p if r["p"] is None))

    def test_cutoff(self):
        g = "2024_01_PIT_ATL"
        src = self.src[g[:7]]
        for stamp in (src["time"],src["early_time"],"2024-09-02T11:00"):
            with self.assertRaises(ValueError):
                blocks(self.i[g],self.m[g],src,stamp)

    def test_wrong_game(self):
        g = "2024_01_PIT_ATL"
        with self.assertRaises(ValueError):
            blocks(self.i[g],dict(self.m[g],game="wrong"),self.src[g[:7]],"2024-09-02T14:00Z")

    def test_only_mon_missing(self):
        g = "2024_01_PIT_ATL"
        result = blocks(self.i[g],dict(self.m[g],hp=""),self.src[g[:7]],self.man[g[:7]+"_mon"]["time"])
        self.assertNotIn("path",result)
        self.assertIn("qbnews",result)

    def test_time_limited(self):
        self.assertIsNone(stress("2024_02_CHI_HOU","rush",.5))
        self.assertIsNone(stress("2024_12_CHI_HOU","blocking",.5))
        self.assertIsNone(stress("2025_13_CHI_HOU","blocking",.5))
        self.assertLess(stress("2024_13_CHI_HOU","blocking",.5),.5)

    def test_no_bet(self):
        self.assertEqual({r["status"] for r in self.rows},{"NO BET"})

    def test_rescheduled(self):
        self.assertEqual(len(self.late),542)
        for g in ("2024_16_NE_BUF","2026_09_LV_SF","2026_11_JAX_NYG","2026_11_PIT_PHI"):
            self.assertNotIn(g,self.late)

    def test_mark(self):
        r = dict(game="2024_01_PIT_ATL",side="HOME",kick="2024-09-08T17:00Z",handicap=-3)
        v = self.late[r["game"]]
        self.assertEqual(mark(r,v,self.man),1)
        self.assertEqual(mark(dict(r,side="AWAY",handicap=3),v,self.man),-1)
        self.assertIsNone(mark(dict(r,side="PASS"),v,self.man))
        for ts in ("2024-09-08T17:00Z","2024-09-08T16:14Z"):
            with self.assertRaises(ValueError):
                mark(r,v,{v["source"]:dict(time=ts)})

    def test_selection(self):
        self.assertEqual(sum(d["side"]!="PASS" for d in self.p),169)
        self.assertTrue(all(d["side"]=="PASS" or abs(d["p"]-.5)>.05 for d in self.p))

    def test_isolation(self):
        from unittest.mock import patch
        with patch("ats31.models.index",side_effect=lambda name,*a: index(name,*a)
                   if name in ("monday","manifest") else self.fail(name)):
            self.assertEqual(list(replay(build())),self.rows)
