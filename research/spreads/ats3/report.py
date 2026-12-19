"""Reproduce NO BET diagnostic tables from research/spreads."""
import csv
from collections import defaultdict
from math import sqrt
from statistics import mean

import spread
from .models import ROOT, dataset, read, replay


def grade(d, r):
    side, p = d["side"], d["p"]
    row = dict(d, season=r["season"], kick=r["kick"].isoformat(),
               sample="Wednesday" if r["wed"] else "Tuesday",
               reason="missing pair" if p is None else "threshold/price" if side=="PASS" else "",
               result="pass", units=0, price=None, handicap=None, confidence=None)
    if side != "PASS":
        line,h,a = r["q"]
        result,u = spread.grade(dict(home_handicap=-line, home_price=h, away_price=a,
                                     final_margin=r["margin"]),side)
        row.update(result=result, units=u, price=h if side=="HOME" else a,
                   handicap=-line if side=="HOME" else line,
                   confidence=p if side=="HOME" else 1-p)
    return row


def stats(rows):
    rows = sorted(rows,key=lambda d:(d["kick"],d["game"]))
    picks = [r for r in rows if r["side"]!="PASS"]
    w,l,t = [sum(r["result"]==v for r in picks) for v in ("win","loss","push")]
    n, k = w+l, len(picks)
    total = peak = dd = streak = worst = 0
    for r in picks:
        total += r["units"]
        peak = max(peak,total)
        dd = max(dd,peak-total)
        if r["result"]!="push":
            streak = streak+1 if r["result"]=="loss" else 0
            worst = max(streak,worst)
    lo = hi = pct = None
    if n:
        z = 1.96
        center = (w+z*z/2)/(n+z*z)
        radius = z*sqrt(w*l/n+z*z/4)/(n+z*z)
        pct,lo,hi = [round(100*x,2) for x in (w/n,center-radius,center+radius)]
    decided = [r for r in picks if r["result"]!="push"]
    return dict(games=len(rows),picks=k,coverage=round(100*k/len(rows),2) if rows else None,
                W=w,L=l,push=t,passes=len(rows)-k,pct=pct,low95=lo,high95=hi,
                avg_price=round(mean(r["price"] for r in picks),2) if k else None,
                units=round(total,3),roi=round(100*total/k,2) if k else None,
                drawdown=round(dd,3),streak=worst,
                expected=round(mean(r["confidence"] for r in decided),5) if n else None,
                brier=round(mean((r["confidence"]-int(r["result"]=="win"))**2
                                 for r in decided),6) if n else None,clv="NA")


def buckets(r):
    yield "all"
    yield str(r["season"])
    yield r["sample"]
    if r["side"]=="PASS":
        return
    h, c = r["handicap"], r["confidence"]
    yield r["side"]
    yield "favorite" if h<0 else "dog" if h>0 else "even"
    yield "key" if abs(h) in (3,7) else "other"
    yield "spread<3" if abs(h)<3 else "spread3-7" if abs(h)<=7 else "spread>7"
    yield "p<=55" if c<=.55 else "55<p<=60" if c<=.6 else "p>60"


def tables(rows):
    groups = defaultdict(list)
    shared = {r["game"] for r in rows if r["model"]=="ensemble" and
              r["mode"]=="select" and r["side"]!="PASS"}
    movement = {r["game"] for r in rows if r["model"]=="movement" and
                r["mode"]=="select" and r["side"]!="PASS"}
    for r in rows:
        for b in buckets(r):
            groups[r["model"],r["mode"],b].append(r)
        if r["game"] in movement and r["mode"]=="full":
            groups[r["model"],r["mode"],"movement picks"].append(r)
        if r["game"] in shared and r["mode"]=="full":
            groups[r["model"],r["mode"],"ensemble picks"].append(r)
    for (model,mode,b), group in groups.items():
        yield dict(model=model,mode=mode,split=b,**stats(group))


def save(name, rows):
    with (ROOT/(name+".csv")).open("w") as f:
        w = csv.DictWriter(f, list(rows[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run():
    data = list(dataset(read("inputs"),read("scores"),read("sources","week")))
    lookup = {r["game"]:r for r in data}
    rows = [grade(d,lookup[d["game"]]) for d in replay(data)]
    save("metrics",list(tables(rows)))
    save("decisions",rows)
    return rows


if __name__=="__main__":
    run()
