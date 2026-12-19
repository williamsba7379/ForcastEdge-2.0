"""Independent raw-quote refit, grading and week-block sensitivity analysis."""
import csv
import sys
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).parent


def load(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def pressure(h,a):
    def implied(z):
        return 100/(100+z) if z>0 else 1-100/(100-z)
    return 20*(implied(h)/(implied(h)+implied(a))-.5)


def raw(base):
    x,y,odds,late = {},{},{},{}
    t = ZoneInfo("America/New_York")
    scores = {r["game"]:int(r["home"])-int(r["away"]) for r in load(ROOT.parent/"ats3/scores.csv")}
    cols = (base/"raw/header").read_text().strip().split(",")
    manifest = {r["key"]:r for r in load(ROOT/"manifest.csv")}
    for w in load(ROOT.parent/"ats3/sources.csv"):
        k = w["week"]
        season,week = map(int,k.split("_"))
        cutoff = datetime(season,9,{2023:6,2024:4,2025:3,2026:9}[season],11,tzinfo=t)+timedelta(weeks=week-1)
        times = [datetime.fromisoformat(v) for v in (manifest[k+"_mon"]["time"],w["early_time"],w["time"])]
        assert times[0]<times[1]<times[2]<=cutoff
        def read(path,extra=False):
            with path.open() as f:
                if extra:
                    key = manifest[path.name]
                    assert next(f).strip().split(",")==[key[z] for z in ("sha","time","start","end")]
                return {r["game_id"]:r for r in csv.DictReader(f,fieldnames=cols) if r["game_id"][:7]==k}
        mon = read(base/"extra"/(k+"_mon"),True)
        early,now = [read(base/"raw"/w[v]) for v in ("early_sha","sha")]
        for g,r in now.items():
            kick = datetime.fromisoformat(r["gameday"]+"T"+r["gametime"]).replace(tzinfo=t)
            assert kick>cutoff
            series = [r,early[g],mon[g]]
            assert all(not v["home_score"] and not v["away_score"] for v in series)
            fields = ("spread_line","home_spread_odds","away_spread_odds")
            if all(r[z] for z in fields):
                odds[g] = tuple(float(r[z]) for z in fields)
            if not all(v[z] for v in series for z in fields):
                continue
            (l,h,a),(e,b,c),(m,d,f) = [[float(v[z]) for z in fields] for v in series]
            keys = (-7,-3,3,7)
            touches = sum(min(l,e)<=j<=max(l,e) for j in keys)
            x[g] = [1,l/7,pressure(h,a),float(l in keys),l-e,pressure(h,a)-pressure(b,c),
                    np.sign(l-e)*touches,e-m,pressure(b,c)-pressure(d,f)]
            y[g] = scores[g]-l
        for tag in ("_sun","_late"):
            if k+tag not in manifest:
                continue
            time = datetime.fromisoformat(manifest[k+tag]["time"])
            for g,v in read(base/"extra"/(k+tag),True).items():
                if (v["gameday"],v["gametime"])!=(now[g]["gameday"],now[g]["gametime"]):
                    continue
                kick = datetime.fromisoformat(v["gameday"]+"T"+v["gametime"]).replace(tzinfo=t)
                if cutoff<time<kick<=time+timedelta(minutes=45) and all(v[z] for z in fields):
                    assert not v["home_score"] and not v["away_score"]
                    assert g not in late,(g,kick,time,now[g]["gametime"],v["gametime"])
                    late[g] = float(v["spread_line"])
    frozen = {r["game"]:(r["date"],r["kickoff"]) for r in load(ROOT.parent/"ats3/inputs.csv")}
    with (base/"raw"/"51cb580ea7888f020599b8ff0b3d197c524e7e7d").open() as f:
        for r in csv.reader(f):
            if r[0] in late and (r[4],r[6])!=frozen[r[0]]:
                del late[r[0]]
    return x,y,odds,scores,late


def audit(base):
    x,y,odds,scores,late = raw(base)
    ref = {}
    for year in ("2024","2025","2026"):
        train = [g for g in sorted(x) if g[:4]<year and y[g]]
        A = np.array([x[g] for g in train])
        target = np.array([float(y[g]>0) for g in train])
        def objective(b):
            z = A@b
            return (np.logaddexp(0,z).sum()-z@target+5*b[1:]@b[1:],
                    A.T@(expit(z)-target)+10*np.r_[0.,b[1:]])
        opt = minimize(objective,np.zeros(9),jac=True,method="BFGS",tol=1e-9)
        assert np.linalg.norm(opt.jac)<1e-5
        ref.update({g:expit(x[g]@opt.x) for g in x if g[:4]==year})
    rows = load(ROOT/"decisions.csv")
    assert len(rows)==len({(r["game"],r["model"],r["mode"]) for r in rows})==18048
    assert len(ref)==748 and len(late)==542
    errors = []
    for r in rows:
        g = r["game"]
        assert r["status"]=="NO BET"
        if r["model"]=="path":
            assert bool(r["p"])==(g in ref)
            if g in ref:
                errors.append(abs(float(r["p"])-ref[g]))
        if not r["p"]:
            assert r["side"]=="PASS" and float(r["units"])==0 and r["result"]=="pass"
            continue
        p = float(r["p"])
        line,h,a = odds[g]
        home = p>.5
        price = h if home else a
        payout = 100/abs(price) if price<0 else price/100
        conf = max(p,1-p)
        skip = p==.5 or (r["mode"]=="select" and (conf<=.55 or conf*(1+payout)<=1))
        delta = (scores[g]-line)*(1 if home else -1)
        assert r["side"]==("PASS" if skip else "HOME" if home else "AWAY")
        assert r["result"]==("pass" if skip else "push" if not delta else "win" if delta>0 else "loss")
        assert abs(float(r["units"])-(0 if skip or not delta else payout if delta>0 else -1))<1e-10
        assert bool(r["proxy"])==(not skip and g in late)
        if r["proxy"]:
            assert float(r["proxy"])==(late[g]-line)*(1 if home else -1)
    assert len(errors)==1496 and max(errors)<1e-7
    print("Independent raw BFGS refit",len(ref),"max error",max(errors))
    print("Regraded",len(rows),"decisions. Sunday marks",len(late))
    def take(model):
        return {r["game"]:r for r in rows if r["mode"]=="select" and r["model"]==model and r["game"] in ref}
    new,old = take("path"),take("movement")
    for label,d,other in [("added",new,old),("removed",old,new)]:
        subset = [r for g,r in d.items() if r["side"]!="PASS" and other[g]["side"]=="PASS"]
        print(label,len(subset),sum(r["result"]=="win" for r in subset),sum(float(r["units"]) for r in subset))
    same = [g for g in new if "PASS" not in (new[g]["side"],old[g]["side"])]
    print("Shared",len(same),"different sides",sum(new[g]["side"]!=old[g]["side"] for g in same))
    rng = np.random.default_rng(310)
    draws = np.zeros((20000,3))
    for season in ("2024","2025","2026"):
        stats = []
        for week in sorted({g[:7] for g in new if g[:4]==season}):
            ids = [g for g in new if g[:7]==week]
            decided = [g for g in ids if y[g]]
            def err(d,g):
                return (float(d[g]["p"])-int(y[g]>0))**2
            stats.append([sum(float(new[g]["units"])-float(old[g]["units"]) for g in ids),
                          sum(err(new,g)-err(old,g) for g in decided),len(decided)])
        draws += np.array(stats)[rng.integers(len(stats),size=(len(draws),len(stats)))].sum(axis=1)
    print("95% paired within-season week bootstrap delta units",np.percentile(draws[:,0],[2.5,97.5]))
    print("95% paired delta Brier",np.percentile(draws[:,1]/draws[:,2],[2.5,97.5]))


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    audit(Path(sys.argv[1]))
