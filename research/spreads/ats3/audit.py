"""Independent offline check. No model, report, or grading code imported."""
import csv
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).parent


def rows(name):
    with (ROOT/name).open() as f:
        return list(csv.DictReader(f))


def implied(h,a):
    def prob(v):
        return 100/(100+v) if v>0 else 1-100/(100-v)
    return 20*(prob(h)/(prob(h)+prob(a))-.5)


def independently_fit(inputs, scores):
    data = {}
    for g,r in inputs.items():
        if not all(r[k] for k in "line hp ap early ehp eap".split()):
            continue
        line,h,a,old,oh,oa = map(float,(r[k] for k in "line hp ap early ehp eap".split()))
        keys = (-7,-3,3,7)
        change = sum(np.sign(line-old) for k in keys if (line-k)*(old-k)<=0)
        x = [1,line/7,implied(h,a),float(line in keys),line-old,
             implied(h,a)-implied(oh,oa),change]
        data[g] = (x,scores[g]-line)
    result = {}
    for year in ("2024","2025","2026"):
        pairs = [(x,float(y>0)) for g,(x,y) in data.items() if g[:4]<year and y]
        X,y = map(np.array,zip(*pairs))
        def loss(b):
            z = X@b
            return (np.logaddexp(0,z).sum()-y@z+5*b[1:]@b[1:],
                    X.T@(expit(z)-y)+10*np.r_[0.,b[1:]])
        opt = minimize(loss,np.zeros(7),method="BFGS",jac=True,tol=1e-8)
        if np.linalg.norm(opt.jac)>1e-5:
            raise ArithmeticError(opt.message)
        result.update({g:expit(x@opt.x) for g,(x,_) in data.items() if g[:4]==year})
    return result


def audit():
    inputs = {r["game"]:r for r in rows("inputs.csv")}
    scores = {r["game"]:int(r["home"])-int(r["away"]) for r in rows("scores.csv")}
    ref = independently_fit(inputs,scores)
    bets = rows("decisions.csv")
    assert len(ref)==749 and len(bets)==len({(r["model"],r["mode"],r["game"]) for r in bets})==16544
    errors = []
    for d in bets:
        g = d["game"]
        r = inputs[g]
        assert d["status"]=="NO BET"
        if g not in ref:
            assert not d["p"] and d["side"]=="PASS" and d["result"]=="pass"
            continue
        p = float(d["p"])
        if d["model"]=="movement":
            errors.append(abs(p-ref[g]))
        home = p>.5
        odds = int(r["hp" if home else "ap"])
        payout = odds/100 if odds>0 else 100/abs(odds)
        prob = max(p,1-p)
        skip = p==.5 or (d["mode"]=="select" and (prob<=.55 or prob*(1+payout)<=1))
        delta = (scores[g]-float(r["line"]))*(1 if home else -1)
        assert d["side"]==("PASS" if skip else "HOME" if home else "AWAY")
        assert d["result"]==("pass" if skip else "push" if not delta else "win" if delta>0 else "loss")
        assert abs(float(d["units"])-(0 if skip or not delta else payout if delta>0 else -1))<1e-9
    assert len(errors)==1498 and max(errors)<1e-7
    print("Independent BFGS refit",len(ref),"max absolute probability difference",max(errors))
    print("Validated",len(bets),"decisions including passes")
    legacy = {r["game"]:r for r in rows("../history.csv") if r["game"][:4]>"2023"}
    assert all(scores[g]==float(r["final_margin"]) for g,r in legacy.items())
    print("Legacy IDs",len(legacy),"shared eligible",len(ref.keys() & legacy.keys()),
          "different lines",sum(float(inputs[g]["line"])!=-float(r["home_handicap"]) for g,r in legacy.items()))
    # Fixed sides only, no cross-era refitting or claim of as-of eligibility.
    old = {r["game"] for r in rows("../replay.csv") if r["method"]=="ATS selective" and r["side"]!="PASS"}
    new = {d["game"] for d in bets if d["model"]=="movement" and d["mode"]=="select" and d["side"]!="PASS"}
    print("Legacy selective and movement selective intersection",len(old & new))


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    audit()
