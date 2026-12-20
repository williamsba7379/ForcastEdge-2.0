"""ATS 3.3 retrospective report: metrics, matched comparisons, bootstrap,
multiplicity corrections, calibration tables and locked benchmark checks.
All outputs are exploratory and status is NO BET.
"""
import csv
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from ats3.report import buckets, grade, stats
from ats31.models import build as build_base, replay as replay_path
from ats33.models import (MODELS, T4_MODELS, load_features, run_replay)

ROOT = Path(__file__).parent
SEED = 330
DRAWS = 20000


def write_csv(name, rows, fields=None):
    if not rows:
        raise ValueError("empty table " + name)
    fields = fields or list(rows[0].keys())
    with (ROOT / name).open("w", newline="") as f:
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def _ece(confs, wins, bins=5):
    if not confs:
        return None
    order = np.argsort(np.asarray(confs))
    confs = np.asarray(confs)[order]
    wins = np.asarray(wins)[order]
    chunks = np.array_split(np.arange(len(confs)), min(bins, len(confs)))
    ece = 0.0
    for idx in chunks:
        if not len(idx):
            continue
        ece += (len(idx) / len(confs)) * abs(confs[idx].mean() - wins[idx].mean())
    return float(ece)


def build_bootstrap(rows):
    lookup_mode = defaultdict(dict)
    for r in rows:
        lookup_mode[r["model"], r["mode"]][r["game"]] = r
    out = []
    for cand in MODELS:
        if cand == "movement":
            continue
        for mode in ("full", "select"):
            group = lookup_mode[cand, mode]
            base = lookup_mode["movement", mode]
            ids = sorted(g for g in group
                         if group[g].get("p") is not None
                         and base[g].get("p") is not None)
            weeks = defaultdict(lambda: [0.0, 0.0, 0])
            obs_du = 0.0
            obs_brier = 0.0
            obs_dec = 0
            for g in ids:
                a, b = group[g], base[g]
                du = float(a["units"]) - float(b["units"])
                obs_du += du
                weeks[g[:7]][0] += du
                cover = a["cover"]
                if cover is not None and cover != 0:
                    y = 1 if cover > 0 else 0
                    diff = (float(a["p"]) - y) ** 2 - (float(b["p"]) - y) ** 2
                    weeks[g[:7]][1] += diff
                    weeks[g[:7]][2] += 1
                    obs_brier += diff
                    obs_dec += 1
            seasons = defaultdict(list)
            for wk, vals in weeks.items():
                seasons[wk[:4]].append(vals)
            rng = np.random.default_rng(SEED)
            acc = np.zeros((DRAWS, 3))
            for season, arr in sorted(seasons.items()):
                if not arr:
                    continue
                arr = np.asarray(arr, dtype=float)
                idx = rng.integers(len(arr), size=(DRAWS, len(arr)))
                acc += arr[idx].sum(axis=1)
            u = acc[:, 0]
            denom = acc[:, 2]
            br = np.divide(acc[:, 1], denom, out=np.full(DRAWS, np.nan), where=denom > 0)
            out.append(dict(
                candidate=cand, mode=mode, matched_games=len(ids),
                matched_weeks=len(weeks),
                delta_units_observed=round(obs_du, 6),
                units_ci_low=round(float(np.percentile(u, 2.5)), 6),
                units_ci_high=round(float(np.percentile(u, 97.5)), 6),
                p_delta_units_le_0=float((u <= 0).mean()),
                delta_brier_observed=(round(obs_brier / obs_dec, 8) if obs_dec else ""),
                brier_ci_low=(round(float(np.nanpercentile(br, 2.5)), 8) if obs_dec else ""),
                brier_ci_high=(round(float(np.nanpercentile(br, 97.5)), 8) if obs_dec else ""),
                draws=DRAWS, seed=SEED,
            ))
    return out


def build_multiplicity(data, rows):
    games = []
    covers = []
    for r in data:
        if r["season"] < 2024:
            continue
        if r.get("q") is None:
            continue
        games.append(r["game"])
        covers.append(float(r["cover"]))
    games = np.array(games)
    covers = np.asarray(covers, dtype=float)
    idx = {g: i for i, g in enumerate(games)}
    q_by_game = {r["game"]: r["q"] for r in data if r["season"] >= 2024}
    cells = [(m, mode) for m in MODELS for mode in ("full", "select")]
    signs = np.zeros((len(cells), len(games)))
    payouts = np.zeros((len(cells), len(games)))
    active = np.zeros((len(cells), len(games)), dtype=bool)
    obs = np.zeros(len(cells))
    rows_by = {(r["model"], r["mode"], r["game"]): r for r in rows}
    for ci, (m, mode) in enumerate(cells):
        tot = 0.0
        for g in games:
            r = rows_by[m, mode, g]
            if r["side"] == "PASS" or r.get("p") is None:
                continue
            q = q_by_game.get(g)
            if q is None:
                continue
            _, hp, ap = q
            home = r["side"] == "HOME"
            price = hp if home else ap
            pay = 100.0 / abs(price) if price < 0 else price / 100.0
            signs[ci, idx[g]] = 1.0 if home else -1.0
            payouts[ci, idx[g]] = pay
            active[ci, idx[g]] = True
            tot += float(r["units"])
        obs[ci] = round(tot, 10)
    seasons = np.array([g[:4] for g in games])
    season_idx = [np.where(seasons == y)[0] for y in ("2024", "2025", "2026")]
    rng = np.random.default_rng(SEED)
    null = np.zeros((DRAWS, len(cells)))
    for it in range(DRAWS):
        cov = covers.copy()
        for arr in season_idx:
            cov[arr] = covers[rng.permutation(arr)]
        delta = cov[None, :] * signs
        val = np.where(active, np.where(delta == 0, 0.0,
                                       np.where(delta > 0, payouts, -1.0)), 0.0)
        null[it] = val.sum(axis=1)
    p_raw = np.array([float((null[:, ci] >= obs[ci] - 1e-9).mean())
                      for ci in range(len(cells))])
    chall_idx = [i for i, c in enumerate(cells) if c[0] != "movement"]
    raw_ch = p_raw[chall_idx]
    order = np.argsort(raw_ch)
    m = len(raw_ch)
    holm = np.empty(m)
    running = 0.0
    for rank, pos in enumerate(order):
        running = max(running, (m - rank) * raw_ch[pos])
        holm[pos] = min(1.0, running)
    bh = np.empty(m)
    running = 1.0
    for rank in range(m - 1, -1, -1):
        pos = order[rank]
        running = min(running, (m / (rank + 1)) * raw_ch[pos])
        bh[pos] = min(1.0, running)
    rows_out = []
    for i, (model, mode) in enumerate(cells):
        fam = "challenger" if model != "movement" else "baseline"
        row = dict(model=model, mode=mode, family=fam,
                   observed_units=round(float(obs[i]), 6),
                   p_raw=round(float(p_raw[i]), 6))
        if fam == "challenger":
            j = chall_idx.index(i)
            row["p_holm"] = round(float(holm[j]), 6)
            row["p_bh"] = round(float(bh[j]), 6)
        else:
            row["p_holm"] = ""
            row["p_bh"] = ""
        rows_out.append(row)
    null_ch_max = null[:, chall_idx].max(axis=1)
    null_all_max = null.max(axis=1)
    summary = dict(
        permutations=DRAWS, seed=SEED, cells=len(cells),
        challenger_cells=len(chall_idx), games=len(games),
        max_stat_challenger_observed=round(float(obs[chall_idx].max()), 6),
        max_stat_challenger_p=float((null_ch_max >= obs[chall_idx].max() - 1e-9).mean()),
        max_stat_all_cells_observed=round(float(obs.max()), 6),
        max_stat_all_cells_p=float((null_all_max >= obs.max() - 1e-9).mean()),
        null_max_challenger_median=round(float(np.median(null_ch_max)), 6),
        null_max_challenger_p95=round(float(np.percentile(null_ch_max, 95)), 6),
        holm_min=round(float(holm.min()), 6),
        bh_min=round(float(bh.min()), 6),
    )
    return rows_out, summary


def build_calibration(rows):
    out = []
    groups = defaultdict(list)
    for r in rows:
        if r["side"] != "PASS" and r.get("confidence") is not None:
            groups[r["model"], r["mode"]].append(r)
    for (model, mode), group in sorted(groups.items()):
        decided = [r for r in group if r["result"] in ("win", "loss")]
        confs = [float(r["confidence"]) for r in decided]
        wins = [1.0 if r["result"] == "win" else 0.0 for r in decided]
        out.append(dict(
            model=model, mode=mode, picks=len(group), decided=len(decided),
            mean_confidence=(round(float(np.mean(confs)), 6) if confs else ""),
            observed_win_rate=(round(float(np.mean(wins)), 6) if wins else ""),
            ece_5bin=(round(_ece(confs, wins), 6) if confs else ""),
            brier=round(float(np.mean((np.asarray(confs) - np.asarray(wins)) ** 2)), 6)
            if confs else "",
        ))
    return out


def benchmark_check(data, lookup):
    path_rows = [grade(d, lookup[d["game"]]) for d in replay_path(data)]
    checks = {}
    committed = list(csv.DictReader((ROOT.parent / "ats31/metrics.csv").open()))
    for model in ("movement", "path"):
        for mode in ("full", "select"):
            got = stats([r for r in path_rows if r["model"] == model and r["mode"] == mode])
            ref = next(r for r in committed
                       if r["model"] == model and r["mode"] == mode and r["split"] == "all")
            checks[f"{model}|{mode}"] = dict(
                picks=got["picks"], W=got["W"], L=got["L"], push=got["push"],
                units=got["units"], brier=got["brier"],
                committed_picks=int(ref["picks"]), committed_units=float(ref["units"]),
                committed_brier=float(ref["brier"]),
                exact=(int(ref["picks"]) == got["picks"]
                       and abs(float(ref["units"]) - got["units"]) < 1e-6
                       and abs(float(ref["brier"]) - got["brier"]) < 1e-6),
            )
    return checks


def run():
    data = build_base()
    features = load_features()
    lookup = {r["game"]: r for r in data}
    decisions, nested = run_replay(data, features)
    rows = [grade(d, lookup[d["game"]]) for d in decisions]
    write_csv("decisions.csv", rows)
    # Carry cover for the paired bootstrap only; decisions.csv keeps the locked schema.
    for r in rows:
        r["cover"] = lookup[r["game"]]["cover"]
    groups = defaultdict(list)
    for d in rows:
        for b in buckets(d):
            groups[d["model"], d["mode"], b].append(d)
    metrics = [dict(model=m, mode=mode, split=split, **stats(ds))
               for (m, mode, split), ds in sorted(groups.items())]
    write_csv("metrics.csv", metrics)
    paired = []
    by_model = defaultdict(dict)
    for d in rows:
        by_model[d["model"], d["mode"]][d["game"]] = d
    for name in MODELS:
        if name == "movement":
            continue
        for mode in ("full", "select"):
            group = by_model[name, mode]
            base = by_model["movement", mode]
            ids = [g for g in group if group[g]["p"] is not None
                   and base[g]["p"] is not None]
            for label, subset in [("eligible", ids),
                                  ("both", [g for g in ids
                                            if "PASS" not in (group[g]["side"],
                                                              base[g]["side"])])]:
                for model in ("movement", name):
                    paired.append(dict(candidate=name, mode=mode, subset=label,
                                       model=model,
                                       **stats([by_model[model, mode][g] for g in subset])))
    write_csv("paired.csv", paired)
    write_csv("nested_selection.csv", nested)
    # Bootstrap needs cover on rows; write without internal cover column later by filtering.
    boot = build_bootstrap(rows)
    write_csv("bootstrap.csv", boot)
    mult, mult_summary = build_multiplicity(data, rows)
    write_csv("multiplicity.csv", mult)
    (ROOT / "multiplicity_summary.json").write_text(
        json.dumps(mult_summary, indent=2, sort_keys=True) + "\n")
    write_csv("calibration.csv", build_calibration(rows))
    checks = benchmark_check(data, lookup)
    (ROOT / "benchmark_check.json").write_text(
        json.dumps(checks, indent=2, sort_keys=True) + "\n")
    # Remove internal cover before saving decisions: grade rows were written before adding cover.
    # (decisions.csv above was written before r["cover"] was appended.)
    summary = dict(
        decisions=len(decisions), nested_rows=len(nested),
        models=list(MODELS), t4_models=list(T4_MODELS),
        bootstrap_rows=len(boot), multiplicity=mult_summary,
        benchmark_exact=all(v["exact"] for v in checks.values()),
    )
    (ROOT / "report_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return summary


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, sort_keys=True))
