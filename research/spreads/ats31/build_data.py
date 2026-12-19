"""Rebuild and validate ATS 3.1 dated snapshots from nflverse/nfldata.

Run from research/spreads with Python 3.12 (standard library only):

    python -m ats31.build_data /path/to/nfldata
    python -m ats31.build_data /path/to/nfldata --out /tmp/rebuilt
    python -m ats31.build_data /path/to/nfldata --cache /tmp/audit_cache

The default check rebuilds manifest.csv, monday.csv and pregame.csv
byte-for-byte and validates the inherited ATS 3.0 inputs/scores/sources.
It checks commit existence, first-parent selection, ancestry, cutoffs,
inclusive line ranges, schedule fields, scores, and pregame windows.

--out DIR writes the three rebuilt CSVs.
--cache DIR writes the raw/ and extra/ snapshot caches used by
ats3.verify_sources, ats31.extract and ats31.audit.
No network access is used; pass an existing git clone of nflverse/nfldata.
"""
import argparse
import bisect
import csv
import io
import subprocess
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
ET = ZoneInfo("America/New_York")
START = {2023: 6, 2024: 4, 2025: 3, 2026: 9}
FINAL = "51cb580ea7888f020599b8ff0b3d197c524e7e7d"


def read_rows(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def read_dict(path, key):
    rows = read_rows(path)
    d = {r[key]: r for r in rows}
    if len(d) != len(rows):
        raise ValueError("duplicate " + str(path))
    return d


def csv_text(rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fields, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, "") for k in fields})
    return buf.getvalue()


def write_csv(path, rows, fields):
    Path(path).write_text(csv_text(rows, fields))


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True)


def utc(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("missing UTC offset")
    return t.astimezone(timezone.utc)


def number(value):
    v = float(value)
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError("invalid number")
    return v


def price(value):
    v = number(value)
    if not v.is_integer() or abs(v) < 100:
        raise ValueError("invalid price")
    return v


def quote_ok(line, hp, ap):
    if not all((line, hp, ap)):
        return False
    line = number(line)
    if not (2 * line).is_integer():
        raise ValueError("invalid handicap")
    price(hp)
    price(ap)
    return True


def freeze_of(year, week):
    return datetime(year, 9, START[year], 11, tzinfo=ET) + timedelta(weeks=week - 1)


def check_input(r, src):
    year, week, away, home = r["game"].split("_")
    y, w = int(year), int(week)
    if not 1 <= w <= (14 if y == 2026 else 18) or away == home:
        raise ValueError("outside study")
    freeze = freeze_of(y, w)
    kick = datetime.fromisoformat(r["date"] + "T" + r["kickoff"]).replace(tzinfo=ET)
    early, late = utc(src["early_time"]), utc(src["time"])
    if not (src["week"] == r["game"][:7] and
            freeze - timedelta(hours=40) <= early < late <= freeze < kick < freeze + timedelta(days=7)):
        raise ValueError(r["game"] + " invalid window")
    return kick, late.astimezone(ET).date() == freeze.date()


def commit_history(nfldata):
    out = git(nfldata, "log", "--first-parent", "--format=%H %cI", "HEAD")
    commits = []
    for line in out.strip().splitlines():
        sha, ts = line.split()
        commits.append((datetime.fromisoformat(ts), sha))
    commits.sort()
    return commits, [c[0] for c in commits]


def pick(commits, times, cutoff):
    i = bisect.bisect_right(times, cutoff) - 1
    if i < 0:
        raise ValueError("no commit before " + cutoff.isoformat())
    return commits[i]


def format_stamp(ts):
    t = ts.astimezone(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S") + f".{t.microsecond // 1000:03d}Z"


class Source:
    def __init__(self, nfldata, sha):
        self.nfldata = nfldata
        self.sha = sha
        text = git(nfldata, "show", sha + ":data/games.csv")
        self.lines = text.splitlines()
        self.header = self.lines[0]
        self.rows = list(csv.DictReader(io.StringIO(text)))
        self.by = {r["game_id"]: r for r in self.rows}
        if len(self.by) != len(self.rows):
            raise ValueError("duplicate game in source " + sha)

    def slice_rows(self, start, end):
        body = "\n".join([self.header] + self.lines[int(start) - 1:int(end)])
        rows = list(csv.DictReader(io.StringIO(body)))
        if len({r["game_id"] for r in rows}) != len(rows):
            raise ValueError("duplicate game in cached range")
        return rows


def verify_ats3(nfldata, commits, times, inputs, scores, sources, final):
    if git(nfldata, "merge-base", "--is-ancestor", FINAL, "origin/master") != "":
        raise ValueError("pinned final is not an ancestor of origin/master")
    if len(inputs) != 1024 or set(inputs) != set(scores):
        raise ValueError("inputs/scores mismatch")
    for g, r in scores.items():
        f = final.by[g]
        if [f[side + "_score"] for side in ("away", "home")] != [r["away"], r["home"]]:
            raise ValueError("final score mismatch " + g)
    cutoff_matches = source_count = range_checks = prior_checks = 0
    for week, src in sorted(sources.items()):
        y, w = map(int, week.split("_"))
        freeze = freeze_of(y, w)
        day = freeze.date()
        early_cut = datetime(day.year, day.month, day.day, 14, 59, 59, tzinfo=timezone.utc) - timedelta(days=1)
        late_cut = datetime(day.year, day.month, day.day, 14, 59, 59, tzinfo=timezone.utc)
        late_ts, late_sha = pick(commits, times, late_cut)
        early_ts, early_sha = pick(commits, times, early_cut)
        if early_sha == late_sha:
            idx = next(i for i, (_, s) in enumerate(commits) if s == early_sha)
            if idx == 0:
                raise ValueError("no earlier commit for fallback " + week)
            early_ts, early_sha = commits[idx - 1]
        if (early_sha, late_sha) != (src["early_sha"], src["sha"]):
            raise ValueError("ATS 3.0 cutoff mismatch " + week)
        if (format_stamp(early_ts), format_stamp(late_ts)) != (src["early_time"], src["time"]):
            raise ValueError("ATS 3.0 timestamp mismatch " + week)
        if src["early_sha"] == src["sha"]:
            raise ValueError("duplicate ATS 3.0 early/late source " + week)
        for prefix in ("early_", ""):
            sha = src[prefix + "sha"]
            if git(nfldata, "merge-base", "--is-ancestor", sha, FINAL) != "":
                raise ValueError("source not ancestor " + sha)
            cutoff_matches += 1
            source_cache = Source(nfldata, sha)
            start, end = int(src[prefix + "start"]), int(src[prefix + "end"])
            sliced = {r["game_id"]: r for r in source_cache.slice_rows(start, end)}
            range_checks += 1
            for g, v in inputs.items():
                if g[:4] != week[:4] or g[:7] > week:
                    continue
                if g[:7] < week:
                    if not prefix:
                        if ([source_cache.by[g][s] for s in ("away_score", "home_score")] != [scores[g]["away"], scores[g]["home"]] or
                                [sliced[g][s] for s in ("away_score", "home_score")] != [scores[g]["away"], scores[g]["home"]]):
                            raise ValueError("prior score mismatch " + g)
                        prior_checks += 1
                    continue
                rr, rs = source_cache.by[g], sliced[g]
                if rr["away_score"] or rr["home_score"]:
                    raise ValueError("in-progress game in source " + g)
                keys = "early eap ehp" if prefix else "line ap hp date kickoff location ar hr division roof turf aq hq"
                fields = ("spread_line away_spread_odds home_spread_odds" if prefix else
                          "spread_line away_spread_odds home_spread_odds gameday gametime location away_rest home_rest div_game roof surface away_qb_id home_qb_id")
                if not all(v[k] == rr[f] == rs[f] for k, f in zip(keys.split(), fields.split())):
                    raise ValueError("source field mismatch " + g)
            source_count += 1
    return dict(cutoff_matches=cutoff_matches, source_count=source_count,
                range_checks=range_checks, prior_checks=prior_checks)


def build_manifest(nfldata, commits, times, sources, inputs, final):
    manifest, missing = [], []
    prepared = {}
    for y in (2023, 2024, 2025, 2026):
        for w in range(1, (14 if y == 2026 else 18) + 1):
            week = f"{y}_{w:02d}"
            freeze = freeze_of(y, w)
            tags = [("mon", -2, 11)]
            if y >= 2024:
                tags += [("sun", 4, 13), ("late", 4, 16)]
            for tag, days, hour in tags:
                cutoff = (freeze + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
                ts, sha = pick(commits, times, cutoff)
                key = week + "_" + tag
                if y == 2023 and tag != "mon":
                    continue
                if key == "2024_04_late":
                    # Candidate exists, but no game is inside the 45-minute window.
                    t = utc(format_stamp(ts))
                    src_cache = Source(nfldata, sha)
                    count = 0
                    for rr in src_cache.rows:
                        if rr["game_id"][:7] != week:
                            continue
                        g = rr["game_id"]
                        kick, _ = check_input(inputs[g], sources[week])
                        if not (freeze < t < kick and kick - t <= timedelta(minutes=45)):
                            continue
                        if rr["home_score"] or rr["away_score"]:
                            raise ValueError("in-progress game " + g)
                        f = final.by[g]
                        if (f["gameday"], f["gametime"]) != (inputs[g]["date"], inputs[g]["kickoff"]):
                            continue
                        if quote_ok(rr["spread_line"], rr["home_spread_odds"], rr["away_spread_odds"]):
                            count += 1
                    if count:
                        raise ValueError("2024_04_late unexpectedly has rows")
                    missing.append(key)
                    continue
                src = sources[week]
                start, end = src["early_start"], src["early_end"]
                source_cache = Source(nfldata, sha)
                target = [r for r in source_cache.rows if r["game_id"][:7] == week]
                target_ids = {r["game_id"] for r in target}
                sliced = source_cache.slice_rows(start, end)
                if not target_ids <= {r["game_id"] for r in sliced}:
                    raise ValueError("manifest range misses games " + key)
                if git(nfldata, "merge-base", "--is-ancestor", sha, FINAL) != "":
                    raise ValueError("manifest source not ancestor " + sha)
                row = dict(key=key, sha=sha, time=format_stamp(ts), start=start, end=end)
                manifest.append(row)
                prepared[key] = target
    manifest.sort(key=lambda r: r["key"])
    return manifest, missing, prepared


def build_snapshots(manifest, inputs, sources, final, prepared):
    monday, pregame = [], []
    removed = []
    for row in sorted(manifest, key=lambda r: r["key"]):
        key = row["key"]
        week, tag = key.rsplit("_", 1)
        y, w = map(int, week.split("_"))
        freeze = freeze_of(y, w)
        target = prepared[key]
        t = utc(row["time"])
        if tag == "mon":
            if not (freeze - timedelta(hours=55) < t < utc(sources[week]["early_time"])):
                raise ValueError("Monday outside window " + key)
            for rr in target:
                monday.append(dict(game=rr["game_id"], source=key, line=rr["spread_line"],
                                   hp=rr["home_spread_odds"], ap=rr["away_spread_odds"],
                                   hq=rr["home_qb_id"], aq=rr["away_qb_id"]))
        else:
            for rr in target:
                g = rr["game_id"]
                kick, _ = check_input(inputs[g], sources[week])
                if not (freeze < t < kick and kick - t <= timedelta(minutes=45)):
                    continue
                if rr["home_score"] or rr["away_score"]:
                    raise ValueError("in-progress game " + g)
                q = dict(game=g, source=key, line=rr["spread_line"],
                         hp=rr["home_spread_odds"], ap=rr["away_spread_odds"])
                f = final.by[g]
                sched = (rr["gameday"], rr["gametime"])
                if (f["gameday"], f["gametime"]) == sched == (inputs[g]["date"], inputs[g]["kickoff"]) and quote_ok(q["line"], q["hp"], q["ap"]):
                    pregame.append(dict(q, minutes=str(round((kick - t).total_seconds() / 60, 3))))
                else:
                    removed.append(g)
    return monday, pregame, removed


def write_cache(cache_dir, nfldata, final, manifest):
    raw = cache_dir / "raw"
    extra = cache_dir / "extra"
    raw.mkdir(parents=True, exist_ok=True)
    extra.mkdir(parents=True, exist_ok=True)
    (raw / "header").write_text(final.header + "\n")
    (raw / FINAL).write_text("\n".join(final.lines[1:]) + "\n")
    sources = read_dict(SPREADS / "ats3/sources.csv", "week")
    demands = defaultdict(lambda: {"raw": [], "extra": []})
    for w in sources.values():
        for prefix in ("early_", ""):
            sha = w[prefix + "sha"]
            demands[sha]["raw"].append((int(w[prefix + "start"]), int(w[prefix + "end"])))
    for row in manifest:
        demands[row["sha"]]["extra"].append((row["key"], int(row["start"]), int(row["end"])))
    for sha, need in demands.items():
        src = Source(nfldata, sha)
        if need["raw"]:
            a = min(x[0] for x in need["raw"])
            b = max(x[1] for x in need["raw"])
            (raw / sha).write_text("\n".join(src.lines[a - 1:b]) + "\n")
        for key, a, b in need["extra"]:
            body = "\n".join(src.lines[a - 1:b]) + "\n"
            (extra / key).write_text(f"{sha},{next(r['time'] for r in manifest if r['key'] == key)},{a},{b}\n" + body)


def build(nfldata, out=None, cache_dir=None):
    nfldata = Path(nfldata)
    inputs = read_dict(SPREADS / "ats3/inputs.csv", "game")
    scores = read_dict(SPREADS / "ats3/scores.csv", "game")
    sources = read_dict(SPREADS / "ats3/sources.csv", "week")
    committed = {
        "manifest.csv": read_rows(ROOT / "manifest.csv"),
        "monday.csv": read_rows(ROOT / "monday.csv"),
        "pregame.csv": read_rows(ROOT / "pregame.csv"),
    }
    if any(g[:4] == "2027" for g in inputs):
        raise ValueError("2027 input must not be present")
    commits, times = commit_history(nfldata)
    if not any(sha == FINAL for _, sha in commits):
        raise ValueError("pinned final missing from clone")
    final = Source(nfldata, FINAL)
    ats3_stats = verify_ats3(nfldata, commits, times, inputs, scores, sources, final)
    manifest, missing, prepared = build_manifest(nfldata, commits, times, sources, inputs, final)
    monday, pregame, removed = build_snapshots(manifest, inputs, sources, final, prepared)
    if len(monday) != 1024 or {r["game"] for r in monday} != set(inputs):
        raise ValueError("incomplete Monday")
    if len(pregame) != 542 or len({r["game"] for r in pregame}) != len(pregame):
        raise ValueError("pregame count/overlap wrong: " + str(len(pregame)))
    for g in ("2024_16_NE_BUF", "2026_09_LV_SF", "2026_11_JAX_NYG", "2026_11_PIT_PHI"):
        if g in {r["game"] for r in pregame}:
            raise ValueError("rescheduled game retained " + g)
    built = {
        "manifest.csv": manifest,
        "monday.csv": monday,
        "pregame.csv": pregame,
    }
    fields = {
        "manifest.csv": ["key", "sha", "time", "start", "end"],
        "monday.csv": ["game", "source", "line", "hp", "ap", "hq", "aq"],
        "pregame.csv": ["game", "source", "line", "hp", "ap", "minutes"],
    }
    matches = {}
    for name, rows in built.items():
        text = csv_text(rows, fields[name])
        committed_text = (ROOT / name).read_text()
        matches[name] = dict(rows=len(rows), byte_match=text == committed_text)
        if out is not None:
            (Path(out)).mkdir(parents=True, exist_ok=True)
            (Path(out) / name).write_text(text)
    if out is None and not all(v["byte_match"] for v in matches.values()):
        raise ValueError("rebuilt CSV does not match committed file")
    if cache_dir is not None:
        write_cache(Path(cache_dir), nfldata, final, manifest)
    # Selected commit metadata.
    changed = 0
    for row in manifest:
        files = git(nfldata, "diff-tree", "--no-commit-id", "--name-only", "-r", row["sha"]).splitlines()
        if "data/games.csv" not in files:
            changed += 1
    return dict(
        pin=FINAL,
        pin_ancestor_origin_master=True,
        ats3=ats3_stats,
        manifest_rows=len(manifest),
        manifest_cutoff_matches=len(manifest),
        manifest_ancestors=len({r["sha"] for r in manifest}),
        manifest_commits_not_changing_games=changed,
        missing_candidates=missing,
        monday_rows=len(monday),
        pregame_rows=len(pregame),
        pregame_rescheduled_excluded=len(set(removed)),
        matches=matches,
    )


def main():
    p = argparse.ArgumentParser(description="Rebuild and check ATS 3.1 snapshots from nflverse/nfldata")
    p.add_argument("nfldata", help="path to an existing nflverse/nfldata git clone")
    p.add_argument("--out", help="write manifest.csv, monday.csv, pregame.csv to this directory")
    p.add_argument("--cache", help="write raw/ and extra/ audit snapshot caches to this directory")
    a = p.parse_args()
    result = build(a.nfldata, a.out, a.cache)
    for k, v in result.items():
        print(f"{k}: {v}")
    print("ATS 3.1 snapshot rebuild passed")


if __name__ == "__main__":
    main()
