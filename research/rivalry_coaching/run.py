import csv, json, hashlib, sys, math
from collections import defaultdict, Counter
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
from statistics import mean
import numpy as np
from scipy.stats import binomtest

ET=ZoneInfo('America/New_York')
END=date(2026,12,22)
MODELS=('RC1','RC2','RC3','RC4')
ALIAS={'OAK':'LV','SD':'LAC','STL':'LA'}
def team(t): return ALIAS.get(t,t)
def clip(x,k=3): return max(-k,min(k,x))
def shrink(a): return sum(a)/(len(a)+6)
def read(p):
    with open(p,newline='') as f:return list(csv.DictReader(f))
def freeze(day):
    return day-timedelta(days=(day.weekday()-2)%7)
def load(path):
    out=[]
    for r in read(path):
        year=int(r['season']); day=date.fromisoformat(r['gameday'])
        if not 1999<=year<=2026 or day>END or not r['result'].strip() or r['game_type']!='REG':continue
        g=dict(id=r['game_id'],season=year,week=int(r['week']),day=day,h=team(r['home_team']),a=team(r['away_team']),div=int(r['div_game']),m=float(r['result']),hc=r['home_coach'].strip(),ac=r['away_coach'].strip(),hq=r['home_qb_id'].strip(),aq=r['away_qb_id'].strip())
        out.append(g)
    assert len({g['id'] for g in out})==len(out)
    weeks=defaultdict(list)
    for g in out:weeks[g['season'],g['week']].append(g)
    for games in weeks.values():
        d=freeze(min(g['day'] for g in games))
        for g in games:g['cut']=d
    return sorted(out,key=lambda g:(g['cut'],g['day'],g['id']))
def pair_values(hist,x,y,key1,key2):
    if not x or not y or x==y:return []
    return [g['res'] if (g[key1],g[key2])==(x,y) else -g['res'] for g in hist if (g[key1],g[key2]) in ((x,y),(y,x))]
def signed(hist,t,k1,k2):
    if not t:return []
    return [g['res'] if g[k1]==t else -g['res'] for g in hist if t in (g[k1],g[k2])]
def compute(g,past):
    h,a=g['h'],g['a']; y=g['season']
    def th(t):return [v for v in past if t in (v['h'],v['a'])]
    ht,at=th(h),th(a)
    def margin(t,v):return v['m'] if t==v['h'] else -v['m']
    hs=[margin(h,v) for v in ht if v['season']==y]; ass=[margin(a,v) for v in at if v['season']==y]
    eligible=min(len(hs),len(ass))>=2
    b=mean(hs)-mean(ass)+1.5 if eligible else 0.
    def last(t,hist,k):
        if not hist:return ''
        v=hist[-1];return v[('h' if v['h']==t else 'a')+k]
    hc,ac,hq,aq=last(h,ht,'c'),last(a,at,'c'),last(h,ht,'q'),last(a,at,'q')
    recent=[v for v in past if v['season']>=y-5 and v['eligible']]
    div=[v for v in recent if v['div']]
    rv=pair_values(div,h,a,'h','a'); cv=pair_values(recent,hc,ac,'hc','ac')
    d=clip(.75*shrink(rv)+.25*(shrink(signed(div,h,'h','a'))-shrink(signed(div,a,'h','a')))/2) if g['div'] else 0.
    c=clip(.75*shrink(cv)+.25*(shrink(signed(recent,hc,'hc','ac'))-shrink(signed(recent,ac,'hc','ac')))/2) if hc and ac else 0.
    continuity=min(1,sum(last(h,[v],'c')==hc for v in ht[-3:])/3,sum(last(a,[v],'c')==ac for v in at[-3:])/3) if hc and ac else 0
    form=(shrink(signed(recent,h,'h','a')[-12:])-shrink(signed(recent,a,'h','a')[-12:]))/2
    qb=(shrink(signed(recent,hq,'hq','aq')[-12:])-shrink(signed(recent,aq,'hq','aq')[-12:]))/2 if hq and aq else 0
    shifts=dict(zip(MODELS,(d,c,clip(d+c),clip(d+c*continuity+.25*form+.25*qb))))
    if not eligible:shifts={k:0. for k in MODELS}
    return dict(id=g['id'],season=y,week=g['week'],freeze=g['cut'].isoformat(),eligible=eligible,div=g['div'],margin=b,B=int(b>=0),**{k:int(b+v>=0) for k,v in shifts.items()},**{k+'_shift':v for k,v in shifts.items()},actual=int(g['m']>0),actual_margin=g['m'],rival_n=len(rv),coach_n=len(cv),coach_proxy=int(bool(hc and ac)),coach_match=int(bool(hc and ac) and (hc,ac)==(g['hc'],g['ac'])),qb_proxy=int(bool(hq and aq)),qb_match=int(bool(hq and aq) and (hq,aq)==(g['hq'],g['aq'])))
def replay(games):
    rows=[]; past=[]; pending=[]; last_cut=None
    for g in games:
        if g['cut']!=last_cut:
            past.extend(v for v in pending if v['day']<g['cut']); pending=[v for v in pending if v['day']>=g['cut']];past.sort(key=lambda v:(v['day'],v['id']));last_cut=g['cut']
        r=compute(g,past); rows.append(r); pending.append(dict(g,eligible=r['eligible'],res=clip(g['m']-r['margin'],21)))
    return rows
def metric(rows,base,model):
    n=len(rows); wins=sum(r[model]==r['actual'] for r in rows); b=sum(r[base]==r['actual'] for r in rows)
    gains=sum(r[model]==r['actual']!=r[base] for r in rows); losses=sum(r[base]==r['actual']!=r[model] for r in rows)
    p=binomtest(gains,gains+losses,.5).pvalue if gains+losses else 1.
    blocks=defaultdict(list)
    for r in rows:blocks[r['season'],r['week']].append(int(r[model]==r['actual'])-int(r[base]==r['actual']))
    v=np.array([(sum(a),len(a)) for a in blocks.values()]); ci=[None,None]
    if len(v):
        rng=np.random.default_rng(20261228); sample=v[rng.integers(0,len(v),size=(4000,len(v)))].sum(axis=1);ci=(100*np.quantile(sample[:,0]/sample[:,1],[.025,.975])).tolist()
    return dict(n=n,baseline_wins=b,wins=wins,baseline_pct=100*b/n if n else None,pct=100*wins/n if n else None,delta_pp=100*(wins-b)/n if n else None,unique_wins=gains,harmful_reversals=losses,p=p,week_block_ci_pp=ci)
def compare(rows,base='B'):
    out={k:metric(rows,base,k) for k in MODELS}; running=0
    for i,k in enumerate(sorted(out,key=lambda k:out[k]['p'])):
        running=max(running,min(1,out[k]['p']*(4-i)));out[k]['holm_p']=running
    return out
def evaluate(rows):
    out={}
    for label,lo,hi in [('warmup',1999,2015),('development',2016,2023),('evaluation',2024,2026),('2024',2024,2024),('2025',2025,2025),('2026',2026,2026)]:
        s=[r for r in rows if lo<=r['season']<=hi and r['actual_margin']!=0]; q=[r for r in s if r['eligible']]
        out[label]=dict(primary=compare(q),all_games=compare(s),division=compare([r for r in q if r['div']]),nondivision=compare([r for r in q if not r['div']]),coverage={k:sum(r[k] for r in q) for k in ('coach_proxy','coach_match','qb_proxy','qb_match')},pair_coverage={k:sum(r[k]>0 for r in q) for k in ('rival_n','coach_n')})
    return out
def pareto(rows,path):
    ix={r['id']:r for r in rows}; joined=[]; skipped=Counter()
    for p in read(path):
        if int(p['season'])<2024:continue
        r=ix.get(p['id'])
        if not r:skipped['missing']+=1;continue
        if r['actual_margin']!=float(p['actual_margin']) or r['actual']!=int(p['y']):skipped['result_conflict']+=1;continue
        if r['freeze']!=p['freeze'][:10] or not r['eligible'] or abs(r['margin']-float(p['margin']))>.011 or r['B']!=int(p['B']):skipped['baseline_or_freeze_conflict']+=1;continue
        sel=int(p['Select']); z=dict(r,Select=sel)
        for k in MODELS:z[k]=int(float(p['margin'])+r[k+'_shift']>=0) if sel==r['B'] else sel
        joined.append(z)
    return dict(skipped=dict(skipped),metrics=compare(joined,'Select'))
def ats(rows,path):
    ix={r['id']:r for r in rows}; groups=defaultdict(list); skips=Counter()
    for p in read(path):
        if p['mode']!='full' or p['sample']!='Wednesday' or p['model'] not in ('movement','trenches','path'):continue
        r=ix.get(p['game']);
        if not r or not r['eligible']:skips['missing_or_early']+=1;continue
        if p['side'] not in ('HOME','AWAY') or p['result'] not in ('win','loss','push'):skips['no_grade']+=1;continue
        base=int(p['side']=='HOME'); line=float(p['handicap']); adjusted=r['actual_margin']+line if base else -r['actual_margin']+line
        grade='win' if adjusted>0 else 'loss' if adjusted<0 else 'push'
        if p['result']!=grade:skips['grade_conflict']+=1;continue
        if grade=='push':skips['push']+=1;continue
        actual=base if grade=='win' else 1-base
        prob=float(p['p']);z=dict(r,ATS=base,actual=actual)
        if int(prob>=.5)!=base:skips['probability_side_conflict']+=1;continue
        for k in MODELS:z[k]=int(prob+r[k+'_shift']/20>=.5)
        groups[p['model']].append(z)
    return dict(skipped=dict(skips),models={k:compare(v,'ATS') for k,v in groups.items()},status='NO BET; historical ATS 3.1 legacy only; Path separate')
def main():
    source,paretofile,atsfile,out=sys.argv[1:5]; rows=replay(load(source)); dest=Path(out);dest.mkdir(parents=True,exist_ok=True)
    with (dest/'predictions.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    report=dict(source_sha256=hashlib.sha256(Path(source).read_bytes()).hexdigest(),rows=len(rows),end=str(END),core=evaluate(rows),pareto=pareto(rows,paretofile),ats=ats(rows,atsfile),status='RESEARCH ONLY / NO BET')
    (dest/'results.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report['core']['evaluation']['primary'],indent=2));print(json.dumps(report['pareto'],indent=2));print(json.dumps(report['ats'],indent=2))
if __name__=='__main__':main()
