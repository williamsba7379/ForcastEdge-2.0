import unittest
from spread import *
class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=load()
        cls.d=list(replay(cls.r))
    def test_rows(self):
        self.assertEqual((len(self.r),len(self.d)),(894,654*3))
    def test_favorite_wins_but_fails(self):
        r=dict(self.r[0],home_handicap=-7,final_margin=3)
        self.assertEqual(grade(r,'HOME')[0],'loss')
        self.assertEqual(grade(r,'AWAY')[0],'win')
    def test_push(self):
        r=dict(self.r[0],home_handicap=3,final_margin=-3)
        for pick in ('HOME','AWAY'):self.assertEqual(grade(r,pick),('push',0))
    def test_odds(self):
        r=dict(self.r[0],home_handicap=0,final_margin=3,home_price=-125,away_price=110)
        self.assertEqual(grade(r,'HOME'),('win',.8))
        self.assertEqual(grade(dict(r,final_margin=-3),'AWAY'),('win',1.1))
    def test_no_leak(self):
        for year in (2024,2025,2026):
            changed=[dict(r,final_margin=100) if r['season']>=year else r for r in self.r]
            np.testing.assert_array_equal(fit(self.r,year),fit(changed,year))
    def test_inputs(self):
        r=self.r[0]
        self.assertEqual(predict(r,np.zeros(4)),predict(dict(r,final_margin=-50),np.zeros(4)))
        self.assertEqual(predict(r,np.zeros(4))[1]['ATS selective'],'PASS')
    def test_baseline(self):
        v=list(summarize(self.d))[-3]
        self.assertEqual(list(v.values())[2:],[340,302,10,2,52.96,6.75])
    def test_same_games(self):
        ids={v['game'] for v in self.d if v['method']=='ATS selective' and v['side']!='PASS'}
        s=list(summarize([v for v in self.d if v['game'] in ids]))[-3:]
        self.assertEqual((len(ids),s[0]['wins'],s[2]['wins']),(137,64,78))
    def test_no_training(self):
        with self.assertRaises(ValueError):fit(self.r,2023)
