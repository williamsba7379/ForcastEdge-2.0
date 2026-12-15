"""Week 15 only. No production token, writes, frozen card or betting output."""
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import zipfile
from contextlib import redirect_stdout

import model_c_engine as engine
import model_c_qb_shadow as shadow
from nfl_four_model_head_to_head import freeze
from nfl_four_model_review_report import build
from nfl_four_model_totals_research import build_from_draft

UTC = dt.timezone.utc
BASE = '4862987959c9aee025c1b107f3e46ebcec411b38823859c12d0eea2a571c1698'

def generate(data, base, preview=False):
    if hashlib.sha256(base).hexdigest()!=BASE:
        raise ValueError('history digest')
    now=dt.datetime.now(UTC)
    observed=dt.datetime.fromisoformat(data['observed'])
    if not dt.timedelta() <= now-observed <= dt.timedelta(minutes=15):
        raise ValueError('stale board')
    games=json.loads(base)
    slate=[]
    seen={str(g['id']) for g in games}
    teams={14:set(),15:set()}
    pending=[]
    for row in data['games']:
        w=row['week']
        gid=row['id']
        if gid in seen or not gid.isdigit():
            raise ValueError('duplicate or invalid ID')
        seen.add(gid)
        kickoff=dt.datetime.fromisoformat(row['date'])
        g=dict(id=gid,date=row['date'],season=2026,week=w)
        for side in ('away','home'):
            team,score=row['teams'][side]
            if not team or team in teams[w]:
                raise ValueError('duplicate team')
            teams[w].add(team)
            g[side]=team
            if w==14 and row['final'] is True:
                if kickoff>=observed or not str(score).isdigit():
                    raise ValueError('invalid final')
                g[side+'Score']=int(score)
        if w==14:
            if row['final'] is True and row['state']=='post':
                games.append(g)
            else:
                pending.append(gid)
        elif kickoff>now and row['state']=='pre' and row['final'] is False and dt.date(2026,12,17)<=kickoff.astimezone(engine.ET).date()<=dt.date(2026,12,21):
            slate.append(g)
        else:
            raise ValueError('wrong week or started')
    if len(teams[14])!=30 or len(teams[15])!=32 or len(seen)!=224:
        raise ValueError('incomplete')
    if not preview and pending:
        raise ValueError('pending finals')
    if not preview and not dt.datetime(2026,12,16,15,tzinfo=UTC)<=now<dt.datetime(2026,12,16,16,tzinfo=UTC):
        raise ValueError('outside staging window')
    history={'games':games}
    schedule={'season':2026,'weeks':[{'week':15,'games':slate}]}
    with tempfile.TemporaryDirectory() as directory:
        engine.DATA=Path(directory)
        for name,obj in [('nfl-schedule',schedule),('nfl-historical-results',history)]:
            (engine.DATA/(name+'.json')).write_text(json.dumps(obj))
        with redirect_stdout(io.StringIO()):
            engine.main()
        draft=engine.load('model-c-automated-draft.json')
        qb=shadow.build(draft,[],{},dt.datetime.now(UTC))
        card=freeze(draft,qb,history,dt.datetime.now(UTC))
        result=build(card,build_from_draft(card,history,draft))
    for game in result['games']:
        for model in game['models'].values():
            if model['wagerStatus']!='NO BET' or not all(isinstance(model[k],(int,float)) for k in ('projectedAway','projectedHome')):
                raise ValueError('incomplete projections')
    result.update(status='STAGING_PREVIEW' if preview else 'STAGING_ONLY',
        sourceStatus='UNPUBLISHED',sourceFrozenAt=None,observed=data['observed'],
        generated=dt.datetime.now(UTC).isoformat(),pending=pending,finals=len(games),
        historyDigest=BASE,sourceBoard=data,
        notice='Staging only. NO BET. No verified QB or injury adjustments supplied. Exclude from grading and KILLA B.')
    return result

if __name__=='__main__':
    if sys.argv[1:] not in ([],['--preview']):
        raise SystemExit('unexpected options')
    with zipfile.ZipFile(sys.argv[0]) as bundle:
        base=bundle.read('history13.json')
    print(json.dumps(generate(json.load(sys.stdin),base,bool(sys.argv[1:])),separators=(',',':'),allow_nan=False))
