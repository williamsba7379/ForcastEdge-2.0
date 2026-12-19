"""Retrospective diagnostics only. Historical quotes have no capture times."""
import csv
import math
from pathlib import Path
from statistics import mean

import spread
from .quotes import candidate


def games(rows):
    for year in sorted({r["season"] for r in rows})[1:]:
        beta = spread.fit(rows, year)
        for r in rows:
            if r["season"] != year:
                continue
            p, picks = spread.predict(r, beta)
            picks["ATS 2 price"] = candidate(p, r["home_price"], r["away_price"])
            yield r, p, picks


def stats(group, method):
    grades = [spread.grade(r, picks[method]) for r, _, picks in group]
    w, l, pushes, passes = [sum(result == k for result, _ in grades)
                            for k in ("win", "loss", "push", "pass")]
    n = w+l
    low = high = rate = ""
    if n:
        z = 1.96
        center = (w+z*z/2)/(n+z*z)
        radius = z*math.sqrt(w*l/n+z*z/4)/(n+z*z)
        rate, low, high = [round(100*x, 2) for x in (w/n, center-radius, center+radius)]
    return dict(w=w, l=l, push=pushes, passed=passes, pct=rate, low95=low, high95=high,
                units=round(sum(u for _, u in grades), 2),
                **{f"units_{a}": round(w*100/a-l, 2) for a in (105,110,115,120,125)})


def breakdown(data):
    for year in ["all"] + sorted({r["season"] for r, _, _ in data}):
        group = [g for g in data if year in ("all", g[0]["season"])]
        selected = [g for g in group if g[2]["ATS 2 price"] != "PASS"]
        for method in group[0][2]:
            yield dict(season=year, sample="full", method=method, **stats(group, method))
        for method in ("B margin", "ATS selective", "ATS 2 price"):
            yield dict(season=year, sample="selected", method=method, **stats(selected, method))
        def handicap(g):
            return g[0]["home_handicap"] * (1 if g[2]["ATS 2 price"] == "HOME" else -1)
        for name, check in (("favorite", lambda h: h < 0), ("dog", lambda h: h > 0),
                            ("even", lambda h: h == 0), ("key", lambda h: abs(h) in (3,7)),
                            ("other", lambda h: abs(h) not in (3,7))):
            subset = [g for g in selected if check(handicap(g))]
            yield dict(season=year, sample=name, method="ATS 2 price", **stats(subset, "ATS 2 price"))


def calibration(data):
    for year in ["all"] + sorted({r["season"] for r, _, _ in data}):
        for label in ("all", "away", "middle", "home"):
            pairs = []
            for r, p, picks in data:
                if year not in ("all", r["season"]):
                    continue
                bucket = "home" if p > .55 else "away" if p < .45 else "middle"
                margin = r["final_margin"] + r["home_handicap"]
                if margin and label in ("all", bucket):
                    pairs.append((p, int(margin > 0)))
            def avg(values):
                return round(mean(values), 5) if pairs else ""
            yield dict(season=year, band=label, n=len(pairs),
                       predicted_home=avg(p for p, y in pairs), observed_home=avg(y for p, y in pairs),
                       brier=avg((p-y)**2 for p, y in pairs))


if __name__ == "__main__":
    data = list(games(spread.load()))
    for name, function in (("results", breakdown), ("calibration", calibration)):
        rows = list(function(data))
        with Path(__file__).with_name(name+".csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, rows[0].keys(), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
