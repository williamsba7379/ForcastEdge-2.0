"""Isolated comparison. No production or betting writes. All model coefficients are experimental."""
import csv,datetime as dt,hashlib,html,json,math,re,sys
from statistics import mean
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo
from feeds import VENUES,URLS
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
from nfl_four_model_totals_research import display_scores,projection,tempo_adjustment
from model_c_qb_shadow import MIN_ATTEMPTS,POINTS_PER_AYA,MAX_ABS_POINTS
ET=ZoneInfo('America/New_York')
SIDES=('away','home')
MODELS=('A','B','C','C-QB')
IDS=dict(zip('LAC PHI BUF GB TEN NYG PIT TB WAS CAR HOU ARI LV LA MIN KC'.split(),
             '7065 3806 11938 3798 3810 3839 3752 3886 3719 3628 3891 3970 6501 7065 5239 3622'.split()))
def instant(s):return dt.datetime.fromisoformat(s)
def require(x,s):
    if not x:raise ValueError(s)
def clamp(v,cap):return max(-cap,min(cap,v))
def key(name):return re.sub('[^a-z0-9]','',name.lower())
def snap_score(h,a):
    ph,pa,_,_=display_scores(h,a,h>=a)
    return [pa,ph]
def score(a,h):return snap_score(h,a)
def baseline(away,home):
    out={}
    for model in MODELS:
        a,h=[projection(x,0 if model=='B' else .3) for x in (away,home)]
        total=sum(a+h)/2
        margin=h[0]-h[1]-a[0]+a[1]+1.5
        if model.startswith('C'):total+=tempo_adjustment(home,away)
        out[model]=score((total-margin)/2,(total+margin)/2)
    return out
def impact(stats,league):
    # Per-game prior rate vs league, shrunk for low sample size.
    return clamp((mean(stats)-league)*len(stats)/(len(stats)+6),1.5)
def disruption(p):
    return sum(float(p[k] or 0)*v for k,v in [('def_sacks',.23),('def_qb_hits',.055),
       ('def_tackles_for_loss',.08),('def_interceptions',.25),('fumble_recovery_opp',.20)])
def weather(roof,fore):
    if roof=='fixed':return 0,'fixed roof'
    if roof=='retractable':return 0,'roof unconfirmed'
    if not fore:return 0,'forecast missing'
    wind,gust,temp,rain,snow=fore
    loss=max(0,wind-10)*.16+max(0,gust-23)*.05+max(0,32-temp)*.035
    if roof=='canopy':loss*=.25
    else:loss+=min(1.5,.45*rain+.65*snow)
    return -min(5,loss),roof
def forecast(root,t,kick,roof):
    if roof in ('fixed','retractable'):return None
    path=root/('LAC' if t=='LA' else t)
    if not path.is_file():return None
    p=json.loads(path.read_text());lat,lon,_=VENUES[t]
    require(abs(p['latitude']-lat)<.3 and abs(p['longitude']-lon)<.3 and p['utc_offset_seconds']==0,'weather grid')
    u=p['hourly_units'];require(u['temperature_2m']=='°F' and u['wind_speed_10m']=='mp/h' and u['wind_gusts_10m']=='mp/h' and u['precipitation']=='mm' and u['snowfall']=='cm','weather units')
    h=p['hourly']; ix=[]
    for n in range(1,4):
        target=(kick.astimezone(dt.timezone.utc)+dt.timedelta(hours=n)).strftime('%Y-%m-%dT%H:00')
        if target not in h['time']:return None
        ix.append(h['time'].index(target))
    values=[]
    for k,fn in zip(('wind_speed_10m','wind_gusts_10m','temperature_2m','precipitation','snowfall'),(mean,max,mean,sum,sum)):
        samples=[h[k][i] for i in ix]
        if any(x is None or not math.isfinite(x) for x in samples):return None
        values.append(round(fn(samples),2))
    return values
def weights(loss):
    raw={m:1/(sum(loss[m])+80)*(len(loss[m])+8) for m in MODELS}
    return {m:v/sum(raw.values()) for m,v in raw.items()}
def blend(p,w):return score(*(sum(w[m]*p[m][i] for m in MODELS) for i in (0,1)))
def enhance(orig,off,defense,ol,skill,absent_def,qb,wx,w):
    out={};effects={}
    for m in MODELS:
        adj=[]
        for i in (0,1):
            j=1-i
            terms={'venue weather':wx/2,'disruption':-defense[j],'OL':-ol[i],
                   'skill':-skill[i],'defensive absences':absent_def[j]}
            if m.startswith('C'):
                terms['matchup']=.22*(off[i]-orig[m][i])
            if m=='C-QB':terms['QB scenario']=qb[i]
            adj.append({k:round(v,3) for k,v in terms.items() if abs(v)>.0005})
        out[m]=score(*(orig[m][i]+sum(adj[i].values()) for i in (0,1)))
        effects[m]=adj
    out['E']=blend(out,w)
    return out,effects
def availability(root,asof):
    data=json.loads((root/'inj').read_text())
    require(data['season']['year']==2026 and len(data['injuries'])==32 and
            dt.timedelta(0)<=asof-instant(data['timestamp'])<dt.timedelta(hours=12),'injury feed stale')
    ir=set()
    for tr in re.findall(r'<tr[^>]*>(.*?)</tr>',(root/'reserve').read_text(),re.S):
        if 'Reserve/Injured' not in tr:continue
        date=re.search(r'<td>(12/\d\d)</td>',tr)
        team=re.search(r'logos/([A-Z]+)',tr)
        name=re.search(r'href="/players/[^"]+"[^>]*>([^<]+)</a>',tr)
        if team and name and date and int(date[1][-2:])<=asof.astimezone(ET).day:
            ir.add((team[1],key(html.unescape(name[1]))))
    require(ir,'no NFL transactions')
    out=defaultdict(list)
    for team in data['injuries']:
        for item in team['injuries']:
            age=asof-instant(item['date'])
            if not dt.timedelta()<=age<dt.timedelta(days=14):continue
            a=item['athlete']
            if item['status']!='Active':out[team['displayName']].append((a['displayName'],a.get('position',{}).get('abbreviation',''),item['status']))
    return ir,out
def qb_effect(old,new):
    if min(old[0],new[0])<MIN_ATTEMPTS:return 0
    return clamp(POINTS_PER_AYA*(new[1]/new[0]-old[1]/old[0]),MAX_ABS_POINTS)
def injuries(t,full,prior,g,side,ir,reports,snaps,qbs):
    last=[x['game_id'] for x in prior if t in (x['home_team'],x['away_team'])][-4:]
    rows=[s for k in last for s in snaps[k,t]]
    use=defaultdict(float)
    for p in rows:use[key(p['player'])]+=max(float(p['offense_pct'] or 0),float(p['defense_pct'] or 0))/len(last)
    costs=[0,0,0];notes=[];watch=[];q=0
    verified=set()
    for name,pos,status in reports[full]:
        k=key(name)
        if status!='Injured Reserve' or (t,k) not in ir:
            if pos=='QB' or (pos in ('C','OL','OT','G','T') and status=='Out'):watch.append(name+' '+status)
            continue
        if k in verified:continue
        verified.add(k)
        if pos=='QB':continue
        share=use[k]
        if share<.15:continue
        if pos in ('C','OL','OT','G','T','OG'):idx,rate=0,.85
        elif pos in ('WR','TE','RB','FB'):idx,rate=1,.65
        elif pos in ('CB','S','FS','SS','LB','DE','DT','OLB','ILB','DB','DL','NT'):idx,rate=2,.55
        else:continue
        costs[idx]+=rate*share
        notes.append(f'{name} {pos} IR ({share:.0%} usage)')
    # A projected replacement is a sensitivity scenario only. Never declare a starter.
    byname=defaultdict(lambda:[0,0]);names={}
    for x in prior:
        for p in qbs[x['game_id'],t]:
            k=key(p['player_display_name']);names[k]=p['player_display_name']
            byname[k][0]+=int(p['attempts'])
            byname[k][1]+=int(p['passing_yards'] or 0)+20*int(p['passing_tds'] or 0)-45*int(p['passing_interceptions'] or 0)
    projected=key(g[side+'_qb_name'])
    if byname:
        old=max(byname,key=lambda k:byname[k][0])
        recent=next(x for x in reversed(prior) if x['game_id']==last[-1])
        prev=key(recent[('away' if recent['away_team']==t else 'home')+'_qb_name'])
        if old in verified and old!=projected and projected==prev and projected not in verified:
            q=qb_effect(byname[old],byname[projected])
            if q:notes.append(f'If {names[projected]} starts for {names[old]} (IR), QB {q:+.2f}')
        elif old in verified:watch.append(names[old]+' IR, no eligible QB delta')
    return [min(2,x) for x in costs]+[q],notes,watch

def metrics(records):
    output={}
    for m in records[0]['pred']:
        pred=[r['pred'][m] for r in records]
        actual=[r['actual'] for r in records]
        pairs=list(zip(pred,actual))
        count=sum(a!=b for a,b in actual)
        wins=sum((p[1]>p[0])==(a[1]>a[0]) for p,a in pairs if a[0]!=a[1])
        output[m]=dict(wins=wins,decisions=count,ties=len(pairs)-count,
            scoreMAE=round(mean(abs(p[i]-a[i]) for p,a in pairs for i in (0,1)),3),
            totalMAE=round(mean(abs(sum(p)-sum(a)) for p,a in pairs),3))
    return output

def run(root,source,pin):
    raw=source.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==pin,'baseline hash')
    card=json.loads(raw)
    require((card['season'],card['week'],card['finals'],card['sourceStatus'])==(2026,15,208,'STAGING_ONLY'),'card')
    manifest=json.loads((root/'sources.json').read_text())
    for k,url in URLS.items():
        m=manifest[k]
        require(m['url']==url,'origin')
        if 'missing' in m and k in VENUES and not (root/k).exists():continue
        require(hashlib.sha256((root/k).read_bytes()).hexdigest()==m['sha256'],'source hash '+k)
    times=[instant(v['retrieved']) for v in manifest.values()]
    asof=max(times)
    require(max(times)-min(times)<dt.timedelta(hours=1) and instant(card['generated'])<=asof and
            asof<dt.datetime(2026,12,16,11,tzinfo=ET),'pregame window')
    ir,reports=availability(root,asof)
    def read(k):
        with (root/k).open() as f:return list(csv.DictReader(f))
    games=sorted([g for g in read('nflgames') if g['season']=='2026' and g['game_type']=='REG' and int(g['week'])<=15],
                 key=lambda x:(x['gameday'],x['gametime']))
    done=[g for g in games if int(g['week'])<15]
    require(len(done)==208 and len(games)==224 and len(set(g['game_id'] for g in games))==224,'schedule count')
    scores=(root/'finals.json').read_bytes()
    require(hashlib.sha256(scores).hexdigest()==card['historyDigest'],'ESPN input digest')
    against={r['id']:r for r in json.loads(scores)}
    require(len(against)==208 and all(x['espn'] in against and int(x['week'])==against[x['espn']]['week']
        and all(int(x[s+'_score'])==against[x['espn']][s+'Score'] for s in SIDES) for x in done),'score conflict')
    stats={(r['game_id'],r['team']):disruption(r) for r in read('nflverse') if r['season_type']=='REG' and int(r['week'])<15}
    require(len(stats)==416,'team games')
    snaps=defaultdict(list);qbs=defaultdict(list)
    for k,d in [('snaps',snaps),('player',qbs)]:
        for r in read(k):
            if r['season']=='2026' and int(r['week'])<15 and (k=='snaps' or r['position']=='QB'):
                d[r['game_id'],r['team']].append(r)
    require(all((x['game_id'],x[s+'_team']) in snaps and (x['game_id'],x[s+'_team']) in qbs for x in done for s in SIDES),'snap or QB coverage')
    board=json.loads((root/'wk15').read_text())
    slate={g['id']:g for g in board['events']}
    saved={g['id']:g for g in card['games']}
    require(set(slate)==set(saved)=={g['espn'] for g in games[-16:]} and len(saved)==len(card['games'])==16,'game IDs')
    records=[];results=[];loss=defaultdict(list)
    for week in range(5,16):
        prior=[g for g in done if int(g['week'])<week]
        target=[g for g in games if int(g['week'])==week]
        cutoff=dt.date.fromisoformat(target[0]['gameday'])
        cutoff-=dt.timedelta(days=(cutoff.weekday()-2)%7)
        require(all(dt.date.fromisoformat(g['gameday'])<cutoff for g in prior),'earlier weeks incomplete')
        form=defaultdict(list);defense=defaultdict(list)
        for g in prior:
            for s,o in (('away','home'),('home','away')):
                t=g[s+'_team']
                form[t].append((int(g[s+'_score']),int(g[o+'_score'])))
                defense[t].append(stats[g['game_id'],t])
        league=mean(x for v in defense.values() for x in v)
        w=weights(loss)
        batch=[]
        for g in target:
            teams=[g[s+'_team'] for s in SIDES]
            forms=[form[t] for t in teams]
            require(min(map(len,forms))>=3,'early season')
            orig=baseline(*forms)
            defense_pts=[impact(defense[t],league) for t in teams]
            attacks=[projection(f,.3) for f in forms]
            matchup=[(attacks[i][0]+attacks[1-i][1])/2+(.75 if i else -.75) for i in (0,1)]
            costs=[[0,0]]*4;wx=0;notes=[];watch=[]
            if week==15:
                eid=g['espn'];game=saved[eid];ev=slate[eid];co=ev['competitions'][0]
                kick=instant(game['date']);home=teams[1]
                require(kick==instant(ev['date']) and kick>asof and
                       kick.astimezone(ET).strftime('%Y-%m-%d %H:%M')==g['gameday']+' '+g['gametime'],'kickoff')
                require(co['venue']['id']==IDS[home],'venue changed')
                base={}
                for m in MODELS:
                    p=game['models'][m]
                    base[m]=[p['projectedAway'],p['projectedHome']]
                    require(p['wagerStatus']=='NO BET' and p['winner']==game['home' if base[m][1]>base[m][0] else 'away'] and
                            base[m][0]!=base[m][1],'baseline consistency')
                require(all(max(abs(x-y) for x,y in zip(base[m],orig[m]))<=.11 for m in MODELS),'score replay mismatch '+eid+' '+str((base,orig)))
                orig=base
                roof=VENUES[home][2]
                fore=forecast(root,home,kick,roof)
                wx,roof_label=weather(roof,fore)
                injuries_by_side=[]
                for s,t in zip(SIDES,teams):
                    club=next(x['team'] for x in co['competitors'] if x['homeAway']==s)
                    require(club['displayName']==game[s] and {'WSH':'WAS','LAR':'LA'}.get(club['abbreviation'],club['abbreviation'])==t,'team mismatch')
                    cost,note,flag=injuries(t,game[s],prior,g,s,ir,reports,snaps,qbs)
                    injuries_by_side.append(cost)
                    notes+= [t+' '+x for x in note];watch+=[t+' '+x for x in flag]
                costs=list(zip(*injuries_by_side))
            adjusted,why=enhance(orig,matchup,defense_pts,*costs,wx,w)
            if week==15:
                results.append(dict(id=eid,teams=teams,kickoff=game['date'],venue=co['venue']['fullName'],
                    roof=roof_label,weather=fore,weatherTotal=round(wx,2),notes=notes,watch=watch,
                    original=orig,enhanced=adjusted,terms=why,wager='NO BET'))
            else:
                actual=[int(g[s+'_score']) for s in SIDES]
                batch.append(dict(week=week,id=g['game_id'],cutoff=str(cutoff),actual=actual,
                  pred={**{'base '+m:v for m,v in orig.items()},**adjusted},weights=w))
        # Update after the full slate, never using the week being predicted.
        for row in batch:
            for m in MODELS:loss[m].append(mean(abs(x-y) for x,y in zip(row['pred'][m],row['actual'])))
        records.extend(batch)
    results.sort(key=lambda r:instant(r['kickoff']))
    require(instant(card['generated'])>=asof-dt.timedelta(hours=3),'refresh baseline')
    return dict(baseline=pin,asOf=asof.isoformat(),sourceHashes=manifest,weights=w,results=results,
        historical=metrics(records),walkForward=records)
if __name__=='__main__':
    a,b,pin,dest=sys.argv[1:]
    result=run(Path(a),Path(b),pin)
    Path(dest).write_text(json.dumps(result,indent=2))
    print(result['historical'])
