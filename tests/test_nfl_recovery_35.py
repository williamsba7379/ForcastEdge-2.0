import concurrent.futures
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ops.nfl35 import rehearse as dr


class Recovery35(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.open = dt.datetime(2026,12,16,16,tzinfo=dt.timezone.utc)
        games = []
        for i in range(16):
            h = f"home{i}"
            m = {name: dict(projectedHome=21,projectedAway=20,winner=h,wagerStatus="NO BET")
                 for name in ("A","B","C","C-QB")}
            games.append(dict(home=h,away=f"away{i}",id=str(i),models=m,date="2026-12-18T01:15Z"))
        self.card = dict(season=2026,week=15,status="preview",sourceStatus="STAGING_ONLY",
                         finals=208,wagerPolicy="NO_BET_NO_CALIBRATED_EDGE",qualifiedWagers=[],
                         sourceFrozenAt=None,games=games)
        self.raw = json.dumps(self.card).encode()

    def run_card(self, offset=0):
        raw = json.dumps(self.card).encode()
        return dr.recover(raw,dr.digest(raw),self.root,self.open,self.open+dt.timedelta(seconds=offset))

    def test_parallel(self):
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual(sum(pool.map(self.run_card,range(20))),1)

    def test_conflicting_retry(self):
        self.run_card()
        self.card["games"][0]["models"]["B"]["projectedHome"]=25
        self.assertRaisesRegex(ValueError,"slot conflict",self.run_card)

    def test_corrupt(self):
        self.assertRaises(ValueError,dr.check,self.raw+b" ",dr.digest(self.raw))

    def test_window(self):
        for n in (-1,1800):
            self.assertRaisesRegex(ValueError,"window",self.run_card,n)

    def test_early_kickoff(self):
        self.card["games"][0]["date"]=self.open.isoformat()
        self.assertRaisesRegex(ValueError,"window",self.run_card)

    def test_policy(self):
        self.card["games"][0]["models"]["A"]["wagerStatus"]="BET"
        self.assertRaises(ValueError,self.run_card)

    def test_duplicate_game(self):
        self.card["games"][1]["id"]="0"
        self.assertRaises(ValueError,self.run_card)

    def test_wrong_week(self):
        self.card["week"]=14
        self.assertRaises(ValueError,self.run_card)

    def test_tie_and_conflict(self):
        for n in (21,22):
            self.card["games"][0]["models"]["C-QB"]["projectedAway"]=n
            self.assertRaises(ValueError,self.run_card)

    def test_official_card_blocked(self):
        self.card["status"]="stage"
        self.assertRaises(ValueError,self.run_card)
