"""Paired, identical-game comparisons. Legacy sides remain retrospective only."""
import csv
from collections import defaultdict

from .models import ROOT, dataset, read
from .report import grade, save, stats


def run():
    lookup = {r["game"]:r for r in dataset(read("inputs"),read("scores"),read("sources","week"))}
    with (ROOT/"decisions.csv").open() as f:
        new = list(csv.DictReader(f))
    with (ROOT.parent/"replay.csv").open() as f:
        old = list(csv.DictReader(f))
    methods = defaultdict(dict)
    subsets = defaultdict(set)
    for r in old:
        g = r["game"]
        if not lookup[g]["x"]["movement"]:
            continue
        subsets["legacy eligible"].add(g)
        if r["side"]!="PASS":
            if r["method"]=="ATS selective":
                subsets["legacy 1 selective = 2 price"].add(g)
            methods[r["method"]][g] = r["side"]
    for r in new:
        if r["side"]=="PASS":
            continue
        if r["mode"]=="full":
            methods[r["model"]][r["game"]] = r["side"]
        elif r["model"]=="movement":
            subsets["movement in legacy eligible"].add(r["game"])
    subsets["movement in legacy eligible"] &= subsets["legacy eligible"]
    subsets["both selected"] = subsets["movement in legacy eligible"] & subsets["legacy 1 selective = 2 price"]
    results = []
    for subset,ids in subsets.items():
        for name,picks in methods.items():
            # Regrade fixed directions only. No probability comparison across different lines.
            rows = [grade(dict(game=g,side=picks.get(g,"PASS"),p=.5),lookup[g]) for g in sorted(ids)]
            out = stats(rows)
            for key in ("expected","brier","clv"):
                del out[key]
            results.append(dict(subset=subset,model=name,**out))
    save("legacy_sensitivity",results)


if __name__=="__main__":
    run()
