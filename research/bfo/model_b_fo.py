"""Research-only adjustment layer; no publication or frozen record writes."""
from datetime import datetime, timedelta
from math import isfinite

FACTORS = {'qb','offensive_line','defensive_pressure','receiver','weather','rest','matchup'}
def stamp(s):
    t = datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('timezone required')
    return t

def adjust(game_id, home_margin, cutoff, kickoff, evidence):
    cutoff, kickoff = stamp(cutoff), stamp(kickoff)
    if cutoff >= kickoff or not isfinite(home_margin): raise ValueError('invalid baseline/cutoff')
    accepted, rejected, seen = [], [], set()
    for e in evidence:
        try:
            if e['game_id'] != game_id or e['factor'] not in FACTORS: raise ValueError('scope')
            if not e['source'].startswith('https://') or e['reviewed'] is not True: raise ValueError('source')
            observed, captured = stamp(e['observed_at']), stamp(e['captured_at'])
            if not cutoff-timedelta(days=7) <= observed <= captured <= cutoff: raise ValueError('timestamp')
            if e['incremental'] is not True: raise ValueError('already reflected')
            keys = set(e['causal_keys'])
            if not keys or any(not isinstance(k,str) or not k.strip() for k in keys) or keys & seen: raise ValueError('overlap')
            points = e['home_margin_delta']
            if type(points) not in (int,float) or not isfinite(points) or abs(points)>3: raise ValueError('points')
            if not e['calibration_id']: raise ValueError('calibration')
            seen.update(keys); accepted.append(e)
        except (KeyError,ValueError,TypeError,AttributeError) as exc:
            rejected.append(str(exc))
    delta = max(-6,min(6,sum(e['home_margin_delta'] for e in accepted)))
    return {'margin':home_margin+delta,'delta':delta,'accepted':len(accepted),'rejected':rejected,'status':'RESEARCH_ONLY' if accepted else 'NO_VERIFIED_ADJUSTMENT','wager':'NO BET'}
