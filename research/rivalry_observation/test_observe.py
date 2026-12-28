import csv,json,tempfile,unittest
from pathlib import Path
from datetime import datetime,timedelta,date
import observe as o
class Test(unittest.TestCase):
 def setUp(self):
  self.cut=o.parse('2026-12-30T16:00:00Z');self.first=o.parse('2026-12-31T20:00:00-05:00');self.temp=tempfile.TemporaryDirectory();self.p=Path(self.temp.name)
 def tearDown(self):self.temp.cleanup()
 def slate(self):
  teams=list(o.DIV); games=[]
  for i in range(0,32,2):
   a,h=teams[i:i+2];games.append(dict(id=f'2026_17_{a}_{h}',home=h,away=a,div=1,game_type='REG',kickoff=self.first.isoformat()))
  return dict(season=2026,week=17,schedule_status='FINAL_CONFIRMED',source='https://example.com/synthetic',captured_at=(self.cut-timedelta(hours=1)).isoformat(),games=games)
 def card(self):
  return dict(season=2026,week=17,status=o.STATUS,model_pin=o.PIN,phase='PREGAME_OBSERVATION',freeze=self.cut.isoformat(),first_kickoff=self.first.isoformat(),prepared_at=(self.cut-timedelta(minutes=1)).isoformat(),postseason_extrapolation=False,rows=[dict(id='2026_17_BUF_MIA',home='MIA',away='BUF',div=1,kickoff=self.first.isoformat(),reconstructed_B='BUF',RC1_pick='MIA')])
 def file(self,name,value):p=self.p/name;o.write(p,value);return p
 def baseline(self,model,pick):
  archive=self.file(model+'.archive',{'original':pick});return self.file(model+'.json',dict(season=2026,week=17,model=model,frozen_at=(self.cut-timedelta(minutes=1)).isoformat(),retrieved_at=self.cut.isoformat(),reviewed_original=True,archive_ref='synthetic only',archive_sha256=o.sha(archive),archive_file=archive.name,picks={'2026_17_BUF_MIA':pick}))
 def final(self,h=20,a=10):return {'2026_17_BUF_MIA':dict(status='FINAL',home='MIA',away='BUF',home_score=h,away_score=a,captured_at=(self.first+timedelta(hours=4)).isoformat(),source='https://example.com/synthetic')}
 def test_schedule_complete(self):self.assertEqual(o.validate_schedule(self.slate())[0],self.cut)
 def test_schedule_tbd(self):s=self.slate();s['schedule_status']='TBD';self.assertRaises(ValueError,o.validate_schedule,s)
 def test_schedule_division_mismatch(self):s=self.slate();s['games'][0]['div']=0;self.assertRaises(ValueError,o.validate_schedule,s)
 def test_2027_season_rejected(self):s=self.slate();s['season']=2027;self.assertRaises(ValueError,o.validate_schedule,s)
 def test_missing_duplicate(self):s=self.slate();s['games'][1]=s['games'][0];self.assertRaises(ValueError,o.validate_schedule,s)
 def test_late_capture(self):self.assertRaises(ValueError,o.capture_time,self.cut+timedelta(seconds=1),self.cut)
 def test_early_capture(self):self.assertRaises(ValueError,o.capture_time,self.cut-timedelta(hours=25),self.cut)
 def test_coach_after_cutoff(self):self.assertRaises(ValueError,o.evidence,{'BUF':{'status':'UNKNOWN','captured_at':(self.cut+timedelta(seconds=1)).isoformat()}},{'BUF'},self.cut,self.cut)
 def test_coach_unknown_not_invented(self):v={'BUF':{'status':'UNKNOWN','captured_at':self.cut.isoformat()}};self.assertEqual(o.evidence(v,{'BUF'},self.cut,self.cut),v)
 def test_no_baseline(self):p=self.file('card',self.card());self.assertRaises(ValueError,o.attach,p,self.cut)
 def test_late_attach(self):p=self.file('card',self.card());self.assertRaises(ValueError,o.attach,p,self.first,self.baseline('B','BUF'))
 def test_unique_vs_actual_pool(self):
  p=self.file('card',self.card());c=o.attach(p,self.cut,self.baseline('B','BUF'),self.baseline('KILLA_B','MIA'));z=o.grade(c,self.final(),self.first+timedelta(hours=5));self.assertEqual(z['metrics']['B/all']['unique_wins'],1);self.assertEqual(z['metrics']['KILLA_B/all']['shared_wins'],1);self.assertEqual(z['metrics']['KILLA_B/all']['unique_wins'],0)
 def test_harmful_reversal(self):p=self.file('card',self.card());c=o.attach(p,self.cut,self.baseline('B','BUF'));z=o.grade(c,self.final(10,20),self.first+timedelta(hours=5));self.assertEqual(z['metrics']['B/all']['harmful_reversals'],1);self.assertEqual(z['metrics']['KILLA_B/all']['unmatched'],1)
 def test_wrong_B_excluded(self):p=self.file('card',self.card());c=o.attach(p,self.cut,self.baseline('B','MIA'),self.baseline('KILLA_B','BUF'));z=o.grade(c,self.final(),self.first+timedelta(hours=5));self.assertEqual(z['metrics']['B/all']['n'],0);self.assertEqual(z['metrics']['KILLA_B/all']['unmatched'],1)
 def test_pending_tie(self):p=self.file('card',self.card());c=o.attach(p,self.cut,self.baseline('B','BUF'));self.assertEqual(o.grade(c,{},self.first)['metrics']['B/all']['pending'],1);self.assertEqual(o.grade(c,self.final(10,10),self.first+timedelta(hours=5))['metrics']['B/all']['tie'],1)
 def test_baseline_digest(self):p=self.file('card',self.card());b=self.baseline('B','BUF');(self.p/'B.archive').write_text('changed');self.assertRaises(ValueError,o.attach,p,self.cut,b)
 def test_playoff_margin_required(self):
  c=self.card();c['postseason_extrapolation']=True;c['rows'][0]['RC1_shift']=2;c['rows'][0]['B_edge']=-4;p=self.file('card',c);b=self.baseline('B','BUF');z=o.attach(p,self.cut,b);self.assertFalse(z['rows'][0]['B_matched']);d=o.read(b);d['verified_home_edges']={'2026_17_BUF_MIA':-1};b.write_text(json.dumps(d));z=o.attach(p,self.cut,b);self.assertTrue(z['rows'][0]['B_matched']);self.assertEqual(z['rows'][0]['RC1_pick'],'MIA')
 def test_create_only(self):self.file('x',{});self.assertRaises(FileExistsError,self.file,'x',{})
 def test_nondivision_invariant_and_coach_disjoint(self):
  past=[]
  for i in range(2):past.append(dict(id=str(i),season=2026,week=i+1,day=date(2026,9,i+10),h='MIA',a='BUF',div=1,m=3,hc='A',ac='B',hq='H',aq='Q',eligible=True,res=5))
  g=dict(id='g',home='MIA',away='BUF',div=0,kickoff=self.first.isoformat());r=o.row(g,past,self.cut,17);self.assertEqual(r['RC1_shift'],0);self.assertEqual(r['RC1_pick'],r['reconstructed_B']);g['div']=1;r=o.row(g,past,self.cut,17);self.assertGreater(r['RC1_shift'],0)
  for x in past:x['hc']='New';x['ac']='Other'
  self.assertEqual(r['RC1_shift'],o.row(g,past,self.cut,17)['RC1_shift'])
if __name__=='__main__':unittest.main()
