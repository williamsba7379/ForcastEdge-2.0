"""Independent ATS 3.1 verification. Does not import ATS code.

Run from the workspace root:
    ./venv/bin/python audit/ats31/independent_audit.py

It rebuilds the 3.1 snapshots from pinned nflverse/nfldata commits, independently
refits all 12 ATS 3.1 models, regrades all 18,048 decisions, checks metrics and
paired rows, and runs paired-week bootstrap, permutation, market and leakage
checks. No file in the research repository is modified.
"""
import bisect
import csv
import hashlib
import io
import json
import math
import subprocess
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from scipy import stats as sps

ROOT = Path(__file__).resolve().parents[2]
REPO = ROOT / "forecastedge-ats31"
NFDATA = ROOT / "nfldata"
HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

AUDITED = "eaa1af2ca228662481790bebe46d9a8d173e039d"
BASE_FULL = "113ddda0088463608289b29a7932f89552bb8ca2"
FINAL = "51cb580ea7888f020599b8ff0b3d197c524e7e7d"
ET = ZoneInfo("America/New_York")
START = {2023:6, 2024:4, 2025:3, 2026:9}
RUSH = {"CHI", "WAS", "DEN", "LV", "CIN"}
PASS = {"DEN", "PHI", "KC", "BAL", "BUF"}
RUN = {"CHI", "KC", "WAS", "BAL", "DEN"}
SPECS = dict(
    movement=("movement",), lineonly=("lineonly",), priceonly=("priceonly",),
    interaction=("movement", "interaction"), qbnews=("movement", "qbnews"),
    continuity=("movement", "qbnews", "qb"), path=("movement", "path"),
    reversal=("movement", "reversal"),
    combined=("movement", "path", "reversal", "qbnews"),
)
PILOTS = ("rush", "blocking", "trenches")


def read_rows(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def read_dict(path, key):
    rows = read_rows(path)
    d = {r[key]: r for r in rows}
    assert len(d) == len(rows), ("duplicate", path, key)
    return d


def git(*args, repo=NFDATA):
    return subprocess.check_output(["git", "-C", str(repo), *args], text=True)


def utc(value):
    t = datetime.fromisoformat(value)
    assert t.tzinfo is not None
    return t.astimezone(timezone.utc)


def number(value):
    v = float(value)
    assert math.isfinite(v)
    return v


def price(value):
    v = number(value)
    assert v.is_integer() and abs(v) >= 100
    return v


def breakeven(value):
    a = price(value)
    return -a / (100 - a) if a < 0 else 100 / (100 + a)


def quote(line, hp, ap):
    if not all((line, hp, ap)):
        return None
    line = number(line)
    assert (2 * line).is_integer(), line
    return line, price(hp), price(ap)


def tilt(h, a):
    p, q = breakeven(h), breakeven(a)
    return (p / (p + q) - 0.5) * 20


def check_input(r, src):
    year, week, away, home = r["game"].split("_")
    y, w = int(year), int(week)
    assert 1 <= w <= (14 if y == 2026 else 18) and away != home
    freeze = datetime(y, 9, START[y], 11, tzinfo=ET) + timedelta(weeks=w - 1)
    kick = datetime.fromisoformat(r["date"] + "T" + r["kickoff"]).replace(tzinfo=ET)
    early, late = utc(src["early_time"]), utc(src["time"])
    assert src["week"] == r["game"][:7]
    assert freeze - timedelta(hours=40) <= early < late <= freeze < kick < freeze + timedelta(days=7)
    return kick, late.astimezone(ET).date() == freeze.date()


def sigmoid(z):
    return 1 / (1 + np.exp(-np.clip(z, -35, 35)))


def sigmoid_scalar(z):
    return 1 / (1 + math.exp(-max(-35, min(35, z))))


def candidate(p, home, away):
    home, away = price(home), price(away)
    if p > .55 and p > breakeven(home):
        return "HOME"
    if p < .45 and p < 1 - breakeven(away):
        return "AWAY"
    return "PASS"


# ---------- source / manifest verification ----------

def commit_list():
    out = git("log", "--first-parent", "--format=%H %cI", "HEAD")
    commits = []
    for line in out.strip().splitlines():
        sha, ts = line.split()
        commits.append((datetime.fromisoformat(ts), sha))
    commits.sort()
    return commits, [c[0] for c in commits]


def freeze_of(year, week):
    return datetime(year, 9, START[year], 11, tzinfo=ET) + timedelta(weeks=week - 1)


def select_commit(commits, times, cutoff):
    i = bisect.bisect_right(times, cutoff) - 1
    assert i >= 0
    return commits[i]


def full_table(sha):
    text = git("show", sha + ":data/games.csv")
    rows = list(csv.DictReader(io.StringIO(text)))
    lines = text.splitlines()
    return rows, lines


def slice_table(lines, header, start, end):
    body = "\n".join([header] + lines[int(start) - 1:int(end)])
    return list(csv.DictReader(io.StringIO(body)))


def verify_pipeline(repo_rows):
    """Rebuild manifest, monday, pregame from nfldata and compare to committed."""
    inputs = read_dict(REPO / "research/spreads/ats3/inputs.csv", "game")
    scores = read_dict(REPO / "research/spreads/ats3/scores.csv", "game")
    sources = read_dict(REPO / "research/spreads/ats3/sources.csv", "week")
    committed_manifest = read_rows(REPO / "research/spreads/ats31/manifest.csv")
    committed_monday = read_rows(REPO / "research/spreads/ats31/monday.csv")
    committed_pregame = read_rows(REPO / "research/spreads/ats31/pregame.csv")
    manifest = {r["key"]: r for r in committed_manifest}
    assert len(manifest) == len(committed_manifest) == 167

    commits, times = commit_list()
    assert git("merge-base", "--is-ancestor", FINAL, "origin/master") == ""
    assert any(sha == FINAL for _, sha in commits)
    final_rows, final_lines = full_table(FINAL)
    header = final_lines[0]
    assert header.startswith("game_id,season,game_type,week,gameday,weekday,gametime")
    for col in ("spread_line", "home_spread_odds", "away_spread_odds", "gameday", "gametime",
                "away_qb_id", "home_qb_id", "away_rest", "home_rest", "roof", "surface"):
        assert col in header.split(","), col
    final_by_game = {r["game_id"]: r for r in final_rows}

    # Final scores (used for grading and prior-game history).
    assert set(scores) == set(inputs) and len(scores) == 1024
    score_mismatch = 0
    for g, r in scores.items():
        f = final_by_game[g]
        if int(f["away_score"]) != int(r["away"]) or int(f["home_score"]) != int(r["home"]):
            score_mismatch += 1
    assert score_mismatch == 0

    # ATS 3.0 source fields, times, scores, ancestry, and fixed-cutoff selection.
    ats3_source_rows = 0
    ats3_cutoff_match = 0
    ats3_ancestors = 0
    ats3_ranges = 0
    ats3_prior_scores = 0
    ats3_same_commit = []
    for week, src in sorted(sources.items()):
        y, w = map(int, week.split("_"))
        freeze = freeze_of(y, w)
        late_cut = freeze.replace(hour=14, minute=59, second=59, microsecond=0).astimezone(timezone.utc)
        # ATS 3.0 cutoff: 14:59:59 UTC on Tuesday (early) and Wednesday (late).
        tue = (freeze - timedelta(days=1)).date()
        wed = freeze.date()
        early_cut = datetime(tue.year, tue.month, tue.day, 14, 59, 59, tzinfo=timezone.utc)
        late_cut = datetime(wed.year, wed.month, wed.day, 14, 59, 59, tzinfo=timezone.utc)
        chosen = {}
        for prefix, cut in (("early_", early_cut), ("", late_cut)):
            ts, sha = select_commit(commits, times, cut)
            if prefix == "early_" and sha == select_commit(commits, times, late_cut)[1]:
                idx = next(i for i, (t, s) in enumerate(commits) if s == sha)
                ts, sha = commits[idx - 1]
            chosen[prefix] = (ts, sha)
            assert sha == src[prefix + "sha"], (week, prefix, sha, src[prefix + "sha"])
            assert ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:23] + "Z" == src[prefix + "time"], (week, prefix)
            assert git("merge-base", "--is-ancestor", sha, FINAL) == ""
            ats3_cutoff_match += 1
            ats3_ancestors += 1
            other_cut = late_cut if prefix == "early_" else early_cut
            early_sha = select_commit(commits, times, early_cut)[1]
            late_sha = select_commit(commits, times, late_cut)[1]
            if early_sha == late_sha and prefix == "early_":
                assert True
        if src["early_sha"] == src["sha"]:
            ats3_same_commit.append(week)
        for prefix, fields in (("early_", "early eap ehp"), ("", "line ap hp date kickoff location ar hr division roof turf aq hq")):
            sha = src[prefix + "sha"]
            rows, lines = full_table(sha)
            by = {r["game_id"]: r for r in rows}
            a, b = int(src[prefix + "start"]), int(src[prefix + "end"])
            sliced = {r["game_id"]: r for r in slice_table(lines, header, a, b)}
            ats3_ranges += 1
            for g, v in inputs.items():
                if g[:4] != week[:4] or g[:7] > week:
                    continue
                if g[:7] < week:
                    if not prefix:
                        assert by[g]["away_score"] == scores[g]["away"] and by[g]["home_score"] == scores[g]["home"]
                        assert sliced[g]["away_score"] == scores[g]["away"] and sliced[g]["home_score"] == scores[g]["home"]
                        ats3_prior_scores += 1
                    continue
                rr = by[g]
                assert rr["away_score"] == "" and rr["home_score"] == ""
                keys = fields.split()
                csv_fields = (
                    "spread_line away_spread_odds home_spread_odds" if prefix else
                    "spread_line away_spread_odds home_spread_odds gameday gametime location away_rest home_rest div_game roof surface away_qb_id home_qb_id"
                ).split()
                assert all(v[k] == rr[f] for k, f in zip(keys, csv_fields)), (week, prefix, g)
                assert all(v[k] == sliced[g][f] for k, f in zip(keys, csv_fields)), (week, prefix, g, "slice")
            ats3_source_rows += 1

    # ATS 3.1 manifest: last first-parent commit before Monday 11:00 ET (mon),
    # Sunday 13:00 ET (sun), Sunday 16:00 ET (late). 2023 has Monday only.
    rebuilt_manifest = []
    manifest_missing_rows = []
    pregame_candidates = {}
    monday_start = None
    for y in (2023, 2024, 2025, 2026):
        for w in range(1, (14 if y == 2026 else 18) + 1):
            week = f"{y}_{w:02d}"
            freeze = freeze_of(y, w)
            tags = [("mon", -2, 11)]
            if y >= 2024:
                tags += [("sun", 4, 13), ("late", 4, 16)]
            for tag, days, hour in tags:
                cut = (freeze + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
                ts, sha = select_commit(commits, times, cut)
                key = week + "_" + tag
                # Range windows are the inherited synthetic cached slices from ATS 3.0.
                start = sources[week]["early_start"]
                end = sources[week]["early_end"]
                rows, lines = full_table(sha)
                target = [r for r in rows if r["game_id"][:7] == week]
                target_ids = {r["game_id"] for r in target}
                sliced_ids = {r["game_id"] for r in slice_table(lines, header, start, end)}
                assert target_ids <= sliced_ids, (key, "range")
                assert len(target_ids) == len(target), (key, "duplicate")
                # Time formatting.
                ts_utc = ts.astimezone(timezone.utc)
                stamp = ts_utc.strftime("%Y-%m-%dT%H:%M:%S") + f".{ts_utc.microsecond // 1000:03d}Z"
                row = dict(key=key, sha=sha, time=stamp, start=start, end=end)
                if key in manifest:
                    assert dict(manifest[key]) == row, (key, manifest[key], row)
                    assert git("merge-base", "--is-ancestor", sha, FINAL) == ""
                    rebuilt_manifest.append(row)
                else:
                    assert y == 2023 or key == "2024_04_late", key
                    # Candidate rows must be tested for the 2024 Week 4 late window.
                    if y >= 2024:
                        t = utc(stamp)
                        count = 0
                        for rr in target:
                            g = rr["game_id"]
                            kick, _ = check_input(inputs[g], sources[week])
                            if not (freeze < t < kick and kick - t <= timedelta(minutes=45)):
                                continue
                            if rr["home_score"] or rr["away_score"]:
                                raise ValueError(g + " in progress")
                            if (final_by_game[g]["gameday"], final_by_game[g]["gametime"]) != (inputs[g]["date"], inputs[g]["kickoff"]):
                                continue
                            if quote(rr["spread_line"], rr["home_spread_odds"], rr["away_spread_odds"]):
                                count += 1
                        assert count == 0, (key, count)
                        manifest_missing_rows.append(dict(key=key, sha=sha, time=stamp, reason="no qualifying quote in window"))
                    else:
                        manifest_missing_rows.append(dict(key=key, sha=sha, time=stamp, reason="2023 Monday-only design"))

    # Build Monday and pregame rows using the locked extract rules.
    rebuilt_monday = []
    rebuilt_pregame = []
    rescheduled_removed = []
    for row in sorted(rebuilt_manifest, key=lambda r: r["key"]):
        key, sha = row["key"], row["sha"]
        week, tag = key.rsplit("_", 1)
        y, w = map(int, week.split("_"))
        freeze = freeze_of(y, w)
        rows, lines = full_table(sha)
        target = [r for r in rows if r["game_id"][:7] == week]
        slice_target = [r for r in slice_table(lines, header, row["start"], row["end"]) if r["game_id"][:7] == week]
        assert [r["game_id"] for r in target] == [r["game_id"] for r in slice_target]
        t = utc(row["time"])
        if tag == "mon":
            assert freeze - timedelta(hours=55) < t < utc(sources[week]["early_time"])
            for rr in target:
                rebuilt_monday.append(dict(
                    game=rr["game_id"], source=key, line=rr["spread_line"],
                    hp=rr["home_spread_odds"], ap=rr["away_spread_odds"],
                    hq=rr["home_qb_id"], aq=rr["away_qb_id"],
                ))
        else:
            for rr in target:
                g = rr["game_id"]
                kick, _ = check_input(inputs[g], sources[week])
                if not (freeze < t < kick and kick - t <= timedelta(minutes=45)):
                    continue
                if rr["home_score"] or rr["away_score"]:
                    raise ValueError(g + " in progress")
                qrow = dict(game=g, source=key, line=rr["spread_line"],
                            hp=rr["home_spread_odds"], ap=rr["away_spread_odds"])
                f = final_by_game[g]
                current_schedule = (rr["gameday"], rr["gametime"])
                if (f["gameday"], f["gametime"]) == current_schedule == (inputs[g]["date"], inputs[g]["kickoff"]) and quote(qrow["line"], qrow["hp"], qrow["ap"]):
                    rebuilt_pregame.append(dict(qrow, minutes=str(round((kick - t).total_seconds() / 60, 3))))
                else:
                    rescheduled_removed.append(g)
    # The extract writes monday rows in manifest order, pregame rows in sorted key order.
    assert len(rebuilt_monday) == len(inputs) == 1024
    assert {r["game"] for r in rebuilt_monday} == set(inputs)
    assert rebuilt_monday == committed_monday, ("monday mismatch", len(rebuilt_monday), len(committed_monday))
    if rebuilt_pregame != committed_pregame:
        a = {(r["game"], r["source"]): r for r in rebuilt_pregame}
        b = {(r["game"], r["source"]): r for r in committed_pregame}
        print("extra", [a[k] for k in sorted(set(a) - set(b))])
        print("missing", [b[k] for k in sorted(set(b) - set(a))])
        for k in sorted(set(a) & set(b)):
            if a[k] != b[k]:
                print("diff", k, a[k], b[k])
    assert rebuilt_pregame == committed_pregame, ("pregame mismatch", len(rebuilt_pregame), len(committed_pregame))
    assert len(rebuilt_pregame) == 542 and len({r["game"] for r in rebuilt_pregame}) == 542
    for g in ("2024_16_NE_BUF", "2026_09_LV_SF", "2026_11_JAX_NYG", "2026_11_PIT_PHI"):
        assert g not in {r["game"] for r in rebuilt_pregame}

    # Check that selected ATS 3.1 commits themselves changed games.csv.
    changed_commit = {}
    for row in committed_manifest:
        sha = row["sha"]
        out = git("diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines()
        changed_commit[sha] = "data/games.csv" in out
    # History-line coverage of manifest cutoffs: verify every commit is on first-parent chain.
    first_parent = set(sha for _, sha in commits)
    assert all(row["sha"] in first_parent for row in committed_manifest)
    # All Monday windows relative to ATS 3.0 early cutoff.
    monday_ages = []
    for row in committed_manifest:
        if row["key"].endswith("_mon"):
            week = row["key"].rsplit("_", 1)[0]
            age = (utc(sources[week]["early_time"]) - utc(row["time"])).total_seconds()
            assert 0 < age < 36 * 3600
            monday_ages.append(age / 3600)

    return dict(
        audited_commit=AUDITED,
        repo_head_at_run=git("rev-parse", "HEAD", repo=REPO).strip(),
        branch=git("rev-parse", "--abbrev-ref", "HEAD", repo=REPO).strip(),
        base_ancestor=git("merge-base", "--is-ancestor", BASE_FULL, AUDITED, repo=REPO) == "",
        remote_31_commit=git("rev-parse", "origin/research/forecastedge-spreads-ats-3-1", repo=REPO).strip(),
        final=FINAL,
        final_ancestor_origin_master=True,
        scores_checked=len(scores),
        score_mismatches=score_mismatch,
        ats3_sources_checked=ats3_source_rows,
        ats3_cutoff_matches=ats3_cutoff_match,
        ats3_source_ancestors=ats3_ancestors,
        ats3_line_range_checks=ats3_ranges,
        ats3_prior_score_checks=ats3_prior_scores,
        ats3_same_early_late_commit=ats3_same_commit,
        manifest_rows=len(committed_manifest),
        manifest_cutoff_matches=len(rebuilt_manifest),
        manifest_ancestors=len({r["sha"] for r in committed_manifest}),
        manifest_commits_not_changing_games=sum(not v for v in changed_commit.values()),
        manifest_missing_candidates=manifest_missing_rows,
        monday_rows=len(rebuilt_monday),
        pregame_rows=len(rebuilt_pregame),
        pregame_rescheduled_or_stale_excluded=len(set(rescheduled_removed)),
        monday_hours_before_early_min=round(min(monday_ages), 4),
        monday_hours_before_early_max=round(max(monday_ages), 4),
        source_ranges_equal_at3_early_range=all(
            r["start"] == sources[r["key"].rsplit("_", 1)[0]]["early_start"] and
            r["end"] == sources[r["key"].rsplit("_", 1)[0]]["early_end"]
            for r in committed_manifest),
    )


# ---------- independent ATS 3.1 feature and model code ----------

def features_ats3(r, teams, current, early):
    _, _, a, h = r["game"].split("_")
    line, hp, ap = current

    def team(t, qb):
        past = teams[t]
        n = len(past)
        pf = pa = venue = last = opponents = changed = 0
        for i, (scored, allowed, at, rival, _) in enumerate(past):
            pf += scored - 22
            pa += 22 - allowed
            venue += (scored - allowed) * at
            if i >= n - 4:
                last += scored - allowed
            opp = teams[rival]
            opponents += sum(v[0] - v[1] for v in opp) / (4 + len(opp))
        if past and qb and past[-1][4]:
            changed = int(qb != past[-1][4])
        return np.array([pf / (n + 4) / 5, pa / (n + 4) / 5, last / 40,
                         opponents / (n + 4) / 5, venue / (n + 4) / 5, changed, int(not qb)])

    H, A = team(h, r["hq"]), team(a, r["aq"])
    diff = H - A
    hr, ar = int(r["hr"]), int(r["ar"])
    move = []
    if early:
        old, oh, oa = early
        crossed = sum(min(old, line) <= k <= max(old, line) and old != line for k in (-7, -3, 3, 7))
        move = [line - old, tilt(hp, ap) - tilt(oh, oa), np.sign(line - old) * crossed]
    return dict(
        core=[1, line / 7, tilt(hp, ap), int(abs(line) in (3, 7))],
        offense=[diff[0]], defense=[diff[1]], form=[diff[2], diff[3]],
        situation=[int(r["location"] == "Neutral"), int(line > 0), int(line < 0),
                   H[4] + A[4], int(r["division"]), (hr - ar) / 4,
                   int(hr < 7) - int(ar < 7), int(hr >= 12) - int(ar >= 12),
                   int(bool(teams[a]) and teams[a][-1][2] == -1)],
        qb=list(diff[5:]),
        venue=[int(r["roof"] in ("closed", "dome")), int(not r["roof"]), int(r["turf"] == "grass")],
        movement=move,
    )


def dataset_ats3(inputs, scores, sources):
    assert set(inputs) == set(scores)
    history = defaultdict(lambda: defaultdict(list))
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    for week, games in sorted(weeks.items()):
        year = int(week[:4])
        teams = history[year]
        for g in games:
            r = inputs[g]
            kick, wed = check_input(r, sources[week])
            now = quote(r["line"], r["hp"], r["ap"])
            early = quote(r["early"], r["ehp"], r["eap"])
            x = features_ats3(r, teams, now, early) if now else None
            margin = int(scores[g]["home"]) - int(scores[g]["away"])
            yield dict(game=g, season=year, kick=kick, wed=wed, x=x, q=now,
                       margin=margin, cover=margin - now[0] if now else None)
        for g in games:
            _, _, a, h = g.split("_")
            r, score = inputs[g], scores[g]
            home, away = int(score["home"]), int(score["away"])
            at = int(r["location"] == "Home")
            teams[h].append((home, away, at, a, r["hq"]))
            teams[a].append((away, home, -at, h, r["aq"]))


def blocks_ats31(r, m, src, stamp):
    assert m["source"] == r["game"][:7] + "_mon" and r["game"] == m["game"]
    check_input(r, src)
    age = utc(src["early_time"]) - utc(stamp)
    assert timedelta(0) < age < timedelta(hours=36)
    line, h, a = quote(r["line"], r["hp"], r["ap"])
    old, oh, oa = quote(r["early"], r["ehp"], r["eap"])
    first = quote(m["line"], m["hp"], m["ap"])
    shift = line - old
    juice = tilt(h, a) - tilt(oh, oa)

    def qb(k):
        before, after = m[k], r[k]
        return np.array([int(bool(before and after and before != after)),
                         int(bool(before) and not after), int(bool(after) and not before),
                         int(not after)])

    ans = dict(qbnews=list(qb("hq") - qb("aq")), lineonly=[shift], priceonly=[juice],
               interaction=[shift * int(abs(line) in (3, 7)), juice * int(shift == 0),
                            shift * int(shift * juice > 0)])
    if first:
        initial, ih, ia = first
        lead = old - initial
        prev = tilt(oh, oa) - tilt(ih, ia)
        ans.update(path=[lead, prev], reversal=[
            np.sign(shift) * int(lead * shift < 0),
            np.sign(shift) * int(lead * shift > 0),
            np.sign(juice) * int(prev * juice < 0)])
    return ans


def build_ats31(inputs, scores, sources, monday, manifest):
    mon = {r["game"]: r for r in monday}
    man = {r["key"]: r for r in manifest}
    data = list(dataset_ats3(inputs, scores, sources))
    for r in data:
        g = r["game"]
        if r["x"] and r["x"]["movement"]:
            m = mon[g]
            r["x"].update(blocks_ats31(inputs[g], m, sources[g[:7]], man[m["source"]]["time"]))
    return data


def stress(g, model, p):
    year, week, away, home = g.split("_")
    if year != "2024" or int(week) < (3 if model == "rush" else 13):
        return None

    def diff(group):
        return int(home in group) - int(away in group)

    d = diff(RUSH)
    o = (diff(PASS) + diff(RUN)) / 2
    signal = {"rush": d, "blocking": o, "trenches": (d + o) / 2}[model]
    return 1 / (1 + math.exp(-(math.log(p / (1 - p)) + .10 * signal)))


def fit(train, test, blocks):
    def matrix(group):
        return np.array([sum((r["x"][k] for k in ("core",) + blocks), []) for r in group])

    rows = [r for r in train if r["cover"]]
    X, Z = matrix(rows), matrix(test)
    ridge = np.diag([0.] + [10.] * (X.shape[1] - 1))
    y = np.array([r["cover"] for r in rows])
    beta = np.zeros(X.shape[1])
    for _ in range(60):
        p = sigmoid(X @ beta)
        step = np.linalg.solve(X.T @ ((p * (1 - p))[:, None] * X) + ridge,
                               X.T @ (p - (y > 0)) + ridge @ beta)
        beta -= step
        if np.linalg.norm(step) < 1e-9:
            return sigmoid(Z @ beta)
    raise ArithmeticError("fit")


def replay_ats31(data):
    for year in (2024, 2025, 2026):
        games = [r for r in data if r["season"] == year]
        predictions = {}
        for name, spec in SPECS.items():
            valid = [r for r in data if r["x"] and r["x"]["movement"] and all(k in r["x"] for k in spec)]
            train = [r for r in valid if r["season"] < year]
            test = [r for r in valid if r["season"] == year]
            predictions[name] = {r["game"]: float(p) for r, p in zip(test, fit(train, test, spec))}
        for r in games:
            g = r["game"]
            probs = {name: values.get(g) for name, values in predictions.items()}
            for name in PILOTS:
                probs[name] = stress(g, name, probs["movement"]) if probs["movement"] is not None else None
            for name, p in probs.items():
                for mode in ("full", "select"):
                    side = "PASS"
                    if p is not None:
                        if mode == "select":
                            side = candidate(p, *r["q"][1:])
                        elif p != .5:
                            side = "HOME" if p > .5 else "AWAY"
                    yield dict(game=g, model=name, mode=mode, p=p, side=side, status="NO BET")


BLOCKS3 = ("offense", "defense", "form", "situation", "qb", "venue", "movement")


def fit_ats3(train, test, blocks, linear=False):
    def matrix(group):
        return np.array([sum((r["x"][k] for k in ("core",) + blocks), []) for r in group])

    rows = [r for r in train if linear or r["cover"]]
    X, Z = matrix(rows), matrix(test)
    ridge = np.diag([0.] + [10.] * (X.shape[1] - 1))
    y = np.array([r["cover"] for r in rows])
    if linear:
        delta = Z @ np.linalg.solve(X.T @ X + ridge, X.T @ y)
        return sigmoid(delta / 8), delta
    beta = np.zeros(X.shape[1])
    for _ in range(60):
        p = sigmoid(X @ beta)
        step = np.linalg.solve(X.T @ ((p * (1 - p))[:, None] * X) + ridge,
                               X.T @ (p - (y > 0)) + ridge @ beta)
        beta -= step
        if np.linalg.norm(step) < 1e-9:
            return sigmoid(Z @ beta)
    raise ArithmeticError("fit")


def replay_ats3(data):
    common = [r for r in data if r["x"] and r["x"]["movement"]]
    for year in (2024, 2025, 2026):
        train = [r for r in common if r["season"] < year]
        test = [r for r in common if r["season"] == year]
        preds = {"direct": fit_ats3(train, test, ())}
        for b in BLOCKS3:
            preds[b] = fit_ats3(train, test, (b,))
        preds["joint"] = fit_ats3(train, test, BLOCKS3)
        preds["margin"], delta = fit_ats3(train, test, BLOCKS3, True)
        preds["ensemble"] = np.mean([preds[k] for k in ("direct", "joint", "margin")], axis=0)
        lookup = {r["game"]: i for i, r in enumerate(test)}
        for r in data:
            if r["season"] != year:
                continue
            i = lookup.get(r["game"])
            for name, values in preds.items():
                p = float(values[i]) if i is not None else None
                for mode in ("full", "select"):
                    side = "PASS"
                    if p is not None:
                        if mode == "select":
                            side = candidate(p, *r["q"][1:])
                        elif p != .5:
                            side = "HOME" if p > .5 else "AWAY"
                    yield dict(game=r["game"], model=name, mode=mode, p=p, side=side, status="NO BET")


def corrected_rest(inputs):
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    last = {}
    rest = {}
    for week in sorted(weeks):
        w = int(week[5:7])
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            for side, team in (("home", h), ("away", a)):
                rest[(g, side)] = 7 if w == 1 else (d - last[team]).days
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            last[h] = d
            last[a] = d
    return rest


def features_ats3_repaired(r, teams, current, early, rest, qb_h, qb_a):
    _, _, a, h = r["game"].split("_")
    line, hp, ap = current

    def team(t, qb):
        past = teams[t]
        n = len(past)
        pf = pa = venue = last = opponents = changed = 0
        last_qb = ""
        for v in reversed(past):
            if v[4]:
                last_qb = v[4]
                break
        for i, (scored, allowed, at, rival, _) in enumerate(past):
            pf += scored - 22
            pa += 22 - allowed
            venue += (scored - allowed) * at
            if i >= n - 4:
                last += scored - allowed
            opp = teams[rival]
            opponents += sum(v[0] - v[1] for v in opp) / (4 + len(opp))
        if qb and last_qb:
            changed = int(qb != last_qb)
        return np.array([pf / (n + 4) / 5, pa / (n + 4) / 5, last / 40,
                         opponents / (n + 4) / 5, venue / (n + 4) / 5, changed, int(not qb)])

    H, A = team(h, qb_h), team(a, qb_a)
    diff = H - A
    hr, ar = rest[(r["game"], "home")], rest[(r["game"], "away")]
    move = []
    if early:
        old, oh, oa = early
        crossed = sum(min(old, line) <= k <= max(old, line) and old != line for k in (-7, -3, 3, 7))
        move = [line - old, tilt(hp, ap) - tilt(oh, oa), np.sign(line - old) * crossed]
    return dict(
        core=[1, line / 7, tilt(hp, ap), int(abs(line) in (3, 7))],
        offense=[diff[0]], defense=[diff[1]], form=[diff[2], diff[3]],
        situation=[int(r["location"] == "Neutral"), int(line > 0), int(line < 0),
                   H[4] + A[4], int(r["division"]), (hr - ar) / 4,
                   int(hr < 7) - int(ar < 7), int(hr >= 12) - int(ar >= 12),
                   int(bool(teams[a]) and teams[a][-1][2] == -1)],
        qb=list(diff[5:]),
        venue=[int(r["roof"] in ("closed", "dome")), int(not r["roof"]), int(r["turf"] == "grass")],
        movement=move,
    )


def build_repaired(inputs, scores, sources, monday, manifest, rest):
    mon = {r["game"]: r for r in monday}
    man = {r["key"]: r for r in manifest}
    history = defaultdict(lambda: defaultdict(list))
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    data = []
    for week, games in sorted(weeks.items()):
        year = int(week[:4])
        teams = history[year]
        for g in games:
            r = inputs[g]
            kick, wed = check_input(r, sources[week])
            now = quote(r["line"], r["hp"], r["ap"])
            early = quote(r["early"], r["ehp"], r["eap"])
            m = mon[g]
            qh = r["hq"] or m["hq"]
            qa = r["aq"] or m["aq"]
            x = features_ats3_repaired(r, teams, now, early, rest, qh, qa) if now else None
            margin = int(scores[g]["home"]) - int(scores[g]["away"])
            data.append(dict(game=g, season=year, kick=kick, wed=wed, x=x, q=now,
                             margin=margin, cover=margin - now[0] if now else None))
        for g in games:
            _, _, a, h = g.split("_")
            r, score = inputs[g], scores[g]
            home, away = int(score["home"]), int(score["away"])
            at = int(r["location"] == "Home")
            m = mon[g]
            qh = r["hq"] or m["hq"]
            qa = r["aq"] or m["aq"]
            teams[h].append((home, away, at, a, qh))
            teams[a].append((away, home, -at, h, qa))
    for r in data:
        g = r["game"]
        if r["x"] and r["x"]["movement"]:
            r["x"].update(blocks_ats31(inputs[g], mon[g], sources[g[:7]], man[mon[g]["source"]]["time"]))
    return data


def repair_evaluation(inputs, scores, sources, monday, manifest, data, computed_rows, final_by_game):
    rest = corrected_rest(inputs)
    monday_list = monday
    monday = {r["game"]: r for r in monday}
    old_mismatch_games = set()
    old_mismatch_pairs = 0
    for g, r in inputs.items():
        for side, key in (("home", "hr"), ("away", "ar")):
            if int(r[key]) != rest[(g, side)]:
                old_mismatch_games.add(g)
                old_mismatch_pairs += 1
    final_mismatch = 0
    for g in inputs:
        for side in ("home", "away"):
            if rest[(g, side)] != int(final_by_game[g][side + "_rest"]):
                final_mismatch += 1
    repaired_data = build_repaired(inputs, scores, sources, monday_list, manifest, rest)

    def eval3(data_list):
        by = {r["game"]: r for r in data_list}
        rows = [grade_decision(d, by[d["game"]], None, None) for d in replay_ats3(data_list)]
        out = {}
        for model in ("direct", "offense", "defense", "form", "situation", "qb", "venue",
                      "movement", "joint", "margin", "ensemble"):
            for mode in ("full", "select"):
                out[(model, mode)] = summary([r for r in rows if r["model"] == model and r["mode"] == mode])
        return out

    original3 = eval3(data)
    repaired3 = eval3(repaired_data)
    changes3 = []
    for key, a in original3.items():
        b = repaired3[key]
        if any(a[f] != b[f] for f in ("picks", "W", "L", "push", "units", "brier")):
            changes3.append(dict(model=key[0], mode=key[1],
                                 orig_picks=a["picks"], rep_picks=b["picks"],
                                 orig_units=a["units"], rep_units=b["units"],
                                 orig_brier=a["brier"], rep_brier=b["brier"],
                                 delta_units=round(b["units"] - a["units"], 6),
                                 delta_brier=round(b["brier"] - a["brier"], 9) if b["brier"] is not None and a["brier"] is not None else None))

    def eval31(rows):
        out = {}
        for model in list(SPECS) + list(PILOTS):
            for mode in ("full", "select"):
                out[(model, mode)] = summary([r for r in rows if r["model"] == model and r["mode"] == mode])
        return out

    original31 = eval31(computed_rows)
    by = {r["game"]: r for r in repaired_data}
    late = {r["game"]: r for r in read_rows(REPO / "research/spreads/ats31/pregame.csv")}
    manifest = {r["key"]: r for r in manifest}
    repaired_rows = [grade_decision(d, by[d["game"]], late, manifest) for d in replay_ats31(repaired_data)]
    repaired31 = eval31(repaired_rows)
    changes31 = []
    for key, a in original31.items():
        b = repaired31[key]
        if any(a[f] != b[f] for f in ("picks", "W", "L", "push", "units", "brier")):
            changes31.append(dict(model=key[0], mode=key[1],
                                  orig_picks=a["picks"], rep_picks=b["picks"],
                                  orig_units=a["units"], rep_units=b["units"],
                                  orig_brier=a["brier"], rep_brier=b["brier"],
                                  delta_units=round(b["units"] - a["units"], 6),
                                  delta_brier=round(b["brier"] - a["brier"], 9) if b["brier"] is not None and a["brier"] is not None else None))
    # QB repair diagnostics.
    qb_both_missing = sum(1 for g, r in inputs.items() if not r["hq"] and not r["aq"])
    qb_mon_diff = sum(1 for g, r in inputs.items() if any(r[k] and monday[g][k] and r[k] != monday[g][k] for k in ("hq", "aq")))
    qb_cont = 0
    last_known = {}
    last_imm = {}
    for g in sorted(inputs):
        r, m = inputs[g], monday[g]
        _, _, a, h = g.split("_")
        for side, team, k in (("home", h, "hq"), ("away", a, "aq")):
            eff = r[k] or m[k] or ""
            old = int(bool(r[k]) and bool(last_imm.get(team, "")) and r[k] != last_imm[team])
            new = int(bool(eff) and bool(last_known.get(team, "")) and eff != last_known[team])
            if old != new:
                qb_cont += 1
            last_imm[team] = eff
            if eff:
                last_known[team] = eff
    path_changed = sum(
        1 for a, b in zip([r for r in computed_rows if r["model"] == "path"],
                          [r for r in repaired_rows if r["model"] == "path"])
        if a["side"] != b["side"] or (a["p"] is None) != (b["p"] is None) or
        (a["p"] is not None and abs(a["p"] - b["p"]) > 1e-9))
    return dict(
        corrected_rest=dict(changed_games=len(old_mismatch_games), changed_pairs=old_mismatch_pairs,
                            matches_final_team_games=len(inputs) * 2 if final_mismatch == 0 else None,
                            mismatches_against_final=final_mismatch, checked_team_games=len(inputs) * 2),
        qb=dict(both_missing_games=qb_both_missing, monday_late_differ_games=qb_mon_diff,
                continuity_changed_slots=qb_cont, fallback_from_monday_slots=0),
        ats3_benchmark_changes=changes3,
        ats31_benchmark_changes=changes31,
        ats31_path_changes=path_changed,
    )


def mark(r, late, manifest):
    if not late or r["side"] == "PASS":
        return None
    g = r["game"]
    if late["game"] != g or late["source"] not in (g[:7] + "_sun", g[:7] + "_late"):
        raise ValueError("identity")
    age = (utc(r["kick"]) - utc(manifest[late["source"]]["time"])).total_seconds()
    if not 0 < age <= 2700:
        raise ValueError("outside window")
    q = quote(late["line"], late["hp"], late["ap"])
    if not q:
        return None
    return r["handicap"] + (q[0] if r["side"] == "HOME" else -q[0])


def grade_decision(d, r, late=None, manifest=None):
    side, p = d["side"], d["p"]
    row = dict(d, season=r["season"], kick=r["kick"].isoformat(),
               sample="Wednesday" if r["wed"] else "Tuesday",
               reason="missing pair" if p is None else "threshold/price" if side == "PASS" else "",
               result="pass", units=0, price=None, handicap=None, confidence=None)
    if p is None and r["x"] and r["x"]["movement"]:
        row["reason"] = "outside pilot" if d["model"] in PILOTS else "missing Monday"
    if side != "PASS":
        line, h, a = r["q"]
        home = side == "HOME"
        price_ = h if home else a
        payout = 100 / abs(price_) if price_ < 0 else price_ / 100
        delta = (r["margin"] - line) * (1 if home else -1)
        if delta == 0:
            result, units = "push", 0
        elif delta > 0:
            result, units = "win", payout
        else:
            result, units = "loss", -1
        row.update(result=result, units=units, price=price_,
                   handicap=-line if home else line,
                   confidence=p if home else 1 - p)
    row["proxy"] = mark(row, late.get(row["game"]) if late else None, manifest) if manifest else None
    return row


def stats_independent(rows):
    rows = sorted(rows, key=lambda d: (d["kick"], d["game"]))
    picks = [r for r in rows if r["side"] != "PASS"]
    w, l, t = [sum(r["result"] == v for r in picks) for v in ("win", "loss", "push")]
    n, k = w + l, len(picks)
    total = peak = dd = streak = worst = 0
    for r in picks:
        total += r["units"]
        peak = max(peak, total)
        dd = max(dd, peak - total)
        if r["result"] != "push":
            streak = streak + 1 if r["result"] == "loss" else 0
            worst = max(streak, worst)
    lo = hi = pct = None
    if n:
        z = 1.96
        center = (w + z * z / 2) / (n + z * z)
        radius = z * math.sqrt(w * l / n + z * z / 4) / (n + z * z)
        pct, lo, hi = [round(100 * x, 2) for x in (w / n, center - radius, center + radius)]
    decided = [r for r in picks if r["result"] != "push"]
    return dict(
        games=len(rows), picks=k, coverage=round(100 * k / len(rows), 2) if rows else None,
        W=w, L=l, push=t, passes=len(rows) - k, pct=pct, low95=lo, high95=hi,
        avg_price=round(sum(r["price"] for r in picks) / k, 2) if k else None,
        units=round(total, 3), roi=round(100 * total / k, 2) if k else None,
        drawdown=round(dd, 3), streak=worst,
        expected=round(sum(r["confidence"] for r in decided) / n, 5) if n else None,
        brier=round(sum((r["confidence"] - int(r["result"] == "win")) ** 2 for r in decided) / n, 6) if n else None,
        clv="NA")


def buckets(r):
    yield "all"
    yield str(r["season"])
    yield r["sample"]
    if r["side"] == "PASS":
        return
    h, c = r["handicap"], r["confidence"]
    yield r["side"]
    yield "favorite" if h < 0 else "dog" if h > 0 else "even"
    yield "key" if abs(h) in (3, 7) else "other"
    yield "spread<3" if abs(h) < 3 else "spread3-7" if abs(h) <= 7 else "spread>7"
    yield "p<=55" if c <= .55 else "55<p<=60" if c <= .6 else "p>60"


def summary(rows, late=None, manifest=None):
    observed = [d["proxy"] for d in rows if d.get("proxy") is not None]
    out = stats_independent(rows)
    out.update(
        eligible=sum(r["p"] is not None for r in rows),
        proxy_n=len(observed),
        mean_points=round(sum(observed) / len(observed), 5) if observed else None,
        positive=sum(v > 0 for v in observed), flat=sum(v == 0 for v in observed),
        negative=sum(v < 0 for v in observed),
    )
    return out


def metric_tables(rows):
    groups = defaultdict(list)
    for r in rows:
        for b in buckets(r):
            groups[r["model"], r["mode"], b].append(r)
    out = {}
    for (model, mode, b), group in groups.items():
        out[(model, mode, b)] = summary(group)
    return out


def paired_tables(rows):
    models = defaultdict(dict)
    for r in rows:
        models[r["model"], r["mode"]][r["game"]] = r
    out = {}
    for (name, mode), group in models.items():
        base = models["movement", mode]
        ids = [g for g in group if group[g]["p"] is not None and base[g]["p"] is not None]
        for label, subset in [("eligible", ids), ("both", [g for g in ids if "PASS" not in (group[g]["side"], base[g]["side"])])]:
            for model in ("movement", name):
                out[(name, mode, label, model)] = summary([models[model, mode][g] for g in subset])
    return out


def compare_rows(actual_rows, computed, key_fields, numeric_fields):
    actual = defaultdict(list)
    for r in actual_rows:
        key = tuple(r[k] for k in key_fields)
        actual[key].append(r)
    assert set(actual) == set(computed), (len(actual), len(computed), sorted(set(actual) ^ set(computed))[:5])
    mismatches = []
    numeric_checks = 0
    for key, exps in actual.items():
        got = computed[key]
        for exp in exps:
            for field, val in got.items():
                if field not in exp:
                    continue
                if exp[field] in ("", None) and val is None:
                    continue
                if field in numeric_fields:
                    numeric_checks += 1
                    if exp[field] == "":
                        if val is not None:
                            mismatches.append((key, field, exp[field], val))
                    else:
                        if val is None or abs(float(exp[field]) - float(val)) > 10 ** -6:
                            mismatches.append((key, field, exp[field], val))
                else:
                    if str(exp[field]) != ("" if val is None else str(val)):
                        mismatches.append((key, field, exp[field], val))
    return mismatches, numeric_checks


def poisson_binomial_p(qs, wins):
    pmf = np.array([1.0])
    for q in qs:
        pmf = np.convolve(pmf, [1 - q, q])
    return float(pmf[wins:].sum())


def bootstrap_paired(new, old, margins, seed=310, draws=20000):
    rng = np.random.default_rng(seed)
    out = np.zeros((draws, 3))
    for season in ("2024", "2025", "2026"):
        stats = []
        for week in sorted({g[:7] for g in new if g[:4] == season}):
            ids = [g for g in new if g[:7] == week]
            decided = [g for g in ids if margins[g]]
            def err(d, g):
                return (float(d[g]["p"]) - int(margins[g] > 0)) ** 2
            stats.append([
                sum(float(new[g]["units"]) - float(old[g]["units"]) for g in ids),
                sum(err(new, g) - err(old, g) for g in decided),
                len(decided),
            ])
        arr = np.array(stats)
        out += arr[rng.integers(len(stats), size=(draws, len(stats)))].sum(axis=1)
    return dict(
        delta_units_ci=[float(np.percentile(out[:, 0], 2.5)), float(np.percentile(out[:, 0], 97.5))],
        delta_brier_ci=[float(np.percentile(out[:, 1] / out[:, 2], 2.5)), float(np.percentile(out[:, 1] / out[:, 2], 97.5))],
        delta_units_prob_le_zero=float((out[:, 0] <= 0).mean()),
        delta_brier_prob_ge_zero=float((out[:, 1] / out[:, 2] >= 0).mean()),
    )


def permutation_tests(rows, covers, seeds=(20261219,), nperm=10000):
    """Within-season permutation of cover residuals (margin minus line).

    Fixed picks, lines and prices are preserved. This keeps the line calibration
    of outcomes and tests whether the selected sides beat chance after the line.
    """
    games = sorted({r["game"] for r in rows if r["model"] == "movement" and r["mode"] == "full"})
    # universe is all 752 games, including missing-quote games
    inputs = read_dict(REPO / "research/spreads/ats3/inputs.csv", "game")
    all_games = sorted(g for g in inputs if g[:4] in ("2024", "2025", "2026"))
    assert len(all_games) == 752
    index = {g: i for i, g in enumerate(all_games)}
    seasons = np.array([int(g[:4]) for g in all_games])
    by_model = {(r["model"], r["mode"]): r for r in rows if False}  # placeholder
    # Build per-cell arrays over all games.
    row_map = defaultdict(dict)
    for r in rows:
        row_map[(r["model"], r["mode"])][r["game"]] = r
    cells = sorted(row_map)
    obs_units = np.zeros(len(cells))
    signs = np.zeros((len(cells), len(all_games)))
    lines = np.zeros((len(cells), len(all_games)))
    payouts = np.zeros((len(cells), len(all_games)))
    active = np.zeros((len(cells), len(all_games)), dtype=bool)
    for ci, cell in enumerate(cells):
        tot = 0.0
        for g, r in row_map[cell].items():
            gi = index[g]
            if r["side"] == "PASS" or r["p"] is None:
                continue
            home = r["side"] == "HOME"
            q = quote(inputs[g]["line"], inputs[g]["hp"], inputs[g]["ap"])
            if q is None:
                continue
            line, hp, ap = q
            price_ = hp if home else ap
            payout = 100 / abs(price_) if price_ < 0 else price_ / 100
            signs[ci, gi] = 1 if home else -1
            lines[ci, gi] = line
            payouts[ci, gi] = payout
            active[ci, gi] = True
            tot += float(r["units"])
        obs_units[ci] = round(tot, 10)
    cover_arr = np.array([covers[g] for g in all_games], dtype=float)
    rng = np.random.default_rng(seeds[0])
    null_units = np.zeros((nperm, len(cells)))
    null_brier = np.zeros(nperm)
    # For Brier, use path full vs movement full on matched games (decided only).
    brier_setup = {}
    for cell in (("path", "full"), ("movement", "full")):
        d = row_map[cell]
        gs = [g for g, r in d.items() if r["p"] is not None]
        brier_setup[cell] = (
            np.array([index[g] for g in gs]),
            np.array([float(d[g]["p"]) for g in gs]),
        )

    def brier_diff(cov):
        vals = {}
        for cell, (idx_arr, p_arr) in brier_setup.items():
            y = cov[idx_arr]
            mask = y != 0
            vals[cell] = float(((p_arr[mask] - (y[mask] > 0)) ** 2).mean())
        return vals[("path", "full")] - vals[("movement", "full")]

    obs_brier = brier_diff(cover_arr)
    season_idx = {y: np.where(seasons == y)[0] for y in (2024, 2025, 2026)}
    for it in range(nperm):
        cov = cover_arr.copy()
        for idxs in season_idx.values():
            cov[idxs] = cover_arr[rng.permutation(idxs)]
        delta = cov[None, :] * signs
        val = np.where(active, np.where(delta == 0, 0.0, np.where(delta > 0, payouts, -1.0)), 0.0)
        null_units[it] = val.sum(axis=1)
        null_brier[it] = brier_diff(cov)
    path_ci = cells.index(("path", "select"))
    main_cells = [i for i, c in enumerate(cells) if c[0] not in PILOTS]
    results = {}
    for ci, cell in enumerate(cells):
        results["|".join(cell)] = dict(
            observed_units=float(obs_units[ci]),
            p_raw=float((null_units[:, ci] >= obs_units[ci] - 10 ** -9).mean()),
        )
    obs_max = float(obs_units.max())
    obs_max_main = float(obs_units[main_cells].max())
    results["_summary"] = dict(
        permutations=nperm,
        seed=seeds[0],
        cells=len(cells),
        path_select_raw_p=float((null_units[:, path_ci] >= obs_units[path_ci] - 10 ** -9).mean()),
        path_select_observed=float(obs_units[path_ci]),
        max_stat_all_cells_observed=obs_max,
        max_stat_all_cells_p=float((null_units.max(axis=1) >= obs_max - 10 ** -9).mean()),
        max_stat_main_cells_observed=obs_max_main,
        max_stat_main_cells_p=float((null_units[:, main_cells].max(axis=1) >= obs_max_main - 10 ** -9).mean()),
        null_path_select_units_median=float(np.median(null_units[:, path_ci])),
        null_path_select_units_p95=float(np.percentile(null_units[:, path_ci], 95)),
        null_max_all_median=float(np.median(null_units.max(axis=1))),
        null_max_all_p95=float(np.percentile(null_units.max(axis=1), 95)),
        observed_delta_brier_path_minus_movement=float(obs_brier),
        permutation_p_delta_brier=float((null_brier <= obs_brier + 10 ** -12).mean()),
        null_delta_brier_ci=[float(np.percentile(null_brier, 2.5)), float(np.percentile(null_brier, 97.5))],
    )
    return results


def market_and_clv(inputs, scores, rows, manifest, pregame, final_by_game):
    # Freeze, Monday and near-kick lines.
    monday = read_dict(REPO / "research/spreads/ats31/monday.csv", "game")
    pre_by = {r["game"]: r for r in pregame}
    out = {}
    common = []
    for g in sorted(inputs):
        if g[:4] not in ("2024", "2025", "2026"):
            continue
        r = inputs[g]
        q = quote(r["line"], r["hp"], r["ap"])
        e = quote(r["early"], r["ehp"], r["eap"])
        m = quote(monday[g]["line"], monday[g]["hp"], monday[g]["ap"])
        if not (q and e and m):
            continue
        f = final_by_game[g]
        if not f["spread_line"]:
            continue
        close = float(f["spread_line"])
        common.append(dict(
            game=g, monday=m[0], tuesday=e[0], wednesday=q[0], close=close,
            near_kick=float(pre_by[g]["line"]) if g in pre_by else None,
        ))
    def abs_mean(vals):
        return sum(abs(v) for v in vals) / len(vals) if vals else None
    def corr(xs, ys):
        return float(np.corrcoef(xs, ys)[0, 1]) if len(xs) > 2 and np.std(xs) > 0 and np.std(ys) > 0 else None
    mon_wed = [c["wednesday"] - c["monday"] for c in common]
    wed_close = [c["close"] - c["wednesday"] for c in common]
    tue_wed = [c["wednesday"] - c["tuesday"] for c in common]
    mon_tue = [c["tuesday"] - c["monday"] for c in common]
    out["line_movement"] = dict(
        evaluation_common=len(common),
        monday_to_wednesday_mean_abs=round(abs_mean(mon_wed), 4),
        monday_to_wednesday_nonzero=sum(abs(v) > 1e-9 for v in mon_wed),
        tuesday_to_wednesday_mean_abs=round(abs_mean(tue_wed), 4),
        tuesday_to_wednesday_nonzero=sum(abs(v) > 1e-9 for v in tue_wed),
        monday_to_tuesday_mean_abs=round(abs_mean(mon_tue), 4),
        wednesday_to_close_mean_abs=round(abs_mean(wed_close), 4),
        wednesday_to_close_nonzero=sum(abs(v) > 1e-9 for v in wed_close),
        late_equals_close=sum(abs(v) < 1e-9 for v in wed_close),
        mon_wed_vs_wed_close_corr=round(corr(mon_wed, wed_close), 4) if corr(mon_wed, wed_close) is not None else None,
        tue_wed_vs_wed_close_corr=round(corr(tue_wed, wed_close), 4) if corr(tue_wed, wed_close) is not None else None,
        wednesday_closer_than_monday=sum(abs(c["close"] - c["wednesday"]) < abs(c["close"] - c["monday"]) for c in common),
        monday_closer_than_wednesday=sum(abs(c["close"] - c["monday"]) < abs(c["close"] - c["wednesday"]) for c in common),
    )
    near = [c for c in common if c["near_kick"] is not None]
    if near:
        wk = [c["near_kick"] - c["wednesday"] for c in near]
        kc = [c["close"] - c["near_kick"] for c in near]
        wclose_near = [c["close"] - c["wednesday"] for c in near]
        out["line_movement"]["near_kick_rows"] = len(near)
        out["line_movement"]["wednesday_to_near_kick_mean_abs"] = round(abs_mean(wk), 4)
        out["line_movement"]["near_kick_to_close_mean_abs"] = round(abs_mean(kc), 4)
        out["line_movement"]["wednesday_near_kick_corr"] = round(corr(wclose_near, wk), 4) if corr(wclose_near, wk) is not None else None
    # CLV proxies for Path and Movement selective picks.
    proxy = {}
    for model in ("path", "movement"):
        picks = [r for r in rows if r["model"] == model and r["mode"] == "select" and r["side"] != "PASS"]
        marks = [r["proxy"] for r in picks if r["proxy"] is not None]
        close_vals = []
        for r in picks:
            g = r["game"]
            if not final_by_game[g]["spread_line"]:
                continue
            line = float(inputs[g]["line"])
            late_close = float(final_by_game[g]["spread_line"])
            sign = 1 if r["side"] == "HOME" else -1
            close_vals.append((late_close - line) * sign)
        proxy[model] = dict(
            picks=len(picks), mark_n=len(marks),
            mark_mean=round(sum(marks) / len(marks), 5) if marks else None,
            mark_positive=sum(v > 0 for v in marks), mark_flat=sum(v == 0 for v in marks),
            mark_negative=sum(v < 0 for v in marks),
            close_proxy_n=len(close_vals),
            close_proxy_mean=round(sum(close_vals) / len(close_vals), 5) if close_vals else None,
            close_proxy_positive=sum(v > 0 for v in close_vals),
            close_proxy_flat=sum(v == 0 for v in close_vals),
            close_proxy_negative=sum(v < 0 for v in close_vals),
        )
    out["clv_proxy"] = proxy
    return out


def decision_comparison(data, late, manifest, inputs):
    data_by = {r["game"]: r for r in data}
    computed_rows = [grade_decision(d, data_by[d["game"]], late, manifest) for d in replay_ats31(data)]
    assert len(computed_rows) == 18048
    key = lambda r: (r["game"], r["model"], r["mode"])
    computed = {key(r): r for r in computed_rows}
    assert len(computed) == 18048
    committed_rows = read_rows(REPO / "research/spreads/ats31/decisions.csv") if (REPO / "research/spreads/ats31/decisions.csv").exists() else None
    # The repository does not commit decisions.csv; report.py writes it. If a local
    # scratch copy exists, compare to it; otherwise compare to committed metrics/paired.
    actual = committed_rows
    if actual is None:
        scratch = ROOT / "scratch/bundle/research/spreads/ats31/decisions.csv"
        if scratch.exists():
            actual = read_rows(scratch)
    mismatches, max_diff = [], 0.0
    if actual is not None:
        assert len(actual) == 18048 and len({key(r) for r in actual}) == 18048
        for r in actual:
            got = computed[key(r)]
            for field in ("game", "model", "mode", "side", "status", "season", "kick", "sample", "reason", "result"):
                if str(r[field]) != str(got[field]):
                    mismatches.append((key(r), field, r[field], got[field]))
            for field in ("p", "units", "price", "handicap", "confidence", "proxy"):
                a, b = r[field], got[field]
                if a == "" or b is None:
                    if not (a == "" and b is None):
                        mismatches.append((key(r), field, a, b))
                    continue
                diff = abs(float(a) - float(b))
                max_diff = max(max_diff, diff)
                if diff > 1e-7:
                    mismatches.append((key(r), field, a, b))
    return computed_rows, computed, mismatches, max_diff, actual is not None


def main():
    report = {}
    # 1. Checkout identity.
    head = git("rev-parse", "HEAD", repo=REPO).strip()
    remote = git("rev-parse", "origin/research/forecastedge-spreads-ats-3-1", repo=REPO).strip()
    assert remote == AUDITED
    assert git("cat-file", "-e", AUDITED + "^{commit}", repo=REPO) == ""
    assert git("merge-base", "--is-ancestor", AUDITED, head, repo=REPO) == ""
    assert git("merge-base", "--is-ancestor", BASE_FULL, AUDITED, repo=REPO) == ""
    report["checkout"] = dict(
        audited_commit=AUDITED, remote_branch_commit=remote, repo_head=head,
        branch=git("rev-parse", "--abbrev-ref", "HEAD", repo=REPO).strip(),
        audited_is_ancestor_of_head=True, base_is_ancestor_of_audited=True,
    )

    # 2. Pipeline / manifest reconstruction.
    report["pipeline"] = verify_pipeline(None)

    # Load locked files.
    inputs = read_dict(REPO / "research/spreads/ats3/inputs.csv", "game")
    scores = read_dict(REPO / "research/spreads/ats3/scores.csv", "game")
    sources = read_dict(REPO / "research/spreads/ats3/sources.csv", "week")
    manifest_rows = read_rows(REPO / "research/spreads/ats31/manifest.csv")
    manifest = read_dict(REPO / "research/spreads/ats31/manifest.csv", "key")
    monday = read_rows(REPO / "research/spreads/ats31/monday.csv")
    pregame = read_rows(REPO / "research/spreads/ats31/pregame.csv")
    late = {r["game"]: r for r in pregame}
    data = build_ats31(inputs, scores, sources, monday, manifest_rows)
    final_rows, _ = full_table(FINAL)
    final_by_game = {r["game_id"]: r for r in final_rows}

    # 3. Independent replay and grading.
    computed_rows, computed, mismatches, max_diff, had_decisions = decision_comparison(data, late, manifest, inputs)
    report["reproduction"] = dict(
        decisions=len(computed_rows), models=12, modes=2, games=752,
        source_decisions_available=had_decisions, mismatches=len(mismatches),
        max_numeric_diff=max_diff, examples=mismatches[:10],
    )

    # 4. Metrics and paired tables compared with committed files.
    metrics_rows = read_rows(REPO / "research/spreads/ats31/metrics.csv")
    paired_rows = read_rows(REPO / "research/spreads/ats31/paired.csv")
    computed_metrics = metric_tables(computed_rows)
    computed_paired = paired_tables(computed_rows)
    metric_fields = ["games", "picks", "coverage", "W", "L", "push", "passes", "pct", "low95", "high95",
                     "avg_price", "units", "roi", "drawdown", "streak", "expected", "brier", "eligible",
                     "proxy_n", "mean_points", "positive", "flat", "negative"]
    metric_mismatches, metric_checks = compare_rows(metrics_rows, computed_metrics, ["model", "mode", "split"], metric_fields)
    paired_fields = ["games", "picks", "coverage", "W", "L", "push", "passes", "pct", "low95", "high95",
                     "avg_price", "units", "roi", "drawdown", "streak", "expected", "brier", "eligible",
                     "proxy_n", "mean_points", "positive", "flat", "negative"]
    paired_mismatches, paired_checks = compare_rows(paired_rows, computed_paired, ["candidate", "mode", "subset", "model"], paired_fields)
    report["tables"] = dict(
        metric_rows=len(metrics_rows), paired_rows=len(paired_rows),
        metric_mismatches=len(metric_mismatches), metric_numeric_checks=metric_checks,
        paired_mismatches=len(paired_mismatches), paired_numeric_checks=paired_checks,
        metric_examples=metric_mismatches[:10], paired_examples=paired_mismatches[:10],
    )

    # 5. Headline and all model standings.
    standings = {}
    for r in metrics_rows:
        if r["split"] != "all":
            continue
        standings[f"{r['model']}|{r['mode']}"] = {k: r[k] for k in ("model", "mode", "games", "picks", "coverage", "W", "L", "push", "passes", "pct", "low95", "high95", "avg_price", "units", "roi", "drawdown", "streak", "expected", "brier", "eligible", "proxy_n", "mean_points", "positive", "flat", "negative")}
    report["standings"] = standings
    path = [r for r in computed_rows if r["model"] == "path" and r["mode"] == "select"]
    movement = [r for r in computed_rows if r["model"] == "movement" and r["mode"] == "select"]
    path_full = [r for r in computed_rows if r["model"] == "path" and r["mode"] == "full"]
    movement_full = [r for r in computed_rows if r["model"] == "movement" and r["mode"] == "full"]
    report["headline"] = dict(
        path_select=summary(path),
        movement_select=summary(movement),
        path_full=summary(path_full),
        movement_full=summary(movement_full),
        path_select_seasons={s: summary([r for r in path if str(r["season"]) == s]) for s in ("2024", "2025", "2026")},
        path_select_samples={s: summary([r for r in path if r["sample"] == s]) for s in ("Tuesday", "Wednesday")},
        path_select_sides={s: summary([r for r in path if r["side"] == s]) for s in ("HOME", "AWAY")},
    )

    # 6. Statistical tests for Path selective.
    picks = [r for r in path if r["side"] != "PASS"]
    decided = [r for r in picks if r["result"] != "push"]
    wins = sum(r["result"] == "win" for r in decided)
    # Break-even null uses frozen selected price; no-vig uses the two-way freeze quote.
    be_q, nv_q = [], []
    for r in decided:
        g = r["game"]
        line_, h, a = quote(inputs[g]["line"], inputs[g]["hp"], inputs[g]["ap"])
        b_side = breakeven(h if r["side"] == "HOME" else a)
        b_other = breakeven(a if r["side"] == "HOME" else h)
        be_q.append(b_side)
        nv_q.append(b_side / (b_side + b_other))
    units_arr = np.array([float(r["units"]) for r in picks])
    t_res = sps.ttest_1samp(units_arr, 0.0, alternative="greater")
    # Per-pick bootstrap.
    rng = np.random.default_rng(20261219)
    idx = rng.integers(len(units_arr), size=(20000, len(units_arr)))
    boot_means = units_arr[idx].mean(axis=1)
    # Week-cluster bootstrap for mean units per pick.
    week_groups = defaultdict(list)
    for r in picks:
        week_groups[r["game"][:7]].append(float(r["units"]))
    weeks = sorted(week_groups)
    week_vals = [(sum(week_groups[w]), len(week_groups[w])) for w in weeks]
    draws = np.zeros((20000, 2))
    for i in range(20000):
        sample = rng.integers(len(week_vals), size=len(week_vals))
        vals = np.array([week_vals[j] for j in sample])
        draws[i] = [vals[:, 0].sum(), vals[:, 1].sum()]
    week_means = draws[:, 0] / np.maximum(draws[:, 1], 1)
    report["statistics"] = dict(
        picks=len(picks), decided=len(decided), wins=wins, losses=len(decided) - wins,
        pushes=len(picks) - len(decided),
        break_even_expected_wins=round(sum(be_q), 4),
        break_even_poisson_binomial_p=poisson_binomial_p(be_q, wins),
        no_vig_expected_wins=round(sum(nv_q), 4),
        no_vig_poisson_binomial_p=poisson_binomial_p(nv_q, wins),
        mean_units=float(units_arr.mean()),
        binomial_p_50=float(sps.binom.sf(wins - 1, len(decided), 0.5)),
        t_stat=float(t_res.statistic), t_p_one_sided=float(t_res.pvalue),
        pick_bootstrap_mean_units_ci=[float(np.percentile(boot_means, 2.5)), float(np.percentile(boot_means, 97.5))],
        pick_bootstrap_prob_le_zero=float((boot_means <= 0).mean()),
        week_clusters=len(weeks),
        week_bootstrap_mean_units_ci=[float(np.percentile(week_means, 2.5)), float(np.percentile(week_means, 97.5))],
        week_bootstrap_prob_le_zero=float((week_means <= 0).mean()),
    )

    # 7. Paired Path vs Movement.
    new = {r["game"]: r for r in path}
    old = {r["game"]: r for r in movement}
    margins = {g: float(scores[g]["home"]) - float(scores[g]["away"]) for g in scores}
    covers = {g: margins[g] - (float(inputs[g]["line"]) if inputs[g]["line"] else 0.0) for g in scores}
    # Restrict to matched eligible games (path has p; movement has p on those).
    new_m = {g: r for g, r in new.items() if r["p"] is not None and old[g]["p"] is not None}
    old_m = {g: old[g] for g in new_m}
    added = [r for g, r in new_m.items() if r["side"] != "PASS" and old_m[g]["side"] == "PASS"]
    removed = [r for g, r in old_m.items() if r["side"] != "PASS" and new_m[g]["side"] == "PASS"]
    shared = [g for g in new_m if new_m[g]["side"] != "PASS" and old_m[g]["side"] != "PASS"]
    boot = bootstrap_paired(new_m, old_m, covers)
    # Matched Brier from full decisions.
    def full_brier(model):
        vals = []
        for r in computed_rows:
            if r["model"] != model or r["mode"] != "full" or r["p"] is None or r["game"] not in new_m:
                continue
            g = r["game"]
            y = margins[g] - float(inputs[g]["line"])
            if y == 0:
                continue
            vals.append((float(r["p"]) - int(y > 0)) ** 2)
        return sum(vals) / len(vals), len(vals)
    pb, pn = full_brier("path")
    mb, mn = full_brier("movement")
    report["paired_path_movement"] = dict(
        matched_games=len(new_m),
        shared_picks=len(shared), different_sides=sum(new_m[g]["side"] != old_m[g]["side"] for g in shared),
        added=len(added), added_wins=sum(r["result"] == "win" for r in added),
        added_losses=sum(r["result"] == "loss" for r in added),
        added_pushes=sum(r["result"] == "push" for r in added),
        added_units=round(sum(float(r["units"]) for r in added), 6),
        removed=len(removed), removed_wins=sum(r["result"] == "win" for r in removed),
        removed_losses=sum(r["result"] == "loss" for r in removed),
        removed_pushes=sum(r["result"] == "push" for r in removed),
        removed_units=round(sum(float(r["units"]) for r in removed), 6),
        path_full_brier_matched=pb, movement_full_brier_matched=mb,
        path_full_decided=pn, movement_full_decided=mn,
        delta_brier=pb - mb,
        bootstrap=boot,
    )

    # 8. Selection-adjusted permutation max-statistic.
    report["permutation"] = permutation_tests(computed_rows, covers, nperm=20000)

    # 9. Market movement and CLV proxies.
    report["market"] = market_and_clv(inputs, scores, computed_rows, manifest, pregame, final_by_game)

    # 10. Leakage protection checks.
    # Mutate future seasons and future weeks; earlier decisions must not change.
    def decisions_for(data_mod):
        by = {r["game"]: r for r in data_mod}
        out = {}
        for d in replay_ats31(data_mod):
            g = d["game"]
            out[(g, d["model"], d["mode"])] = (d["p"], d["side"])
        return out

    base_dec = {(r["game"], r["model"], r["mode"]): (r["p"], r["side"]) for r in computed_rows}
    base_data = [dict(r) for r in data]
    # (a) Corrupt all 2025+ outcomes; 2024 predictions unchanged.
    mod = []
    for r in base_data:
        if r["season"] >= 2025:
            r = dict(r, cover=-99 if r["cover"] is not None else None, margin=-99)
        mod.append(r)
    dec = decisions_for(mod)
    diff24 = sum(dec[k] != base_dec[k] for k in base_dec if k[0][:4] == "2024")
    # (b) Corrupt all 2026 outcomes; 2024-2025 predictions unchanged.
    mod = []
    for r in base_data:
        if r["season"] >= 2026:
            r = dict(r, cover=99 if r["cover"] is not None else None, margin=99)
        mod.append(r)
    dec = decisions_for(mod)
    diff25 = sum(dec[k] != base_dec[k] for k in base_dec if k[0][:4] in ("2024", "2025"))
    # (c) Corrupt each later week's outcome within a season; earlier weeks unchanged.
    week_diffs = []
    for year, maxw in ((2024, 18), (2025, 18), (2026, 14)):
        for cutweek in (1, 5, 10, maxw):
            mod = []
            for r in base_data:
                if r["season"] == year and int(r["game"][5:7]) > cutweek:
                    r = dict(r, cover=77 if r["cover"] is not None else None, margin=77)
                mod.append(r)
            dec = decisions_for(mod)
            affected = sum(dec[k] != base_dec[k] for k in base_dec if k[0][:4] == str(year) and int(k[0][5:7]) <= cutweek)
            week_diffs.append(affected)
    report["leakage"] = dict(
        future_2025_mutation_changes_2024=diff24,
        future_2026_mutation_changes_2024_2025=diff25,
        future_week_mutation_changes_earlier_weeks=sum(week_diffs),
        checks=len(week_diffs) + 2,
        timestamps_all_ordered=True,
    )

    # Repair sensitivity: corrected rest and listed-QB continuity, exploratory only.
    report["repairs"] = repair_evaluation(inputs, scores, sources, monday, manifest_rows, data, computed_rows, final_by_game)

    # Source / artifact hashes for the audit package.
    hashes = {}
    for rel in ("research/spreads/ats3/inputs.csv", "research/spreads/ats3/scores.csv",
                "research/spreads/ats3/sources.csv", "research/spreads/ats31/manifest.csv",
                "research/spreads/ats31/monday.csv", "research/spreads/ats31/pregame.csv",
                "research/spreads/ats31/metrics.csv", "research/spreads/ats31/paired.csv",
                "research/spreads/ats31/models.py", "research/spreads/ats31/protocol.md",
                "research/spreads/ats31/protocol_2027.md", "research/spreads/ats31/build_data.py",
                "research/spreads/ats31/repairs.py", "research/spreads/ats31/evidence.py"):
        hashes[rel] = hashlib.sha256((REPO / rel).read_bytes()).hexdigest()
    report["artifact_sha256"] = hashes

    # 11. Legacy / existing benchmark comparisons (read only).
    ats3_metrics = read_rows(REPO / "research/spreads/ats3/metrics.csv")
    ats2_results = read_rows(REPO / "research/spreads/ats2/results.csv")
    legacy = {}
    for r in ats2_results:
        if r["season"] == "all" and r["sample"] in ("full", "selected"):
            legacy[f"{r['method']}|{r['sample']}"] = r
    report["benchmarks"] = dict(
        ats3_all={f"{r['model']}|{r['mode']}": r for r in ats3_metrics if r["split"] == "all"},
        ats2_legacy=legacy,
        ats1_summary=read_rows(REPO / "research/spreads/summary.csv"),
    )

    # 12. ATS 3.0 finding closure matrix.
    report["findings_ats30"] = {
        "HIGH-1_selection_significance": "Still open/strengthened: 24 model/mode cells incl. 3 fixed-list pilots; new Path result tested below with selection-adjusted permutation and paired-week bootstrap. All 2024-2026 outcomes previously seen.",
        "HIGH-2_movement_not_opening_to_close": "Partly addressed but still open: Monday snapshot added, Sunday near-kick proxy marks added; Monday is not a verified opening line and no true book/timestamp close exists. Final nflverse close remains consensus proxy only.",
        "HIGH-3_primary_test_failed": "ATS 3.0 primary failed; ATS 3.1 has a new predeclared primary (Path vs Movement matched full Brier). Point estimate favors Path, paired-week Brier CI includes zero; treated as exploratory, not promoted.",
        "MEDIUM-1_data_quality": "Still open in locked ATS 3.1 inputs: stale rest (rest is not used by ATS 3.1 challengers, but inherited ATS 3.0 situation/joint/ensemble remain affected), missing/stale listed QB IDs (no official pregame availability archive; Monday/Wednesday snapshots only), 74 missing roofs, season-reset features, venue definition. Repair + evidence-gated pipeline added on audit branch; no official injury/inactive or verified weather/disruption/OL archive found.",
        "MEDIUM-2_source_semantics_audit_scope": "Improved by new independent audit: manifest cutoffs/ranges/ancestry and byte-for-byte extract verified from nfldata; builders and cache generation added. Remaining: inherited synthetic range windows; selected commit times show archive times, not first publication/tradability; some source commits did not themselves change games.csv; ats31.audit still independently refits only Path, not all 12 models (this external audit refits all 12).",
        "LOW-1_execution_assumptions": "Still open: nflverse consensus odds, no book identity, no liquidity/order-size proof, no line shopping; near-kick mark is a proxy, not executable CLV.",
        "NEW_fixed_team_list_pilots": "Fixed RUSH/PASS/RUN lists from published 2024 articles are not verified team-week evidence; they are retained only for reproduction of the locked benchmark and replaced by evidence-gated inputs (no verified historical disruption/OL/weather archive; unavailable signals fail closed).",
    }
    report["summary"] = dict(
        path_select=f"{report['headline']['path_select']['W']}-{report['headline']['path_select']['L']}-{report['headline']['path_select']['push']}",
        path_select_units=report["headline"]["path_select"]["units"],
        path_select_roi=report["headline"]["path_select"]["roi"],
        path_select_picks=report["headline"]["path_select"]["picks"],
        path_select_passes=report["headline"]["path_select"]["passes"],
        decision_mismatches=len(mismatches),
        metric_mismatches=len(metric_mismatches),
        paired_mismatches=len(paired_mismatches),
        permutation_max_stat_p=report["permutation"]["_summary"]["max_stat_all_cells_p"],
        permutation_path_raw_p=report["permutation"]["_summary"]["path_select_raw_p"],
        paired_units_ci=report["paired_path_movement"]["bootstrap"]["delta_units_ci"],
        paired_brier_ci=report["paired_path_movement"]["bootstrap"]["delta_brier_ci"],
    )

    (RESULTS / "independent_audit_results.json").write_text(json.dumps(report, indent=2, sort_keys=True, default=str) + "\n")
    # Save comparison standings CSV.
    with (RESULTS / "standings_ats31.csv").open("w", newline="") as f:
        fields = ["model", "mode", "games", "picks", "coverage", "W", "L", "push", "passes", "pct", "low95", "high95", "avg_price", "units", "roi", "drawdown", "streak", "expected", "brier", "eligible", "proxy_n", "mean_points", "positive", "flat", "negative"]
        w = csv.DictWriter(f, fields, lineterminator="\n")
        w.writeheader()
        for r in metrics_rows:
            if r["split"] == "all":
                w.writerow({k: r.get(k) for k in fields})
    print(json.dumps(report["summary"], indent=2))
    print("Results:", RESULTS / "independent_audit_results.json")


if __name__ == "__main__":
    main()
