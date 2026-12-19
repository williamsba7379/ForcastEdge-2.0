"""ATS 3.2 retrospective report. Generates metrics, paired comparisons and local decisions."""
from collections import defaultdict
from pathlib import Path

from ats3.report import grade, stats, buckets
from ats31.models import build, index
from .models import replay, load_features, MODELS

ROOT = Path(__file__).parent


def write(name, rows):
    import csv
    with (ROOT / (name + ".csv")).open("w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def run(features_path=None):
    data = build()
    lookup = {r["game"]: r for r in data}
    rows = [grade(d, lookup[d["game"]])
            for d in replay(data, load_features(features_path))]
    groups = defaultdict(list)
    models = defaultdict(dict)
    for d in rows:
        name, mode, g = d["model"], d["mode"], d["game"]
        models[name, mode][g] = d
        for b in buckets(d):
            groups[name, mode, b].append(d)
    write("decisions", rows)
    write("metrics", [dict(model=m, mode=v, split=b, **stats(ds))
                      for (m, v, b), ds in sorted(groups.items())])
    comparisons = []
    for name in MODELS:
        if name == "movement":
            continue
        for mode in ("full", "select"):
            group = models[name, mode]
            base = models["movement", mode]
            ids = [g for g in group if group[g]["p"] is not None and base[g]["p"] is not None]
            for label, subset in [("eligible", ids), ("both", [g for g in ids if
                                 "PASS" not in (group[g]["side"], base[g]["side"])])]:
                for model in ("movement", name):
                    comparisons.append(dict(candidate=name, mode=mode, subset=label,
                                            model=model,
                                            **stats([models[model, mode][g] for g in subset])))
    write("paired", comparisons)
    return rows


if __name__ == "__main__":
    run()
