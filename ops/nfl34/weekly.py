"""Private regular-season staging only. One serialized request at a time."""
import datetime as dt
import hashlib, json, os, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
import model_c_engine as engine
import model_c_qb_shadow as shadow
from nfl_four_model_head_to_head import freeze
from nfl_four_model_review_report import build
from nfl_four_model_totals_research import build_from_draft
from nfl_review_current_schedule import fetch_board,upcoming_schedule,WEEKS
from archive_mirror import store,verify
UTC=dt.timezone.utc

def window(now):
    local=now.astimezone(engine.ET)
    return local.weekday()==2 and 10<=local.hour<11

def collect(now):
    year=now.year-int(now.month<3)
    with ThreadPoolExecutor(4) as pool:
        boards=dict(zip(WEEKS,pool.map(lambda w:fetch_board(year,w),WEEKS)))
    schedule=upcoming_schedule(now,lambda y,w:boards[w])
    if not schedule:return None
    scores=schedule.pop('completedScores')
    week=schedule['weeks'][0]['week']
    history=[]
    for w in range(1,week):
        for e in boards[w]['events']:
            k=str(e['id'])
            pts=scores[k]
            teams={c['homeAway']:c['team']['displayName'] for c in e['competitions'][0]['competitors']}
            history.append(dict(id=k,season=year,week=w,date=e['date'],**teams,
                                homeScore=pts['home'],awayScore=pts['away']))
    if len(history)!=len(scores):raise ValueError('out-of-order schedule')
    return schedule,history

def compute(schedule,games,mode):
    hist={'games':games}
    slate=schedule['weeks'][0]
    with tempfile.TemporaryDirectory() as tmp:
        engine.DATA=Path(tmp)
        for name,obj in [('nfl-schedule',schedule),('nfl-historical-results',hist)]:
            (engine.DATA/(name+'.json')).write_text(json.dumps(obj))
        engine.main()
        draft=engine.load('model-c-automated-draft.json')
        qb=shadow.build(draft,[],{},dt.datetime.now(UTC))
        picks=freeze(draft,qb,hist,dt.datetime.now(UTC))
        card=build(picks,build_from_draft(picks,hist,draft))
        expected={g['id']:g for g in slate['games']}
        if len(expected)!=len(card['games']) or set(expected)!={g['id'] for g in card['games']}:
            raise ValueError('coverage')
        now=dt.datetime.now(UTC)
        for g in card['games']:
            if dt.datetime.fromisoformat(g['date'])<=now:raise ValueError('started')
            if set(g['models'])!={'A','B','C','C-QB'}:raise ValueError('models')
            for m in g['models'].values():
                h,a=m['projectedHome'],m['projectedAway']
                if type(h) not in (float,int) or type(a) not in (float,int) or h==a or m['winner']!=g['home' if h>a else 'away'] or m['wagerStatus']!='NO BET':
                    raise ValueError('score validation')
        card.update(generated=now.isoformat(),status=mode,sourceStatus='STAGING_ONLY',sourceFrozenAt=None,
            finals=len(games),byes=schedule['byes'],notice='Private staging. NO BET. No verified QB or injury adjustments. No official grades or pool changes.',
            historyDigest=hashlib.sha256(json.dumps(games,sort_keys=True).encode()).hexdigest())
        raw=json.dumps(card,sort_keys=True,allow_nan=False).encode()
        store(tmp,raw,source='staging')
        if not verify(tmp)['ok']:raise ValueError('scratch mirror')
        return card

def weekly(mode):
    now=dt.datetime.now(UTC)
    if mode=='stage' and not window(now):raise ValueError('outside preparation')
    if mode=='fault':raise ValueError('intentional failure')
    inputs=collect(now)
    if inputs is None:return {'status':'NO_SLATE'}
    result=compute(*inputs,mode)
    if mode=='stage' and not window(dt.datetime.now(UTC)):raise ValueError('late')
    return result
