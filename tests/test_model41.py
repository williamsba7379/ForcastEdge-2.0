import sys,unittest,json,datetime as dt
from pathlib import Path
from collections import defaultdict
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ops/nfl41'))
import compare as mi

class Intelligence(unittest.TestCase):
    def test_fixed(self):
        self.assertEqual(mi.weather('fixed',[30,50,15,8,1])[0],0)
    def test_unknown_roof(self):
        self.assertEqual(mi.weather('retractable',[30,50,15,8,1])[0],0)
    def test_weather_limit(self):
        self.assertEqual(mi.weather('open',[100,100,-20,20,10])[0],-5)
    def test_no_rain_under_canopy(self):
        self.assertEqual(mi.weather('canopy',[5,10,65,20,0])[0],0)
    def test_wind_and_snow(self):
        self.assertLess(mi.weather('open',[20,30,20,0,1])[0],-1)
    def test_qb_minimum(self):
        self.assertEqual(mi.qb_effect([79,100],[800,5500]),0)
    def test_qb_cap(self):
        self.assertEqual(mi.qb_effect([80,1200],[80,0]),-3)
    def test_qb_ir_requires_two_sources(self):
        g={'away_qb_name':'New Guy'}
        rows=[{'game_id':'one','home_team':'H','away_team':'T','away_qb_name':'New Guy'}]
        q=defaultdict(list)
        for name,n,y in [('Old Guy',160,1300),('New Guy',110,500)]:
            q['one','T'].append(dict(player_display_name=name,attempts=n,passing_yards=y,passing_tds=0,passing_interceptions=0))
        def value(ir,status):
            return mi.injuries('T','Team',rows,g,'away',ir,{'Team':[('Old Guy','QB',status)]},defaultdict(list),q)[0][3]
        self.assertEqual(value(set(),'Injured Reserve'),0)
        self.assertEqual(value({('T','oldguy')},'Questionable'),0)
        self.assertLess(value({('T','oldguy')},'Injured Reserve'),0)
    def test_weighting(self):
        loss=defaultdict(list)
        self.assertEqual(mi.weights(loss)['B'],.25)
        loss['B']=[1]*50
        self.assertGreater(mi.weights(loss)['B'],.25)
        self.assertAlmostEqual(sum(mi.weights(loss).values()),1)
    def test_ol_direction_and_qb_scope(self):
        base={m:[24,23] for m in mi.MODELS}
        zero=[0,0]
        out,_=mi.enhance(base,[24,23],zero,[1.5,0],zero,zero,[2,0],0,mi.weights(defaultdict(list)))
        self.assertEqual(out['B'],[22.5,23])
        self.assertEqual(out['C-QB'],[24.5,23])
        self.assertEqual(base['A'],[24,23])
    def test_defense_direction(self):
        base={m:[24,23] for m in mi.MODELS}
        z=[0,0]
        out,_=mi.enhance(base,[24,23],[0,1.2],z,z,z,z,0,mi.weights(defaultdict(list)))
        self.assertLess(out['A'][0],out['A'][1])
    def test_ties(self):
        self.assertNotEqual(*mi.score(20,20))
    def test_missing_forecast(self):
        self.assertEqual(mi.weather('open',None)[0],0)
