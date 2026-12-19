"""Offline winner-only research. Run with Python 3.11+ without -O."""
import csv, json, math
from collections import defaultdict,Counter
from datetime import datetime as dt,timedelta
from itertools import product
from pathlib import Path
from statistics import mean
from prepare import read,D
if not __debug__:raise RuntimeError('Assertions required')
BASE=(40,25,20,10,5)
ORDER=('Select','B','CQB','FO','A')
NAMES=('A','B','C','CQB','Equal','Weighted','FO','SO','Select','Proposed','Match','Rest','Protection','Disruption','Pressure','Weather','Combined','NestedSelect','NestedE','PressureEdge','Schedule','WideSchedule')
def vote(v,w,tie):
    n=sum((2*a-1)*b for a,b in zip(v,w,strict=True))
    return tie if n==0 else int(n>0)
def fit(rows,year):
    train=Counter((tuple(r[k] for k in ORDER),r['y']) for r in rows if r['season']<year)
    if not train:raise ValueError('no training')
    candidates=[BASE]+[(*w,100-sum(w)) for w in product(range(0,101,10),repeat=4) if sum(w)<=100]
    def key(w):
        wins=sum(n for (v,y),n in train.items() if vote(v,w,v[1])==y)
        return wins,-sum((i-j)**2 for i,j in zip(w,BASE))
    return max(candidates,key=key)
def qb_delta(e,freeze,game,team):
    if not isinstance(e,dict):return 0
    if (e.get('game')!=game or e.get('team')!=team or e.get('official') is not True
        or e.get('reviewed') is not True or not e.get('source') or not e.get('starter')
        or not e.get('baseline') or e['starter']==e['baseline']):return 0
    if any(not isinstance(e.get(k),str) or not e[k].strip() for k in ('starter','baseline','source')):return 0
    if e['starter'].strip().casefold()==e['baseline'].strip().casefold():return 0
    try:
        a,p,c=(dt.fromisoformat(e[k]) for k in ('stats_asof','published','captured'))
        if any(t.tzinfo is None for t in (a,p,c,freeze)) or not a<=p<=c<freeze:return 0
    except (TypeError,ValueError,KeyError):return 0
    attempts=e.get('same_team_attempts',[])
    if not isinstance(attempts,(list,tuple)) or len(attempts)!=2 or not all(type(v)==int and v>=80 for v in attempts):return 0
    if any(type(e.get(t)) not in (int,float) for t in ("starter_aya","baseline_aya")):return 0
    delta=.35*(e['starter_aya']-e['baseline_aya'])
    if not math.isfinite(delta):raise ValueError('AYA')
    return max(-3,min(3,delta))
def factors(row,fo,b):
    if fo==b:return (b,)*4
    direction=2*fo-1
    m=float(row['matchup'])*direction
    rest=float(row['rest'])*direction
    match=fo if m>=1.5 else b
    chosen=match if rest>=0 else b
    weather=chosen
    if row['roof'] in ('outdoors','open') and float(row['weather_total_penalty'])>0:
        # Sensitivity test only. Require an extra 0.1 matchup points per penalty point.
        if m<1.5+.1*float(row['weather_total_penalty']):weather=b
    return match,chosen,weather,int(fo if rest>=0 else b)
def rates(hist):
    def rate(i):
        return (sum(x[i] for x in hist)+6)/(sum(x[i+1] for x in hist)+100)
    return rate(2),rate(4)
def guard(r,minimum,rest):
    if r['FO']==r['B']:return r['B']
    direction=2*r['FO']-1
    ok=direction*float(r['matchup'])>=minimum and (not rest or direction*float(r['rest'])>=0)
    return r['FO'] if ok else r['B']

def train_guard(rows,year):
    train=[r for r in rows if r['season']<year]
    # Conservative tie-break by fewest changes then higher threshold.
    def key(rule):
        votes=[guard(r,*rule) for r in train]
        return (sum(v==r['y'] for r,v in zip(train,votes)),
                -sum(v!=r['B'] for r,v in zip(train,votes)),*rule)
    return max(product((0,.5,1,1.5,1.8,2), (False,True)),key=key)

def opponent_strength(hist,year,team,freeze):
    # Shrink prior opponents' scoring margins toward zero with four neutral games.
    # Exclude head-to-head contests from each opponent's strength.
    def prior(t):
        return [v for v in hist[year,t] if v[0]+timedelta(minutes=195)<freeze]
    strength=[]
    for game in prior(team):
        other=[v[1] for v in prior(game[-1]) if v[-1]!=team]
        strength.append(sum(other)/(4+len(other)))
    return mean(strength)

def inputs(packets=None):
    packets=packets or {}
    def load(pattern):
        data=[x for p in sorted(D.parent.glob(pattern)) for x in read(p)]
        index={x['game_id']:x for x in data}
        assert len(index)==len(data)
        return index
    games=load('selective-cohort-2.1/rows/wednesday_1100et/*.csv')
    changes=load('causal-factor-attribution-2.3/rows/*.csv')
    assert len(games)==894 and len(changes)==60
    signals=defaultdict(list)
    for x in read(D/'signals.csv'):
        assert dt.fromisoformat(x['time'])<dt.fromisoformat(games[x['id']]['wednesday_freeze'])
        signals[x['id']].append(x['team']+'-'+x['status'])
    hist=defaultdict(list)
    scores={}
    for x in read(D/'form.csv'):
        k=x['id']
        yr,_,a,h=k.split('_')
        diff=int(x['home'])-int(x['away'])
        t=dt.fromisoformat(x['kickoff'])
        assert k not in scores
        scores[k]=diff
        hs,hd,ats,ad=map(int,(x['hs'],x['hd'],x['as'],x['ad']))
        hist[yr,h].append((t,diff,hs,hd,ats,ad,a))
        hist[yr,a].append((t,-diff,ats,ad,hs,hd,h))
    assert len(scores)==1024
    for k,g in sorted(games.items()):
        yr,w,a,h=k.split('_')
        freeze=dt.fromisoformat(g['wednesday_freeze'])
        assert freeze<dt.fromisoformat(g['kickoff'])
        for f in ['history_evidence_ts','weather_evidence_ts','injury_evidence_ts']:
            if g[f]:assert dt.fromisoformat(g[f])<freeze
        def form(team):
            past=sorted(v for v in hist[yr,team] if v[0]+timedelta(minutes=195)<freeze)
            assert len(past)>=2
            d=[v[1] for v in past]
            return .7*mean(d)+.3*mean(d[-3:]),round(mean(d),2),*rates(past)
        hf,hb,hp,hd=form(h)
        af,ab,ap,ad=form(a)
        margin=float(g['original_predicted_margin'])
        assert abs(hb-ab+1.5-margin)<.0001,(k,hb,ab,margin)
        def pick(t):
            assert t in (a,h)
            return int(t==h)
        b,fo,so=map(pick,[g[z] for z in ('b_winner','b_fo_winner','b_so_winner')])
        assert (k in changes)==(b!=fo)
        f=changes.get(k,{})
        if f:
            assert f['b_pick']==g['b_winner'] and f['b_fo_pick']==g['b_fo_winner']
            assert f['all_evidence_before_freeze']=='true' and f['wednesday_freeze']==g['wednesday_freeze']
        match,sel,weather,rest=factors(f,fo,b)
        am=hf-af+1.5
        A,C=int(am>=0),int(round(am,2)>=0)
        # No official reviewed starter packets in the pinned research snapshot.
        dq=qb_delta(packets.get((k,h)),freeze,k,h)-qb_delta(packets.get((k,a)),freeze,k,a)
        Q=int(round(am,2)+dq>=0)
        eq=vote((A,b,C,Q),(1,1,1,1),A)
        protection=ap-hp
        disruption=hd-ad
        def veto(choice,edge):
            return b if choice!=b and (2*choice-1)*edge<-.01 else choice
        r=dict(id=k,season=int(yr),week=int(w),freeze=g['wednesday_freeze'],margin=margin,
            band='under1' if abs(margin)<1 else '1to3' if abs(margin)<3 else '3to7' if abs(margin)<7 else '7plus',
            A=A,B=b,C=C,CQB=Q,Equal=eq,FO=fo,SO=so,Select=sel,Match=match,Rest=rest,
            Protection=veto(sel,protection),Disruption=veto(sel,disruption),
            Pressure=veto(sel,protection+disruption),Weather=weather,Combined=veto(weather,protection+disruption),
            protection=round(protection,6),disruption=round(disruption,6),signals='|'.join(signals[k]),
            qb_status='adjusted' if dq else 'fallback',matchup=f.get('matchup',''),rest=f.get('rest',''),weather_penalty=f.get('weather_total_penalty',''))
        # One sack-rate point of advantage shifts the margin by 0.15 points, capped at one point.
        shift=max(-1,min(1,15*(protection+disruption)))
        r['PressureEdge']=int(margin+shift>=0) if abs(margin)<3 else b
        sos=opponent_strength(hist,yr,h,freeze)-opponent_strength(hist,yr,a,freeze)
        r['schedule_delta']=round(sos,5)
        r['Schedule']=int(margin+sos>=0)
        r['WideSchedule']=r['Schedule'] if abs(margin)>=3 else sel
        r['Proposed']=vote([r[t] for t in ORDER],BASE,b)
        r['y']=pick(g['actual_winner'])
        assert scores[k]!=0 and r['y']==int(scores[k]>0)
        r['actual_margin']=scores[k]
        r['shared']=int(r['y'] not in (b,fo,so))
        yield r
def compare(rows,name,control):
    good=sum(x[name]==x['y']!=x[control] for x in rows)
    bad=sum(x[control]==x['y']!=x[name] for x in rows)
    n=good+bad
    p=min(1,2*sum(math.comb(n,i) for i in range(min(good,bad)+1))/2**n)
    return [good,bad,good-bad,round(p,5)]
def report(rows):
    return {k:[sum(r[k]==r['y'] for r in rows),len(rows),compare(rows,k,'B'),compare(rows,k,'Select')] for k in NAMES if all(k in r for r in rows)}
def main():
    rows=list(inputs())
    weights={}
    guards={}
    for year in (2024,2025,2026):
        w=weights[year]=fit(rows,year)
        rule=train_guard(rows,year)
        nested=[dict(r,Select=guard(r,*rule)) for r in rows]
        nw=fit(nested,year)
        guards[year]=[rule,nw]
        for r,n in zip(rows,nested):
            if r['season']!=year:continue
            r['Weighted']=vote([r[k] for k in ORDER],w,r['B'])
            r['NestedSelect']=n['Select']
            r['NestedE']=vote([n[k] for k in ORDER],nw,r['B'])
    for r in rows:
        r['split']=int(len({r[t] for t in NAMES[:9] if t in r})>1)
        r['loss_size']='close' if abs(r['actual_margin'])<=3 else 'one_score' if abs(r['actual_margin'])<=8 else 'multi_score'
    out=D/'output'
    out.mkdir(exist_ok=True)
    for name,items in [('ledger',rows),('shared',[r for r in rows if r['shared']]),('disagreements',[r for r in rows if r['split']])]:
        with (out/(name+'.csv')).open('w',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=list(rows[-1]))
            writer.writeheader()
            writer.writerows(items)
    tests=[r for r in rows if r['season']>2023]
    sets={'all':rows,'test':tests,**{str(y):[r for r in rows if r['season']==y] for y in range(2023,2027)}}
    summary={'weights':weights,'nested':guards,'status':'RESEARCH_ONLY NO BET','sets':{}}
    for name,data in sets.items():
        lost=[r for r in data if r['shared']]
        summary['sets'][name]=dict(models=report(data),by_band={b:report([r for r in data if r['band']==b]) for b in sorted(set(r['band'] for r in data))},
            shared=len(lost),common_by_band=dict(Counter(r['band'] for r in lost)),common_by_size=dict(Counter(r['loss_size'] for r in lost)),
            rescued_A=sum(r['A']==r['y'] for r in lost),splits=sum(r['split'] for r in data))
    (out/'metrics.json').write_text(json.dumps(summary,indent=1)+'\n')
    print(weights)
    for name,s in summary['sets'].items():
        print(name,s['shared'],s['common_by_band'],s['common_by_size'],s['rescued_A'],s['splits'],{k:v[0] for k,v in s['models'].items()})
if __name__=='__main__':main()
