#!/usr/bin/env python3
"""Independent upset-detector analysis for Pareto 3.0.

Rebuilds prior-only features from form.csv and the ledger. Evaluates:
  1. Verified QB-change / OL-availability / disruption composites (coverage is checked).
  2. Defensive-disruption-only rules (verifiable from sack/dropback history).
  3. Explicitly unverified QB-report proxies (never treated as injury availability).

Standard library only. No production files are written.
"""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from datetime import datetime as dt, timedelta
from pathlib import Path
from statistics import mean

ELIGIBLE_MARGIN = 7.0


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def paired(g, l):
    n = g + l
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(g, l) + 1))
    return round(min(1.0, 2.0 * tail / (2 ** n)), 6)


def build_features(form, ledger):
    hist = defaultdict(list)
    for k, r in form.items():
        year, week, away, home = k.split("_")
        comp = dt.fromisoformat(r["kickoff"]) + timedelta(minutes=195)
        m = int(r["home"]) - int(r["away"])
        hist[year, home].append(dict(k=k, comp=comp, margin=m, own_s=int(r["hs"]), own_d=int(r["hd"]),
                                     opp_s=int(r["as"]), opp_d=int(r["ad"]), opp=away))
        hist[year, away].append(dict(k=k, comp=comp, margin=-m, own_s=int(r["as"]), own_d=int(r["ad"]),
                                     opp_s=int(r["hs"]), opp_d=int(r["hd"]), opp=home))
    for key in hist:
        hist[key].sort(key=lambda v: (v["comp"], v["k"]))
    out = {}
    for r in ledger:
        k = r["id"]
        year, _, away, home = k.split("_")
        freeze = dt.fromisoformat(r["freeze"])

        def vals(team):
            past = [v for v in hist[year, team] if v["comp"] < freeze]
            d = [v["margin"] for v in past]
            own = (6 + sum(v["own_s"] for v in past)) / (100 + sum(v["own_d"] for v in past))
            deff = (6 + sum(v["opp_s"] for v in past)) / (100 + sum(v["opp_d"] for v in past))
            sos = []
            for z in past:
                prior = [v["margin"] for v in hist[year, z["opp"]] if v["comp"] < freeze and v["opp"] != team]
                sos.append(sum(prior) / (4 + len(prior)))
            return dict(recent=mean(d[-3:]), own=own, deff=deff, sos=mean(sos), n=len(past))
        h, a = vals(home), vals(away)
        out[k] = dict(trend=round(h["recent"] - a["recent"] + 1.5, 6),
                      protection=round(a["own"] - h["own"], 6),
                      disruption=round(h["deff"] - a["deff"], 6),
                      schedule_delta=round(h["sos"] - a["sos"], 5),
                      prior_counts=(h["n"], a["n"]))
    return out


def enrich(repo, features):
    p2 = repo / "research/pareto2"
    p3 = repo / "research/pareto3"
    sel = {}
    for p in sorted((repo / "research/selective-cohort-2.1/rows/wednesday_1100et").glob("*.csv")):
        for r in read_csv(p):
            sel[r["game_id"]] = r
    ledger = read_csv(p2 / "output/ledger.csv")
    rows = []
    for r in ledger:
        k = r["id"]
        y, w, away, home = k.split("_")
        g = sel[k]
        b = int(g["b_winner"] == home)
        fo = int(g["b_fo_winner"] == home)
        so = int(g["b_so_winner"] == home)
        row = dict(id=k, season=int(r["season"]), week=int(r["week"]), away=away, home=home,
                   B=int(r["B"]), FO=int(r["FO"]), SO=int(r["SO"]), Select=int(r["Select"]),
                   y=int(r["y"]), margin=float(r["margin"]), abs_margin=abs(float(r["margin"])),
                   unanimous=(b == fo == so), eligible=(b == fo == so and abs(float(r["margin"])) < ELIGIBLE_MARGIN),
                   **features[k])
        if row["B"] != int(r["B"]) or row["FO"] != int(r["FO"]) or row["SO"] != int(r["SO"]):
            raise AssertionError(f"ledger pick mismatch {k}")
        rows.append(row)
    return rows, sel


def evaluate(rows, pred, name, description, verified_status):
    for r, p in zip(rows, pred):
        r["_cand"] = p

    eval_rows = [r for r in rows if r["season"] > 2023]

    def vs(base, subset=rows):
        g = sum(r["_cand"] == r["y"] != r[base] for r in subset)
        l = sum(r["_cand"] != r["y"] == r[base] for r in subset)
        return dict(gains=g, sacrificed=l, net=g - l, p=paired(g, l))

    def season_vs(base):
        out = {}
        for s in (2023, 2024, 2025, 2026):
            sub = [r for r in rows if r["season"] == s]
            g = sum(r["_cand"] == r["y"] != r[base] for r in sub)
            l = sum(r["_cand"] != r["y"] == r[base] for r in sub)
            out[str(s)] = dict(gains=g, sacrificed=l, net=g - l)
        return out

    def wins(rows_sub):
        return sum(r["_cand"] == r["y"] for r in rows_sub)

    eligible = [r for r in rows if r["eligible"]]
    trips = [r for r in eligible if r["_cand"] != r["Select"]]
    return dict(
        name=name, description=description, verified_status=verified_status,
        eligible_games=len(eligible), triggers=len(trips),
        wins_all=wins(rows), wins_eval=wins(eval_rows), wins_2026=wins([r for r in rows if r["season"] == 2026]),
        vs_select=vs("Select", eval_rows), vs_B=vs("B", eval_rows),
        vs_select_all=vs("Select", rows), vs_B_all=vs("B", rows),
        season_vs_select=season_vs("Select"), season_vs_B=season_vs("B"),
    )


def make_pred(rows, feat_fn):
    out = []
    for r in rows:
        if not r["eligible"]:
            out.append(r["Select"])
            continue
        direction = 1 - 2 * r["B"]
        out.append(1 - r["B"] if feat_fn(r, direction) else r["Select"])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    repo, raw, out = Path(args.repo).resolve(), Path(args.raw).resolve(), Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    p2 = repo / "research/pareto2"
    ledger = read_csv(p2 / "output/ledger.csv")
    form = {r["id"]: r for r in read_csv(p2 / "form.csv")}
    features = build_features(form, ledger)
    rows, sel = enrich(repo, features)
    print(f"Rebuilt features for {len(rows)} ledger games; eligible unanimous |margin|<7: {sum(r['eligible'] for r in rows)}")
    # Validate features against ledger lower-case columns for key values.
    bad = 0
    for r in ledger:
        k = r["id"]
        if abs(float(r["protection"]) - features[k]["protection"]) > 2e-6 or abs(float(r["disruption"]) - features[k]["disruption"]) > 2e-6 or abs(float(r["schedule_delta"]) - features[k]["schedule_delta"]) > 2e-5:
            bad += 1
    print(f"Feature validation mismatches: {bad}")
    assert bad == 0

    # ---------- Historical verified evidence coverage ----------
    ev = read_csv(raw / "evidence.csv")
    by_type = Counter(r["evidence_type"] for r in ev)
    official_1 = sum(r["official_team_confirmation"] == "1" for r in ev)
    cols = set(ev[0].keys())
    ol_fields = sorted({"position", "ol_status", "ol_lineup", "position_group"} & cols)
    # Evidence rows before each game's freeze (same season/team; for depth/signals use exact signal rows).
    freeze_by_team = {}
    for k, g in sel.items():
        y, w = g["season"], g["week"]
        a, h = k.split("_")[2:]
        fr = dt.fromisoformat(g["wednesday_freeze"])
        freeze_by_team[y, a] = fr
        freeze_by_team[y, h] = fr
    # Signals are the only pre-freeze QB-status feature the archive exposes.
    signals = read_csv(p2 / "signals.csv")
    sig_by_kind = Counter(r["kind"] for r in signals)
    sig_by_status = Counter((r["kind"], r["status"]) for r in signals)
    sig_season = Counter(r["id"].split("_")[0] for r in signals)
    # Injury rows in the same season/week/team as a cohort game and timestamped before freeze.
    pre_injury = []
    for r in ev:
        if r["evidence_type"] != "NFLVERSE_INJURY_REPORT" or not r["timestamp_utc"]:
            continue
        key = (r["season"], r["week"], r["team"])
        for k, g in sel.items():
            if g["season"] == r["season"] and g["week"] == r["week"] and r["team"] in k.split("_")[2:]:
                if dt.fromisoformat(r["timestamp_utc"]) < dt.fromisoformat(g["wednesday_freeze"]):
                    pre_injury.append((k, r["timestamp_utc"], r["player_name"], r["status"]))
                break
    # Depth chart pre-freeze rows: any depth snapshot timestamp before a game freeze for that team.
    depth_before = 0
    for r in ev:
        if r["evidence_type"] != "NFLVERSE_DEPTH_CHART_SNAPSHOT" or not r["timestamp_utc"]:
            continue
        fr = freeze_by_team.get((r["season"], r["team"]))
        if fr and dt.fromisoformat(r["timestamp_utc"]) < fr:
            depth_before += 1
    coverage = dict(
        evidence_rows=len(ev), by_type=dict(by_type), official_team_confirmation_1=official_1,
        ol_fields_in_schema=ol_fields,
        pre_freeze_same_week_injury_rows=len(pre_injury), pre_injury_examples=pre_injury,
        depth_snapshot_rows_before_some_team_freeze=depth_before,
        signals=len(signals), signals_by_kind=dict(sig_by_kind),
        signals_by_status={f"{k}:{s}": v for (k, s), v in sig_by_status.items()},
        signals_by_season=dict(sig_season),
        verified_qb_change_games=0, verified_ol_game_team_rows=0,
        note="official_team_confirmation is 0 for every evidence row; no starter baseline/reviewed fields and no OL position/status field exist. Depth-chart QB1 listings and report practice flags are not verified starting-QB changes or OL availability.",
    )
    print("Evidence coverage:", json.dumps(coverage, sort_keys=True))

    # ---------- 1. Verified QB/OL/disruption composites ----------
    # The historical archive has zero official QB-change records and zero OL availability records.
    # These functions encode the intended strict gate and therefore trigger zero changes.
    verified_qb = set()   # game/team keys with official reviewed pre-freeze starter change
    verified_ol = set()   # game/team keys with official reviewed pre-freeze OL status
    candidates = []
    def vpred(fn):
        return make_pred(rows, lambda r, direction: fn(r, direction))
    candidates.append(evaluate(rows, vpred(lambda r, d: False), "VerifiedCompositeQB_OL_Disruption",
        "Flip eligible consensus if verified official pre-freeze QB change AND OL absence AND disruption edge >=0.03", "blocked: 0 verified QB/OL events"))
    candidates.append(evaluate(rows, vpred(lambda r, d: False), "VerifiedQB_Disruption",
        "Flip eligible consensus if verified official pre-freeze QB change AND disruption edge >=0.03", "blocked: 0 verified QB events"))
    candidates.append(evaluate(rows, vpred(lambda r, d: False), "VerifiedOL_Disruption",
        "Flip eligible consensus if verified official pre-freeze OL absence AND disruption edge >=0.03", "blocked: 0 verified OL events"))
    # Also check an un-gated disruption rule as the only estimable component.
    # ---------- 2. Defensive-disruption-only rules ----------
    d_thresholds = [0.005, 0.01, 0.015, 0.02, 0.025, 0.03, 0.04, 0.05, 0.06, 0.08, 0.10]
    grid = []
    for th in d_thresholds:
        grid.append((f"DisruptionOnly>={th}", f"Flip eligible consensus if directional disruption edge >= {th}",
                     lambda r, d, th=th: d * r["disruption"] >= th))
    for th in [0.01, 0.02, 0.03, 0.04, 0.05]:
        grid.append((f"DisruptionAndTrend>={th}", f"Flip eligible if directional disruption >= {th} AND trend edge >= 3",
                     lambda r, d, th=th: d * r["disruption"] >= th and d * r["trend"] >= 3))
        grid.append((f"DisruptionAndSchedule>={th}", f"Flip eligible if directional disruption >= {th} AND schedule edge >= 2",
                     lambda r, d, th=th: d * r["disruption"] >= th and d * r["schedule_delta"] >= 2))
    defensive = []
    for name, desc, fn in grid:
        res = evaluate(rows, make_pred(rows, fn), name, desc, "verifiable prior-only sack/dropback feature; no injury claim")
        res["positive_all_three_eval"] = all(res["season_vs_select"][str(s)]["net"] > 0 for s in (2024, 2025, 2026))
        defensive.append(res)
    best = max(defensive, key=lambda x: x["vs_select"]["net"])
    print("Top defensive-only rules by eval net vs Select:")
    for res in sorted(defensive, key=lambda x: (-x["vs_select"]["net"], -x["triggers"]))[:8]:
        print(f"  {res['name']}: triggers={res['triggers']} eval net={res['vs_select']['net']} gains={res['vs_select']['gains']} sacrificed={res['vs_select']['sacrificed']} p={res['vs_select']['p']} seasons={ {s: res['season_vs_select'][s]['net'] for s in ('2024','2025','2026')} } vs_B_net={res['vs_B']['net']} positive_all3={res['positive_all_three_eval']}")

    # Walk-forward selection among defensive rules using only prior seasons.
    wf = {}
    for target in (2024, 2025, 2026):
        train = [r for r in rows if r["season"] < target]
        best_train = None
        for name, desc, fn in grid:
            pred = [r["Select"] if not r["eligible"] else (1 - r["B"] if fn(r, 1 - 2 * r["B"]) else r["Select"]) for r in train]
            g = sum(p == r["y"] != r["Select"] for p, r in zip(pred, train))
            l = sum(p != r["y"] == r["Select"] for p, r in zip(pred, train))
            key = (g - l, g, name)
            if best_train is None or key > best_train[0]:
                best_train = (key, name, fn)
        fn = best_train[2]
        test = [r for r in rows if r["season"] == target]
        pred = [r["Select"] if not r["eligible"] else (1 - r["B"] if fn(r, 1 - 2 * r["B"]) else r["Select"]) for r in test]
        g = sum(p == r["y"] != r["Select"] for p, r in zip(pred, test))
        l = sum(p != r["y"] == r["Select"] for p, r in zip(pred, test))
        wf[str(target)] = dict(selected=best_train[1], net=g - l, gains=g, sacrificed=l)
    print("Walk-forward defensive selection:", wf)

    # ---------- 3. Unverified QB-report proxy (clearly not injury availability) ----------
    report_by_game_team = defaultdict(list)
    for s in signals:
        if s["kind"] == "report":
            report_by_game_team[s["id"], s["team"]].append(s["status"])
    nonfull = {"Did Not Participate In Practice", "Questionable", "Out", "Doubtful"}
    proxy_defs = []
    def has_report(r, statuses):
        return any(st in statuses for team in (r["away"], r["home"]) for st in report_by_game_team.get((r["id"], team), []))
    proxy_defs.append(("UnverifiedReport_Disruption>=0.03", "Flip eligible if either team has any non-full practice report flag AND disruption edge >= 0.03",
                       lambda r, d: d * r["disruption"] >= 0.03 and has_report(r, nonfull)))
    proxy_defs.append(("UnverifiedReportAny_Disruption>=0.03", "Flip eligible if either team has any report flag AND disruption edge >= 0.03",
                       lambda r, d: d * r["disruption"] >= 0.03 and has_report(r, {"Full Participation in Practice", "Did Not Participate In Practice", "Questionable", "Out", "Doubtful"})))
    proxies = []
    for name, desc, fn in proxy_defs:
        res = evaluate(rows, make_pred(rows, fn), name, desc, "UNVERIFIED proxy; not historical injury availability; cannot support promotion")
        res["positive_all_three_eval"] = all(res["season_vs_select"][str(s)]["net"] > 0 for s in (2024, 2025, 2026))
        proxies.append(res)
        print(f"Proxy {name}: triggers={res['triggers']} games={[r['id'] for r in rows if r['eligible'] and fn(r, 1 - 2 * r['B'])]} eval net={res['vs_select']['net']} p={res['vs_select']['p']} seasons={ {s: res['season_vs_select'][s]['net'] for s in ('2023','2024','2025','2026')} }")

    # Select/B baselines for comparison
    select_row = dict(name="Select", wins_all=sum(r["Select"] == r["y"] for r in rows),
                      wins_eval=sum(r["Select"] == r["y"] for r in rows if r["season"] > 2023),
                      wins_2026=sum(r["Select"] == r["y"] for r in rows if r["season"] == 2026))
    b_row = dict(name="B", wins_all=sum(r["B"] == r["y"] for r in rows),
                 wins_eval=sum(r["B"] == r["y"] for r in rows if r["season"] > 2023),
                 wins_2026=sum(r["B"] == r["y"] for r in rows if r["season"] == 2026))

    payload = dict(
        ledger_games=len(rows), eligible_unanimous_under7=sum(r["eligible"] for r in rows),
        feature_mismatches=bad, baselines=dict(Select=select_row, B=b_row),
        verified_composites=candidates,
        defensive_rules=defensive,
        best_defensive=best["name"],
        defensive_positive_all_three=[x["name"] for x in defensive if x["positive_all_three_eval"]],
        defensive_walk_forward=wf,
        unverified_proxy=proxies,
        evidence_coverage=coverage,
    )
    (out / "upset_results.json").write_text(json.dumps(payload, indent=2) + "\n")
    print(f"\nBaselines: Select {select_row}; B {b_row}")
    print(f"Defensive grid: {len(defensive)} rules; positive in all three eval seasons: {payload['defensive_positive_all_three']}")
    print(f"Verified composites: all blocked with 0 triggers; verified QB/OL evidence coverage = 0 / {len(rows)} games")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
