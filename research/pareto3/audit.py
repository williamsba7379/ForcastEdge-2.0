"""ZIP-only independent regression. No imports from either model."""
import unittest,csv,json,hashlib
from datetime import datetime as dt,timedelta
from pathlib import Path
from collections import defaultdict,Counter
from statistics import mean
D=Path(__file__).resolve().parent
P=D.parent/'pareto2'
R=D.parents[1]/'raw'
def read(p):
    with p.open() as f:return list(csv.DictReader(f))
class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=read(P/'output/ledger.csv')
        cls.games={r['game_id']:r for f in D.parent.glob('selective*/rows/*/*.csv') for r in read(f)}
        cls.form={r['id']:r for r in read(P/'form.csv')}
        cls.raw=read(R/'qb.csv')
        cls.report=json.loads((D/'results.json').read_text())
    def test_hashes(self):
        lines=(D/'baseline.sha256').read_text().splitlines()
        self.assertEqual(len(lines),4)
        for s in lines:
            sha,path=s.split()
            self.assertEqual(hashlib.sha256((D.parents[1]/path).read_bytes()).hexdigest(),sha)
    def test_schedule_and_rates(self):
        totals=Counter()
        for r in self.raw:
            k=r['game_id']
            self.assertEqual(dt.fromisoformat(r['kickoff_utc']),dt.fromisoformat(self.form[k]['kickoff']))
            for col in ('sacks_suffered','dropbacks'): totals[k,r['team'],col]+=int(r[col])
        self.assertEqual(len(self.form),1024)
        for k,r in self.form.items():
            for t,p in zip(k.split('_')[2:],'ah'):
                for name,s in [('sacks_suffered','s'),('dropbacks','d')]:self.assertEqual(int(r[p+s]),totals[k,t,name])
    def test_results(self):
        self.assertEqual(len(self.rows),894)
        self.assertEqual({r['id'] for r in self.rows},set(self.games))
        shared=set()
        for r in self.rows:
            k=r['id']
            g=self.games[k]
            form=self.form[k]
            y=int(form['home'])>int(form['away'])
            self.assertEqual(int(r['y']),y)
            for name,src in zip(('B','FO','SO'),('b_winner','b_fo_winner','b_so_winner')):
                self.assertEqual(int(r[name]),g[src]==k.split('_')[-1])
            if all(g[c]!=g['actual_winner'] for c in ('b_winner','b_fo_winner','b_so_winner')):shared.add(k)
        self.assertEqual(len(shared),295)
        self.assertEqual(shared,{r['id'] for r in read(P/'output/shared.csv')})
    def test_replay(self):
        changes={r['id']:r for r in read(D/'changes.csv')}
        hist=defaultdict(list)
        for k,f in self.form.items():
            yr,_,a,h=k.split('_')
            for team,opp,s,o in [(a,h,'a','h'),(h,a,'h','a')]:
                diff=(int(f['home'])-int(f['away']))*(1 if team==h else -1)
                hist[yr,team].append((dt.fromisoformat(f['kickoff']),diff,opp,int(f[s+'s']),int(f[s+'d']),int(f[o+'s']),int(f[o+'d'])))
        counts=Counter()
        for r in self.rows:
            k=r['id']
            yr,_,a,h=k.split('_')
            cutoff=dt.fromisoformat(self.games[k]['wednesday_freeze'])-timedelta(minutes=195)
            def past(t):return sorted(m for m in hist[yr,t] if m[0]<cutoff)
            def values(t):
                games=past(t)
                def rate(i):return (6+sum(z[i] for z in games))/(100+sum(z[i+1] for z in games))
                sos=[]
                for z in games:
                    prior=[v[1] for v in past(z[2]) if v[2]!=t]
                    sos.append(sum(prior)/(4+len(prior)))
                return mean(z[1] for z in games[-3:]),rate(3),rate(5),mean(sos)
            home,away=values(h),values(a)
            edges=[round(home[0]-away[0]+1.5,6),round(away[1]-home[1],6)+round(home[2]-away[2],6),round(home[3]-away[3],5)]
            b=int(r['B'])
            tests=[v<=-limit if b else v>=limit for v,limit in zip(edges,[3,.03,2])]
            allow=r['B']==r['SO']==r['FO'] and -7<float(r['margin'])<7
            if allow and any(tests[:2]):self.assertIn(k,changes)
            else:self.assertNotIn(k,changes)
            for rule,trigger in zip(['Trend','Trench','TwoSignals'],[tests[0],tests[1],sum(tests)>1]):
                pred=1-b if allow and trigger else int(r['Select'])
                if k in changes:self.assertEqual(int(changes[k][rule]),pred)
                for group in (yr,'all', 'evaluation' if yr!='2023' else 'train'):
                    win=pred==int(r['y'])
                    counts[group,rule,0]+=win
                    counts[group,rule,1]+=win and pred!=int(r['Select'])
                    counts[group,rule,2]+=not win and pred!=int(r['Select'])
        for group,d in self.report.items():
            for rule in ['Trend','Trench','TwoSignals']:
                self.assertEqual(d['models'][rule][:3],[counts[group,rule,i] for i in range(3)])
    def test_injury_availability(self):
        rows=read(R/'evidence.csv')
        for year in ['2023','2024','2025','2026']:
            group=[r for r in rows if r['season']==year and r['evidence_type']=='NFLVERSE_INJURY_REPORT']
            tagged=sum(bool(r['timestamp_utc']) for r in group)
            print(year,'injury rows',len(group),'timestamped',tagged)
            if year>='2025':self.assertEqual(tagged,0)
        self.assertFalse(any(r['official_team_confirmation']=='1' for r in rows))
if __name__=='__main__':unittest.main(verbosity=2)
