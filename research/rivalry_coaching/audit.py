"""Independent checks: no import of challenger implementation for baseline or grading."""
import csv,json,sys,math,hashlib
from collections import defaultdict,Counter
from pathlib import Path
from datetime import date
from fractions import Fraction
from scipy.stats import binomtest

def read(p):
    with open(p,newline='') as f:return list(csv.DictReader(f))
def main():
    src,out,pareto,fixture=sys.argv[1:]; out=Path(out); predictions=read(out/'predictions.csv'); raw=read(src); idx={r['game_id']:r for r in raw}; report=json.loads((out/'results.json').read_text()); counts=Counter(); hist=defaultdict(list)
    alias={'OAK':'LV','SD':'LAC','STL':'LA'}
    def norm(s):return alias.get(s,s)
    for g in raw:
        if g['game_type']!='REG' or not g['result'] or g['gameday']>'2026-12-22':continue
        m=int(float(g['home_score']))-int(float(g['away_score'])); assert m==float(g['result']);counts['raw_score_margin']+=1
        for side,sign in [('home',1),('away',-1)]:hist[g['season'],norm(g[side+'_team'])].append((g['gameday'],sign*m))
    for r in predictions:
        g=idx[r['id']]; cut=r['freeze'];assert date.fromisoformat(cut).weekday()==2 and cut<=g['gameday'];assert g['season']<= '2026';counts['cutoff_and_scope']+=1
        def prior(side):return [m for d,m in hist[g['season'],norm(g[side+'_team'])] if d<cut]
        h,a=prior('home'),prior('away'); e=min(len(h),len(a))>=2; b=float(Fraction(sum(h),len(h))-Fraction(sum(a),len(a))+Fraction(3,2)) if e else 0
        # Allow floating arithmetic at exact-zero boundaries; check source engine convention separately.
        bf=(sum(h)/len(h)-sum(a)/len(a)+1.5) if e else 0
        assert abs(b-float(r['margin']))<1e-10 and int(bf>=0)==int(r['B']) and e==(r['eligible']=='True');counts['model_b_reconstruction']+=1
        assert int(float(g['result'])>0)==int(r['actual']);counts['actual_winner']+=1
        for k in ['RC1','RC2','RC3','RC4']:
            shift=float(r[k+'_shift']);assert abs(shift)<=3 and int(float(r['margin'])+shift>=0)==int(r[k]);counts['challenger_decision']+=1
            if not e:assert shift==0
        if g['div_game']=='0':assert float(r['RC1_shift'])==0;counts['nondivisional_invariance']+=1
    selected=[r for r in predictions if r['eligible']=='True' and int(r['season'])>=2024 and float(r['actual_margin'])!=0]
    for k in ['RC1','RC2','RC3','RC4']:
        wins=sum(r[k]==r['actual'] for r in selected);g=sum(r[k]==r['actual']!=r['B'] for r in selected);l=sum(r[k]!=r['actual']==r['B'] for r in selected); z=report['core']['evaluation']['primary'][k];assert (len(selected),wins,g,l)==(z['n'],z['wins'],z['unique_wins'],z['harmful_reversals']);assert abs(z['p']-(binomtest(g,g+l).pvalue if g+l else 1))<1e-12;counts['paired_result']+=1
    # Source branch's reconstructed Model B and Select are independently matched.
    lookup={r['id']:r for r in predictions}; pcount=0
    for r in read(pareto):
        if int(r['season'])<2024:continue
        q=lookup[r['id']];assert q['freeze']==r['freeze'][:10] and int(q['B'])==int(r['B']) and abs(float(q['margin'])-float(r['margin']))<=.011 and q['actual']==r['y'];pcount+=1
    counts['pareto_B_match']=pcount
    # Current locked model fixture, no new predictions for archived PASS rows.
    doc=json.loads(Path(fixture).read_text()); games={g['game_id']:g for g in doc['games']}; groups=defaultdict(lambda:defaultdict(Counter)); skips=Counter(); models=['RC1','RC2','RC3','RC4']
    for p in doc['predictions']+doc['path_predictions']:
        g=games[p['game_id']];r=lookup.get(p['game_id']); group=p['model']+'/'+p['mode'];side=p['side'];
        if side not in ('HOME','AWAY') or p['p'] is None:skips[group+'/pass_or_missing']+=1;continue
        assert r and r['eligible']=='True' and float(r['actual_margin'])==g['home_score']-g['away_score'];cover=float(r['actual_margin'])-g['market_line'];base=int(side=='HOME');expected='push' if cover==0 else 'win' if (cover>0)==bool(base) else 'loss';assert expected==p['archived_result'];counts['locked_ats_grade_match']+=1
        if cover==0:skips[group+'/push']+=1;continue
        actual=int(cover>0);prob=p['p'];assert int(prob>=.5)==base
        for k in models:
            pred=int(prob+float(r[k+'_shift'])/20>=.5);c=groups[group][k];c['n']+=1;c['baseline_wins']+=base==actual;c['wins']+=pred==actual;c['unique_wins']+=pred==actual!=base;c['harmful_reversals']+=base==actual!=pred
    locked={}
    for group,mm in groups.items():
        locked[group]={}
        for k,c in mm.items():
            d=dict(c);g,l=d['unique_wins'],d['harmful_reversals'];d['p']=binomtest(g,g+l).pvalue if g+l else 1;locked[group][k]=d
    audit={'checks':dict(counts),'locked_ats_fixture':{'metrics':locked,'exclusions':dict(skips),'status':'NO BET; 64-game late-season archive sensitivity only; fixed archived select coverage, no new selections; Path separate'},'status':'PASS'}
    (out/'audit.json').write_text(json.dumps(audit,indent=2)+'\n');print(json.dumps(audit['checks'],indent=2))
if __name__=='__main__':main()
