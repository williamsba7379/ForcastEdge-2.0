"""ForecastEdge Spreads ATS 3.0. Offline NO BET."""
import csv
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from ats2.quotes import breakeven, candidate, number, price, utc
from spread import sigmoid

ROOT = Path(__file__).parent
ET = ZoneInfo("America/New_York")
START = {2023: 6, 2024: 4, 2025: 3, 2026: 9}


def read(name, key="game"):
    with (ROOT / (name+".csv")).open() as f:
        rows = list(csv.DictReader(f))
    d = {r[key]: r for r in rows}
    if len(d) != len(rows):
        raise ValueError("duplicate")
    return d


def check(r, src):
    year, week, away, home = r["game"].split("_")
    y, w = int(year), int(week)
    if not 1 <= w <= (14 if y == 2026 else 18) or away == home:
        raise ValueError("outside study")
    freeze = datetime(y, 9, START[y], 11, tzinfo=ET) + timedelta(weeks=w-1)
    kick = datetime.fromisoformat(r["date"]+"T"+r["kickoff"]).replace(tzinfo=ET)
    early, late = utc(src["early_time"]), utc(src["time"])
    if not (src["week"] == r["game"][:7] and
            freeze-timedelta(hours=40) <= early < late <= freeze < kick < freeze+timedelta(days=7)):
        raise ValueError(r["game"]+" invalid window")
    return kick, late.astimezone(ET).date() == freeze.date()


def quote(line, hp, ap):
    if not all((line, hp, ap)):
        return None
    line = number(line)
    if not (2*line).is_integer():
        raise ValueError("handicap")
    return line, price(hp), price(ap)


def tilt(h, a):
    p, q = breakeven(h), breakeven(a)
    return (p/(p+q)-.5)*20


def disruption(home, away):
    """Optional prevalidated per-dropback/pass or per-drive rates. No imputation."""
    keys = ("pressure", "sack", "hit", "takeaway")
    if not all(t and all(k in t for k in keys) for t in (home, away)):
        return None
    if any(not 0 <= number(t[k]) <= 1 for t in (home, away) for k in keys):
        raise ValueError("invalid rate")
    return [(float(home[k])-float(away[k]))/scale
            for k, scale in zip(keys, (.1, .04, .08, .06))]


def features(r, teams, current, early):
    _, _, a, h = r["game"].split("_")
    line, hp, ap = current
    def team(t, qb):
        past = teams[t]
        n = len(past)
        pf, pa, venue, last, opponents, changed = 0, 0, 0, 0, 0, 0
        for i, (scored, allowed, at, rival, _) in enumerate(past):
            pf += scored-22
            pa += 22-allowed
            venue += (scored-allowed)*at
            if i >= n-4:
                last += scored-allowed
            opp = teams[rival]
            opponents += sum(v[0]-v[1] for v in opp)/(4+len(opp))
        if past and qb and past[-1][4]:
            changed = int(qb != past[-1][4])
        return np.array([pf/(n+4)/5, pa/(n+4)/5, last/40,
                         opponents/(n+4)/5, venue/(n+4)/5, changed, int(not qb)])
    H, A = team(h, r["hq"]), team(a, r["aq"])
    diff = H-A
    hr, ar = int(r["hr"]), int(r["ar"])
    move = []
    if early:
        old, oh, oa = early
        crossed = sum(min(old,line) <= k <= max(old,line) and old != line
                      for k in (-7,-3,3,7))
        move = [line-old, tilt(hp,ap)-tilt(oh,oa), np.sign(line-old)*crossed]
    return dict(core=[1, line/7, tilt(hp, ap), int(abs(line) in (3,7))],
                offense=[diff[0]], defense=[diff[1]], form=[diff[2], diff[3]],
                situation=[int(r["location"]=="Neutral"), int(line>0), int(line<0),
                           H[4]+A[4], int(r["division"]), (hr-ar)/4,
                           int(hr<7)-int(ar<7), int(hr>=12)-int(ar>=12),
                           int(bool(teams[a]) and teams[a][-1][2]==-1)],
                qb=list(diff[5:]), venue=[int(r["roof"] in ("closed","dome")),
                                          int(not r["roof"]), int(r["turf"]=="grass")],
                movement=move)


def dataset(inputs, scores, sources):
    if set(inputs) != set(scores):
        raise ValueError("schedule mismatch")
    history = defaultdict(lambda: defaultdict(list))
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    for week, games in sorted(weeks.items()):
        year = int(week[:4])
        teams = history[year]
        for g in games:
            r = inputs[g]
            kick, wed = check(r, sources[week])
            now = quote(r["line"], r["hp"], r["ap"])
            early = quote(r["early"], r["ehp"], r["eap"])
            x = features(r, teams, now, early) if now else None
            margin = int(scores[g]["home"])-int(scores[g]["away"])
            yield dict(game=g, season=year, kick=kick, wed=wed, x=x, q=now,
                       margin=margin, cover=margin-now[0] if now else None)
        # All prior scores verified against the next pre-deadline source.
        for g in games:
            _, _, a, h = g.split("_")
            r, score = inputs[g], scores[g]
            home, away = int(score["home"]), int(score["away"])
            at = int(r["location"]=="Home")
            teams[h].append((home, away, at, a, r["hq"]))
            teams[a].append((away, home, -at, h, r["aq"]))


BLOCKS = ("offense", "defense", "form", "situation", "qb", "venue", "movement")


def fit(train, test, blocks, linear=False):
    def matrix(group):
        return np.array([sum((r["x"][k] for k in ("core",)+blocks), []) for r in group])
    rows = [r for r in train if linear or r["cover"]]
    X, Z = matrix(rows), matrix(test)
    ridge = np.diag([0.]+[10.]*(X.shape[1]-1))
    y = np.array([r["cover"] for r in rows])
    if linear:
        delta = Z@np.linalg.solve(X.T@X+ridge, X.T@y)
        return sigmoid(delta/8), delta
    beta = np.zeros(X.shape[1])
    for _ in range(60):
        p = sigmoid(X@beta)
        step = np.linalg.solve(X.T@((p*(1-p))[:,None]*X)+ridge,
                               X.T@(p-(y>0))+ridge@beta)
        beta -= step
        if np.linalg.norm(step)<1e-9:
            return sigmoid(Z@beta)
    raise ArithmeticError("fit")


def replay(data):
    common = [r for r in data if r["x"] and r["x"]["movement"]]
    for year in (2024, 2025, 2026):
        train = [r for r in common if r["season"] < year]
        test = [r for r in common if r["season"] == year]
        preds = {"direct": fit(train,test,())}
        for b in BLOCKS:
            preds[b] = fit(train,test,(b,))
        preds["joint"] = fit(train,test,BLOCKS)
        preds["margin"], delta = fit(train,test,BLOCKS,True)
        preds["ensemble"] = np.mean([preds[k] for k in ("direct","joint","margin")], axis=0)
        lookup = {r["game"]: i for i,r in enumerate(test)}
        for r in data:
            if r["season"] != year:
                continue
            i = lookup.get(r["game"])
            for name, values in preds.items():
                p = float(values[i]) if i is not None else None
                projected = float(delta[i]+r["q"][0]) if i is not None and name=="margin" else None
                for mode in ("full","select"):
                    side = "PASS"
                    if p is not None:
                        if mode=="select":
                            side = candidate(p,*r["q"][1:])
                        elif p != .5:
                            side = "HOME" if p>.5 else "AWAY"
                    yield dict(game=r["game"], model=name, mode=mode, p=p, side=side,
                               projected=projected, status="NO BET")


def fit_disruption(train, test):
    """Inputs must already have independently audited as-of rate blocks."""
    if not all(r.get("x") and len(r["x"].get("disruption",[]))==4 for r in train+test):
        return None
    return fit(train, test, ("disruption",))
