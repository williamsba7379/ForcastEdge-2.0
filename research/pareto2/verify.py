"""Independent replay using home vote shares and enumerated partitions. No run.py imports."""
import csv,json,unittest,math
from pathlib import Path
from collections import Counter
from datetime import datetime,timedelta
D=Path(__file__).resolve().parent
def rows(p):
    with p.open() as f:return list(csv.DictReader(f))
def load(glob):
    return {r['game_id']:r for f in D.parent.glob(glob) for r in rows(f)}
def partitions(n,k):
    if k==1:yield (n,)
    else:
        for j in range(n+1):
            for t in partitions(n-j,k-1):yield (j,)+t
def winner(v,w):
    share=sum(p for bit,p in zip(v,w) if bit)
    return v[1] if share==50 else int(share>50)
prior=(40,25,20,10,5)
def solve(train):
    freq=Counter(train)
    def score(w):
        misses=sum(n for (v,y),n in freq.items() if winner(v,w)!=y)
        return misses,sum((x-y)**2 for x,y in zip(w,prior))
    return min([prior]+[tuple(10*q for q in z) for z in partitions(10,5)],key=score)
class Verification(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.log=rows(D/'output/ledger.csv')
        cls.metrics=json.loads((D/'output/metrics.json').read_text())
        cls.original=load('selective-cohort-2.1/rows/*/*.csv')
        cls.changes=load('causal-factor-attribution-2.3/rows/*.csv')
        cls.form=rows(D/'form.csv')
    def test_cohort(self):
        self.assertEqual((len(self.log),len(self.original),len(self.changes),len(self.form)),(894,894,60,1024))
        self.assertEqual(set(self.original),{r['id'] for r in self.log})
    def test_reconstruct(self):
        past={}
        for g in self.form:
            y,w,a,h=g['id'].split('_')
            t=datetime.fromisoformat(g['kickoff'])+timedelta(hours=3,minutes=15)
            d=int(g['home'])-int(g['away'])
            for team,m in ((h,d),(a,-d)):past.setdefault((y,team),[]).append((t,m))
        for r in self.log:
            k=r['id']
            y,w,a,h=k.split('_')
            t=datetime.fromisoformat(r['freeze'])
            def form(team):
                v=[m for stamp,m in sorted(past[y,team]) if stamp<t]
                return sum(v)/len(v),sum(v[-3:])/len(v[-3:])
            x,u=form(h)
            z,v=form(a)
            margin=(.7*x+.3*u)-(.7*z+.3*v)+1.5
            self.assertEqual(int(r['A']),int(margin>=0))
            self.assertEqual(int(r['C']),int(round(margin,2)>=0))
            self.assertAlmostEqual(float(r['margin']),round(x,2)-round(z,2)+1.5)
            self.assertEqual(r['C'],r['CQB'])
            self.assertEqual(r['Equal'],r['C'])
            g=self.original[k]
            for col,s in [('B','b_winner'),('FO','b_fo_winner'),('SO','b_so_winner'),('y','actual_winner')]:
                self.assertEqual((a,h)[int(r[col])],g[s])
            select=r['B']
            if r['B']!=r['FO']:
                f=self.changes[k]
                m=float(f['matchup'])
                if abs(m)>=1.5 and (m>0)==bool(int(r['FO'])) and m*float(f['rest'])>=0:select=r['FO']
            self.assertEqual(select,r['Select'])
    def test_shared(self):
        loss=[r for r in self.log if r['B']==r['FO']==r['SO']!=r['y']]
        self.assertEqual(loss,rows(D/'output/shared.csv'))
        self.assertEqual((len(loss),sum(x['season']=='2026' for x in loss)),(295,54))
    def test_disagreements(self):
        split=[r for r in self.log if len({r[x] for x in ('A','B','C','CQB','Equal','Weighted','FO','SO','Select')}- {''})>1]
        self.assertEqual(split,rows(D/'output/disagreements.csv'))
        self.assertEqual((len(split),sum(abs(float(r['margin']))<3 for r in split)),(103,91))
    def test_weighted(self):
        data=[]
        for year in ['2023','2024','2025','2026']:
            if data:
                w=solve(data)
                self.assertEqual(list(w),self.metrics['weights'][year])
            for r in self.log:
                if r['season']!=year:continue
                v=tuple(int(r[x]) for x in ('Select','B','CQB','FO','A'))
                self.assertEqual(winner(v,prior),int(r['Proposed']))
                if year!='2023':self.assertEqual(winner(v,w),int(r['Weighted']))
                else:self.assertFalse(r['Weighted'])
                data.append((v,int(r['y'])))
    def test_scores(self):
        for group,records in [('all',self.log),('test',self.log[240:]),('2026',self.log[-175:])]:
            for model,stats in self.metrics['sets'][group]['models'].items():
                wins=sum(r[model]==r['y'] for r in records)
                self.assertEqual(stats[:2],[wins,len(records)])
                for j,base in enumerate(('B','Select'),2):
                    self.assertEqual(stats[j][2],wins-sum(r[base]==r['y'] for r in records))
if __name__=='__main__':unittest.main(verbosity=2)
