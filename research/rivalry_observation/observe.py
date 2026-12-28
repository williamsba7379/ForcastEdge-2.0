"""Manual isolated RC1 observer. No network, scheduling or publication. Python 3.11+."""
import argparse,csv,hashlib,json,math,re,sys
from collections import Counter,defaultdict
from datetime import date,datetime,time,timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'rivalry_coaching'))
import run as rc
ET=ZoneInfo('America/New_York'); UTC=ZoneInfo('UTC')
PIN='06c95ffba996026ac157b30830b79d6f786f18e2'
ENGINE_PIN='298dab0c98c86638ec7945da988d7ed6243f8f0e6d3dce17018b927762c459b3'
HISTORY_PIN='bab30977b5d1925bac649fffbde5a90a164b9e071112a5520c0814917e55b8c4'
DIVS=['BUF MIA NE NYJ','BAL CIN CLE PIT','HOU IND JAX TEN','DEN KC LAC LV','DAL NYG PHI WAS','CHI DET GB MIN','ATL CAR NO TB','ARI LA SEA SF']
DIV={t:i for i,s in enumerate(DIVS) for t in s.split()}
COUNTS={17:16,18:16,19:6,20:4,21:2,22:1}
TYPES={17:'REG',18:'REG',19:'WC',20:'DIV',21:'CON',22:'SB'}
STATUS='RESEARCH_ONLY / NO BET'
def parse(s):
    d=datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError('timezone required')
    return d.astimezone(UTC)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def write(p,x):
    with open(p,'x') as f:json.dump(x,f,indent=2,sort_keys=True);f.write('\n')
def capture_time(now,cut):
    if not cut-timedelta(hours=24)<=now<=cut:raise ValueError('outside pre-freeze 24-hour capture window')
def validate_schedule(s):
    w=s['week'];games=s['games'];
    if s['season']!=2026 or w not in COUNTS or len(games)!=COUNTS[w] or s.get('schedule_status')!='FINAL_CONFIRMED':raise ValueError('2026 season only; complete confirmed slate required')
    if not str(s.get('source','')).startswith('https://'):raise ValueError('schedule source required')
    ids=set();teams=set()
    for g in games:
        h,a=g['home'],g['away']
        if h not in DIV or a not in DIV or h==a:raise ValueError('invalid team')
        if g['id']!=f'2026_{w:02d}_{a}_{h}' or g['id'] in ids or h in teams or a in teams or g['game_type']!=TYPES[w]:raise ValueError('game identity/type/coverage mismatch')
        if g['div']!=int(DIV[h]==DIV[a]):raise ValueError('division mismatch')
        ids.add(g['id']);teams.update((h,a));parse(g['kickoff'])
    first=min(parse(g['kickoff']) for g in games);day=first.astimezone(ET).date();d=rc.freeze(day);cut=datetime.combine(d,time(11),ET).astimezone(UTC)
    if w==17 and d!=date(2026,12,30) or w==18 and d!=date(2027,1,6) or first<=cut:raise ValueError('unexpected freeze')
    if parse(s['captured_at'])>cut:raise ValueError('schedule captured after freeze')
    return cut,first

def history(path,w,cut,pinned=None):
    # Target and future rows are never read beyond identification, schedule and presence-of-result gate.
    limit=cut.astimezone(ET).date();rows=[];seen=set();teamcounts=Counter();prior_max=min(w-1,18)
    with open(path,newline='') as f:
        for x in csv.DictReader(f):
            y=int(x['season']);ww=int(x['week'])
            if not 1999<=y<=2026 or x['game_type']!='REG':continue
            if y==2026 and ww>prior_max:continue
            day=date.fromisoformat(x['gameday'])
            if day>=limit or not x['result'].strip():
                if y==2026:raise ValueError('incomplete prior game: '+x['game_id'])
                continue
            h,a=rc.team(x['home_team']),rc.team(x['away_team']);m=float(x['result'])
            if not math.isfinite(m) or m!=float(x['home_score'])-float(x['away_score']) or x['game_id'] in seen:raise ValueError('historical result mismatch or duplicate')
            seen.add(x['game_id']);rows.append(dict(id=x['game_id'],season=y,week=ww,day=day,h=h,a=a,div=int(x['div_game']),m=m,hc=x['home_coach'].strip(),ac=x['away_coach'].strip(),hq=x['home_qb_id'].strip(),aq=x['away_qb_id'].strip()))
            if y==2026:teamcounts.update((h,a))
    expected={17:15,18:16,19:17,20:17,21:17,22:17}[w]
    if set(teamcounts)!=set(DIV) or any(n!=expected for n in teamcounts.values()):raise ValueError('prior team games incomplete')
    if pinned is not None:
        if sha(pinned)!=HISTORY_PIN:raise ValueError('frozen historical source hash mismatch')
        with open(pinned,newline='') as f:
            old={x['game_id']:(float(x['result']),rc.team(x['home_team']),rc.team(x['away_team']),int(x['div_game']),x['gameday'],x['home_coach'].strip(),x['away_coach'].strip(),x['home_qb_id'].strip(),x['away_qb_id'].strip()) for x in csv.DictReader(f) if x['game_type']=='REG' and 1999<=int(x['season'])<=2026 and x['gameday']<='2026-12-22' and x['result']}
        new={g['id']:(g['m'],g['h'],g['a'],g['div'],str(g['day']),g['hc'],g['ac'],g['hq'],g['aq']) for g in rows if str(g['day'])<='2026-12-22'}
        if old!=new or len(old)!=7191:raise ValueError('historical input revision detected; stop')
    weeks=defaultdict(list)
    for g in rows:weeks[g['season'],g['week']].append(g)
    for group in weeks.values():
        d=rc.freeze(min(g['day'] for g in group))
        for g in group:g['cut']=d
    return sorted(rows,key=lambda g:(g['cut'],g['day'],g['id']))
def residuals(games):
    if sha(rc.__file__)!=ENGINE_PIN:raise ValueError('frozen RC1 engine changed')
    predictions=rc.replay(games); past=[dict(g,eligible=r['eligible'],res=rc.clip(g['m']-r['margin'],21)) for g,r in zip(games,predictions,strict=True)]
    return sorted(past,key=lambda g:(g['day'],g['id']))
def row(g,past,cut,w):
    # Frozen compute receives dummy realized fields. Only RC1/B outputs are retained.
    h,a=g['home'],g['away'];d=cut.astimezone(ET).date();x=dict(id=g['id'],season=2026,week=w,cut=d,h=h,a=a,div=g['div'],m=0,hc='',ac='',hq='',aq='')
    r=rc.compute(x,past)
    if not r['eligible']:raise ValueError('ineligible B reconstruction')
    last={}
    for t in (h,a):
        p=next((v for v in reversed(past) if t in (v['h'],v['a'])),None)
        last[t]=dict(name=p['hc'] if p['h']==t else p['ac'],prior_game=p['id'],date=str(p['day'])) if p else None
    return dict(id=g['id'],away=a,home=h,kickoff=g['kickoff'],div=g['div'],prior_rivalry_games=r['rival_n'],B_edge=r['margin'],reconstructed_B=h if r['B'] else a,RC1_shift=r['RC1_shift'],RC1_pick=h if r['RC1'] else a,last_known_coach=last)
def evidence(e,teams,cut,now):
    if set(e)!=teams:raise ValueError('coach review missing teams')
    for t,v in e.items():
        if v['status'] not in ('CONFIRMED_FOR_GAME','LISTED_UNCONFIRMED','UNAVAILABLE','UNKNOWN'):raise ValueError('invalid coach status')
        if not cut-timedelta(hours=24)<=parse(v['captured_at'])<=now<=cut:raise ValueError('coach review after cutoff')
        if v['status']!='UNKNOWN' and (not v.get('name') or not str(v.get('source','')).startswith('https://')):raise ValueError('coach source absent')
    return e

def prepare(schedule,source,source_receipt,coaches,pinned,now):
    s=read(schedule);cut,first=validate_schedule(s);capture_time(now,cut)
    r=read(source_receipt)
    if r['sha256']!=sha(source) or not str(r['source']).startswith('https://') or not cut-timedelta(hours=24)<=parse(r['captured_at'])<=now or not cut-timedelta(hours=24)<=parse(s['captured_at'])<=now:raise ValueError('source receipt mismatch/stale')
    w=s['week']
    with open(source,newline='') as f:
        targets={x['game_id']:x for x in csv.DictReader(f) if x['season']=='2026' and int(x['week'])==w and x['game_type']==TYPES[w]}
    if set(targets)!={g['id'] for g in s['games']}:raise ValueError('source/schedule coverage mismatch')
    for g in s['games']:
        x=targets[g['id']]
        if x['result'].strip() or rc.team(x['home_team'])!=g['home'] or rc.team(x['away_team'])!=g['away'] or int(x['div_game'])!=g['div']:raise ValueError('source target conflict or completed game')
        if datetime.combine(date.fromisoformat(x['gameday']),time.fromisoformat(x['gametime']),ET).astimezone(UTC)!=parse(g['kickoff']):raise ValueError('kickoff differs from source; verify updated slate')
    games=history(source,w,cut,pinned);past=residuals(games)
    # Must still be within the actual manual CLI time window when finishing.
    records=[row(g,past,cut,w) for g in s['games']];teamset={t for g in records for t in (g['home'],g['away'])};review=evidence(read(coaches),teamset,cut,now)
    for g in records:g['coach_review']={t:review[t] for t in (g['home'],g['away'])}
    return dict(season=2026,week=w,status=STATUS,phase='PREGAME_OBSERVATION',model_pin=PIN,freeze=cut.isoformat(),first_kickoff=first.isoformat(),prepared_at=now.isoformat(),input_sha256={str(k):sha(k) for k in [schedule,source,source_receipt,coaches,pinned]},rows=records,postseason_extrapolation=w>=19)
def attach(card_path,now,B=None,K=None):
    c=read(card_path);cut=parse(c['freeze']);first=parse(c['first_kickoff']);
    if c['model_pin']!=PIN or c['season']!=2026 or c['status']!=STATUS or parse(c['prepared_at'])>cut or not cut<=now<first:raise ValueError('not a timely frozen observation')
    if c.get('phase')!='PREGAME_OBSERVATION':raise ValueError('bad phase')
    if B is None and K is None:raise ValueError('no original baseline available')
    records=[];source_hash={};inputs={'B':B,'KILLA_B':K};margins={}
    for model,path in inputs.items():
        if path is None:continue
        p=read(path)
        if p['season']!=2026 or p['week']!=c['week'] or p['model']!=model or not parse(p['frozen_at'])<=cut or not parse(p['frozen_at'])<=parse(p['retrieved_at'])<=now or not p.get('archive_ref') or not p.get('reviewed_original') is True:raise ValueError('baseline timing/provenance mismatch')
        if not re.fullmatch('[0-9a-f]{64}',p['archive_sha256']):raise ValueError('original archive digest required')
        a=Path(path).parent/p['archive_file'];
        if sha(a)!=p['archive_sha256']:raise ValueError('baseline archive bytes mismatch')
        source_hash[model]=sha(path);inputs[model]=p['picks']
        if model=='B':margins=p.get('verified_home_edges',{})
        xids={g['id'] for g in c['rows']}
        if set(p['picks'])-xids or set(margins)-xids:raise ValueError('unknown baseline game')
    for g in c['rows']:
        q=dict(g);b=(inputs['B'] or {}).get(g['id']);k=(inputs['KILLA_B'] or {}).get(g['id']);
        for p in (b,k):
            if p is not None and p not in (g['home'],g['away']):raise ValueError('invalid winner')
        edge=margins.get(g['id']);verified=False;matched=b==g['reconstructed_B'];
        if edge is not None:
            if type(edge) not in (float,int) or not math.isfinite(edge) or b!=(g['home'] if edge>=0 else g['away']):raise ValueError('archived Model B edge/pick mismatch')
            verified=True
            if c['postseason_extrapolation']:
                q['RC1_pick']=g['home'] if edge+g['RC1_shift']>=0 else g['away'];q['effective_B_edge']=edge;matched=True
            else:matched=matched and abs(edge-g['B_edge'])<=.011
        elif c['postseason_extrapolation']:matched=False
        q.update(frozen_B=b,frozen_KILLA_B=k,B_matched=matched,B_edge_archive_verified=verified,KILLA_B_available=k is not None)
        records.append(q)
    return dict(c,phase='MATCHED_PREGAME',matched_at=now.isoformat(),observation_sha256=sha(card_path),baseline_sha256=source_hash,rows=records)
def grade(card,finals,now):
    if card['phase']!='MATCHED_PREGAME' or card['season']!=2026 or card['model_pin']!=PIN or parse(card['matched_at'])>=parse(card['first_kickoff']):raise ValueError('invalid matched observation')
    if set(finals)-{g['id'] for g in card['rows']}:raise ValueError('unknown result')
    rows=[];summaries={}
    for g in card['rows']:
        f=finals.get(g['id']);q=dict(g,grade_status='PENDING',winner=None)
        if f and f['status']=='FINAL':
            if not str(f.get('source','')).startswith('https://') or not parse(g['kickoff'])<parse(f['captured_at'])<=now or (f['home'],f['away'])!=(g['home'],g['away']):raise ValueError('bad final evidence')
            h,a=f['home_score'],f['away_score'];
            if type(h)!=int or type(a)!=int or min(h,a)<0:raise ValueError('invalid score')
            q.update(grade_status='TIE' if h==a else 'DECIDED',winner=None if h==a else g['home'] if h>a else g['away'])
        rows.append(q)
    for model in ('B','KILLA_B'):
        for scope in ('all','division','nondivision'):
            m=[g for g in rows if scope=='all' or g['div']==int(scope=='division')];counts=Counter()
            for g in m:
                if g['grade_status']!='DECIDED':counts[g['grade_status'].lower()]+=1;continue
                # KILLA B is the actual archived pool pick, not a reconstruction. Require matched B before attributing RC1.
                p=g['frozen_'+model]
                if not g['B_matched'] or p is None:counts['unmatched']+=1;continue
                win=g['RC1_pick']==g['winner'];orig=p==g['winner'];counts.update({'n':1,'RC1_wins':int(win),'baseline_wins':int(orig),'unique_wins':int(win and not orig),'harmful_reversals':int(orig and not win),'shared_wins':int(win and orig),'shared_losses':int(not win and not orig)})
            for key in ('n','RC1_wins','baseline_wins','unique_wins','harmful_reversals','shared_wins','shared_losses','pending','tie','unmatched'):counts[key]+=0
            n=counts['unique_wins']+counts['harmful_reversals'];z=dict(counts,net=counts['unique_wins']-counts['harmful_reversals'],exact_p=float(rc.binomtest(counts['unique_wins'],n).pvalue) if n else 1.)
            summaries[model+'/'+scope]=z
    return dict(status=STATUS,season=2026,week=card['week'],graded_at=now.isoformat(),postseason_extrapolation=card['postseason_extrapolation'],rows=rows,metrics=summaries)
def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='mode',required=True)
    a=s.add_parser('prepare');[a.add_argument(k) for k in ('schedule','source','receipt','coaches','pinned','output')]
    a=s.add_parser('match');a.add_argument('card');a.add_argument('output');a.add_argument('--B');a.add_argument('--KILLA-B',dest='K')
    a=s.add_parser('grade');[a.add_argument(k) for k in ('card','finals','output')]
    v=p.parse_args();now=datetime.now(UTC)
    if v.mode=='prepare':
        z=prepare(v.schedule,v.source,v.receipt,v.coaches,v.pinned,now);finished=datetime.now(UTC);capture_time(finished,parse(z['freeze']));z['prepared_at']=finished.isoformat()
    elif v.mode=='match':z=attach(v.card,now,v.B,v.K)
    else:z=grade(read(v.card),read(v.finals),now);z['matched_card_sha256']=sha(v.card);z['finals_sha256']=sha(v.finals)
    write(v.output,z)
if __name__=='__main__':main()
