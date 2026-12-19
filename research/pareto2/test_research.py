import unittest
from run import inputs,dt,fit,train_guard,qb_delta,vote,factors,BASE,guard
class TestResearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r=list(inputs())
        cls.t=dt.fromisoformat(cls.r[0]['freeze'])
        cls.q=dict(game=cls.r[0]['id'],team='DET',official=True,reviewed=True,source='fixture',starter='new',baseline='old',
            published='2023-09-19T13:00Z',captured='2023-09-19T14:00Z',stats_asof='2023-09-19T10:00Z',
            same_team_attempts=[80,80],starter_aya=8,baseline_aya=6)
    def adjust(self,**kw):
        return qb_delta(dict(self.q,**kw),self.t,self.q['game'],'DET')
    def test_packet(self):
        for changes in [dict(stats_asof='2023-09-19T15:00Z'),dict(stats_asof='2023-09-19T13:01Z'),dict(source='   '),dict(starter=' '),dict(baseline=' '),dict(captured='bad'),dict(starter=' OLD ')]:
            self.assertEqual(self.adjust(**changes),0)
    def test_cap(self):
        self.assertEqual(self.adjust(starter_aya=25),3)
        self.assertEqual(self.adjust(starter_aya=-5),-3)
    def test_attempts(self):
        self.assertEqual(self.adjust(same_team_attempts=[79,120]),0)
        self.assertAlmostEqual(self.adjust(),.7)
    def test_confirmation(self):
        for changes in [dict(official=False),dict(reviewed=False),dict(source=''),dict(team='GB'),dict(game='other'),dict(starter='old')]:
            self.assertEqual(self.adjust(**changes),0)
    def test_late(self):
        for key in ['published','captured','stats_asof']:
            self.assertEqual(self.adjust(**{key:self.t.isoformat()}),0)
    def test_nan(self):
        with self.assertRaises(ValueError):self.adjust(starter_aya=float('nan'))
    def test_packets(self):
        k=self.q['game']
        a=next(inputs({(k,'DET'):self.q}))
        self.assertEqual(a['qb_status'],'adjusted')
        self.assertTrue(all(r['qb_status']=='fallback' for r in self.r))
    def test_votes(self):
        self.assertEqual(vote([0,1],[50,50],0),0)
        self.assertEqual(vote([1,0],[50,50],1),1)
        self.assertEqual(vote([1,0,0,0,0],BASE,1),0)
    def test_boundaries(self):
        f=dict(matchup=1.5,rest=0,roof='open',weather_total_penalty=1)
        self.assertEqual(factors(f,1,0),(1,1,0,1))
        self.assertEqual(factors(dict(f,roof='dome'),1,0)[2],1)
        self.assertEqual(factors(dict(f,rest=-.01),1,0)[1],0)
        self.assertEqual(factors(dict(f,matchup=-1.5),0,1)[1],0)
    def test_no_future_training(self):
        for year in (2024,2025,2026):
            changed=[dict(r,y=1-r['y']) if r['season']>=year else r for r in self.r]
            for fn in [fit,train_guard]:
                self.assertEqual(fn(self.r,year),fn(changed,year))
    def test_no_initial_training(self):
        with self.assertRaises(ValueError):fit(self.r,2023)
    def test_changes(self):
        self.assertEqual(sum(r['FO']!=r['B'] for r in self.r),60)
        self.assertEqual(sum(r['Select']!=r['B'] for r in self.r),40)
        self.assertTrue(all(guard(r,1.5,True)==r['Select'] for r in self.r))
    def test_cutoffs(self):
        self.assertEqual(sum(abs(r['margin'])<1 for r in self.r),80)
        self.assertEqual(sum(abs(r['margin'])<3 for r in self.r),230)
    def test_week14(self):
        slate=[r for r in self.r if r['season']==2026 and r['week']==14]
        self.assertEqual(len(slate),15)
        for name in ('B','FO','Select','A','C','CQB'):
            self.assertEqual(sum(r[name]==r['y'] for r in slate),11)
if __name__=='__main__':unittest.main(verbosity=2)
