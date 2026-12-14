"""Read-only ESPN probe. Export only public fixtures and completed scores."""
import datetime as dt
import json
from pathlib import Path
import sys
sys.path.insert(0, 'scripts')
from nfl_review_current_schedule import fetch_board

def collect():
    now = dt.datetime.now(dt.timezone.utc)
    data = dict(observed=now.isoformat(), games=[], finals=[], pending=[])
    seen = set()
    for w in (14, 15):
        board = fetch_board(2026,w)
        if (board['season']['year'],board['season']['type'],board['week']['number']) != (2026,2,w):
            raise ValueError('Season mismatch')
        teams = set(board['week'].get('teamsOnBye',[]) and [t['displayName'] for t in board['week']['teamsOnBye']] or [])
        for e in board['events']:
            gid = str(e['id'])
            if not gid.isdigit() or gid in seen:
                raise ValueError('Duplicate game')
            seen.add(gid)
            comp, = e['competitions']
            sides = {c['homeAway']:c for c in comp['competitors']}
            game = dict(id=gid,date=e['date'],**{k:sides[k]['team']['displayName'] for k in ('home','away')})
            for team in (game['away'],game['home']):
                if team in teams or not team:
                    raise ValueError('Duplicate team')
                teams.add(team)
            kickoff = dt.datetime.fromisoformat(game['date'])
            if w == 15:
                if kickoff <= now or e['status']['type']['state']!='pre':
                    raise ValueError('Week already started')
                data['games'].append(game)
            elif e['status']['type']['completed'] is True and kickoff <= now:
                data['finals'].append(dict(game,awayScore=int(sides['away']['score']),homeScore=int(sides['home']['score'])))
            else:
                data['pending'].append(gid)
        if len(teams)!=32:
            raise ValueError('Incomplete slate')
    if len(data['games'])!=16 or len(data['finals'])+len(data['pending'])!=15:
        raise ValueError('Invalid coverage')
    print('STAGE_BOARD '+json.dumps(data,separators=(',',':')))
    print('STAGE_OK',len(data['games']),len(data['finals']),len(data['pending']))

if __name__=='__main__':
    collect()
