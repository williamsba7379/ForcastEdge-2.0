"""Original 16-game defensive-pressure feature and strict missing-data handling.

The historical formula is copied exactly from the audited ATS 3.2
build_features.py at pinned commit 56172bc (source hashes match ATS 3.7 Week 16
provenance at 28c007a):

  def_pressure(team) = (def_sacks + def_qb_hits) / opponent_dropbacks
  opponent_dropbacks = opponent attempts + opponent sacks_suffered
  team prior mean = mean of the team's prior team-game rates (last 16 valid
                    prior team games; strictly earlier season/week)
  signed pressure feature = (home prior mean - away prior mean) * 10
  absolute pressure feature = abs(signed pressure feature)

ATS 3.9.1 strict data quality: required team-stat fields must be present and
finite. Missing, blank or non-finite values are never converted to zero and
never silently imputed. Invalid rows are excluded and recorded; prospective
games whose team has an invalid prior row or an incomplete/stale 16-game window
are marked missing with an explicit reason.
"""
import csv
import gzip
import math
from collections import defaultdict
from pathlib import Path

from .protocol import SEASON, WEEKS

WINDOW = 16
YEARS = (2022, 2023, 2024, 2025, 2026)
TEAM_REQUIRED_FIELDS = (
    "attempts", "sacks_suffered", "sack_yards_lost", "passing_epa",
    "carries", "rushing_yards", "rushing_epa", "passing_interceptions",
    "rushing_fumbles_lost", "receiving_fumbles_lost",
    "def_tackles_for_loss", "def_interceptions", "def_fumbles_forced",
    "def_sacks", "def_qb_hits",
)
PRESSURE_REQUIRED_FIELDS = (
    "attempts", "sacks_suffered", "def_sacks", "def_qb_hits",
)
IDENTITY_FIELDS = ("season", "week", "team", "opponent_team")


class RawStatsError(ValueError):
    pass


class StatValueError(ValueError):
    pass


def num(x, default=0.0):
    """Legacy optional numeric helper (kept for non-required metadata only)."""
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def required_num(value, field):
    """Parse a required numeric stat. Missing/blank/non-finite fails closed."""
    if value is None or isinstance(value, bool):
        raise StatValueError("missing_" + field)
    if isinstance(value, str) and not value.strip():
        raise StatValueError("missing_" + field)
    try:
        v = float(value)
    except (TypeError, ValueError) as exc:
        raise StatValueError("invalid_" + field) from exc
    if not math.isfinite(v):
        raise StatValueError("non_finite_" + field)
    return v


def _read_gz_csv(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _checked_team_rates(raw_dir, years=YEARS):
    """Load team rates with strict required-field validation.

    Returns (per_team, quality). Rows with missing/invalid required fields are
    skipped and recorded in quality['invalid_rows']; they are never zero-filled.
    """
    raw = Path(raw_dir)
    rows = []
    found = 0
    files = []
    invalid_rows = []
    missing_columns = []
    duplicate_keys = []
    valid_by_key = {}
    raw_by_key = {}
    for y in years:
        path = raw / f"stats_team_week_{y}.csv.gz"
        if not path.exists():
            continue
        found += 1
        file_rows = _read_gz_csv(path)
        if file_rows:
            header = list(file_rows[0].keys())
        else:
            header = []
        missing = [f for f in TEAM_REQUIRED_FIELDS + IDENTITY_FIELDS if f not in header]
        weeks = sorted({int(r["week"]) for r in file_rows if str(r.get("week", "")).strip().isdigit()})
        files.append({
            "file": path.name, "year": y, "rows": len(file_rows),
            "columns": len(header), "required_columns_missing": missing,
            "min_week": weeks[0] if weeks else None,
            "max_week": weeks[-1] if weeks else None,
            "season_types": sorted({str(r.get("season_type", "")) for r in file_rows}),
        })
        if missing:
            missing_columns.append({"file": path.name, "columns": missing})
            continue
        for r in file_rows:
            if r.get("season_type") not in (None, "", "REG"):
                continue
            key = (str(r.get("season", "")), str(r.get("week", "")), r.get("team", ""))
            if key in raw_by_key:
                duplicate_keys.append({"file": path.name, "key": list(key)})
                invalid_rows.append({
                    "season": key[0], "week": key[1], "team": key[2],
                    "fields": ["duplicate_team_week_row"],
                })
                continue
            raw_by_key[key] = r
            bad = []
            values = {}
            for field in TEAM_REQUIRED_FIELDS:
                try:
                    values[field] = required_num(r.get(field), field)
                except StatValueError as exc:
                    bad.append(str(exc))
            if not str(r.get("opponent_team") or "").strip():
                bad.append("missing_opponent_team")
            if bad:
                invalid_rows.append({
                    "season": key[0], "week": key[1], "team": key[2],
                    "fields": sorted(set(bad)),
                })
                continue
            valid_by_key[key] = (r, values)
            rows.append((key, r, values))
    if found == 0:
        raise RawStatsError("no stats_team_week_YYYY.csv.gz files in " + str(raw))
    if missing_columns:
        raise RawStatsError(
            "missing required columns: " +
            "; ".join(f"{m['file']}:{','.join(m['columns'])}" for m in missing_columns))

    rates = {}
    invalid_opponent = []
    for key, r, values in rows:
        season, week, team = key
        opp_key = (season, week, str(r.get("opponent_team", "")))
        opp_entry = valid_by_key.get(opp_key)
        if not opp_entry:
            invalid_opponent.append({
                "season": season, "week": week, "team": team,
                "fields": ["missing_or_invalid_opponent_row"],
            })
            continue
        opp_r, opp_values = opp_entry
        att, sacks = values["attempts"], values["sacks_suffered"]
        opp_att, opp_sacks = opp_values["attempts"], opp_values["sacks_suffered"]
        opp_db = opp_att + opp_sacks
        opp_plays = opp_db + opp_values["carries"]
        db = att + sacks
        plays = db + values["carries"]
        carries = values["carries"]
        if db <= 0 or opp_db <= 0 or opp_plays <= 0 or plays <= 0:
            invalid_rows.append({
                "season": season, "week": week, "team": team,
                "fields": ["non_positive_denominator"],
            })
            continue
        rates[(season, week, team)] = {
            "off_sack_rate": values["sacks_suffered"] / db,
            "off_sack_yards": abs(values["sack_yards_lost"]) / db,
            "off_pass_epa": values["passing_epa"] / db,
            "off_rush_epa": values["rushing_epa"] / carries if carries > 0 else 0.0,
            "off_rush_yds": values["rushing_yards"] / carries if carries > 0 else 0.0,
            "off_turnover": (
                values["passing_interceptions"]
                + values["rushing_fumbles_lost"]
                + values["receiving_fumbles_lost"]
            ) / plays,
            "def_pressure": (values["def_sacks"] + values["def_qb_hits"]) / opp_db,
            "def_sack": values["def_sacks"] / opp_db,
            "def_tfl": values["def_tackles_for_loss"] / opp_plays,
            "def_takeaway": (
                values["def_interceptions"] + values["def_fumbles_forced"]
            ) / opp_plays,
            "def_epa": -(opp_values["passing_epa"] + opp_values["rushing_epa"]) / opp_plays,
        }
    per_team = defaultdict(list)
    for (s, w, t), v in rates.items():
        per_team[t].append((int(s), int(w), v))
    for team in per_team:
        per_team[team].sort(key=lambda x: (x[0], x[1]))
    invalid_rows.extend(invalid_opponent)
    invalid_rows.sort(key=lambda x: (str(x["season"]), str(x["week"]), str(x["team"])))
    quality = {
        "raw_dir": str(raw),
        "files": files,
        "rows_loaded": len(rows),
        "valid_rate_rows": len(rates),
        "invalid_rows": invalid_rows,
        "invalid_row_count": len(invalid_rows),
        "duplicate_keys": duplicate_keys,
        "missing_columns": missing_columns,
        "max_week_by_year": {
            str(f["year"]): f["max_week"] for f in files if f["max_week"] is not None
        },
        "required_fields": list(TEAM_REQUIRED_FIELDS),
        "pressure_required_fields": list(PRESSURE_REQUIRED_FIELDS),
        "strict_no_missing_to_zero": True,
    }
    return per_team, quality


def load_team_rows(raw_dir, years=YEARS):
    """Load audited team-week rates. Invalid required values are skipped, not zeroed."""
    per_team, _ = _checked_team_rates(raw_dir, years)
    return per_team


def load_team_rows_checked(raw_dir, years=YEARS):
    """Return (per_team, quality_report) with strict required-field validation."""
    return _checked_team_rates(raw_dir, years)


def validate_team_stats(raw_dir, years=YEARS):
    """Return a standalone data-quality report for team weekly stats."""
    try:
        _, quality = _checked_team_rates(raw_dir, years)
    except (RawStatsError, OSError, ValueError) as exc:
        return {
            "version": "ats391-team-stats-quality-1.0",
            "raw_dir": str(raw_dir),
            "ok": False,
            "error": str(exc),
            "strict_no_missing_to_zero": True,
        }
    quality = dict(quality)
    quality["version"] = "ats391-team-stats-quality-1.0"
    quality["ok"] = quality["invalid_row_count"] == 0 and not quality["missing_columns"]
    quality["compatible_with_original_pressure"] = quality["ok"]
    quality["compatible_with_original_football_features"] = quality["ok"]
    return quality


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


def _invalid_prior_for_team(quality, team, season, week):
    """Return first invalid prior row for a team, if any (strict prospective gate)."""
    for row in quality.get("invalid_rows", []):
        try:
            s = int(row.get("season"))
            w = int(row.get("week"))
        except (TypeError, ValueError):
            continue
        if row.get("team") == team and (s < season or (s == season and w < week)):
            return row
    return None


def build_pressure_for_games(raw_dir, games, prospective=True, return_quality=False):
    """Return {game_id: pressure_result} for schedule games. Fails soft to missing.

    Invalid required prior statistics are never converted to zero. When
    prospective=True, any invalid prior row for either team marks the game
    pressure missing with an explicit invalid_required_stats reason.
    """
    out = {}
    quality = None
    try:
        per_team, quality = _checked_team_rates(raw_dir)
        load_error = None
    except (RawStatsError, OSError, ValueError) as exc:
        per_team = None
        load_error = str(exc)
    for g in games:
        gid = g["game_id"]
        if per_team is None:
            out[gid] = _missing({"home": 0, "away": 0}, "raw_stats_unavailable:" + (load_error or ""))
            continue
        season, week = int(g["season"]), int(g["week"])
        if prospective:
            bad = None
            bad_label = None
            for label in ("home", "away"):
                team = g[label]
                bad = _invalid_prior_for_team(quality, team, season, week)
                if bad is not None:
                    bad_label = f"{label}={team}"
                    break
            if bad is not None:
                used = {
                    "home": len(team_prior(per_team, g["home"], season, week)[-WINDOW:]),
                    "away": len(team_prior(per_team, g["away"], season, week)[-WINDOW:]),
                }
                fields = ",".join(bad.get("fields", [])) or "invalid_required_stats"
                out[gid] = _missing(
                    used,
                    f"invalid_required_stats:{bad_label}@{bad.get('season')}_W{bad.get('week')}:{fields}",
                )
                continue
        out[gid] = compute_pressure(
            per_team, g["home"], g["away"], season, week,
            prospective=prospective,
        )
    if return_quality:
        return out, quality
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
        "version": "ats391-pressure-verification-1.1",
        "matched_csv": str(matched_csv_path),
        "rows_checked": len(rows),
        "matched_exact": len(rows) - len(mismatches),
        "mismatches": mismatches,
        "max_abs_diff": max_abs_diff,
        "all_exact": not mismatches,
        "window": WINDOW,
        "strict_no_missing_to_zero": True,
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
        "version": "ats391-week16-pressure-verification-1.1",
        "rows_checked": len(rows),
        "matched_exact": len(rows) - len(mismatches),
        "mismatches": mismatches,
        "max_abs_diff": max_abs_diff,
        "all_exact": not mismatches,
        "window": WINDOW,
        "strict_no_missing_to_zero": True,
    }
