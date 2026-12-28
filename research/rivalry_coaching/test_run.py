import unittest,copy
from datetime import date
from run import load,replay,compute,MODELS,pair_values,shrink
class Test(unittest.TestCase):
    def g(self,id,day,h='X',a='Y',m=10,**kw):
        return dict(id=id,season=2024,week=1,day=date.fromisoformat(day),cut=date.fromisoformat(day),h=h,a=a,m=m,div=1,hc='HC',ac='AC',hq='HQ',aq='AQ',**kw)
    def test_target_actual_labels_excluded(self):
        past=[dict(self.g(str(i),'2024-09-01'),eligible=True,res=8) for i in range(2)]
        g=self.g('t','2024-09-11');a=compute(g,past);g.update(hc='OTHER',ac='OTHER2',hq='NEW',aq='NEW2',m=-50);b=compute(g,past)
        for k in ['B',*MODELS,*[k+'_shift' for k in MODELS]]:self.assertEqual(a[k],b[k])
    def test_same_freeze_and_future_outcome_invariance(self):
        g=[self.g('a','2024-09-01'),self.g('b','2024-09-04'),self.g('c','2024-09-11'),self.g('d','2024-09-11')]; a=replay(g);g[-2]['m']=-99;b=replay(g)
        for k in ['B',*MODELS,*[k+'_shift' for k in MODELS]]:self.assertEqual(a[-1][k],b[-1][k]);self.assertEqual(a[-2][k],b[-2][k])
    def test_early_fallback(self):
        r=compute(self.g('x','2024-09-11'),[]);self.assertEqual(r['B'],1);self.assertFalse(r['eligible']);self.assertTrue(all(r[k+'_shift']==0 for k in MODELS))
    def test_pair_orientation(self):
        g=dict(self.g('x','2024-09-01'),res=12);self.assertEqual(pair_values([g],'Y','X','h','a'),[-12]);self.assertEqual(shrink([]),0)
    def test_nondivision_no_rc1(self):
        g=self.g('x','2024-09-11');g['div']=0;past=[dict(self.g(str(i),'2024-09-01'),eligible=True,res=8) for i in range(2)];self.assertEqual(compute(g,past)['RC1_shift'],0)
if __name__=='__main__':unittest.main()
