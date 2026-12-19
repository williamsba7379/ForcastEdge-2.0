import unittest
from tempfile import TemporaryDirectory
from trial import build,grade,evidence,choose,digest,write_once,Path,dt,timedelta,time

class Pilot(unittest.TestCase):
    def setUp(self):
        teams='ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS'.split()
        self.now=time('2026-12-23T15:59Z')
        self.later=time('2026-12-29T15:00Z')
        self.s=dict(week=16,source='synthetic',captured='2026-12-23T14:00Z',games={})
        self.f={}
        self.results={}
        for a,h in zip(teams[::2],teams[1::2]):
            k=f'2026_16_{a}_{h}'
            self.s['games'][k]='2026-12-27T18:00Z'
            x=dict(B=1,FO=1,SO=1,Select=1,margin=2,protection=-.04,disruption=0,schedule_delta=0,trend=-5)
            self.f[k]=dict(features=x,matchup=0,rest=0,captured=self.s['captured'],evidence={a:None,h:None})
            self.results[k]=dict(home=14,away=7,final_at='2026-12-27T22:00Z',source='synthetic')
        self.k=k
        self.row=self.f[k]
        self.e=dict(team=h,game=k,reviewed=True,official=True,source='https://example.invalid',
                    captured='2026-12-23T15:00Z',published='2026-12-23T13:00Z')
        self.packet=dict(ol=[dict(self.e,position=p,player=p,player_id='id-'+str(i),status='out') for i,p in enumerate('LT LG C RG RT'.split())],
                         qb=dict(self.e,starter='new',baseline='old',stats_asof='2026-12-22T13:00Z',
                                 starter_aya=8,baseline_aya=6,same_team_attempts=[80,81]))
    def lock(self):return build(self.s,self.f,self.now)
    def note(self):return evidence(self.packet,self.k,'WAS',self.now)
    def score(self,flag=''):
        obj=self.lock()
        receipt=dict(digest=digest(obj),recorded='2026-12-23T15:59:01Z',source='synthetic')
        if flag=='edit':obj['picks'][self.k]['B']=0
        if flag=='late':receipt['recorded']=obj['cut']
        return grade(obj,receipt,self.results,self.later)
    def test_grade(self):self.assertEqual(self.score()['wins'],dict(B=16,Select=16,Trend=0,Trench=0,TwoSignals=0))
    def test_tie(self):
        self.results[self.k]['away']=14
        self.assertEqual(self.score()['ties'],1)
    def test_late(self):
        self.now+=timedelta(minutes=1)
        self.assertRaises(ValueError,self.lock)
    def test_tamper(self):self.assertRaises(ValueError,self.score,'edit')
    def test_receipt(self):self.assertRaises(ValueError,self.score,'late')
    def test_stale_slate(self):
        self.s['captured']='2026-11-01T12:00Z'
        self.assertRaises(ValueError,self.lock)
    def test_stale_feed(self):
        self.row['captured']='2026-11-01T12:00Z'
        self.assertRaises(ValueError,self.lock)
    def test_future_feed(self):
        self.row['captured']='2026-12-23T16:00Z'
        self.assertRaises(ValueError,self.lock)
    def test_gap(self):
        del self.f[self.k]
        self.assertRaises(ValueError,self.lock)
    def test_postgame(self):
        self.row['features']['y']=1
        self.assertRaises(ValueError,self.lock)
    def test_nonfinite(self):
        self.row['features']['margin']=float('nan')
        self.assertRaises(ValueError,self.lock)
    def test_select(self):
        self.row['features'].update(Select=0,FO=0)
        self.assertRaises(ValueError,self.lock)
    def test_missing(self):
        self.assertEqual(self.lock()['picks'][self.k]['evidence']['WAS'],{'ol':'unknown','qb':'unknown'})
    def test_qb(self):self.assertAlmostEqual(self.note()['qb'],.7)
    def test_line(self):self.assertEqual(self.note()['ol']['LT'],'out')
    def test_stale_qb_capture(self):
        self.packet['qb'].update(published='2026-12-01T12:00Z',captured='2026-12-02T12:00Z',stats_asof='2026-11-30T12:00Z')
        self.row['evidence']['WAS']=self.packet
        self.assertRaises(ValueError,self.lock)
    def test_stale_ol_capture(self):
        self.packet['ol'][0].update(published='2026-12-01T12:00Z',captured='2026-12-02T12:00Z')
        self.row['evidence']['WAS']=self.packet
        self.assertRaises(ValueError,self.lock)
    def test_nonfinite_qb(self):
        self.packet['qb']['starter_aya']=float('inf')
        self.assertRaises(ValueError,self.note)
    def test_current_evidence(self):
        self.row['evidence']['WAS']=self.packet
        self.assertAlmostEqual(self.lock()['picks'][self.k]['evidence']['WAS']['qb'],.7)
    def test_partial(self):
        self.packet['ol'].pop()
        self.assertRaises(ValueError,self.note)
    def test_repeat(self):
        self.packet['ol'][0]['player']=' RG '
        self.assertRaises(ValueError,self.note)
    def test_line_id_missing(self):
        self.packet['ol'][0].pop('player_id')
        self.assertRaises(ValueError,self.note)
    def test_line_id_duplicate(self):
        self.packet['ol'][1]['player_id']=self.packet['ol'][0]['player_id']
        self.assertRaises(ValueError,self.note)
    def test_line_id_blank(self):
        self.packet['ol'][0]['player_id']='  '
        self.assertRaises(ValueError,self.note)
    def test_bad_source(self):
        for value in ('https:///path','https://?','https://#','https://.','https://user@:80','https://exa mple.org/x','https://example.org/\n'):
            self.packet['qb']['source']=value
            self.assertRaises(ValueError,self.note)
    def test_bad_time_type(self):
        self.packet['qb']['captured']=None
        self.assertRaises(ValueError,self.note)
    def test_team(self):
        self.packet['ol'][0]['team']='KC'
        self.assertRaises(ValueError,self.note)
    def test_date(self):
        self.packet['qb']['stats_asof']=self.e['captured']
        self.assertRaises(ValueError,self.note)
    def test_stale_result(self):
        self.results[self.k]['final_at']=self.e['captured']
        self.assertRaises(ValueError,self.score)
    def test_no_overwrite(self):
        with TemporaryDirectory() as t:
            p=Path(t)/'check'
            write_once(p,{})
            self.assertRaises(FileExistsError,write_once,p,{})
if __name__=='__main__':unittest.main()
