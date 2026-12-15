"""Public, read-only 2026 Week 15 research inputs. Use a new snapshot per run."""
import concurrent.futures as cf, datetime as dt, json, urllib.request, hashlib, sys
from pathlib import Path
from urllib.parse import urlencode
# Stadium area, decimal degrees. Covered SoFi is open-sided; no direct rain.
VENUES={
'LAC':(33.953,-118.339,'canopy'),'LA':(33.953,-118.339,'canopy'),
'PHI':(39.901,-75.168,'open'),'BUF':(42.77,-78.79,'open'),
'GB':(44.501,-88.062,'open'),'TEN':(36.166,-86.771,'open'),
'NYG':(40.813,-74.074,'open'),'PIT':(40.447,-80.016,'open'),
'TB':(27.976,-82.503,'open'),'WAS':(38.908,-76.865,'open'),
'CAR':(35.226,-80.853,'open'),'HOU':(29.685,-95.411,'retractable'),
'ARI':(33.528,-112.263,'retractable'),'LV':(36.091,-115.184,'fixed'),
'MIN':(44.974,-93.258,'fixed'),'KC':(39.049,-94.484,'open')}
BASE='https://github.com/nflverse/nflverse-data/releases/download/'
ESPN='https://site.api.espn.com/apis/site/v2/sports/football/nfl/'
URLS={'reserve':'https://www.nfl.com/transactions/league/reserve-list/2026/12','nflgames':'https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv',
 'inj':ESPN+'injuries','wk15':ESPN+'scoreboard?dates=2026&seasontype=2&week=15',
 'player':BASE+'stats_player/stats_player_week_2026.csv','snaps':BASE+'snap_counts/snap_counts_2026.csv',
 'nflverse':BASE+'stats_team/stats_team_week_2026.csv'}
for team,(lat,lon,roof) in VENUES.items():
    if roof=='fixed' or team=='LA':continue
    URLS[team]='https://api.open-meteo.com/v1/forecast?'+urlencode(dict(latitude=lat,longitude=lon,
      hourly='temperature_2m,wind_speed_10m,wind_gusts_10m,precipitation_probability,precipitation,snowfall',
      temperature_unit='fahrenheit',wind_speed_unit='mph',forecast_days=8),safe=',')
def collect(root):
    root.mkdir(exist_ok=False)
    def fetch(item):
        k,url=item
        out=dict(url=url)
        try:
            with urllib.request.urlopen(url,timeout=42) as r:data=r.read()
            if k not in ('reserve','snaps','player','nflverse','nflgames'):json.loads(data)
            out.update(sha256=hashlib.sha256(data).hexdigest())
            (root/k).write_bytes(data)
        except Exception as exc:out['missing']=str(exc)[:100]
        out['retrieved']=dt.datetime.now(dt.timezone.utc).isoformat()
        print(k,out.get('missing','OK'),flush=True)
        return k,out
    with cf.ThreadPoolExecutor(6) as pool:
        m=dict(pool.map(fetch,URLS.items()))
    (root/'sources.json').write_text(json.dumps(m,indent=2))
    if any('sha256' not in m[k] for k in ('reserve','inj','wk15','snaps','player','nflgames','nflverse')):
        raise ValueError('incomplete snapshot')
if __name__=='__main__':collect(Path(sys.argv[1]))
