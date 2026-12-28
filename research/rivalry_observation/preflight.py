"""No prediction generation; date-limited preflight from prior completed history."""
import csv,json,sys,hashlib
from collections import Counter
from pathlib import Path
from observe import DIV,rc,sha
source,ledger,dest=sys.argv[1:];raw=list(csv.DictReader(open(source)));eligible={r['id'] for r in csv.DictReader(open(ledger)) if r['eligible']=='True'}
prior=[g for g in raw if g['game_type']=='REG' and g['gameday']<='2026-12-22' and g['result']];assert len(prior)==7191
coaches={}
for g in prior:
 if g['season']=='2026' and g['week']=='15':
  for s in ('home','away'):coaches[g[s+'_team']]=g[s+'_coach']
assert len(coaches)==32
rows=[]
for g in raw:
 if g['season']!='2026' or g['week'] not in ('17','18'):continue
 a,h=g['away_team'],g['home_team'];d=int(DIV[a]==DIV[h]);assert d==int(g['div_game']) and not g['result']
 pairs=[v for v in prior if v['game_id'] in eligible and int(v['season'])>=2021 and v['div_game']=='1' and {rc.team(v['home_team']),rc.team(v['away_team'])}=={a,h}]
 rows.append(dict(week=int(g['week']),id=g['game_id'],away=a,home=h,division=d,known_prior_rivalry_games=len(pairs),last_known_away_coach=coaches[a],last_known_home_coach=coaches[h],coach_status='LISTED_UNCONFIRMED',kickoff_et=g['gameday']+' '+g['gametime'] if g['week']=='17' else None,kickoff_status='CONFIRMED' if g['week']=='17' else 'TBD'))
assert len(rows)==32 and sum(g['division'] for g in rows)==22 and all(g['known_prior_rivalry_games']>0 for g in rows if g['division'])
x=dict(status='PREFLIGHT_ONLY_NO_PICKS_NO_BET',as_of='2026-12-28',source_sha256=sha(source),history_through='2026-12-22',coach_list_reference='https://statz.ai/nfl/head-coaches (updated 2026-12-27; manual 32-name comparison)',coach_identity_count=32,coach_game_availability_confirmed=0,official_week17_source='https://media.nfl.com/news-and-releases/nfl-finalizes-week-17-schedule--broncos-patriots-to-sunday-night',official_week18_source='https://www.nfl.com/schedules/2026/by-week/week-18',matches=rows,pending_prior_game='2026_16_NYG_DET',counts={'Week17':16,'Week18':16,'division_week17':6,'division_week18':16,'division_history_available':22,'coach_names':32,'real_frozen_predictions':0,'graded_comparisons':0})
Path(dest).write_text(json.dumps(x,indent=2)+'\n');print(json.dumps(x['counts']))
