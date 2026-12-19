"""Optional source check. Point to an existing full nflverse/nfldata Git clone."""
import csv
import io
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .models import read, utc

FINAL = "51cb580ea7888f020599b8ff0b3d197c524e7e7d"


def verify(folder):
    cache = Path(folder)
    ranges = (cache/"header").is_file()
    def git(*args):
        return subprocess.check_output(["git","-C",folder,*args],text=True)
    def load(sha):
        body = ((cache/"header").read_text()+(cache/sha).read_text()
                if ranges else git("show",sha+":data/games.csv"))
        return {r["game_id"]:r for r in csv.DictReader(io.StringIO(body))}
    inputs, scores = read("inputs"),read("scores")
    final = load(FINAL)
    for g,r in scores.items():
        assert [final[g][side+"_score"] for side in ("away","home")]==[r["away"],r["home"]]
    for week,source in read("sources","week").items():
        for prefix in ("early_",""):
            sha = source[prefix+"sha"]
            if not ranges:
                assert datetime.fromisoformat(git("show","-s","--format=%cI",sha).strip())==utc(source[prefix+"time"])
            rows = load(sha)
            for g,v in inputs.items():
                if g[:4]!=week[:4] or g[:7]>week:
                    continue
                if g[:7]<week:
                    if not prefix:
                        assert all(rows[g][side+"_score"]==scores[g][side] for side in ("away","home"))
                    continue
                r = rows[g]
                assert not r["away_score"] and not r["home_score"]
                keys = "early eap ehp" if prefix else "line ap hp"
                fields = "spread_line away_spread_odds home_spread_odds"
                if not prefix:
                    keys += " date kickoff location ar hr division roof turf aq hq"
                    fields += " gameday gametime location away_rest home_rest div_game roof surface away_qb_id home_qb_id"
                assert all(v[k]==r[f] for k,f in zip(keys.split(),fields.split())),g
    print("Verified 136 pregame sources and final scores", "from cached ranges" if ranges else "from git")


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    verify(sys.argv[1])
