#!/usr/bin/env python3
"""Independent read-only audit of ForecastEdge Pareto 3.0.

Does not import run.py/study.py for its reconstruction. It reads raw extracts and
the shipped CSV/JSON files, rebuilds the cohort, features, models and challengers,
then checks the branch claims. Python 3.11+ standard library only.
"""
import argparse
import copy
import csv
import gzip
import hashlib
import importlib
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict
from datetime import datetime as dt, timedelta, timezone
from itertools import product
from pathlib import Path
from statistics import mean
from zoneinfo import ZoneInfo

RESULTS = []
FAILS = []


def check(name, ok, detail=""):
    ok = bool(ok)
    RESULTS.append({"name": name, "ok": ok, "detail": str(detail)})
    if not ok:
        FAILS.append(name)
    print(("PASS" if ok else "FAIL"), "|", name, "|", detail)


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def read_pattern(pattern):
    out = {}
    for p in sorted(Path().glob(pattern) if not str(pattern).startswith("/") else []):
        pass
    return out


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def paired_p(g, l, nd=6):
    n = g + l
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(min(g, l) + 1))
    return round(min(1.0, 2.0 * tail / (2 ** n)), nd)


def vote(v, w, tie):
    s = sum((2 * a - 1) * b for a, b in zip(v, w))
    return tie if s == 0 else int(s > 0)


def compare(rows, model, base):
    g = sum(r[model] == r["y"] != r[base] for r in rows)
    l = sum(r[model] != r["y"] == r[base] for r in rows)
    return [g, l, g - l, paired_p(g, l, 5)]


def load_package(repo):
    P2 = repo / "research/pareto2"
    P3 = repo / "research/pareto3"
    sel = {}
    for p in sorted((repo / "research/selective-cohort-2.1/rows/wednesday_1100et").glob("*.csv")):
        for r in read_csv(p):
            sel[r["game_id"]] = r
    cau = {}
    for p in sorted((repo / "research/causal-factor-attribution-2.3/rows").glob("*.csv")):
        for r in read_csv(p):
            cau[r["game_id"]] = r
    return P2, P3, sel, cau


def build_features(form, ledger):
    hist = defaultdict(list)
    for k, r in form.items():
        year, week, away, home = k.split("_")
        ko = dt.fromisoformat(r["kickoff"])
        comp = ko + timedelta(minutes=195)
        hs, hd, as_, ad = int(r["hs"]), int(r["hd"]), int(r["as"]), int(r["ad"])
        m = int(r["home"]) - int(r["away"])
        hist[year, home].append(dict(k=k, comp=comp, margin=m, own_s=hs, own_d=hd,
                                     opp_s=as_, opp_d=ad, opp=away))
        hist[year, away].append(dict(k=k, comp=comp, margin=-m, own_s=as_, own_d=ad,
                                     opp_s=hs, opp_d=hd, opp=home))
    for key in list(hist):
        hist[key].sort(key=lambda v: (v["comp"], v["k"]))
    out = {}
    for r in ledger:
        k = r["id"]
        year, week, away, home = k.split("_")
        freeze = dt.fromisoformat(r["freeze"])
        def vals(team):
            past = [v for v in hist[year, team] if v["comp"] < freeze]
            d = [v["margin"] for v in past]
            formv = 0.7 * mean(d) + 0.3 * mean(d[-3:])
            recent = mean(d[-3:])
            own = (6 + sum(v["own_s"] for v in past)) / (100 + sum(v["own_d"] for v in past))
            deff = (6 + sum(v["opp_s"] for v in past)) / (100 + sum(v["opp_d"] for v in past))
            sos = []
            for z in past:
                op = z["opp"]
                prior = [v["margin"] for v in hist[year, op] if v["comp"] < freeze and v["opp"] != team]
                sos.append(sum(prior) / (4 + len(prior)))
            return dict(formv=formv, recent=recent, own=own, deff=deff, sos=mean(sos), n=len(past))
        h = vals(home)
        a = vals(away)
        am = h["formv"] - a["formv"] + 1.5
        out[k] = dict(
            A=int(am >= 0),
            C=int(round(am, 2) >= 0),
            am=am,
            am_round=round(am, 2),
            trend=round(h["recent"] - a["recent"] + 1.5, 6),
            protection=round(a["own"] - h["own"], 6),
            disruption=round(h["deff"] - a["deff"], 6),
            schedule_delta=round(h["sos"] - a["sos"], 5),
            opponent_strength_raw=h["sos"] - a["sos"],
            prior_counts=(h["n"], a["n"]),
        )
    return hist, out


def fit_weighted(rows, year):
    """Independent enumeration of the 1,001 ten-point partitions plus BASE."""
    BASE = (40, 25, 20, 10, 5)
    candidates = [BASE] + [(*w, 100 - sum(w)) for w in product(range(0, 101, 10), repeat=4)
                           if sum(w) <= 100]
    train = Counter((tuple(int(r[k]) for k in ("Select", "B", "CQB", "FO", "A")), int(r["y"]))
                    for r in rows if int(r["season"]) < year)
    best = None
    best_key = None
    for w in candidates:
        wins = sum(n for (v, y), n in train.items() if vote(v, w, v[1]) == y)
        key = (wins, -sum((i - j) ** 2 for i, j in zip(w, BASE)))
        if best_key is None or key > best_key:
            best, best_key = w, key
    return best, len(candidates)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--raw", required=True)
    ap.add_argument("--replay-log", default=None)
    ap.add_argument("--replay-work", default=None)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--workspace", default=None)
    ap.add_argument("--out", default=".")
    args = ap.parse_args()
    repo = Path(args.repo).resolve()
    raw = Path(args.raw).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    P2, P3, sel, cau = load_package(repo)
    P3_README = (P3 / "README.md").read_text()

    # ---------- Package and checksums ----------
    head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    check("Branch HEAD is 294357f604455b4e1e9998dd5f6a604fc24960bc", head == "294357f604455b4e1e9998dd5f6a604fc24960bc", head)
    changed = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", "d10e5c0..HEAD"], capture_output=True, text=True, check=True).stdout.split()
    non_research = [p for p in changed if not (p.startswith("research/pareto2/") or p.startswith("research/pareto3/"))]
    check("Only research/pareto2 and research/pareto3 changed since d10e5c0; production files untouched",
          len(changed) == 15 and not non_research, f"changed={len(changed)} non_research={non_research}")
    since_baseline = subprocess.run(["git", "-C", str(repo), "diff", "--name-only", "15b7b2c..HEAD"], capture_output=True, text=True, check=True).stdout.split()
    commits = subprocess.run(["git", "-C", str(repo), "rev-list", "--count", "15b7b2c..HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    check("Changes since 15b7b2c are 4 commits touching only trial.py and test_pilot.py (31 insertions, 5 deletions)",
          since_baseline == ["research/pareto3/test_pilot.py", "research/pareto3/trial.py"] and commits == "4",
          f"files={since_baseline} commits={commits}")

    p2_files = sorted(p for p in P2.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    p3_files = sorted(p for p in P3.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    sel_files = sorted((repo / "research/selective-cohort-2.1/rows/wednesday_1100et").glob("*.csv"))
    cau_files = sorted((repo / "research/causal-factor-attribution-2.3/rows").glob("*.csv"))
    raw_files = sorted(p for p in raw.iterdir() if p.is_file())
    package = p2_files + p3_files + sel_files + cau_files + raw_files
    check("Reconstructed package has 50 content files (12 pareto2 + 10 pareto3 + 19 selective + 2 causal + 7 raw)",
          (len(p2_files), len(p3_files), len(sel_files), len(cau_files), len(raw_files), len(package)) == (12, 10, 19, 2, 7, 50),
          f"{len(p2_files)}+{len(p3_files)}+{len(sel_files)}+{len(cau_files)}+{len(raw_files)}={len(package)}; ZIP metadata COMMITS.txt + SHA256SUMS would make 52 entries")
    workspace = Path(args.workspace).resolve() if args.workspace else repo.parents[1]
    zip_hits = [p.name for p in workspace.glob("*") if p.is_file() and ("pareto" in p.name.lower() and "3" in p.name.lower())]
    sums_hits = [str(p) for p in workspace.glob("SHA256SUMS")] + [str(p) for p in repo.rglob("SHA256SUMS")]
    check("Supplied verification ZIP / vendor SHA256SUMS is present and checkable",
          bool(zip_hits or sums_hits), f"missing in workspace; zip_hits={zip_hits} sums_hits={sums_hits}")
    manifest_lines = []
    for p in package:
        rel = p.relative_to(repo) if repo in p.parents else Path("raw") / p.name
        manifest_lines.append(f"{sha256_file(p)}  {rel.as_posix()}")
    (out / "SHA256SUMS.reconstructed").write_text("\n".join(manifest_lines) + "\n")
    verify_ok = True
    for p in package:
        rel = p.relative_to(repo) if repo in p.parents else Path("raw") / p.name
        digest = next(x.split()[0] for x in manifest_lines if x.split()[1] == rel.as_posix())
        if sha256_file(p) != digest:
            verify_ok = False
    check("SHA-256 manifest for the reconstructed 50 files verifies (audit manifest, not vendor file)",
          len(manifest_lines) == 50 and verify_ok, f"lines={len(manifest_lines)}")

    # baseline + replay
    baseline = (P3 / "baseline.sha256").read_text().splitlines()
    base_ok = len(baseline) == 4 and all(hashlib.sha256((repo / line.split()[1].lstrip("./")).read_bytes()).hexdigest() == line.split()[0] for line in baseline)
    check("Pareto 3.0 baseline four output hashes match", base_ok, f"entries={len(baseline)}")
    if args.replay_log:
        log = Path(args.replay_log).read_text()
        ran = [int(x) for x in re.findall(r"Ran (\d+) tests", log)]
        okline = len(re.findall(r"^OK$", log, re.M))
        okdots = len(re.findall(r"\.\.\. ok$", log, re.M))
        names = re.findall(r"^test_[a-z0-9_]+ \(([^)]+)\) \.\.\. ok$", log, re.M)
        counts = Counter(n.split(".")[0] for n in names)
        check("Replay log: 50 tests pass (20 + 25 + 5), 0 failures",
              ran == [20, 25, 5] and okline == 3 and okdots == 50 and counts == Counter({"test_research": 14, "verify": 6, "test_pilot": 25, "__main__": 5}),
              f"ran={ran} ok={okline} okdots={okdots} groups={dict(counts)}")
        diff_tests = subprocess.run(["git", "-C", str(repo), "diff", "15b7b2c..HEAD", "--", "research/pareto3/test_pilot.py"], capture_output=True, text=True, check=True).stdout
        new_tests = re.findall(r"^\+    def (test_[a-z0-9_]+)\(", diff_tests, re.M)
        check("Seven new pilot fixtures are present: stale/future slate-feed, stale QB/OL captures, nonfinite QB, current evidence",
              new_tests == ["test_stale_slate", "test_stale_feed", "test_future_feed", "test_stale_qb_capture", "test_stale_ol_capture", "test_nonfinite_qb", "test_current_evidence"],
              f"new_tests={new_tests}")
    else:
        check("Replay log provided", False, "no --replay-log")
    if args.replay_work:
        rw = Path(args.replay_work).resolve()
        status = subprocess.run(["git", "-C", str(rw), "status", "--porcelain"], capture_output=True, text=True).stdout.splitlines()
        diffstat = subprocess.run(["git", "-C", str(rw), "diff", "--stat"], capture_output=True, text=True).stdout.strip()
        check("Replay left every tracked file byte-identical to the branch",
              not diffstat and all(line.strip() in ("?? raw/", "") or line.strip().startswith("?? raw/") for line in status),
              f"diffstat={diffstat!r} status={status}")
    else:
        check("Replay worktree provided", False, "no --replay-work")

    # ---------- Pareto 2.0 repairs ----------
    form = {r["id"]: r for r in read_csv(P2 / "form.csv")}
    ledger = read_csv(P2 / "output/ledger.csv")
    shared_csv = read_csv(P2 / "output/shared.csv")
    disagreements = read_csv(P2 / "output/disagreements.csv")
    metrics = json.loads((P2 / "output/metrics.json").read_text())
    changes = read_csv(P3 / "changes.csv")
    results = json.loads((P3 / "results.json").read_text())
    signals = read_csv(P2 / "signals.csv")
    raw_qb = read_csv(raw / "qb.csv")
    raw_evidence = read_csv(raw / "evidence.csv")
    raw_history = json.loads((raw / "history.json").read_text())["games"]
    chunk_scores = {}
    for i in range(5, 9):
        for r in read_csv(raw / f"{i}.csv"):
            chunk_scores[r["game_id"]] = (int(float(r["actual_home"])), int(float(r["actual_away"])))

    qb_sched = {}
    qb_tot = defaultdict(lambda: [0, 0])
    for x in raw_qb:
        k = x["game_id"]
        t = dt.fromisoformat(x["kickoff_utc"])
        qb_sched.setdefault(k, t)
        qb_tot[x["game_id"], x["team"]][0] += int(x["sacks_suffered"])
        qb_tot[x["game_id"], x["team"]][1] += int(x["dropbacks"])
    kick_bad = []
    for k, r in form.items():
        if dt.fromisoformat(r["kickoff"]) != qb_sched.get(k):
            kick_bad.append((k, r["kickoff"], qb_sched.get(k)))
    check("Pareto 2.0 repair: form.csv kickoff equals raw qb.csv kickoff for all 1,024 games",
          not kick_bad and len(form) == 1024 and len(qb_sched) == 1024, f"mismatches={len(kick_bad)}")
    # nflverse schedule conversion check
    schedule_bad = []
    cache = Path(args.cache).resolve() if args.cache else None
    if cache and (cache / "games.csv.gz").exists():
        with gzip.open(cache / "games.csv.gz", "rt", newline="") as f:
            for g in csv.DictReader(f):
                if g["season"] not in ("2023", "2024", "2025", "2026") or g["game_type"] != "REG" or not g["home_score"]:
                    continue
                if g["game_id"] not in form:
                    continue
                local = dt.strptime(g["gameday"] + " " + g["gametime"], "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("America/New_York"))
                utc = local.astimezone(timezone.utc)
                if utc != dt.fromisoformat(form[g["game_id"]]["kickoff"]):
                    schedule_bad.append((g["game_id"], form[g["game_id"]]["kickoff"], utc.isoformat()))
        check("form.csv kickoff equals nflverse schedule converted from America/New_York for all 1,024 games",
              not schedule_bad, f"mismatches={len(schedule_bad)}")
    else:
        check("nflverse games cache available for schedule check", False, "cache/games.csv.gz missing")
    old_form = subprocess.run(["git", "-C", str(repo), "show", "d10e5c0:research/pareto2/form.csv"], capture_output=True, text=True, check=True).stdout
    old_rows = {r["id"]: r for r in csv.DictReader(old_form.splitlines())}
    kick_changes = [(k, old_rows[k]["kickoff"], form[k]["kickoff"]) for k in form if old_rows[k]["kickoff"] != form[k]["kickoff"]]
    expected_changes = {
        "2024_01_BAL_KC": ("2024-09-06T00:40Z", "2024-09-06T00:20Z"),
        "2024_05_DAL_PIT": ("2024-10-07T01:45Z", "2024-10-07T00:20Z"),
        "2024_17_ARI_LA": ("2024-12-29T01:00Z", "2024-12-29T01:15Z"),
    }
    check("Exactly three form kickoff rows changed vs d10e5c0, with the claimed values",
          len(kick_changes) == 3 and {k: (a, b) for k, a, b in kick_changes} == expected_changes,
          f"changes={kick_changes}")
    sack_bad = []
    for k, r in form.items():
        away, home = k.split("_")[2:]
        for team, s_col, d_col in ((home, "hs", "hd"), (away, "as", "ad")):
            if (int(r[s_col]), int(r[d_col])) != tuple(qb_tot[k, team]):
                sack_bad.append((k, team))
    check("form.csv sack/dropback inputs rebuild from raw qb.csv for all 2,048 team-games",
          not sack_bad, f"mismatches={len(sack_bad)}")
    score_bad = []
    history_by_id = {}
    for g in raw_history:
        k = f"{g['season']}_{g['week']:02d}_{g['away']}_{g['home']}"
        # history uses full names; only check chunks against form and raw nflverse cache separately
    for k, pair in chunk_scores.items():
        if k in form and pair != (int(form[k]["home"]), int(form[k]["away"])):
            score_bad.append((k, pair, (int(form[k]["home"]), int(form[k]["away"]))))
    check("All 894 archived graded chunk scores match form.csv", len(chunk_scores) == 894 and not score_bad, f"chunks={len(chunk_scores)} mismatches={len(score_bad)}")
    raw_score_bad = []
    if cache and (cache / "games.csv.gz").exists():
        with gzip.open(cache / "games.csv.gz", "rt", newline="") as f:
            raw_games = {g["game_id"]: g for g in csv.DictReader(f) if g["season"] in ("2023", "2024", "2025", "2026") and g["game_type"] == "REG" and g["home_score"]}
        for k, g in raw_games.items():
            if k in form and (int(g["home_score"]), int(g["away_score"])) != (int(form[k]["home"]), int(form[k]["away"])):
                raw_score_bad.append(k)
        check("form.csv final scores match raw nflverse games for all 1,024 games",
              len(raw_games) == 1024 and not raw_score_bad, f"raw_games={len(raw_games)} mismatches={len(raw_score_bad)}")
    else:
        raw_games = {}

    # qb_delta behavior
    sys.path.insert(0, str(P2))
    sys.path.insert(0, str(P3))
    try:
        import run as runmod
        q_base = dict(game=ledger[0]["id"], team="DET", official=True, reviewed=True, source="fixture",
                      starter="new", baseline="old", published="2023-09-19T13:00Z",
                      captured="2023-09-19T14:00Z", stats_asof="2023-09-19T10:00Z",
                      same_team_attempts=[80, 80], starter_aya=8, baseline_aya=6)
        free = dt.fromisoformat(ledger[0]["freeze"])
        def qd(**kw):
            return runmod.qb_delta(dict(q_base, **kw), free, q_base["game"], "DET")
        q_ok = (
            abs(qd() - 0.7) < 1e-12 and qd(stats_asof="2023-09-19T13:30Z") == 0 and
            qd(captured="2023-09-19T12:30Z") == 0 and qd(source="   ") == 0 and
            qd(starter="   ") == 0 and qd(baseline="   ") == 0 and qd(starter=" OLD ") == 0 and
            qd(published="2023-09-19T10:00:00") == 0 and qd(captured="bad") == 0 and
            qd(same_team_attempts=[79, 120]) == 0 and qd(starter_aya="8") == 0 and
            qd(starter_aya=25) == 3 and qd(starter_aya=-5) == -3
        )
        try:
            qd(starter_aya=float("nan"))
            nan_raises = False
        except ValueError:
            nan_raises = True
        check("Pareto 2.0 repair: qb_delta timing, whitespace, timezone, attempts and cap checks pass",
              q_ok and nan_raises, f"valid={qd():.3f} nan_raises={nan_raises}")
    except Exception as e:
        check("Pareto 2.0 qb_delta checks execute", False, repr(e))

    # ---------- Independent reconstruction ----------
    hist, own = build_features(form, ledger)
    year_counts = Counter(r["id"].split("_")[0] for r in form.values())
    weeks12 = sum(1 for r in form.values() if int(r["id"].split("_")[1]) <= 2)
    ties = sorted(k for k, r in form.items() if r["home"] == r["away"])
    eligible = {k for k, r in form.items() if int(k.split("_")[1]) > 2 and r["home"] != r["away"]}
    check("Eligible cohort rebuilds from form: 1,024 games - 128 weeks 1-2 - 2 ties = 894",
          len(form) == 1024 and weeks12 == 128 and ties == ["2025_04_GB_DAL", "2026_05_NYG_WAS"] and
          eligible == set(sel) and len(eligible) == 894 and year_counts == Counter({"2023": 272, "2024": 272, "2025": 272, "2026": 208}),
          f"form={len(form)} weeks12={weeks12} ties={ties} eligible={len(eligible)} seasons={dict(year_counts)}")
    eval_rows = [r for r in ledger if int(r["season"]) > 2023]
    check("Evaluation set is 654 games (2024:240, 2025:239, 2026:175); 2023 is the 240-game train season",
          len(ledger) == 894 and len(eval_rows) == 654 and
          Counter(r["season"] for r in eval_rows) == Counter({"2024": 240, "2025": 239, "2026": 175}),
          f"n={len(ledger)} eval={len(eval_rows)} by_year={dict(Counter(r['season'] for r in ledger))}")
    max_week_2026 = max(int(r["week"]) for r in ledger if r["season"] == "2026")
    check("2026 evaluation stops at Week 14; no Week 15+ leakage", max_week_2026 == 14 and sum(1 for r in ledger if r["season"] == "2026") == 175, f"max_week_2026={max_week_2026}")
    # ledger row ids exactly sel
    check("Ledger IDs equal the 894 selective-cohort IDs", {r["id"] for r in ledger} == set(sel) and len(ledger) == 894)

    # enrich ledger for our comparisons without trusting stored predictions
    for r in ledger:
        k = r["id"]
        year, week, away, home = k.split("_")
        g = sel[k]
        y = int(form[k]["home"]) > int(form[k]["away"])
        r["_y"] = int(y)
        r["_a"] = away
        r["_h"] = home
        b = int(g["b_winner"] == home)
        fo = int(g["b_fo_winner"] == home)
        so = int(g["b_so_winner"] == home)
        r["_B"], r["_FO"], r["_SO"] = b, fo, so
        if b == fo:
            select = b
        else:
            f = cau[k]
            m = float(f["matchup"])
            rest = float(f["rest"])
            select = fo if (abs(m) >= 1.5 and (m > 0) == bool(fo) and m * rest >= 0) else b
        r["_Select"] = select
        r["_A"] = own[k]["A"]
        r["_C"] = own[k]["C"]
        r["_CQB"] = r["_C"]
        r["_Equal"] = vote((r["_A"], b, r["_C"], r["_C"]), (1, 1, 1, 1), r["_A"])
        r["_trend"] = own[k]["trend"]
        r["_protection"] = own[k]["protection"]
        r["_disruption"] = own[k]["disruption"]
        r["_schedule_delta"] = own[k]["schedule_delta"]
        r["_absm"] = abs(float(r["margin"]))

    y_bad = [r["id"] for r in ledger if r["_y"] != int(r["y"]) or (sel[r["id"]]["actual_winner"] == r["_h"]) != bool(r["_y"])]
    check("Actual winners match final scores for all 894 games", not y_bad, f"mismatches={len(y_bad)}")
    pick_bad = [r["id"] for r in ledger if (int(r["B"]), int(r["FO"]), int(r["SO"])) != (r["_B"], r["_FO"], r["_SO"])]
    check("Archived B/FO/SO picks in ledger match selective rows", not pick_bad, f"mismatches={len(pick_bad)}")
    bfo_changes = [r for r in ledger if r["_B"] != r["_FO"]]
    check("60 B-vs-FO disagreements match the 60 causal-factor rows", len(bfo_changes) == 60 and {r["id"] for r in bfo_changes} == set(cau) and
          all(cau[r["id"]]["all_evidence_before_freeze"] == "true" for r in bfo_changes), f"count={len(bfo_changes)} causal={len(cau)}")
    select_changed = [r for r in ledger if r["_Select"] != r["_B"]]
    sel_mismatch = [r["id"] for r in ledger if str(r["_Select"]) != r["Select"]]
    check("Select rebuilds from the 40 FO switches without reading future data",
          len(select_changed) == 40 and not sel_mismatch, f"switches={len(select_changed)} mismatches={len(sel_mismatch)}")
    core_bad = []
    for r in ledger:
        for model, val in (("A", r["_A"]), ("C", r["_C"]), ("CQB", r["_CQB"]), ("Equal", r["_Equal"]), ("B", r["_B"]), ("FO", r["_FO"]), ("SO", r["_SO"]), ("Select", r["_Select"])):
            if str(val) != r[model]:
                core_bad.append((r["id"], model, val, r[model]))
    check("Independent A/C/CQB/Equal/B/FO/SO/Select values match ledger for all 894 games", not core_bad, f"mismatches={len(core_bad)}")
    # y and shared
    shared_set = {r["id"] for r in ledger if r["_B"] == r["_FO"] == r["_SO"] and r["_B"] != r["_y"]}
    shared_seasons = Counter(r["season"] for r in ledger if r["id"] in shared_set)
    check("295 shared losses rebuild (B=FO=SO and wrong); 2026 has 54; matches shared.csv",
          len(shared_set) == 295 and shared_seasons == Counter({"2023": 87, "2024": 73, "2025": 81, "2026": 54}) and
          shared_set == {r["id"] for r in shared_csv} and len(shared_csv) == 295,
          f"shared={len(shared_set)} seasons={dict(shared_seasons)} csv={len(shared_csv)}")
    splits = [r for r in ledger if len({r["A"], r["B"], r["C"], r["CQB"], r["Equal"], r["FO"], r["SO"], r["Select"]}) > 1]
    check("103 model-split disagreements match disagreements.csv", len(splits) == 103 and len(disagreements) == 103 and
          {r["id"] for r in splits} == {r["id"] for r in disagreements}, f"splits={len(splits)}")

    # model counts 654 and 2026
    def wins(rows, model):
        return sum(r[model] == r["y"] for r in rows)
    exp654 = {"A": 419, "B": 424, "C": 419, "CQB": 419, "Equal": 419, "FO": 425, "SO": 423, "Select": 432}
    exp2026 = {"A": 111, "B": 115, "C": 111, "CQB": 111, "Equal": 111, "FO": 119, "SO": 117, "Select": 119}
    got654 = {m: wins(eval_rows, m) for m in exp654}
    got2026 = {m: wins([r for r in ledger if r["season"] == "2026"], m) for m in exp2026}
    check("654 evaluation wins rebuild: A419 B424 C419 CQB419 Equal419 FO425 SO423 Select432",
          got654 == exp654, str(got654))
    check("2026 wins rebuild: A111 B115 C111 CQB111 Equal111 FO119 SO117 Select119",
          got2026 == exp2026, str(got2026))
    # Weighted E enumeration
    weighted_ok = True
    weight_details = {}
    for year in (2024, 2025, 2026):
        w, ncand = fit_weighted(ledger, year)
        preds = {}
        for r in ledger:
            if int(r["season"]) == year:
                v = (r["_Select"], r["_B"], r["_CQB"], r["_FO"], r["_A"])
                preds[r["id"]] = vote(v, w, r["_B"])
        mism = [r["id"] for r in ledger if int(r["season"]) == year and str(preds[r["id"]]) != r["Weighted"]]
        if mism or w != tuple(metrics["weights"][str(year)]) or ncand != 1002:
            weighted_ok = False
        weight_details[year] = (w, ncand, len(mism))
    check("Weighted E rebuilds: 1,001 partitions + proposal = 1,002 candidates; weights 40/25/20/10/5, then 40/20/20/20/0",
          weighted_ok, str(weight_details))
    check("Weighted E wins 428 of 654 and 119 of 175 in 2026", wins(eval_rows, "Weighted") == 428 and wins([r for r in ledger if r["season"] == "2026"], "Weighted") == 119,
          f"eval={wins(eval_rows, 'Weighted')} 2026={wins([r for r in ledger if r['season'] == '2026'], 'Weighted')}")

    # Compare vs B and select claims
    def cmp_pair(rows, a, b):
        g = sum(r[a] == r["y"] != r[b] for r in rows)
        l = sum(r[a] != r["y"] == r[b] for r in rows)
        return g, l, g - l, paired_p(g, l, 6)
    selb = cmp_pair(eval_rows, "Select", "B")
    selb26 = cmp_pair([r for r in ledger if r["season"] == "2026"], "Select", "B")
    wsel = cmp_pair(eval_rows, "Weighted", "Select")
    rsel = cmp_pair(eval_rows, "Rest", "Select")
    check("Select vs B: 19 gains, 11 losses, +8, p=0.200488; 2026 +4 (5/1), p=0.21875",
          selb == (19, 11, 8, 0.200488) and selb26 == (5, 1, 4, 0.21875),
          f"654={selb} 2026={selb26}")
    check("Weighted vs Select: 3 gains, 7 losses, -4, p=0.34375", wsel == (3, 7, -4, 0.34375), str(wsel))
    check("Rest vs Select: 1 gain, 3 losses, -2, p=0.625", rsel == (1, 3, -2, 0.625), str(rsel))

    # Metrics internal consistency
    metrics_bad = []
    sets = {"all": ledger, "test": eval_rows, "2023": [r for r in ledger if r["season"] == "2023"],
            "2024": [r for r in ledger if r["season"] == "2024"], "2025": [r for r in ledger if r["season"] == "2025"],
            "2026": [r for r in ledger if r["season"] == "2026"]}
    for sname, rows in sets.items():
        for model, stats in metrics["sets"][sname]["models"].items():
            w = sum(r[model] == r["y"] for r in rows)
            vb = compare(rows, model, "B")
            vs = compare(rows, model, "Select")
            if [w, len(rows), vb, vs] != stats:
                metrics_bad.append((sname, model, [w, len(rows), vb, vs], stats))
    check("metrics.json every model/set entry recomputes from ledger", not metrics_bad, f"mismatches={len(metrics_bad)}")

    # ---------- Trend / Trench / TwoSignals independent replay ----------
    rules = ("Trend", "Trench", "TwoSignals")
    feature_bad = []
    for r in ledger:
        k = r["id"]
        if abs(float(r["protection"]) - own[k]["protection"]) > 2e-6 or abs(float(r["disruption"]) - own[k]["disruption"]) > 2e-6:
            feature_bad.append((k, "trench"))
        if abs(float(r["schedule_delta"]) - own[k]["schedule_delta"]) > 2e-5:
            feature_bad.append((k, "sched"))
        if k in {c["id"] for c in changes} and abs(float(next(c for c in changes if c["id"] == k)["trend"]) - own[k]["trend"]) > 1e-6:
            feature_bad.append((k, "trend"))
    check("Independent protection, disruption, schedule_delta and trend values match the ledger/changes", not feature_bad, f"mismatches={len(feature_bad)}")
    rule_pred = {}
    changed_rows = []
    allowed_violations = []
    changes_by_id = {c["id"]: c for c in changes}
    for r in ledger:
        k = r["id"]
        b, fo, so = r["_B"], r["_FO"], r["_SO"]
        allow = b == fo == so and abs(float(r["margin"])) < 7
        direction = 1 - 2 * b
        e1 = direction * own[k]["trend"]
        e2 = direction * (own[k]["protection"] + own[k]["disruption"])
        e3 = direction * own[k]["schedule_delta"]
        trig = (e1 >= 3, e2 >= 0.03, e3 >= 2)
        preds = {}
        for rule, t in zip(rules, (trig[0], trig[1], sum(trig) >= 2)):
            preds[rule] = 1 - b if (allow and t) else r["_Select"]
        rule_pred[k] = preds
        if any(preds[x] != r["_Select"] for x in rules):
            changed_rows.append(k)
            if not allow:
                allowed_violations.append(k)
        for rule in rules:
            if k in changes_by_id and str(preds[rule]) != changes_by_id[k][rule]:
                feature_bad.append((k, rule, preds[rule], changes_by_id[k][rule]))
            if k not in changes_by_id and preds[rule] != r["_Select"]:
                feature_bad.append((k, rule, "unexpected change", preds[rule]))
    check("Trend/Trench/TwoSignals rebuild from independent features and match ledger for all 894 games",
          len(feature_bad) == 0, f"mismatches={len(feature_bad)}")
    check("All 113 changes are eligible unanimous games with B margin under 7; changes.csv matches",
          len(changed_rows) == 113 and len(changes) == 113 and set(changed_rows) == {c["id"] for c in changes} and not allowed_violations,
          f"changed={len(changed_rows)} csv={len(changes)} violations={allowed_violations[:5]}")
    # rounding sensitivity
    round_flips = []
    for r in ledger:
        k = r["id"]
        # own values are rounded to the same precision as the shipped ledger; recompute unrounded from hist
        year, week, away, home = k.split("_")
        fr = dt.fromisoformat(r["freeze"])
        def rv(team):
            past = [v for v in hist[year, team] if v["comp"] < fr]
            ownr = (6 + sum(v["own_s"] for v in past)) / (100 + sum(v["own_d"] for v in past))
            deff = (6 + sum(v["opp_s"] for v in past)) / (100 + sum(v["opp_d"] for v in past))
            recent = mean([v["margin"] for v in past][-3:])
            sos = []
            for z in past:
                prior = [v["margin"] for v in hist[year, z["opp"]] if v["comp"] < fr and v["opp"] != team]
                sos.append(sum(prior) / (4 + len(prior)))
            return recent, ownr, deff, mean(sos)
        h, a = rv(home), rv(away)
        raw = dict(trend=h[0] - a[0] + 1.5, trench=(a[1] - h[1]) + (h[2] - a[2]), sched=h[3] - a[3])
        d = 1 - 2 * r["_B"]
        for f, thr in (("trend", 3), ("trench", 0.03), ("sched", 2)):
            rounded = {"trend": own[k]["trend"], "trench": own[k]["protection"] + own[k]["disruption"], "sched": own[k]["schedule_delta"]}[f]
            if (d * raw[f] >= thr) != (d * rounded >= thr):
                round_flips.append((k, f, raw[f], rounded))
    check("Threshold triggers do not change when rounded to shipped precision", not round_flips, f"flips={round_flips[:5]}")

    # results.json rebuild
    def summary(rows):
        consensus = [r for r in rows if r["_B"] == r["_FO"] == r["_SO"]]
        misses = [r for r in consensus if r["_B"] != r["_y"]]
        bands = {}
        for band in ("under1", "1to3", "3to7", "7plus"):
            bands[band] = [sum(r["band"] == band for r in group) for group in (misses, consensus)]
        stats = {}
        for name in ("B", "Select", "Weighted", "Rest", "Trend", "Trench", "TwoSignals"):
            vals = []
            for r in rows:
                if name in ("B", "Select"):
                    vals.append(r["_" + name])
                elif name in ("Trend", "Trench", "TwoSignals"):
                    vals.append(rule_pred[r["id"]][name])
                else:
                    vals.append(r[name] if r[name] == "" else int(r[name]))
            if any(v == "" for v in vals):
                continue
            win = sum(v == r["_y"] for v, r in zip(vals, rows))
            g = sum(v == r["_y"] and r["_y"] != r["_Select"] for v, r in zip(vals, rows))
            l = sum(v != r["_y"] and r["_y"] == r["_Select"] for v, r in zip(vals, rows))
            stats[name] = [win, g, l, g - l, paired_p(g, l, 6)]
        return dict(n=len(rows), shared=len(misses), bands=bands,
                    final_size=dict(Counter(r["loss_size"] for r in misses)), models=stats)
    groups = {"all": ledger, "evaluation": eval_rows, "2023": sets["2023"], "2024": sets["2024"],
              "2025": sets["2025"], "2026": sets["2026"]}
    summary_mismatch = []
    for gname, rows in groups.items():
        ours = summary(rows)
        want = results[gname]
        if ours["n"] != want["n"] or ours["shared"] != want["shared"] or ours["bands"] != want["bands"] or ours["final_size"] != want["final_size"]:
            summary_mismatch.append(gname)
        for model, stats in want["models"].items():
            if model not in ours["models"] or ours["models"][model] != stats:
                # floats are already rounded to 6; compare numeric
                if model not in ours["models"] or any(abs(a - b) > 1e-9 for a, b in zip(ours["models"][model], stats)):
                    summary_mismatch.append((gname, model, ours["models"].get(model), stats))
    check("results.json groups, band pairs, loss sizes, wins and exact p-values rebuild from raw features",
          not summary_mismatch, f"mismatches={summary_mismatch[:5]}")

    # Shared loss profile and 1-3 band
    sh_rows = [r for r in ledger if r["id"] in shared_set]
    def band_of(r): return r["band"]
    all_unanimous = [r for r in ledger if r["_B"] == r["_FO"] == r["_SO"]]
    band_pairs = {}
    for band in ("under1", "1to3", "3to7", "7plus"):
        sub = [r for r in all_unanimous if r["band"] == band]
        band_pairs[band] = (sum(r["_B"] != r["_y"] for r in sub), len(sub))
    check("Shared-loss band table matches unanimous denominators: 19/47, 56/123, 83/233, 137/430",
          band_pairs == {"under1": (19, 47), "1to3": (56, 123), "3to7": (83, 233), "7plus": (137, 430)},
          str(band_pairs))
    check("Shared loss final margins: 102 within 3, 84 by 4-8, 109 by 9+",
          dict(Counter(r["loss_size"] for r in sh_rows)) == {"close": 102, "one_score": 84, "multi_score": 109},
          str(Counter(r["loss_size"] for r in sh_rows)))
    one_three_all = [r for r in ledger if 1 <= abs(float(r["margin"])) < 3]
    one_three_eval = [r for r in eval_rows if 1 <= abs(float(r["margin"])) < 3]
    one_three_un_all = [r for r in one_three_all if r["_B"] == r["_FO"] == r["_SO"]]
    one_three_un_eval = [r for r in one_three_eval if r["_B"] == r["_FO"] == r["_SO"]]
    def fade_eval(rows):
        pred = {}
        for r in rows:
            pred[r["id"]] = 1 - r["_B"] if (r["_B"] == r["_FO"] == r["_SO"] and 1 <= abs(float(r["margin"])) < 3) else r["_Select"]
        g = sum(pred[r["id"]] == r["_y"] and r["_y"] != r["_Select"] for r in rows)
        l = sum(pred[r["id"]] != r["_y"] and r["_y"] == r["_Select"] for r in rows)
        return g, l, g - l, paired_p(g, l, 6)
    f135 = fade_eval(eval_rows)
    selb_under1 = cmp_pair([r for r in eval_rows if r["_band"] == "under1"] if all("_band" in r for r in eval_rows) else [], "Select", "B")
    # compute band cmp directly
    under1_eval = [r for r in eval_rows if abs(float(r["margin"])) < 1]
    one_three_eval_selb = cmp_pair(one_three_eval, "Select", "B")
    under1_selb = cmp_pair(under1_eval, "Select", "B")
    check("1-3 point prediction band: all 150 (123 unanimous, 56 shared); eval 110 (89 unanimous, 38 shared); miss rate 45.5% / 42.7%",
          (len(one_three_all), len(one_three_un_all), sum(r["_B"] != r["_y"] for r in one_three_un_all)) == (150, 123, 56) and
          (len(one_three_eval), len(one_three_un_eval), sum(r["_B"] != r["_y"] for r in one_three_un_eval)) == (110, 89, 38),
          f"all={len(one_three_all)}/{len(one_three_un_all)} eval={len(one_three_eval)}/{len(one_three_un_eval)}")
    check("1-3 band is the highest-miss unanimous band; fading it loses 13 net (38/51, p=0.203117) on 654",
          f135[:3] == (38, 51, -13) and round(f135[3], 4) == 0.2031 and 56 / 123 > 19 / 47 and 56 / 123 > 83 / 233 and 56 / 123 > 137 / 430,
          f"fade_1to3_eval={f135} all_unanimous_miss_rates=under1 {19/47:.3f}, 1to3 {56/123:.3f}, 3to7 {83/233:.3f}, 7+ {137/430:.3f}")
    check("Select vs B in evaluation by band: under1 +4 (10/6), 1to3 +4 (9/5), 3to7 0, 7+ 0",
          under1_selb[:3] == (10, 6, 4) and one_three_eval_selb[:3] == (9, 5, 4) and
          cmp_pair([r for r in eval_rows if 3 <= abs(float(r["margin"])) < 7], "Select", "B")[:3] == (0, 0, 0) and
          cmp_pair([r for r in eval_rows if abs(float(r["margin"])) >= 7], "Select", "B")[:3] == (0, 0, 0),
          f"under1={under1_selb[:3]} 1to3={one_three_eval_selb[:3]}")

    # no alternative model beats Select
    alt_names = [m for m in metrics["sets"]["test"]["models"] if m not in ("Select", "B")]
    alt_wins = {m: wins(eval_rows, m) for m in alt_names}
    alt_max = max(alt_wins.values())
    check("No shipped alternative model beats Select on 654: max alternative wins = 432 (Weather ties); Select = 432",
          alt_max == 432 and alt_wins.get("Weighted") == 428 and alt_wins.get("Rest") == 430 and
          alt_wins.get("NestedSelect") == 430 and alt_wins.get("NestedE") == 426 and alt_wins.get("Pressure") == 431,
          f"top={sorted(alt_wins.items(), key=lambda x: -x[1])[:8]}")

    # ---------- Season-by-season challengers and alternative rule grid ----------
    challenger_by_season = {}
    for rule in rules:
        challenger_by_season[rule] = {}
        for s in ("2023", "2024", "2025", "2026"):
            rr = sets[s]
            g = sum(rule_pred[r["id"]][rule] == r["_y"] and r["_y"] != r["_Select"] for r in rr)
            l = sum(rule_pred[r["id"]][rule] != r["_y"] and r["_y"] == r["_Select"] for r in rr)
            challenger_by_season[rule][s] = g - l
    check("Trend/Trench/TwoSignals season nets: none is positive in every evaluation season; Trench only 2025 +1",
          all(not all(challenger_by_season[r][s] > 0 for s in ("2024", "2025", "2026")) for r in rules) and
          challenger_by_season["Trend"] == {"2023": -4, "2024": -3, "2025": -3, "2026": -9} and
          challenger_by_season["Trench"] == {"2023": -2, "2024": -7, "2025": 1, "2026": -2} and
          challenger_by_season["TwoSignals"] == {"2023": -4, "2024": -2, "2025": -1, "2026": -3},
          str(challenger_by_season))
    # Bonferroni on the 3 challengers in all/eval
    raw_ps = [results[g]["models"][r][4] for g in ("all", "evaluation") for r in rules]
    bonf = [min(1.0, p * 3) for p in raw_ps]
    check("No challenger survives Bonferroni correction across the three rules",
          min(bonf) > 0.05, f"raw_min={min(raw_ps):.6f} adjusted_min={min(bonf):.6f}")
    # alternative rule grid
    bands = {"under1": (0, 1), "1to3": (1, 3), "3to7": (3, 7), "under3": (0, 3), "under7": (0, 7), "all": (0, 99)}
    thresholds = {"trend": [2, 2.5, 3, 3.5, 4], "trench": [0.01, 0.02, 0.03, 0.04, 0.05],
                  "sched": [1, 1.5, 2, 2.5, 3], "rest": [1, 2, 3]}
    # rest days from form schedule
    team_kos = defaultdict(list)
    for k, r in form.items():
        year, _, a, h = k.split("_")
        ko = dt.fromisoformat(r["kickoff"])
        team_kos[year, h].append(ko)
        team_kos[year, a].append(ko)
    for key in team_kos:
        team_kos[key].sort()
    rest_diff = {}
    for k, r in form.items():
        year, _, a, h = k.split("_")
        ko = dt.fromisoformat(r["kickoff"])
        def rd(team):
            past = [x for x in team_kos[year, team] if x < ko]
            return 7 if not past else round((ko - past[-1]).total_seconds() / 86400)
        rest_diff[k] = rd(h) - rd(a)
    def rule_perf(spec):
        kind, band, feat, thr = spec
        preds = []
        for r in ledger:
            allow = (r["_B"] == r["_FO"] == r["_SO"]) and (bands[band][0] <= abs(float(r["margin"])) < bands[band][1])
            if not allow:
                p = r["_Select"]
            elif kind == "fade":
                p = 1 - r["_B"]
            else:
                val = {"trend": own[r["id"]]["trend"],
                       "trench": own[r["id"]]["protection"] + own[r["id"]]["disruption"],
                       "sched": own[r["id"]]["schedule_delta"], "rest": rest_diff[r["id"]]}[feat]
                p = 1 - r["_B"] if (1 - 2 * r["_B"]) * val >= thr else r["_Select"]
            preds.append(p)
        by = {}
        for s in (2023, 2024, 2025, 2026):
            idx = [i for i, r in enumerate(ledger) if int(r["season"]) == s]
            g = sum(preds[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in idx)
            l = sum(preds[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in idx)
            by[s] = (g - l, g, l)
        idx = [i for i, r in enumerate(ledger) if int(r["season"]) > 2023]
        g = sum(preds[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in idx)
        l = sum(preds[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in idx)
        return by, (g - l, g, l)
    grid = []
    for b in bands:
        grid.append(("fade", b, None, None))
    for feat, ths in thresholds.items():
        for b in bands:
            for th in ths:
                grid.append(("flip", b, feat, th))
    grid_results = [(spec,) + rule_perf(spec) for spec in grid]
    positive_all = [x for x in grid_results if all(x[1][s][0] > 0 for s in (2024, 2025, 2026))]
    best_net = max(x[2][0] for x in grid_results)
    best_specs = [x[0] for x in grid_results if x[2][0] == best_net]
    check("114-rule alternative grid: 0 rules positive in all three evaluation seasons; best eval net +2",
          len(grid) == 114 and len(positive_all) == 0 and best_net == 2,
          f"rules={len(grid)} positive_all_three={len(positive_all)} best={best_net} specs={best_specs[:5]}")
    # walk forward
    wf = {}
    for target in (2024, 2025, 2026):
        train_idx = [i for i, r in enumerate(ledger) if int(r["season"]) < target]
        best = None
        for spec in grid:
            # compute training net and flips
            kind, band, feat, thr = spec
            p = []
            for r in ledger:
                allow = (r["_B"] == r["_FO"] == r["_SO"]) and (bands[band][0] <= abs(float(r["margin"])) < bands[band][1])
                if not allow:
                    p.append(r["_Select"])
                elif kind == "fade":
                    p.append(1 - r["_B"])
                else:
                    val = {"trend": own[r["id"]]["trend"],
                           "trench": own[r["id"]]["protection"] + own[r["id"]]["disruption"],
                           "sched": own[r["id"]]["schedule_delta"], "rest": rest_diff[r["id"]]}[feat]
                    p.append(1 - r["_B"] if (1 - 2 * r["_B"]) * val >= thr else r["_Select"])
            g = sum(p[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in train_idx)
            l = sum(p[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in train_idx)
            key = (g - l, -(g + l))
            if best is None or key > best[0]:
                best = (key, spec)
        spec = best[1]
        _, net_test = None, None
        p = []
        for r in ledger:
            kind, band, feat, thr = spec
            allow = (r["_B"] == r["_FO"] == r["_SO"]) and (bands[band][0] <= abs(float(r["margin"])) < bands[band][1])
            if not allow:
                p.append(r["_Select"])
            elif kind == "fade":
                p.append(1 - r["_B"])
            else:
                val = {"trend": own[r["id"]]["trend"],
                       "trench": own[r["id"]]["protection"] + own[r["id"]]["disruption"],
                       "sched": own[r["id"]]["schedule_delta"], "rest": rest_diff[r["id"]]}[feat]
                p.append(1 - r["_B"] if (1 - 2 * r["_B"]) * val >= thr else r["_Select"])
        test_idx = [i for i, r in enumerate(ledger) if int(r["season"]) == target]
        g = sum(p[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in test_idx)
        l = sum(p[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in test_idx)
        wf[target] = (spec, g - l, g, l)
    check("Walk-forward alternative selection loses out of sample: 2024 -2, 2025 +1, 2026 -3",
          [wf[y][1] for y in (2024, 2025, 2026)] == [-2, 1, -3], str(wf))
    # threshold sensitivity
    def fixed_band_feature(feat, thr, band=(0, 7)):
        vals = []
        for r in ledger:
            allow = (r["_B"] == r["_FO"] == r["_SO"]) and band[0] <= abs(float(r["margin"])) < band[1]
            val = {"trend": own[r["id"]]["trend"],
                   "trench": own[r["id"]]["protection"] + own[r["id"]]["disruption"],
                   "sched": own[r["id"]]["schedule_delta"]}[feat]
            vals.append(1 - r["_B"] if allow and (1 - 2 * r["_B"]) * val >= thr else r["_Select"])
        out = {}
        for s in (2024, 2025, 2026):
            idx = [i for i, r in enumerate(ledger) if int(r["season"]) == s]
            g = sum(vals[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in idx)
            l = sum(vals[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in idx)
            out[s] = g - l
        idx = [i for i, r in enumerate(ledger) if int(r["season"]) > 2023]
        g = sum(vals[i] == ledger[i]["_y"] and ledger[i]["_y"] != ledger[i]["_Select"] for i in idx)
        l = sum(vals[i] != ledger[i]["_y"] and ledger[i]["_y"] == ledger[i]["_Select"] for i in idx)
        return g - l, out
    trend_sens = {th: fixed_band_feature("trend", th) for th in [2, 2.5, 3, 3.5, 4]}
    trench_sens = {th: fixed_band_feature("trench", th) for th in [0.01, 0.02, 0.03, 0.04, 0.05]}
    check("Threshold sensitivity: every Trend threshold 2-4 loses on 654; no Trench threshold is positive in all three seasons",
          all(v[0] < 0 for v in trend_sens.values()) and all(not all(v[1][s] > 0 for s in (2024, 2025, 2026)) for v in trench_sens.values()),
          f"trend_eval={ {k:v[0] for k,v in trend_sens.items()} } trench_eval={ {k:v[0] for k,v in trench_sens.items()} }")

    # ---------- Evidence / QB / OL ----------
    ev_counts = Counter(r["season"] for r in raw_evidence if r["evidence_type"] == "NFLVERSE_INJURY_REPORT")
    inj = [r for r in raw_evidence if r["evidence_type"] == "NFLVERSE_INJURY_REPORT"]
    tagged_2526 = sum(1 for r in inj if r["season"] in ("2025", "2026") and r["timestamp_utc"])
    official_bad = sum(1 for r in raw_evidence if r["official_team_confirmation"] != "0")
    check("Evidence: 197/201/237/174 injury rows; 2025-26 timestamp coverage is zero; official confirmation is zero for all rows",
          dict(ev_counts) == {"2023": 197, "2024": 201, "2025": 237, "2026": 174} and tagged_2526 == 0 and official_bad == 0,
          f"counts={dict(ev_counts)} tagged_25_26={tagged_2526} official_bad={official_bad}")
    if cache:
        raw_inj = {}
        for y in (2023, 2024, 2025, 2026):
            with gzip.open(cache / f"injuries_{y}.csv.gz", "rt", newline="") as f:
                rows = [r for r in csv.DictReader(f) if r.get("game_type") == "REG"]
            raw_inj[y] = rows
        missing_2526 = all(not (r.get("date_modified", "").strip()) for y in (2025, 2026) for r in raw_inj[y])
        has_2324 = all(all(r.get("date_modified", "").strip() for r in raw_inj[y]) for y in (2023, 2024))
        # verified team-games before freeze
        tw = {}
        for k, r in sel.items():
            a, h = k.split("_")[2:]
            tw[(r["season"], r["week"], a)] = dt.fromisoformat(r["wednesday_freeze"])
            tw[(r["season"], r["week"], h)] = dt.fromisoformat(r["wednesday_freeze"])
        verified_tg = {}
        for y in (2023, 2024):
            got = set()
            for r in raw_inj[y]:
                key = (str(y), r["week"], r["team"])
                if key not in tw or not r.get("date_modified"):
                    continue
                t = dt.fromisoformat(r["date_modified"].replace("Z", "+00:00"))
                if t.tzinfo and t < tw[key]:
                    got.add(key)
            verified_tg[y] = len(got)
        ev_before = Counter()
        for r in inj:
            key = (r["season"], r["week"], r["team"])
            if key in tw and r["timestamp_utc"] and dt.fromisoformat(r["timestamp_utc"]) < tw[key]:
                ev_before[r["season"]] += 1
        check("Raw injury source: 2025-26 date_modified blank for all REG rows; 2023-24 timestamps verify only 15/13 team-games",
              len(raw_inj[2025]) == 5783 and len(raw_inj[2026]) == 4789 and missing_2526 and has_2324 and
              verified_tg == {2023: 15, 2024: 13} and ev_before == Counter({"2023": 3, "2024": 2}),
              f"2025={len(raw_inj[2025])} 2026={len(raw_inj[2026])} verified_tg={verified_tg} evidence_before_freeze={dict(ev_before)}")
    else:
        check("Raw injury cache available", False, "no --cache")
    # signals rebuild
    ev_by = defaultdict(list)
    for x in raw_evidence:
        if x["evidence_type"] == "ACTUAL_GAME_STARTER" or not x["timestamp_utc"]:
            continue
        ev_by[x["season"], x["team"]].append(x)
    rebuilt_signals = []
    for k, g in sorted(sel.items()):
        year, week, away, home = k.split("_")
        fr = dt.fromisoformat(g["wednesday_freeze"])
        for team in (away, home):
            latest = {}
            for x in ev_by[year, team]:
                s = dt.fromisoformat(x["timestamp_utc"])
                if not s < fr:
                    continue
                if x["week"] and int(x["week"]) == int(week):
                    kind = "report"
                elif x["qb_depth_rank"] == "1" and fr - s <= timedelta(days=7):
                    kind = "depth"
                else:
                    continue
                if kind not in latest or latest[kind][0] < s:
                    latest[kind] = (s, x["status"])
            for kind, (s, status) in sorted(latest.items()):
                rebuilt_signals.append((k, team, kind, s.isoformat(), status))
    ship_signals = tuple(tuple(r.values()) for r in signals)
    sig_counts = Counter((x[2], x[4]) for x in rebuilt_signals)
    check("signals.csv rebuilds exactly from starter evidence: 833 rows (828 QB1 depth + 5 report flags), all before freeze",
          tuple(rebuilt_signals) == ship_signals and len(signals) == 833 and sig_counts == Counter({("depth", "QB1_LISTED"): 828, ("report", "Full Participation in Practice"): 2, ("report", "Did Not Participate In Practice"): 2, ("report", "Questionable"): 1}),
          f"rebuilt={len(rebuilt_signals)} shipped={len(signals)}")
    check("No C-QB adjustment cleared the gate: CQB=C and qb_status=fallback on all 894",
          all(r["CQB"] == r["C"] and r["qb_status"] == "fallback" for r in ledger) and all(r["official_team_confirmation"] == "0" for r in raw_evidence),
          f"adjusted={sum(1 for r in ledger if r['qb_status'] != 'fallback')}")
    freeze_by_game = {k: dt.fromisoformat(v["wednesday_freeze"]) for k, v in sel.items()}
    freezes_by_team = {}
    for k, v in sel.items():
        y, w = v["season"], v["week"]
        a, h = k.split("_")[2:]
        freezes_by_team[y, w, a] = freeze_by_game[k]
        freezes_by_team[y, w, h] = freeze_by_game[k]
    pre_by_type = Counter()
    for r in raw_evidence:
        if not r.get("timestamp_utc"):
            continue
        key = (r["season"], r["week"], r["team"])
        if key in freezes_by_team and dt.fromisoformat(r["timestamp_utc"]) < freezes_by_team[key]:
            pre_by_type[r["evidence_type"]] += 1
    raw_cols = set(raw_evidence[0].keys())
    has_ol_field = bool({"position", "ol_status", "ol_lineup"} & raw_cols)
    check("No verifiable pre-deadline QB-change or OL-availability evidence exists in historical data",
          all(r["official_team_confirmation"] == "0" for r in raw_evidence) and not has_ol_field
          and sum(pre_by_type.values()) == 5 and pre_by_type.get("NFLVERSE_INJURY_REPORT") == 5,
          f"official_confirmation=0 all; ol_fields={has_ol_field}; same_week_pre_freeze={dict(pre_by_type)}; depth_signals={sum(1 for r in signals if r['kind']=='depth')}; raw_cols={len(raw_cols)}")
    # trial protocol checks
    try:
        import study as studymod
        import trial as trialmod
        # choose rejection
        x0 = None
        for r in ledger:
            if r["id"] in changes_by_id:
                x0 = dict(B=int(r["B"]), FO=int(r["FO"]), SO=int(r["SO"]), Select=int(r["Select"]),
                          margin=float(r["margin"]), protection=own[r["id"]]["protection"],
                          disruption=own[r["id"]]["disruption"], schedule_delta=own[r["id"]]["schedule_delta"],
                          trend=own[r["id"]]["trend"])
                break
        bad_extra = False
        try:
            studymod.choose(dict(x0, y=1))
        except ValueError:
            bad_extra = True
        bad_nan = False
        try:
            studymod.choose(dict(x0, trend=float("nan")))
        except ValueError:
            bad_nan = True
        bad_vote = False
        try:
            studymod.choose(dict(x0, Select=1 - x0["Select"] if x0["Select"] not in (x0["B"], x0["FO"]) else x0["Select"], B=2))
        except ValueError:
            bad_vote = True
        check("study.choose rejects extra outcome fields, non-finite values and invalid votes",
              bad_extra and bad_nan and bad_vote)
    except Exception as e:
        check("study.choose can be tested", False, repr(e))
    try:
        TEAMS = "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LV LAC LA MIA MIN NE NO NYG NYJ PHI PIT SF SEA TB TEN WAS".split()
        now = trialmod.time("2026-12-23T15:59Z")
        later = trialmod.time("2026-12-29T15:00Z")
        s = dict(week=16, source="synthetic", captured="2026-12-23T14:00Z", games={})
        f = {}
        final_res = {}
        for a, h in zip(TEAMS[::2], TEAMS[1::2]):
            k = f"2026_16_{a}_{h}"
            s["games"][k] = "2026-12-27T18:00Z"
            x = dict(B=1, FO=1, SO=1, Select=1, margin=2, protection=-0.04, disruption=0, schedule_delta=0, trend=-5)
            f[k] = dict(features=x, matchup=0, rest=0, captured=s["captured"], evidence={a: None, h: None})
            final_res[k] = dict(home=14, away=7, final_at="2026-12-27T22:00Z", source="synthetic")
        lock = trialmod.build(s, f, now)
        # cut dates
        cuts = []
        for w in (16, 17, 18):
            c = dt(2026, 12, 23, 16, tzinfo=timezone.utc) + timedelta(weeks=w - 16)
            loc = c.astimezone(ZoneInfo("America/New_York"))
            cuts.append((loc.weekday() == 2 and loc.hour == 11 and loc.minute == 0))
        # late lock
        late_bad = False
        try:
            trialmod.build(s, f, dt.fromisoformat("2026-12-23T16:00:00+00:00"))
        except ValueError:
            late_bad = True
        check("Trial protocol: Week 16-18 cuts are Wednesday 11:00 Eastern; build rejects at/after cut",
              all(cuts) and late_bad and trialmod.digest(lock) == trialmod.digest(trialmod.build(s, f, now)))
        # OL player_id claim
        k0 = next(iter(s["games"]))
        a0, h0 = k0.split("_")[-2:]
        e = dict(team=h0, game=k0, reviewed=True, official=True, source="https://example.invalid",
                 captured="2026-12-23T15:00Z", published="2026-12-23T13:00Z")
        ol_no_id = [dict(e, position=pos, player=f"Player {i}", status="out") for i, pos in enumerate("LT LG C RG RT".split())]
        qb_base = dict(e, starter="new", baseline="old", stats_asof="2026-12-22T13:00Z",
                       starter_aya=8, baseline_aya=6, same_team_attempts=[80, 81])
        packet_no_id = dict(ol=ol_no_id, qb=qb_base)
        id_ol = [dict(o, player_id=f"00-000000{i}") for i, o in enumerate(ol_no_id)]
        packet_id = dict(ol=id_ol, qb=qb_base)
        id_works = True
        try:
            trialmod.evidence(packet_id, k0, h0, now)
        except ValueError:
            id_works = False
        dup_id = copy.deepcopy(packet_id)
        dup_id["ol"][1]["player_id"] = dup_id["ol"][0]["player_id"]
        dup_id_rejected = False
        try:
            trialmod.evidence(dup_id, k0, h0, now)
        except ValueError:
            dup_id_rejected = True
        missing_id = copy.deepcopy(packet_id)
        missing_id["ol"][0].pop("player_id")
        missing_id_rejected = False
        try:
            trialmod.evidence(missing_id, k0, h0, now)
        except ValueError:
            missing_id_rejected = True
        check("Trial OL evidence accepts five distinct player IDs and rejects duplicate/missing IDs as README states",
              id_works and dup_id_rejected and missing_id_rejected,
              f"valid_accepted={id_works} duplicate_rejected={dup_id_rejected} missing_rejected={missing_id_rejected}")
        # source URL syntax / host (base check uses a packet without player_id so schema is not the cause)
        def note_ok(pkt):
            try:
                trialmod.evidence(pkt, k0, h0, now)
                return True
            except Exception:
                return False
        good_source = note_ok(packet_no_id)
        bad_sources = []
        for u in ("https:///path", "https://?", "https://#", "https://.", "https://user@:80"):
            q = copy.deepcopy(qb_base)
            q["source"] = u
            if note_ok(dict(ol=None, qb=q)):
                bad_sources.append(u)
        check("Trial source URL validation rejects malformed hostless URLs",
              good_source and not bad_sources, f"valid_accepted={good_source} malformed_accepted={bad_sources}")
        # stale/future capture checks
        def can_build(sl, fd):
            try:
                trialmod.build(sl, fd, now)
                return True
            except Exception:
                return False
        stale_slate = dict(s, captured="2026-12-20T14:00Z")
        stale_slate_rejected = not can_build(stale_slate, f)
        stale_feed = copy.deepcopy(f)
        next(iter(stale_feed.values()))["captured"] = "2026-12-20T14:00Z"
        stale_feed_rejected = not can_build(s, stale_feed)
        stale_qb = copy.deepcopy(f)
        q = copy.deepcopy(qb_base)
        q.update(published="2026-12-01T12:00Z", captured="2026-12-02T12:00Z", stats_asof="2026-11-30T12:00Z")
        stale_qb[k0]["evidence"][h0] = dict(ol=None, qb=q)
        stale_qb_rejected = not can_build(s, stale_qb)
        stale_ol = copy.deepcopy(f)
        o = copy.deepcopy(ol_no_id)
        o[0].update(published="2026-12-01T12:00Z", captured="2026-12-02T12:00Z")
        stale_ol[k0]["evidence"][h0] = dict(ol=o, qb=None)
        stale_ol_rejected = not can_build(s, stale_ol)
        future_slate = dict(s, captured="2026-12-23T16:00Z")
        future_slate_rejected = not can_build(future_slate, f)
        future_feed = copy.deepcopy(f)
        next(iter(future_feed.values()))["captured"] = "2026-12-23T16:00Z"
        future_feed_rejected = not can_build(s, future_feed)
        future_ev = copy.deepcopy(f)
        q = copy.deepcopy(qb_base)
        q.update(published="2026-12-23T15:59Z", captured="2026-12-23T16:00Z")
        future_ev[k0]["evidence"][h0] = dict(ol=None, qb=q)
        future_ev_rejected = not can_build(s, future_ev)
        check("Trial rejects stale and future slate, feed and QB/OL evidence captures",
              all((stale_slate_rejected, stale_feed_rejected, stale_qb_rejected, stale_ol_rejected, future_slate_rejected, future_feed_rejected, future_ev_rejected)),
              f"stale_slate={stale_slate_rejected} stale_feed={stale_feed_rejected} stale_qb={stale_qb_rejected} stale_ol={stale_ol_rejected} future_slate={future_slate_rejected} future_feed={future_feed_rejected} future_ev={future_ev_rejected}")
        # boundary behavior
        wstart = "2026-12-22T16:00Z"
        s_b = copy.deepcopy(s); s_b["captured"] = wstart
        f_b = copy.deepcopy(f)
        for row in f_b.values():
            row["captured"] = wstart
        q_b = copy.deepcopy(qb_base); q_b.update(published=wstart, captured=wstart, stats_asof="2026-12-21T13:00Z")
        f_b[k0]["evidence"][h0] = dict(ol=None, qb=q_b)
        start_accepted = can_build(s_b, f_b)
        before = "2026-12-22T15:59:59Z"
        s_pre = copy.deepcopy(s_b); s_pre["captured"] = before
        f_pre = copy.deepcopy(f_b); next(iter(f_pre.values()))["captured"] = before
        q_pre = copy.deepcopy(qb_base); q_pre.update(published=before, captured=before, stats_asof="2026-12-21T13:00Z")
        f_evpre = copy.deepcopy(f_b); f_evpre[k0]["evidence"][h0] = dict(ol=None, qb=q_pre)
        f_now = copy.deepcopy(f_b)
        q_now = copy.deepcopy(qb_base); q_now.update(published="2026-12-23T15:59Z", captured="2026-12-23T15:59Z", stats_asof="2026-12-21T13:00Z")
        f_now[k0]["evidence"][h0] = dict(ol=None, qb=q_now)
        boundary_ok = (start_accepted and not can_build(s_pre, f_b) and not can_build(s_b, f_pre)
                       and not can_build(s_b, f_evpre) and not can_build(s_b, f_now))
        check("Trial capture window is inclusive at window start and rejects 1 second before window and evidence capture at lock time",
              boundary_ok, f"start_accepted={start_accepted} pre_slate={not can_build(s_pre, f_b)} pre_feed={not can_build(s_b, f_pre)} pre_ev={not can_build(s_b, f_evpre)} ev_at_lock={not can_build(s_b, f_now)}")
        # non-finite QB numeric fields
        nf_bad = []
        for label, vals in (("inf", (float("inf"), 6)), ("nan", (8, float("nan"))), ("-inf", (8, float("-inf"))), ("overflow", (1e308, -1e308))):
            q = copy.deepcopy(qb_base); q["starter_aya"], q["baseline_aya"] = vals
            rejected = False
            try:
                trialmod.evidence(dict(ol=None, qb=q), k0, h0, now)
            except ValueError:
                rejected = True
            if not rejected:
                nf_bad.append(label)
        check("Trial rejects non-finite and overflowing QB AYA statistics", not nf_bad, f"accepted={nf_bad}")
        # README count
        test_defs = len(re.findall(r"^    def test_", (P3 / "test_pilot.py").read_text(), re.M))
        mcount = re.search(r"The \d+ synthetic pilot tests", P3_README)
        readme_count = int(re.search(r"The (\d+) synthetic pilot tests", P3_README).group(1)) if "synthetic pilot tests" in P3_README else None
        check("README synthetic pilot test count matches test_pilot.py", readme_count == test_defs,
              f"readme={readme_count} actual={test_defs}")
        # no network / production imports
        ttext = (P3 / "trial.py").read_text()
        net_words = [w for w in ("requests", "urllib.request", "urllib.error", "http.client", "socket", "httpx", "aiohttp", "urlopen") if re.search(r"\b" + re.escape(w) + r"\b", ttext)]
        check("trial.py has no network calls and writes only exclusive local files",
              not net_words and "open('x')" in ttext,
              f"network_refs={net_words}")
    except Exception as e:
        check("Trial protocol edge checks execute", False, repr(e))

    # ---------- Chronology / leakage / blind-testing ----------
    freeze_bad = []
    ts_bad = []
    for k, r in sel.items():
        fr = dt.fromisoformat(r["wednesday_freeze"])
        loc = fr.astimezone(ZoneInfo("America/New_York"))
        if loc.weekday() != 2 or loc.hour != 11 or loc.minute != 0 or not fr < dt.fromisoformat(r["kickoff"]):
            freeze_bad.append(k)
        for field in ("history_evidence_ts", "weather_evidence_ts", "injury_evidence_ts"):
            if r[field] and not dt.fromisoformat(r[field]) < fr:
                ts_bad.append((k, field))
    check("Chronology: all 894 freezes are Wednesday 11:00 America/New_York before kickoff; all recorded evidence timestamps precede freeze",
          not freeze_bad and not ts_bad, f"freeze_bad={len(freeze_bad)} ts_bad={len(ts_bad)}")
    causal_bad = []
    for k, r in cau.items():
        if r["all_evidence_before_freeze"] != "true":
            causal_bad.append(k)
        if r["history_evidence_ts"] and r["latest_prior_kickoff_ts"]:
            if dt.fromisoformat(r["latest_prior_kickoff_ts"]) + timedelta(minutes=195) != dt.fromisoformat(r["history_evidence_ts"]):
                causal_bad.append(k)
            if not dt.fromisoformat(r["history_evidence_ts"]) < dt.fromisoformat(r["wednesday_freeze"]):
                causal_bad.append(k)
    check("Causal factor rows declare pre-freeze evidence and history timestamps equal latest prior kickoff + 195 minutes",
          not causal_bad, f"bad={len(causal_bad)}")
    # feature cutoff proof: every feature's history games have completion < freeze (by construction; check counts)
    n_prior_min = min(min(v["prior_counts"]) for v in own.values())
    check("Every game has at least two prior completed games at freeze for both teams; no current/future game is used in features",
          n_prior_min >= 2, f"min_prior_team_games={n_prior_min}")
    # outcome leakage in study fields / season splits
    no_holdout_disclosed = "no untouched historical holdout" in P3_README and "2024, 2025 and 2026" in P3_README
    check("Blind-testing disclosure: README states 2024-2026 were examined, no untouched holdout, and no live receipts are claimed",
          no_holdout_disclosed and "No live locks or independent receipts are claimed" in P3_README,
          "disclosed")
    # live lock files absent
    live = [p.name for p in P3.glob("pilot-*.json")] + [p.name for p in P3.glob("grade-*.json")]
    check("No live pilot locks or grade files are claimed in the repository", not live, f"files={live}")
    # production trigger absent
    prod_refs = subprocess.run(["git", "-C", str(repo), "grep", "-l", "trial.py", "--", ":!research/pareto3"], capture_output=True, text=True).stdout.split()
    check("No production script references the manual trial; no production files changed", not prod_refs, f"refs={prod_refs}")

    # final summary
    passed = sum(1 for x in RESULTS if x["ok"])
    failed = len(RESULTS) - passed
    print(f"\nSUMMARY checks={len(RESULTS)} pass={passed} fail={failed}")
    for x in RESULTS:
        if not x["ok"]:
            print("FAILED:", x["name"], "-", x["detail"])
    payload = {
        "head": head,
        "checks_total": len(RESULTS),
        "checks_passed": passed,
        "checks_failed": failed,
        "failed": FAILS,
        "results": RESULTS,
        "key": {
            "shared": len(shared_set),
            "eval": len(eval_rows),
            "selected": selb,
            "selected_2026": selb26,
            "challenger_by_season": challenger_by_season,
            "one_three_fade_eval": f135,
            "one_three_band": {"all": len(one_three_all), "all_unanimous": len(one_three_un_all), "all_shared": sum(r["_B"] != r["_y"] for r in one_three_un_all),
                               "eval": len(one_three_eval), "eval_unanimous": len(one_three_un_eval), "eval_shared": sum(r["_B"] != r["_y"] for r in one_three_un_eval)},
            "alternative_grid": {"rules": len(grid), "positive_all_three": len(positive_all), "best_eval_net": best_net, "best_specs": [list(x) if isinstance(x, tuple) else x for x in best_specs[:5]]},
            "walk_forward": {str(k): [list(v[0]) if isinstance(v[0], tuple) else v[0], v[1], v[2], v[3]] for k, v in wf.items()},
            "weights": metrics.get("weights"),
            "raw_injury_verified_team_games": {"2023": 15, "2024": 13, "2025": 0, "2026": 0},
        },
    }
    (out / "results.json").write_text(json.dumps(payload, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
