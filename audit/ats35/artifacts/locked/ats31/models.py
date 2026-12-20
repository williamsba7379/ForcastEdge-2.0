"""Predeclared market challengers. No later quotes or final scores in feature construction."""
import csv
from datetime import timedelta
from math import exp, log
from pathlib import Path

import numpy as np
from ats2.quotes import candidate, utc
from ats3.models import read, check, quote, tilt, dataset, fit

ROOT = Path(__file__).parent
RUSH = {"CHI","WAS","DEN","LV","CIN"}
PASS = {"DEN","PHI","KC","BAL","BUF"}
RUN = {"CHI","KC","WAS","BAL","DEN"}


def index(name,key="game"):
    with (ROOT/(name+".csv")).open() as f:
        rows = list(csv.DictReader(f))
    d = {r[key]:r for r in rows}
    if len(rows)!=len(d):
        raise ValueError("duplicate "+name)
    return d


def blocks(r, m, src, stamp):
    if m["source"]!=r["game"][:7]+"_mon" or r["game"]!=m["game"]:
        raise ValueError("Monday identity")
    check(r,src)
    age = utc(src["early_time"])-utc(stamp)
    if not timedelta(0)<age<timedelta(hours=36):
        raise ValueError("Monday cutoff")
    line,h,a = quote(r["line"],r["hp"],r["ap"])
    old,oh,oa = quote(r["early"],r["ehp"],r["eap"])
    first = quote(m["line"],m["hp"],m["ap"])
    shift = line-old
    juice = tilt(h,a)-tilt(oh,oa)
    def qb(k):
        before, after = m[k],r[k]
        return np.array([int(bool(before and after and before!=after)),
                         int(bool(before) and not after), int(bool(after) and not before),
                         int(not after)])
    ans = dict(qbnews=list(qb("hq")-qb("aq")),lineonly=[shift],priceonly=[juice],
               interaction=[shift*int(abs(line) in (3,7)),juice*int(shift==0),
                            shift*int(shift*juice>0)])
    if first:
        initial,ih,ia = first
        lead = old-initial
        prev = tilt(oh,oa)-tilt(ih,ia)
        ans.update(path=[lead,prev],reversal=[np.sign(shift)*int(lead*shift<0),
                   np.sign(shift)*int(lead*shift>0),np.sign(juice)*int(prev*juice<0)])
    return ans


SPECS = dict(movement=("movement",),lineonly=("lineonly",),priceonly=("priceonly",),
             interaction=("movement","interaction"),qbnews=("movement","qbnews"),
             continuity=("movement","qbnews","qb"),path=("movement","path"),
             reversal=("movement","reversal"),combined=("movement","path","reversal","qbnews"))
PILOTS = ("rush","blocking","trenches")


def stress(g, model, p):
    year, week, away, home = g.split("_")
    if year!="2024" or int(week)<(3 if model=="rush" else 13):
        return None
    def diff(group):
        return int(home in group)-int(away in group)
    d = diff(RUSH)
    o = (diff(PASS)+diff(RUN))/2
    signal = {"rush":d,"blocking":o,"trenches":(d+o)/2}[model]
    return 1/(1+exp(-(log(p/(1-p))+.10*signal)))


def build():
    i, s, t = read("inputs"),read("scores"),read("sources","week")
    mon, manifest = index("monday"),index("manifest","key")
    data = list(dataset(i,s,t))
    for r in data:
        g = r["game"]
        if r["x"] and r["x"]["movement"]:
            m = mon[g]
            r["x"].update(blocks(i[g],m,t[g[:7]],manifest[m["source"]]["time"]))
    return data


def replay(data):
    for year in (2024,2025,2026):
        games = [r for r in data if r["season"]==year]
        predictions = {}
        for name,spec in SPECS.items():
            valid = [r for r in data if r["x"] and r["x"]["movement"] and all(k in r["x"] for k in spec)]
            train = [r for r in valid if r["season"]<year]
            test = [r for r in valid if r["season"]==year]
            predictions[name] = {r["game"]:float(p) for r,p in zip(test,fit(train,test,spec))}
        for r in games:
            g = r["game"]
            probs = {name:values.get(g) for name,values in predictions.items()}
            for name in PILOTS:
                probs[name] = stress(g,name,probs["movement"]) if probs["movement"] is not None else None
            for name,p in probs.items():
                for mode in ("full","select"):
                    side = "PASS"
                    if p is not None:
                        if mode=="select":
                            side = candidate(p,*r["q"][1:])
                        elif p!=.5:
                            side = "HOME" if p>.5 else "AWAY"
                    yield dict(game=g,model=name,mode=mode,p=p,side=side,status="NO BET")
