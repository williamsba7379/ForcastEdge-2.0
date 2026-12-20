"""Manual shadow pilot. No network calls or production writes."""
import json, hashlib, sys, re
from pathlib import Path
from datetime import datetime as dt, timezone, timedelta
from urllib.parse import urlsplit
from study import choose, paired, RULES
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'pareto2'))
from run import qb_delta

def check(ok):
    if not ok:raise ValueError('invalid or incomplete trial record')

def time(s):
    try:
        t=dt.fromisoformat(s)
    except (TypeError, ValueError) as e:
        raise ValueError('invalid or incomplete trial record') from e
    check(t.tzinfo is not None)
    return t

def exact(obj,keys):
    check(isinstance(obj,dict) and set(obj)==set(keys.split()))

def text(x):
    return isinstance(x,str) and bool(x.strip())

def source(x):
    check(isinstance(x,str) and x.startswith('https://') and not any(c.isspace() for c in x))
    try:
        p=urlsplit(x)
        host=p.hostname
        p.port
    except ValueError:
        check(False)
    check(p.scheme=='https' and bool(p.netloc) and bool(host) and all(host.split('.')) and any(c.isalnum() for c in host))

def evidence(packet,g,team,cut,window_start=None):
    if packet is None:return {'qb':'unknown','ol':'unknown'}
    exact(packet,'qb ol')
    def review(e):
        check(e['team']==team and e['game']==g and e['official'] is True and e['reviewed'] is True)
        source(e['source'])
        check(time(e['published'])<=time(e['captured'])<cut)
        if window_start is not None:
            check(window_start<=time(e['captured']))
    q=packet['qb']
    result={'qb':'unknown','ol':'unknown'}
    if q is not None:
        exact(q,'starter baseline source team game reviewed official published captured stats_asof same_team_attempts starter_aya baseline_aya')
        review(q)
        check(all(text(q[k]) for k in ('starter','baseline')))
        check(q['starter'].strip().casefold()!=q['baseline'].strip().casefold())
        check(time(q['stats_asof'])<=time(q['published']))
        check(isinstance(q['same_team_attempts'],list) and len(q['same_team_attempts'])==2 and
              all(type(v)==int and v>=80 for v in q['same_team_attempts']))
        import math
        check(all(type(q[k]) in (int,float) and math.isfinite(q[k]) for k in ('starter_aya','baseline_aya')))
        result['qb']=qb_delta(q,cut,g,team)
    line=packet['ol']
    if line is not None:
        check(isinstance(line,list) and len(line)==5)
        for e in line:
            exact(e,'player_id player position status source team game reviewed official published captured')
            review(e)
            check(text(e['player']) and text(e['player_id']) and e['status'] in ('out','doubtful','questionable','available'))
        check({e['position'] for e in line}=={'LT','LG','C','RG','RT'})
        check(len({e['player'].strip().casefold() for e in line})==5)
        check(len({e['player_id'].strip() for e in line})==5)
        result['ol']={e['position']:e['status'] for e in line}
    return result

def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def utc_z(value):
    value=value.astimezone(timezone.utc)
    if value.microsecond:
        return value.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    return value.strftime('%Y-%m-%dT%H:%M:%SZ')

def build(slate,feed,now):
    exact(slate,'week games source captured')
    w=slate['week']
    check(type(w)==int and 16<=w<=18 and text(slate['source']))
    cut=dt(2026,12,23,16,tzinfo=timezone.utc)+timedelta(weeks=w-16)
    check(cut-timedelta(hours=24)<=now<cut and cut-timedelta(hours=24)<=time(slate['captured'])<=now)
    games=slate['games']
    check(len(games)==16 and set(games)==set(feed))
    teams=set()
    picks={}
    for g,kick in games.items():
        check(re.fullmatch(f'2026_{w}_[A-Z]{{2,3}}_[A-Z]{{2,3}}',g) and cut<time(kick)<cut+timedelta(days=7))
        a,h=g.split('_')[-2:]
        teams.update([a,h])
        row=feed[g]
        exact(row,'features matchup rest captured evidence')
        check(cut-timedelta(hours=24)<=time(row['captured'])<=now)
        x=row['features']
        calls=choose(x)
        direction=2*x['FO']-1
        import math
        check(all(type(row[k]) in (int,float) and math.isfinite(row[k]) for k in ('matchup','rest')))
        switch=direction*row['matchup']>=1.5 and direction*row['rest']>=0
        check(x['Select']==(x['FO'] if switch else x['B']))
        exact(row['evidence'],a+' '+h)
        notes={t:evidence(row['evidence'][t],g,t,now,cut-timedelta(hours=24)) for t in (a,h)}
        picks[g]=dict(B=x['B'],Select=x['Select'],**calls,evidence=notes)
    check(teams==set('ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS'.split()))
    return dict(version='3.0',status='NO BET',week=w,cut=utc_z(cut),locked=utc_z(now),
                slate=slate,feed=feed,picks=picks)

def write_once(path,obj):
    data=json.dumps(obj,sort_keys=True,indent=2,allow_nan=False)
    with path.open('x') as f:f.write(data+'\n')

def grade(lock,receipt,finals,now):
    exact(receipt,'digest recorded source')
    check(text(receipt['source']) and digest(lock)==receipt['digest'])
    check(lock==build(lock['slate'],lock['feed'],time(lock['locked'])))
    check(time(lock['locked'])<=time(receipt['recorded'])<time(lock['cut'])<=now)
    check(set(finals)==set(lock['picks']))
    scores={k:0 for k in ('B','Select',*RULES)}
    g=l=ties=0
    for game,r in finals.items():
        exact(r,'home away final_at source')
        check(text(r['source']) and time(lock['slate']['games'][game])<time(r['final_at'])<=now)
        check(all(type(r[t])==int and r[t]>=0 for t in ('home','away')))
        if r['home']==r['away']:
            ties+=1
            continue
        y=int(r['home']>r['away'])
        p=lock['picks'][game]
        for k in scores:scores[k]+=int(p[k]==y)
        g+=p['Select']==y!=p['B']
        l+=p['B']==y!=p['Select']
    return dict(digest=receipt['digest'],wins=scores,ties=ties,gains=g,losses=l,p=paired(g,l))

if __name__=='__main__':
    command,*paths=sys.argv[1:]
    def unique(items):
        check(len(items)==len(dict(items)))
        return dict(items)
    data=[json.loads(Path(p).read_text(),object_pairs_hook=unique) for p in paths]
    now=dt.now(timezone.utc)
    if command=='lock':
        obj=build(*data,now)
        write_once(Path(f"pilot-{obj['week']}.json"),obj)
        print(digest(obj))
    elif command=='grade':
        result=grade(*data,now)
        write_once(Path(f"grade-{data[0]['week']}.json"),result)
        print(result)
    else:raise ValueError(command)
