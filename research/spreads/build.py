"""Rebuild from the earlier ForecastEdge ATS log and nflverse schedules."""
import csv,sys
from pathlib import Path
def build(log,market):
    with open(market) as f:
        lines={r['game_id']:r for r in csv.DictReader(f)}
    with open(log) as src, Path(__file__).with_name('history.csv').open('w',newline='') as out:
        w=csv.writer(out,lineterminator='\n')
        w.writerow('game,home_handicap,A_margin,B_margin,home_price,away_price,final_margin'.split(','))
        for r in csv.DictReader(src):
            m=lines[r['game']]
            assert m['game_type']=='REG' and (m['home_team'],m['away_team'])==(r['home'],r['away'])
            assert float(r['home_handicap'])==-float(m['spread_line'])
            assert int(m['home_score'])-int(m['away_score'])==int(r['home_margin'])
            w.writerow([r['game'],r['home_handicap'],r['A_projected'],r['B_projected'],m['home_spread_odds'],m['away_spread_odds'],r['home_margin']])
if __name__=='__main__':build(*sys.argv[1:])
