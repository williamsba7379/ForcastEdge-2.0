"""Optional rebuild of compact research inputs from the original local sources."""
import csv, json, sys
from collections import defaultdict
from pathlib import Path
from datetime import datetime as dt, timedelta
from statistics import mean
D=Path(__file__).resolve().parent

def read(p):
    with open(p,newline='') as f: yield from csv.DictReader(f)

def build(root):
    games={r['game_id']:r for f in sorted(D.parent.glob('selective-cohort-2.1/rows/*/*.csv')) for r in read(f)}
    history=json.loads((root/'history.json').read_text())['games']
    teams=sorted({g['home'] for g in history})
    codes=dict(zip(teams,"ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split(),strict=True))
    scores={}
    for g in history:
        k=f"{g['season']}_{g['week']:02}_{codes[g['away']]}_{codes[g['home']]}"
        scores[k]=[g['date'],g['homeScore'],g['awayScore']]
    for i in range(5,9):
        for x in read(root/f'{i}.csv'):
            k=x['game_id']
            s=[int(float(x[t])) for t in ('actual_home','actual_away')]
            if k in scores: assert scores[k][1:]==s
            else: scores[k]=[games[k]['kickoff'],*s]
    assert len(scores)==1024 and len(games)==894
    qb=defaultdict(lambda:[0,0])
    schedule={}
    for x in read(root/'qb.csv'):
        k=x['game_id']
        t=dt.fromisoformat(x['kickoff_utc'])
        assert schedule.setdefault(k,t)==t
        v=qb[x['game_id'],x['team']]
        v[0]+=int(x['sacks_suffered'])
        v[1]+=int(x['dropbacks'])
    assert schedule.keys()==scores.keys()
    for k,t in schedule.items():
        scores[k][0]=t.isoformat(timespec='minutes').replace('+00:00','Z')
    ev=defaultdict(list)
    for x in read(root/'evidence.csv'):
        if x['evidence_type']=='ACTUAL_GAME_STARTER' or not x['timestamp_utc']:continue
        assert x['official_team_confirmation']=='0'
        ev[x['season'],x['team']].append(x)
    with (D/'form.csv').open('w') as f:
        print('id,kickoff,home,away,hs,hd,as,ad',file=f)
        for k,v in sorted(scores.items()):
            a,h=k.split('_')[2:]
            print(k,*v,*qb[k,h],*qb[k,a],sep=',',file=f)
    with (D/'signals.csv').open('w') as f:
        print('id,team,kind,time,status',file=f)
        for k,g in sorted(games.items()):
            y,w,a,h=k.split('_')
            t=dt.fromisoformat(g['wednesday_freeze'])
            for team in (a,h):
                latest={}
                for x in ev[y,team]:
                    s=dt.fromisoformat(x['timestamp_utc'])
                    if not s<t:continue
                    if x['week'] and int(x['week'])==int(w):kind='report'
                    elif x['qb_depth_rank']=='1' and t-s<=timedelta(days=7):kind='depth'
                    else:continue
                    if kind not in latest or latest[kind][0]<s:latest[kind]=(s,x['status'])
                for kind,(s,status) in sorted(latest.items()):
                    print(k,team,kind,s.isoformat(),status,sep=',',file=f)
if __name__=='__main__':build(Path(sys.argv[1]))
