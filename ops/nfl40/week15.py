"""Private NFL 2026 Week 15. Never dispatch or modify an official card."""
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from zoneinfo import ZoneInfo

ET=ZoneInfo('America/New_York')
OPEN=dt.datetime(2026,12,16,11,tzinfo=ET)
MODELS=('A','B','C','C-QB')
TEAMS = {'401873124': ('San Francisco 49ers', 'Los Angeles Chargers'),
 '401873125': ('Seattle Seahawks', 'Philadelphia Eagles'),
 '401873126': ('Chicago Bears', 'Buffalo Bills'),
 '401873127': ('Atlanta Falcons', 'Washington Commanders'),
 '401873128': ('Baltimore Ravens', 'Pittsburgh Steelers'),
 '401873129': ('Cincinnati Bengals', 'Carolina Panthers'),
 '401873130': ('Cleveland Browns', 'New York Giants'),
 '401873131': ('Indianapolis Colts', 'Tennessee Titans'),
 '401873132': ('Jacksonville Jaguars', 'Houston Texans'),
 '401873133': ('Miami Dolphins', 'Green Bay Packers'),
 '401873134': ('New Orleans Saints', 'Tampa Bay Buccaneers'),
 '401873135': ('New York Jets', 'Arizona Cardinals'),
 '401873136': ('Dallas Cowboys', 'Los Angeles Rams'),
 '401873137': ('Denver Broncos', 'Las Vegas Raiders'),
 '401873138': ('Detroit Lions', 'Minnesota Vikings'),
 '401873139': ('New England Patriots', 'Kansas City Chiefs')}

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def now():
    return dt.datetime.now(ET)

def require(ok,reason):
    if not ok:
        raise ValueError(reason)

def timestamp(v):
    d=dt.datetime.fromisoformat(v)
    require(d.tzinfo is not None,'missing zone')
    return d.astimezone(ET)

def validate(raw,pin,mode):
    require(sha(raw)==pin,'archive digest')
    c=json.loads(raw)
    require(mode in ('stage','preview') and c['status']==mode and c['sourceStatus']=='STAGING_ONLY'
            and c['sourceFrozenAt'] is None,'private staging only')
    require((c['season'],c['week'],c['finals'])==(2026,15,208),'history or week')
    require(c['wagerPolicy']=='NO_BET_NO_CALIBRATED_EDGE' and c['qualifiedWagers']==[],'NO BET')
    gen=timestamp(c['generated'])
    if mode=='stage':
        require(OPEN-dt.timedelta(hours=1)<=gen<OPEN,'preparation time')
    else:
        require(gen.date()==dt.date(2026,12,15),'preview date')
    games=c['games']
    require(len(games)==16 and {g['id']:(g['away'],g['home']) for g in games}==TEAMS,'schedule')
    for g in games:
        kick=timestamp(g['date'])
        require(gen<kick and OPEN.date()<=kick.date()<=dt.date(2026,12,21),'kickoff')
        require(set(g['models'])==set(MODELS),'models')
        for p in g['models'].values():
            h,a=p['projectedHome'],p['projectedAway']
            require(all(type(x) in (float,int) and math.isfinite(x) and 0<=x<=150 for x in (h,a)),'points')
            require(h!=a and p['winner']==g['home' if h>a else 'away'] and p['wagerStatus']=='NO BET','winner or wager')
    return c

def window(card,at):
    deadline=min(OPEN+dt.timedelta(minutes=30),*(timestamp(g['date']) for g in card['games']))
    require(OPEN<=at<deadline,'outside delivery window')

def write_once(path,raw):
    path=Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        try:
            os.link(tmp,path)
        except FileExistsError:
            require(path.read_bytes()==raw,'conflicting archive')
    finally:
        tmp.unlink()

def prepare(mode):
    if mode=='stage':
        require(OPEN-dt.timedelta(hours=1)<=now()<OPEN,'not preparation hour')
    if not getattr(sys,'frozen',False) and Path(__file__).exists():
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'nfl34'))
    import weekly
    data=json.dumps(weekly.weekly(mode),sort_keys=True,allow_nan=False).encode()
    validate(data,sha(data),mode)
    if mode=='stage':
        require(now()<OPEN,'late preparation')
    name='NFL40-'+mode+'-'+sha(data)+'.json'
    write_once(name,data)
    print(name)

def print_card(raw,pin,mode):
    c=validate(raw,pin,mode)
    if mode=='stage':
        window(c,now())
    from sheets40 import render
    files=render(c,pin)
    for name,content in files.items():
        if mode=='stage':
            window(c,now())
        write_once(name,content)
    if mode=='stage':
        window(c,now())
    print(json.dumps(dict(files=list(files),sha256=pin,card=c['status'],userDelivered=False)))

def main():
    os.umask(0o077)
    args=sys.argv[1:]
    if args in (['prepare'],['preview']):
        prepare('stage' if args[0]=='prepare' else 'preview')
    elif len(args)==3 and args[0] in ('print','rehearse'):
        print_card(Path(args[1]).read_bytes(),args[2],'stage' if args[0]=='print' else 'preview')
    else:
        raise SystemExit('prepare | preview | print FILE SHA | rehearse FILE SHA')

if __name__=='__main__':
    main()
