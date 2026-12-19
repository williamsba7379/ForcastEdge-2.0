"""Offline replay. Forecast functions see only a whitelist of pregame inputs."""
from pathlib import Path
from datetime import datetime as dt, timedelta
from collections import Counter, defaultdict
from statistics import mean
import csv, json, math
D=Path(__file__).resolve().parent
P=D.parent/'pareto2'
FIELDS=('B','FO','SO','Select','margin','protection','disruption','schedule_delta','trend')
RULES=('Trend','Trench','TwoSignals')
def read(path):
    with path.open() as f:return list(csv.DictReader(f))

def choose(x):
    if set(x)!=set(FIELDS) or not all(type(v) in (int,float) and math.isfinite(v) for v in x.values()):
        raise ValueError('invalid features')
    b=x['B']
    if any(type(x[k]) is not int or x[k] not in (0,1) for k in FIELDS[:4]) or x['Select'] not in (b,x['FO']):
        raise ValueError('votes')
    direction=1-2*b
    opposing=(direction*x['trend']>=3,
              direction*(x['protection']+x['disruption'])>=.03,
              direction*x['schedule_delta']>=2)
    eligible=b==x['FO']==x['SO'] and abs(x['margin'])<7
    return {rule:1-b if eligible and trigger else x['Select']
            for rule,trigger in zip(RULES,(*opposing[:2],sum(opposing)>=2))}

def features():
    history=defaultdict(list)
    for g in read(P/'form.csv'):
        yr,_,a,h=g['id'].split('_')
        d=int(g['home'])-int(g['away'])
        t=dt.fromisoformat(g['kickoff'])+timedelta(minutes=195)
        for team,v in [(h,d),(a,-d)]:history[yr,team].append((t,v))
    for r in read(P/'output/ledger.csv'):
        yr,_,a,h=r['id'].split('_')
        def recent(team):
            return mean([d for t,d in sorted(history[yr,team]) if t<dt.fromisoformat(r['freeze'])][-3:])
        x={k:int(r[k]) for k in FIELDS[:4]}
        x.update({k:float(r[k]) for k in FIELDS[4:-1]})
        x['trend']=round(recent(h)-recent(a)+1.5,6)
        yield r,x

def paired(g,l):
    return round(min(1,2*sum(math.comb(g+l,i) for i in range(min(g,l)+1))/2**(g+l)),6)

def summary(rows):
    consensus=[r for r in rows if r['B']==r['FO']==r['SO']]
    misses=[r for r in consensus if r['B']!=r['y']]
    bands={}
    for band in ('under1','1to3','3to7','7plus'):
        bands[band]=[sum(r['band']==band for r in group) for group in (misses,consensus)]
    stats={}
    for k in ('B','Select','Weighted','Rest',*RULES):
        if any(r[k]=='' for r in rows):continue
        g=sum(r[k]==r['y']!=r['Select'] for r in rows)
        l=sum(r[k]!=r['y']==r['Select'] for r in rows)
        stats[k]=[sum(r[k]==r['y'] for r in rows),g,l,g-l,paired(g,l)]
    return dict(n=len(rows),shared=len(misses),bands=bands,final_size=Counter(r['loss_size'] for r in misses),models=stats)

def main():
    rows=[]
    for r,x in features():
        r.update({k:str(v) for k,v in choose(x).items()})
        r['trend']=x['trend']
        rows.append(r)
    report={k:summary([r for r in rows if k in ('all',r['season']) or (k=='evaluation' and r['season']>'2023')])
            for k in ['all','evaluation','2023','2024','2025','2026']}
    with (D/'changes.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['id',*FIELDS,*RULES,'y'],extrasaction='ignore')
        w.writeheader()
        w.writerows(r for r in rows if any(r[k]!=r['Select'] for k in RULES))
    (D/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    for k,v in report.items(): print(k,v['shared'],v['bands'],v['models'])
if __name__=='__main__':main()
