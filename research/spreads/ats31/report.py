"""Retrospective paired analysis only."""
from collections import defaultdict
from statistics import mean
from ats3.models import quote, utc
from ats3.report import grade, stats, buckets
from .extract import write
from .models import build, replay, index, PILOTS


def mark(r, late, manifest):
    if not late or r["side"]=="PASS":
        return None
    g = r["game"]
    if late["game"]!=g or late["source"] not in (g[:7]+"_sun",g[:7]+"_late"):
        raise ValueError("identity")
    age = (utc(r["kick"])-utc(manifest[late["source"]]["time"])).total_seconds()
    if not 0<age<=2700:
        raise ValueError("outside window")
    q = quote(late["line"],late["hp"],late["ap"])
    if not q:
        return None
    return r["handicap"] + (q[0] if r["side"]=="HOME" else -q[0])


def summary(rows):
    observed = [d["proxy"] for d in rows if d["proxy"] is not None]
    return dict(**stats(rows),eligible=sum(r["p"] is not None for r in rows),
                proxy_n=len(observed),mean_points=round(mean(observed),5) if observed else None,
                positive=sum(v>0 for v in observed),flat=sum(v==0 for v in observed),
                negative=sum(v<0 for v in observed))


def run():
    data = build()
    byid = {r["game"]:r for r in data}
    rows = [grade(d,byid[d["game"]]) for d in replay(data)]
    late,manifest = index("pregame"),index("manifest","key")
    groups = defaultdict(list)
    models = defaultdict(dict)
    for d in rows:
        name,mode,g = d["model"],d["mode"],d["game"]
        d["proxy"] = mark(d,late.get(g),manifest)
        if d["p"] is None and byid[g]["x"] and byid[g]["x"]["movement"]:
            d["reason"] = "outside pilot" if name in PILOTS else "missing Monday"
        models[name,mode][g] = d
        for b in buckets(d):
            groups[name,mode,b].append(d)
    write("decisions",rows)
    write("metrics",[dict(model=m,mode=v,split=b,**summary(ds)) for (m,v,b),ds in groups.items()])
    comparisons = []
    for (name,mode),group in models.items():
        base = models["movement",mode]
        ids = [g for g in group if group[g]["p"] is not None and base[g]["p"] is not None]
        for label,subset in [("eligible",ids),("both",[g for g in ids if
                             "PASS" not in (group[g]["side"],base[g]["side"])])]:
            for model in ("movement",name):
                comparisons.append(dict(candidate=name,mode=mode,subset=label,model=model,
                                        **summary([models[model,mode][g] for g in subset])))
    write("paired",comparisons)


if __name__=="__main__":
    run()
