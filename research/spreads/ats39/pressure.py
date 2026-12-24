"""Original 16-game defensive-pressure feature and missing-data handling.

The historical formula is copied exactly from the audited ATS 3.2
build_features.py at pinned commit 56172bc (source hashes match ATS 3.7 Week 16
provenance at 28c007a):

  def_pressure(team) = (def_sacks + def_qb_hits) / opponent_dropbacks
  opponent_dropbacks = opponent attempts + opponent sacks_suffered
  team prior mean = mean of the team's prior team-game rates (last 16 valid
                    prior team games; strictly earlier season/week)
  signed pressure feature = (home prior mean - away prior mean) * 10
  absolute pressure feature = abs(signed pressure feature)

Prospective mode never replaces missing pressure with zero and never uses data
from the target week or later. It marks the feature missing when a full
16-game prior window or the immediately prior week is unavailable.
"""
import csv
import gzip
import math
from collections import defaultdict
from pathlib import Path

from .protocol import SEASON, WEEKS

WINDOW = 16
YEARS = (2022, 2023, 2024, 2025, 2026)


class RawStatsError(ValueError):
    pass


def num(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def _read_gz_csv(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_team_rows(raw_dir, years=YEARS):
    """Load audited team-week rates exactly as ATS 3.2 build_features.py."""
    raw = Path(raw_dir)
    rows = []
    found = 0
    for y in years:
        path = raw / f"stats_team_week_{y}.csv.gz"
        if not path.exists():
            continue
        found += 1
        for r in _read_gz_csv(path):
            if r.get("season_type") not in (None, "", "REG"):
                continue
            rows.append(r)
    if found == 0:
        raise RawStatsError("no stats_team_week_YYYY.csv.gz files in " + str(raw))
    by_key = {(r["season"], r["week"], r["team"]): r for r in rows}
    rates = {}
    for r in rows:
        opp = by_key.get((r["season"], r["week"], r.get("opponent_team")))
        if not opp:
            continue
        att, sacks = num(opp.get("attempts")), num(opp.get("sacks_suffered"))
        opp_db = att + sacks
        opp_plays = opp_db + num(opp.get("carries"))
        db = num(r.get("attempts")) + num(r.get("sacks_suffered"))
        plays = db + num(r.get("carries"))
        carries = num(r.get("carries"))
        if db <= 0 or opp_db <= 0 or opp_plays <= 0 or plays <= 0:
            continue
        rates[(r["season"], r["week"], r["team"])] = {
            "off_sack_rate": num(r.get("sacks_suffered")) / db,
            "off_sack_yards": abs(num(r.get("sack_yards_lost"))) / db,
            "off_pass_epa": num(r.get("passing_epa")) / db,
            "off_rush_epa": num(r.get("rushing_epa")) / carries if carries > 0 else 0.0,
            "off_rush_yds": num(r.get("rushing_yards")) / carries if carries > 0 else 0.0,
            "off_turnover": (
                num(r.get("passing_interceptions"))
                + num(r.get("rushing_fumbles_lost"))
                + num(r.get("receiving_fumbles_lost"))
            ) / plays,
            "def_pressure": (num(r.get("def_sacks")) + num(r.get("def_qb_hits"))) / opp_db,
            "def_sack": num(r.get("def_sacks")) / opp_db,
            "def_tfl": num(r.get("def_tackles_for_loss")) / opp_plays,
            "def_takeaway": (
                num(r.get("def_interceptions")) + num(r.get("def_fumbles_forced"))
            ) / opp_plays,
            "def_epa": -(num(opp.get("passing_epa")) + num(opp.get("rushing_epa"))) / opp_plays,
        }
    per_team = defaultdict(list)
    for (s, w, t), v in rates.items():
        per_team[t].append((int(s), int(w), v))
    for team in per_team:
        per_team[team].sort(key=lambda x: (x[0], x[1]))
    return per_team


def team_prior(per_team, team, season, week):
    """All valid prior team games from strictly earlier season/week only."""
    return [
        (s, w, v)
        for s, w, v in per_team.get(team, [])
        if s < season or (s == season and w < week)
    ]


def _missing(base, reason):
    return {
        "status": "missing",
        "missing_reason": reason,
        "signed_pressure": None,
        "abs_pressure": None,
        "games_used_home": base.get("home", 0),
        "games_used_away": base.get("away", 0),
        "window_complete": False,
        "window": WINDOW,
    }


def compute_pressure(per_team, home, away, season, week, prospective=False, window=WINDOW):
    """Compute signed/absolute pressure feature with exact original formula.

    Historically the original mean uses the last up to 16 valid prior rows.
    Prospectively a feature is valid only when both teams have a full 16-row
    window and their latest prior game is in the target season at least at
    Week-1 (Week 17 requires Week 16; Week 18 requires Week 17). Missing values
    are marked missing and are never filled with zero or backfilled.
    """
    hp = team_prior(per_team, home, season, week)
    ap = team_prior(per_team, away, season, week)
    used = {"home": len(hp[-window:]), "away": len(ap[-window:])}
    if not hp or not ap:
        which = "home" if not hp else "away"
        return _missing(used, f"no_prior_team_games:{which}")
    if prospective:
        for label, rows in (("home", hp), ("away", ap)):
            if len(rows) < window:
                return _missing(used, f"prior_window_incomplete:{label}={len(rows)}<{window}")
            last_s, last_w, _ = rows[-1]
            if last_s != season or last_w < week - 1:
                return _missing(
                    used,
                    f"latest_prior_week_missing:{label}={last_s}_W{last_w},expected>={season}_W{week - 1}",
                )
    hrows, arows = hp[-window:], ap[-window:]
    hmean = sum(v["def_pressure"] for _, _, v in hrows) / len(hrows)
    amean = sum(v["def_pressure"] for _, _, v in arows) / len(arows)
    signed = (hmean - amean) * 10.0
    return {
        "status": "ok",
        "missing_reason": None,
        "signed_pressure": signed,
        "abs_pressure": abs(signed),
        "games_used_home": len(hrows),
        "games_used_away": len(arows),
        "window_complete": len(hrows) == window and len(arows) == window,
        "window": window,
    }


def build_pressure_for_games(raw_dir, games, prospective=True):
    """Return {game_id: pressure_result} for schedule games. Fails soft to missing."""
    out = {}
    try:
        per_team = load_team_rows(raw_dir)
        load_error = None
    except (RawStatsError, OSError, ValueError) as exc:
        per_team = None
        load_error = str(exc)
    for g in games:
        gid = g["game_id"]
        if per_team is None:
            out[gid] = _missing({"home": 0, "away": 0}, "raw_stats_unavailable:" + (load_error or ""))
            continue
        out[gid] = compute_pressure(
            per_team, g["home"], g["away"], int(g["season"]), int(g["week"]),
            prospective=prospective,
        )
    return out


def verify_historical_pressure(matched_csv_path, raw_dir):
    """Verify exact original formula against all rows of matched_games.csv."""
    per_team = load_team_rows(raw_dir)
    with Path(matched_csv_path).open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    mismatches = []
    max_abs_diff = 0.0
    for r in rows:
        val = compute_pressure(
            per_team, r["home"], r["away"], int(r["season"]), int(r["week"]),
            prospective=False,
        )
        expected = float(r["abs_pressure"])
        actual = val["abs_pressure"]
        diff = abs(actual - expected) if actual is not None else float("inf")
        max_abs_diff = max(max_abs_diff, diff)
        if diff > 1e-12:
            mismatches.append({
                "game": r["game"], "expected": expected, "actual": actual,
                "games_used_home": val["games_used_home"],
                "games_used_away": val["games_used_away"],
            })
    return {
        "version": "ats39-pressure-verification-1.0",
        "matched_csv": str(matched_csv_path),
        "rows_checked": len(rows),
        "matched_exact": len(rows) - len(mismatches),
        "mismatches": mismatches,
        "max_abs_diff": max_abs_diff,
        "all_exact": not mismatches,
        "window": WINDOW,
    }


def verify_week16_pressure(raw_dir, reviewed_rows_path):
    """Verify Week 16 signed pressure (trenches[6]) against 28c007a rows."""
    import json
    per_team = load_team_rows(raw_dir)
    doc = json.loads(Path(reviewed_rows_path).read_text(encoding="utf-8"))
    rows = doc.get("rows", doc)
    mismatches = []
    max_abs_diff = 0.0
    for r in rows:
        gid = r["game"]
        _, _, away, home = gid.split("_")
        val = compute_pressure(per_team, home, away, SEASON, 16, prospective=True)
        expected = float(r["x"]["trenches"][6])
        actual = val["signed_pressure"]
        diff = abs(actual - expected) if actual is not None else float("inf")
        max_abs_diff = max(max_abs_diff, diff)
        if diff > 1e-12:
            mismatches.append({
                "game": gid, "expected": expected, "actual": actual,
                "status": val["status"], "missing_reason": val["missing_reason"],
            })
    return {
        "version": "ats39-week16-pressure-verification-1.0",
        "rows_checked": len(rows),
        "matched_exact": len(rows) - len(mismatches),
        "mismatches": mismatches,
        "max_abs_diff": max_abs_diff,
        "all_exact": not mismatches,
        "window": WINDOW,
    }
