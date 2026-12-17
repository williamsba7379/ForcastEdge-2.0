import unittest
from model_b_fo import adjust
class Tests(unittest.TestCase):
    def setUp(self):
        self.e=dict(game_id='1',factor='qb',source='https://example.org',reviewed=True,observed_at='2026-12-16T14:00Z',captured_at='2026-12-16T15:00Z',incremental=True,causal_keys=['qb1'],home_margin_delta=-2,calibration_id='synthetic-test')
    def run_case(self,*e): return adjust('1',1,'2026-12-16T16:00Z','2026-12-18T01:15Z',e)
    def test_empty(self): self.assertEqual(self.run_case()['margin'],1)
    def test_flip(self): self.assertEqual(self.run_case(self.e)['margin'],-1)
    def test_duplicate(self): self.assertEqual(self.run_case(self.e,self.e)['accepted'],1)
    def test_future(self): self.assertEqual(self.run_case(dict(self.e,captured_at='2026-12-17T00:00Z'))['accepted'],0)
    def test_stale(self): self.assertEqual(self.run_case(dict(self.e,observed_at='2026-12-01T00:00Z'))['accepted'],0)
    def test_overlap_baseline(self): self.assertEqual(self.run_case(dict(self.e,incremental=False))['accepted'],0)
    def test_wrong_game(self): self.assertEqual(self.run_case(dict(self.e,game_id='2'))['accepted'],0)
    def test_nan(self): self.assertEqual(self.run_case(dict(self.e,home_margin_delta=float('nan')))['accepted'],0)
    def test_uncalibrated(self): self.assertEqual(self.run_case(dict(self.e,calibration_id=''))['accepted'],0)
    def test_no_bet(self): self.assertEqual(self.run_case(self.e)['wager'],'NO BET')
if __name__=='__main__': unittest.main()
