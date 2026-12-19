"""Build pinned summaries from GitHub CSV ranges. No network or model fitting."""
import csv
import sys
from pathlib import Path
from datetime import datetime, timedelta
from ats3.models import read, check, ET, START, utc, quote

ROOT = Path(__file__).parent


def write(name,rows):
    with (ROOT/(name+".csv")).open("w") as f:
        w = csv.DictWriter(f,list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def extract(folder):
    ins, sources = read("inputs"),read("sources","week")
    manifest, monday, close = [],[],[]
    fields = (folder.parent/"raw"/"header").read_text().strip().split(",")
    # Grading only. Exclude Sunday marks for games rescheduled since freeze.
    with (folder.parent/"raw"/"51cb580ea7888f020599b8ff0b3d197c524e7e7d").open() as f:
        times = {r[0]:(r[4],r[6]) for r in csv.reader(f)}
    for path in sorted(folder.glob("*_*_*")):
        week, tag = path.name.rsplit("_",1)
        y,w = map(int,week.split("_"))
        freeze = datetime(y,9,START[y],11,tzinfo=ET)+timedelta(weeks=w-1)
        with path.open() as f:
            sha,stamp,lo,hi = next(f).strip().split(",")
            rows = [r for r in csv.DictReader(f,fieldnames=fields) if r["game_id"][:7]==week]
        if len(rows)!=len(set(r["game_id"] for r in rows)):
            raise ValueError("duplicate")
        t = utc(stamp)
        if tag=="mon" and not freeze-timedelta(hours=55)<t<utc(sources[week]["early_time"]):
            raise ValueError(path)
        manifest.append(dict(key=path.name,sha=sha,time=stamp,start=lo,end=hi))
        for r in rows:
            g = r["game_id"]
            kick,_ = check(ins[g],sources[week])
            if tag!="mon" and not (freeze<t<kick and kick-t<=timedelta(minutes=45)):
                continue
            if r["home_score"] or r["away_score"]:
                raise ValueError(g+" in progress")
            row = dict(game=g,source=path.name,line=r["spread_line"],hp=r["home_spread_odds"],
                       ap=r["away_spread_odds"])
            if tag=="mon":
                monday.append(dict(row,hq=r["home_qb_id"],aq=r["away_qb_id"]))
            elif times[g]==(r["gameday"],r["gametime"])==(ins[g]["date"],ins[g]["kickoff"]) and quote(row["line"],row["hp"],row["ap"]):
                close.append(dict(row,minutes=round((kick-t).total_seconds()/60,3)))
    if len(monday)!=len(ins) or {m["game"] for m in monday}!=set(ins):
        raise ValueError("incomplete Monday")
    if len(close)!=len(set(r["game"] for r in close)):
        raise ValueError("overlap")
    write("manifest",manifest)
    write("monday",monday)
    write("pregame",close)


if __name__=="__main__":
    extract(Path(sys.argv[1]))
