"""Offline ATS experiment. Usage: python spread.py. No service or scheduler."""
import csv
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent

def load():
    with (ROOT/'history.csv').open() as f:
        rows=list(csv.DictReader(f))
    if len({r['game'] for r in rows})!=len(rows):raise ValueError('duplicate game')
    for r in rows:
        for k in r.keys()-{'game'}:
            r[k]=float(r[k])
            if not np.isfinite(r[k]):raise ValueError(k)
        r['season']=int(r['game'][:4])
        if min(abs(r['home_price']),abs(r['away_price']))<100:raise ValueError('price')
    return rows

def features(home_handicap,A_margin,B_margin):
    # Predicted home margin minus the home margin required by the line.
    return [1,(B_margin+home_handicap)/10,(A_margin-B_margin)/5,home_handicap/7]

def x(r):
    return features(r['home_handicap'],r['A_margin'],r['B_margin'])

def sigmoid(z):return 1/(1+np.exp(-np.clip(z,-35,35)))

def fit(rows,year):
    # Conditional on a decision. Pushes return the stake and have no binary label.
    train=[r for r in rows if r['season']<year and r['final_margin']+r['home_handicap']!=0]
    if not train:raise ValueError('no earlier seasons')
    X=np.array([x(r) for r in train])
    y=np.array([r['final_margin']+r['home_handicap']>0 for r in train],float)
    beta=np.zeros(X.shape[1])
    penalty=np.diag([0.,10.,10.,10.])
    for _ in range(50):
        p=sigmoid(X@beta)
        hessian=X.T@((p*(1-p))[:,None]*X)+penalty
        step=np.linalg.solve(hessian,X.T@(p-y)+penalty@beta)
        beta-=step
        if np.linalg.norm(step)<1e-9:return beta
    raise ArithmeticError('no convergence')

def side(value,minimum=0):
    return 'PASS' if abs(value)<=minimum else 'HOME' if value>0 else 'AWAY'

def predict(r,beta):
    p=float(sigmoid(np.dot(x(r),beta)))
    return p,{'B margin':side(r['B_margin']+r['home_handicap']),
              'ATS direct':side(p-.5),'ATS selective':('HOME' if p>.55 else 'AWAY' if p<.45 else 'PASS')}

def grade(r,pick):
    if pick=='PASS':return 'pass',0
    if pick not in ('HOME','AWAY'):raise ValueError(pick)
    cover=(r['final_margin']+r['home_handicap'])*(1 if pick=='HOME' else -1)
    odds=r[pick.lower()+'_price']
    if cover==0:return 'push',0
    if cover<0:return 'loss',-1
    return 'win',odds/100 if odds>0 else -100/odds

def replay(rows):
    for year in sorted({r['season'] for r in rows})[1:]:
        beta=fit(rows,year)
        for r in rows:
            if r['season']!=year:continue
            p,picks=predict(r,beta)
            for name,pick in picks.items():
                result,units=grade(r,pick)
                yield dict(game=r['game'],season=year,method=name,side=pick,home_handicap=r['home_handicap'],
                           direct_score=round(p,7),result=result,units=round(units,9))

def summarize(data):
    for year in [2024,2025,2026,'All']:
        for method in ['B margin','ATS direct','ATS selective']:
            group=[r for r in data if r['method']==method and year in ('All',r['season'])]
            w,l,p,s=[sum(r['result']==v for r in group) for v in ('win','loss','push','pass')]
            yield dict(season=year,method=method,wins=w,losses=l,pushes=p,passes=s,
                       cover_pct=round(100*w/(w+l),2) if w+l else None,
                       units=round(sum(r['units'] for r in group),2))

def save(name,rows):
    with (ROOT/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
if __name__=='__main__':
    data=list(replay(load()))
    save('replay.csv',data)
    save('summary.csv',list(summarize(data)))
