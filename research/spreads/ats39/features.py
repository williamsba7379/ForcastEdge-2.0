"""Prospective original ATS football feature builder with strict data quality.

Builds the six locked feature blocks (core, movement, path, trenches,
disruption, agreement) using only the original formulas copied from the
pinned ATS 3.1-3.4 build code at commit 56172bc. No coefficients, thresholds
or algorithms are changed and no new training outcomes are used.

ATS 3.9.2 fail-closed rules (denominator-aware QB EPA validation):
- market snapshots (monday/early/late) must be documented and timestamped
  strictly before the fixed cutoff, kickoff and before capture;
- required team-stat fields for defensive pressure and trenches must be valid
  finite numbers; invalid prior rows and incomplete/stale 16-game windows make
  the affected blocks missing with an explicit reason (never zero-filled);
- required QB prior stats are strictly parsed; missing QBs or no valid prior QB
  rows make the disruption block missing;
- QB passing EPA is required only when attempts > 0 and rushing EPA only when
  carries > 0; an explicit numeric zero denominator keeps the exact original
  0.0 rate semantics without modifying raw data. Missing/invalid opportunity
  counts and missing EPA with a positive denominator fail closed;
- every missing block is recorded; no partial block is emitted.
Research only. NO BET.
"""
import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

from .market import MarketError, normalize_market_values, validate_market_roles
from .pressure import (
    WINDOW,
    StatValueError,
    _invalid_prior_for_team,
    load_team_rows_checked,
    required_num,
    team_prior,
)
from .protocol import (
    FEATURE_VERSION,
    SEASON,
    STATUS_NO_BET,
    WEEKS,
    cutoff_utc,
    parse_utc,
    validate_scope,
    zulu,
)

YEARS = (2022, 2023, 2024, 2025, 2026)
T1_KEYS = (
    "off_sack_rate", "off_sack_yards", "off_pass_epa", "off_rush_epa",
    "off_rush_yds", "off_turnover", "def_pressure", "def_sack", "def_tfl",
    "def_takeaway", "def_epa",
)
QB_REQUIRED_FIELDS = (
    "attempts", "sacks_suffered", "carries", "passing_epa", "completions",
    "passing_interceptions", "rushing_epa",
)
QB_ALWAYS_REQUIRED_FIELDS = tuple(
    f for f in QB_REQUIRED_FIELDS if f not in ("passing_epa", "rushing_epa"))
QB_NONNEGATIVE_FIELDS = (
    "attempts", "sacks_suffered", "carries", "completions",
    "passing_interceptions",
)
QB_EPA_DENOMINATORS = (
    ("passing_epa", "attempts"),
    ("rushing_epa", "carries"),
)
BLOCK_LENGTHS = {
    "core": 4, "movement": 3, "path": 2, "trenches": 11,
    "disruption": 4, "agreement": 5,
}
BLOCK_KEYS = {
    "trenches": (
        "ol_sack_rate_diff", "ol_sack_yards_diff", "ol_pass_epa_diff",
        "ol_rush_epa_diff", "ol_rush_yds_diff", "off_turnover_diff",
        "def_pressure_diff", "def_sack_diff", "def_tfl_diff",
        "def_takeaway_diff", "def_epa_diff",
    ),
    "disruption": ("t1_pressure_sack", "t1_sack_yards", "t1_tfl_rush", "t1_def_pass"),
    "agreement": (
        "t2_move_trench", "t2_move_qb", "t2_move_rest", "t2_juice_trench",
        "t2_move_joint",
    ),
}


class FeatureError(ValueError):
    pass


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _canonical_sha256(doc):
    return _sha256_bytes(json.dumps(doc, sort_keys=True, separators=(",", ":")).encode())


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def finite(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _number(value):
    if isinstance(value, bool):
        raise ValueError("invalid number")
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("invalid number")
    return v


def _price(value):
    a = _number(value)
    if not a.is_integer() or abs(a) < 100:
        raise ValueError("invalid American odds")
    return a


def _breakeven(value):
    a = _price(value)
    return -a / (100 - a) if a < 0 else 100 / (100 + a)


def tilt(h, a):
    p, q = _breakeven(h), _breakeven(a)
    return (p / (p + q) - 0.5) * 20


def quote(line, hp, ap):
    if line is None or hp is None or ap is None:
        return None
    line = _number(line)
    if not (2 * line).is_integer():
        raise ValueError("handicap")
    return line, _price(hp), _price(ap)


def mean_block(prior_rows, keys, window=WINDOW):
    rows = prior_rows[-window:]
    if not rows:
        return None
    return {k: sum(v[k] for _, _, v in rows) / len(rows) for k in keys}


def qb_prior_original(per_qb, qb, year, week):
    rows = [(s, w, v) for s, w, v in per_qb.get(qb, [])
            if s < year or (s == year and w < week)]
    rows = rows[-16:]
    if not rows:
        return dict(pass_epa=0.0, comp=0.0, sack_rate=0.0, int_rate=0.0,
                    rush_epa=0.0, known=0, games=0)
    n = len(rows)
    total_att = sum(v["attempts"] for _, _, v in rows)
    return dict(pass_epa=sum(v["pass_epa"] for _, _, v in rows) / n,
                comp=sum(v["comp"] for _, _, v in rows) / n,
                sack_rate=sum(v["sack_rate"] for _, _, v in rows) / n,
                int_rate=sum(v["int_rate"] for _, _, v in rows) / n,
                rush_epa=sum(v["rush_epa"] for _, _, v in rows) / n,
                known=int(total_att >= 20), games=n)


def t1_features(H, A):
    return dict(
        t1_pressure_sack=(H["def_pressure"] * A["off_sack_rate"]
                          - A["def_pressure"] * H["off_sack_rate"]) * 100.0,
        t1_sack_yards=(H["def_sack"] * A["off_sack_yards"]
                       - A["def_sack"] * H["off_sack_yards"]) * 100.0,
        t1_tfl_rush=(H["def_tfl"] * (-A["off_rush_epa"])
                     - A["def_tfl"] * (-H["off_rush_epa"])) * 10.0,
        t1_def_pass=(H["def_epa"] * (-A["off_pass_epa"])
                     - A["def_epa"] * (-H["off_pass_epa"])) * 10.0,
    )


def _read_gz_csv(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _legacy_num(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def load_qb_rows_original(raw_dir, years=YEARS):
    """Exact original ATS 3.2 QB loader (for historical Week 16 reproduction only).

    Historical player files can contain blank optional stats on rows where a
    QB did not throw; the original audited loader uses num(..., 0.0). This
    legacy path is used only to reproduce frozen Week 16 features and is never
    used for prospective Weeks 17-18.
    """
    raw = Path(raw_dir)
    per_qb = defaultdict(list)
    files = []
    for y in years:
        path = raw / f"stats_player_week_{y}.csv.gz"
        if not path.exists():
            continue
        rows = _read_gz_csv(path)
        qb_count = 0
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            qb_count += 1
            att, sacks = _legacy_num(r.get("attempts")), _legacy_num(r.get("sacks_suffered"))
            carries = _legacy_num(r.get("carries"))
            if att + sacks <= 0 and carries <= 0:
                continue
            per_qb[r.get("player_id") or r.get("gsis_id")].append((int(r["season"]), int(r["week"]), dict(
                pass_epa=_legacy_num(r.get("passing_epa")) / att if att > 0 else 0.0,
                comp=_legacy_num(r.get("completions")) / att if att > 0 else 0.0,
                sack_rate=sacks / (att + sacks) if att + sacks > 0 else 0.0,
                int_rate=_legacy_num(r.get("passing_interceptions")) / att if att > 0 else 0.0,
                rush_epa=_legacy_num(r.get("rushing_epa")) / carries if carries > 0 else 0.0,
                attempts=att,
            )))
        files.append({"file": path.name, "rows": len(rows), "qb_rows": qb_count})
    for q in per_qb:
        per_qb[q].sort(key=lambda x: (x[0], x[1]))
    return per_qb, {
        "files": files, "invalid_rows": [], "invalid_row_count": 0,
        "required_fields": list(QB_REQUIRED_FIELDS), "historical_legacy_loader": True,
        "strict_no_missing_to_zero": False,
    }


def _missing_stat_value(value):
    """Return True when an optional numerator is absent, blank or non-finite."""
    if value is None:
        return True
    if isinstance(value, bool):
        return False
    if isinstance(value, str):
        return value.strip().lower() in ("", "nan", "na", "null", "none")
    if isinstance(value, float):
        return not math.isfinite(value)
    return False


def parse_qb_row_checked(row):
    """Validate one QB row with denominator-aware EPA requirements.

    Attempts, sacks, carries, completions and interceptions are always required
    finite non-negative numbers. Passing EPA is required only when attempts is
    positive; rushing EPA is required only when carries is positive. An explicit
    numeric zero denominator keeps the original loader semantics (rate 0.0) but
    never rewrites the raw CSV. A missing/invalid opportunity count is rejected,
    so an absent denominator is never treated as zero.
    """
    values = {}
    errors = []
    for field in QB_ALWAYS_REQUIRED_FIELDS:
        try:
            v = required_num(row.get(field), field)
            if field in QB_NONNEGATIVE_FIELDS and v < 0:
                raise StatValueError("negative_" + field)
            values[field] = v
        except StatValueError as exc:
            errors.append(str(exc))
    zero_denominator_missing = []
    for numerator, denominator in QB_EPA_DENOMINATORS:
        denominator_value = values.get(denominator)
        if denominator_value is None:
            # Missing or invalid opportunity count: reject, never assume zero.
            continue
        if denominator_value > 0:
            try:
                values[numerator] = required_num(row.get(numerator), numerator)
            except StatValueError as exc:
                errors.append(str(exc))
            continue
        raw_numerator = row.get(numerator)
        if _missing_stat_value(raw_numerator):
            zero_denominator_missing.append({
                "field": numerator,
                "denominator": denominator,
                "denominator_value": denominator_value,
            })
        else:
            try:
                required_num(raw_numerator, numerator)
            except StatValueError:
                errors.append("invalid_" + numerator + "_with_zero_denominator")
        # Exact original ATS 3.2 semantics for an explicit zero denominator.
        values[numerator] = 0.0
    return values, zero_denominator_missing, errors


def _load_qb_rows_checked(raw_dir, years=YEARS, legacy_strict=False):
    """Load QB rows, optionally reproducing the ATS 3.9.1 strict field set."""
    raw = Path(raw_dir)
    per_qb = defaultdict(list)
    invalid = []
    zero_denominator_rows = []
    files = []
    found = 0
    accepted_action_rows = 0
    skipped_no_action_rows = 0
    qb_required_header = QB_REQUIRED_FIELDS + ("player_id", "position", "season", "week")
    for y in years:
        path = raw / f"stats_player_week_{y}.csv.gz"
        if not path.exists():
            continue
        found += 1
        rows = _read_gz_csv(path)
        header = list(rows[0].keys()) if rows else []
        missing_cols = [c for c in qb_required_header if c not in header
                        and not (c == "player_id" and "gsis_id" in header)]
        if missing_cols:
            raise FeatureError("player stats missing required columns: " + ",".join(missing_cols))
        qb_count = 0
        for r in rows:
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            qb_count += 1
            pid = r.get("player_id") or r.get("gsis_id") or ""
            errors = []
            zero_meta = []
            vals = {}
            if legacy_strict:
                try:
                    vals = {f: required_num(r.get(f), f) for f in QB_REQUIRED_FIELDS}
                except StatValueError as exc:
                    errors.append(str(exc))
            else:
                vals, zero_meta, errors = parse_qb_row_checked(r)
            try:
                season = int(str(r.get("season", "")).strip())
                week = int(str(r.get("week", "")).strip())
            except ValueError as exc:
                season = r.get("season")
                week = r.get("week")
                errors.append(str(exc))
            if not pid:
                errors.append("missing_player_id")
            if errors:
                invalid.append({
                    "season": r.get("season"), "week": r.get("week"),
                    "player_id": pid, "fields": errors,
                })
                continue
            att, sacks = vals["attempts"], vals["sacks_suffered"]
            carries = vals["carries"]
            action_row = not (att + sacks <= 0 and carries <= 0)
            if zero_meta:
                zero_denominator_rows.append({
                    "season": season, "week": week, "player_id": pid,
                    "team": r.get("team"),
                    "fields": [z["field"] for z in zero_meta],
                    "attempts": att, "carries": carries,
                    "action_row": action_row,
                })
            if not action_row:
                skipped_no_action_rows += 1
                continue
            accepted_action_rows += 1
            per_qb[pid].append((season, week, dict(
                pass_epa=vals["passing_epa"] / att if att > 0 else 0.0,
                comp=vals["completions"] / att if att > 0 else 0.0,
                sack_rate=sacks / (att + sacks) if att + sacks > 0 else 0.0,
                int_rate=vals["passing_interceptions"] / att if att > 0 else 0.0,
                rush_epa=vals["rushing_epa"] / carries if carries > 0 else 0.0,
                attempts=att,
            )))
        files.append({"file": path.name, "rows": len(rows), "qb_rows": qb_count})
    if found == 0:
        raise FeatureError("no stats_player_week_YYYY.csv.gz files in " + str(raw))
    for q in per_qb:
        per_qb[q].sort(key=lambda x: (x[0], x[1]))
    quality = {
        "files": files,
        "invalid_rows": invalid,
        "invalid_row_count": len(invalid),
        "required_fields": list(QB_REQUIRED_FIELDS),
        "always_required_fields": list(QB_ALWAYS_REQUIRED_FIELDS),
        "conditional_required_fields": {
            "passing_epa": "required when attempts > 0; rate is 0.0 with explicit numeric zero attempts",
            "rushing_epa": "required when carries > 0; rate is 0.0 with explicit numeric zero carries",
        },
        "denominator_aware_validation": not legacy_strict,
        "legacy_strict_required_fields": bool(legacy_strict),
        "denominator_zero_missing_epa_rows": zero_denominator_rows,
        "denominator_zero_missing_epa_row_count": len(zero_denominator_rows),
        "accepted_action_rows": accepted_action_rows,
        "skipped_no_action_rows": skipped_no_action_rows,
        "strict_no_missing_to_zero": True,
        "raw_data_zero_fill_used": False,
        "raw_rows_mutated": False,
        "semantics": (
            "Original ATS 3.2 QB semantics are preserved: pass_epa = passing_epa / attempts "
            "when attempts > 0 else 0.0, and rush_epa = rushing_epa / carries when "
            "carries > 0 else 0.0. Missing/invalid opportunity counts and missing EPA "
            "with a positive denominator are rejected. Raw CSV values are never filled."),
    }
    return per_qb, quality


def load_qb_rows_checked(raw_dir, years=YEARS):
    """Load valid QB prior rows with denominator-aware EPA validation."""
    return _load_qb_rows_checked(raw_dir, years, legacy_strict=False)


def load_qb_rows_checked_legacy_strict(raw_dir, years=YEARS):
    """Reproduce the ATS 3.9.1 strict flag set for FE-ATS-001 evidence only."""
    return _load_qb_rows_checked(raw_dir, years, legacy_strict=True)


def _strict_team_mean(per_team, quality, team, season, week, prospective):
    bad = _invalid_prior_for_team(quality, team, season, week)
    if bad is not None:
        fields = ",".join(bad.get("fields", [])) or "invalid_required_stats"
        return None, f"invalid_required_stats:{team}@{bad.get('season')}_W{bad.get('week')}:{fields}"
    rows = team_prior(per_team, team, season, week)
    used = rows[-WINDOW:]
    if not used:
        return None, f"no_prior_team_games:{team}"
    if prospective:
        if len(used) < WINDOW:
            return None, f"prior_window_incomplete:{team}={len(used)}<{WINDOW}"
        last_s, last_w, _ = used[-1]
        if last_s != season or last_w < week - 1:
            return None, f"latest_prior_week_missing:{team}={last_s}_W{last_w},expected>={season}_W{week - 1}"
    mean = mean_block(used, T1_KEYS)
    if mean is None or any(not finite(v) for v in mean.values()):
        return None, f"invalid_prior_mean:{team}"
    return mean, None


def _strict_qb_mean(per_qb, qb_quality, qb_id, season, week, prospective):
    for bad in qb_quality.get("invalid_rows", []):
        if bad.get("player_id") == qb_id:
            try:
                s, w = int(bad.get("season")), int(bad.get("week"))
            except (TypeError, ValueError):
                s, w = 0, 0
            if s < season or (s == season and w < week):
                return None, f"invalid_qb_required_stats:{qb_id}@{bad.get('season')}_W{bad.get('week')}"
    rows = [(s, w, v) for s, w, v in per_qb.get(qb_id, [])
            if s < season or (s == season and w < week)]
    if not rows:
        return None, f"no_prior_qb_games:{qb_id}"
    if prospective and (rows[-1][0] != season or rows[-1][1] < week - 1):
        return None, f"latest_prior_qb_week_missing:{qb_id}={rows[-1][0]}_W{rows[-1][1]},expected>={season}_W{week - 1}"
    val = qb_prior_original(per_qb, qb_id, season, week)
    return val, None


def _last_dates_from_history(history_games, season, week):
    last_date = {}
    for r in history_games:
        if int(r.get("season", 0)) != season:
            continue
        try:
            w = int(r.get("week"))
        except (TypeError, ValueError):
            continue
        if w >= week:
            continue
        gd = date.fromisoformat(str(r["gameday"]))
        for team in (r["home"], r["away"]):
            if team not in last_date or gd > last_date[team]:
                last_date[team] = gd
    return last_date


def _normalize_schedule_games(schedule_games, season, week):
    out = []
    for g in schedule_games:
        gid = g.get("game_id")
        if int(g.get("season", season)) != season or int(g.get("week", week)) != week:
            continue
        for k in ("home", "away", "kickoff_utc"):
            if not g.get(k):
                raise FeatureError("schedule game missing " + k + ": " + str(gid))
        out.append({
            "game_id": gid, "season": season, "week": week,
            "home": g["home"], "away": g["away"],
            "kickoff_utc": zulu(parse_utc(g["kickoff_utc"])),
        })
    if len(out) != 16:
        raise FeatureError("schedule must contain exactly 16 games for season/week")
    out.sort(key=lambda g: g["game_id"])
    return out


def build_features(
    season,
    week,
    schedule_games,
    markets,
    raw_stats_dir,
    schedule_history_games,
    cutoff,
    synthetic_only=False,
    source_commit=None,
    allow_historical_week16=False,
    command=None,
):
    """Build six-block feature rows. Returns a documented feature document."""
    if allow_historical_week16 and season == 2026 and week == 16:
        pass
    else:
        validate_scope(season, week)
    cutoff_ts = parse_utc(cutoff)
    if not (synthetic_only is True or synthetic_only is False):
        raise FeatureError("synthetic_only must be boolean")
    schedule = _normalize_schedule_games(schedule_games, season, week)
    if source_commit is not None:
        if (not isinstance(source_commit, str) or len(source_commit) != 40
                or any(c not in "0123456789abcdef" for c in source_commit)):
            raise FeatureError("source_commit must be 40-char lowercase hex")
    try:
        market_validation = validate_market_roles(
            markets, ("monday", "early", "late"), season, week, schedule,
            cutoff_ts, captured_at=None, require_synthetic=bool(synthetic_only),
            allow_historical_week16=allow_historical_week16)
    except (MarketError, ValueError) as exc:
        raise FeatureError("market timing sequence invalid: " + str(exc)) from exc
    normalized_markets = market_validation["roles"]
    market_timing = market_validation["timing"]
    try:
        per_team, team_quality = load_team_rows_checked(raw_stats_dir)
        team_error = None
    except (OSError, ValueError) as exc:
        per_team, team_quality, team_error = {}, {"invalid_rows": [], "invalid_row_count": 0}, str(exc)
    strict_prospective = not (allow_historical_week16 and season == 2026 and week == 16)
    try:
        if strict_prospective:
            per_qb, qb_quality = load_qb_rows_checked(raw_stats_dir)
        else:
            per_qb, qb_quality = load_qb_rows_original(raw_stats_dir)
        qb_error = None
    except (OSError, ValueError) as exc:
        per_qb, qb_quality, qb_error = {}, {"invalid_rows": [], "invalid_row_count": 0}, str(exc)
    last_date = _last_dates_from_history(schedule_history_games, season, week)
    rows = []
    for g in schedule:
        gid = g["game_id"]
        home, away = g["home"], g["away"]
        mkt = {role: normalized_markets[role]["games"][gid] for role in ("monday", "early", "late")}
        q_late = q_early = q_monday = None
        quote_errors = []
        for role, target in (("late", "q_late"), ("early", "q_early"), ("monday", "q_monday")):
            m = mkt[role]
            try:
                val = quote(m["market_line"], m["home_price"], m["away_price"])
            except (TypeError, ValueError) as exc:
                val = None
                quote_errors.append(f"{role}:{exc}")
            if val is None:
                quote_errors.append(f"{role}:missing")
            if target == "q_late":
                q_late = val
            elif target == "q_early":
                q_early = val
            else:
                q_monday = val
        missing_blocks = {}
        x = {}
        if q_late is not None:
            line, hp, ap = q_late
            core = [1.0, line / 7.0, tilt(hp, ap), float(abs(line) in (3, 7))]
            x["core"] = [float(v) for v in core]
        else:
            missing_blocks["core"] = "market_quote_missing:late"
        if q_late is not None and q_early is not None:
            line, hp, ap = q_late
            old, oh, oa = q_early
            shift = line - old
            juice = tilt(hp, ap) - tilt(oh, oa)
            crossed = sum(
                min(old, line) <= k <= max(old, line) and old != line
                for k in (-7, -3, 3, 7))
            movement = [line - old, juice,
                        float(1 if shift > 0 else (-1 if shift < 0 else 0)) * crossed]
            x["movement"] = [float(v) for v in movement]
        else:
            missing_blocks["movement"] = "market_quote_missing:" + ",".join(
                r for r, q in (("late", q_late), ("early", q_early)) if q is None)
        if q_early is not None and q_monday is not None:
            old, oh, oa = q_early
            initial, ih, ia = q_monday
            path = [old - initial, tilt(oh, oa) - tilt(ih, ia)]
            x["path"] = [float(v) for v in path]
        else:
            missing_blocks["path"] = "market_quote_missing:" + ",".join(
                r for r, q in (("early", q_early), ("monday", q_monday)) if q is None)
        H = A = trench = None
        if team_error:
            missing_blocks["trenches"] = "raw_stats_unavailable:" + team_error
            missing_blocks["disruption"] = "raw_stats_unavailable:" + team_error
        else:
            H, h_reason = _strict_team_mean(per_team, team_quality, home, season, week, True)
            A, a_reason = _strict_team_mean(per_team, team_quality, away, season, week, True)
            if H is None or A is None:
                reason = "team_prior_missing:" + ";".join(r for r in (h_reason, a_reason) if r)
                missing_blocks["trenches"] = reason
                missing_blocks["disruption"] = reason
            else:
                trench = dict(
                    ol_sack_rate_diff=(A["off_sack_rate"] - H["off_sack_rate"]) * 10.0,
                    ol_sack_yards_diff=(A["off_sack_yards"] - H["off_sack_yards"]),
                    ol_pass_epa_diff=(H["off_pass_epa"] - A["off_pass_epa"]) * 2.0,
                    ol_rush_epa_diff=(H["off_rush_epa"] - A["off_rush_epa"]) * 2.0,
                    ol_rush_yds_diff=(H["off_rush_yds"] - A["off_rush_yds"]) / 2.0,
                    off_turnover_diff=(A["off_turnover"] - H["off_turnover"]) * 5.0,
                    def_pressure_diff=(H["def_pressure"] - A["def_pressure"]) * 10.0,
                    def_sack_diff=(H["def_sack"] - A["def_sack"]) * 10.0,
                    def_tfl_diff=(H["def_tfl"] - A["def_tfl"]) * 5.0,
                    def_takeaway_diff=(H["def_takeaway"] - A["def_takeaway"]) * 10.0,
                    def_epa_diff=(H["def_epa"] - A["def_epa"]) * 5.0,
                )
                x["trenches"] = [float(trench[k]) for k in BLOCK_KEYS["trenches"]]
        qbh = qba = None
        qb_reason = None
        monday_m = mkt["monday"]
        hq_id = monday_m.get("home_qb_id") or ""
        aq_id = monday_m.get("away_qb_id") or ""
        if not hq_id or not aq_id:
            qb_reason = "monday_qb_id_missing"
        elif qb_error:
            qb_reason = "raw_player_stats_unavailable:" + qb_error
        else:
            qbh, hq_reason = _strict_qb_mean(
                per_qb, qb_quality, hq_id, season, week, strict_prospective)
            qba, aq_reason = _strict_qb_mean(
                per_qb, qb_quality, aq_id, season, week, strict_prospective)
            if qbh is None or qba is None:
                qb_reason = "qb_prior_missing:" + ";".join(
                    r for r in (hq_reason, aq_reason) if r)
        if H is not None and A is not None and qbh is not None and qba is not None:
            t1 = t1_features(H, A)
            x["disruption"] = [float(t1[k]) for k in BLOCK_KEYS["disruption"]]
            if "disruption" in missing_blocks:
                missing_blocks.pop("disruption", None)
        else:
            if qb_reason and "disruption" not in missing_blocks:
                missing_blocks["disruption"] = qb_reason
            elif qb_reason and missing_blocks.get("disruption", "").startswith("raw_stats_unavailable"):
                missing_blocks["disruption"] = qb_reason
        gameday_raw = mkt["late"].get("gameday")
        rest_diff = None
        rest_reason = None
        try:
            gd = date.fromisoformat(str(gameday_raw))
            if home not in last_date or away not in last_date:
                rest_reason = "prior_game_date_missing"
            else:
                home_rest_days = (gd - last_date[home]).days
                away_rest_days = (gd - last_date[away]).days
                rest_diff = (home_rest_days - away_rest_days) / 7.0
        except (TypeError, ValueError):
            rest_reason = "market_gameday_missing"
        shift = None
        juice = None
        if q_late is not None and q_early is not None:
            line, hp, ap = q_late
            old, oh, oa = q_early
            shift = line - old
            juice = tilt(hp, ap) - tilt(oh, oa)
        agreement_reasons = []
        if shift is None:
            agreement_reasons.append("market_quote_missing")
        if trench is None:
            agreement_reasons.append("trenches_missing")
        if qbh is None or qba is None:
            agreement_reasons.append("qb_missing")
        if rest_diff is None:
            agreement_reasons.append("rest_missing:" + str(rest_reason))
        if not agreement_reasons:
            qb_pass_epa_diff = (qbh["pass_epa"] - qba["pass_epa"]) * 2.0
            trench_avg = (trench["ol_pass_epa_diff"] + trench["ol_rush_epa_diff"]
                          + trench["def_epa_diff"]) / 3.0
            agreement = {
                "t2_move_trench": shift * trench_avg,
                "t2_move_qb": shift * qb_pass_epa_diff,
                "t2_move_rest": shift * rest_diff,
                "t2_juice_trench": juice * trench_avg,
                "t2_move_joint": shift * (trench_avg + qb_pass_epa_diff + rest_diff) / 3.0,
            }
            x["agreement"] = [float(agreement[k]) for k in BLOCK_KEYS["agreement"]]
        else:
            missing_blocks["agreement"] = ";".join(agreement_reasons)
        for block, vals in list(x.items()):
            if len(vals) != BLOCK_LENGTHS[block] or not all(finite(v) for v in vals):
                x.pop(block)
                missing_blocks[block] = "non_finite_or_wrong_length_block"
        q = None
        if q_late is not None:
            q = [float(q_late[0]), int(round(q_late[1])), int(round(q_late[2]))]
        rows.append({
            "game": gid, "season": season, "week": week,
            "q": q,
            "x": {k: x[k] for k in BLOCK_LENGTHS if k in x},
            "blocks_present": [k for k in BLOCK_LENGTHS if k in x],
            "missing_blocks": missing_blocks,
            "provenance": {
                "market_captured_at_utc": {role: mkt[role]["captured_at_utc"] for role in mkt},
                "market_line": mkt["late"].get("market_line"),
                "monday_home_qb_id": hq_id,
                "monday_away_qb_id": aq_id,
                "gameday": gameday_raw,
                "rest_diff": rest_diff,
            },
        })
    doc = {
        "version": FEATURE_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": bool(synthetic_only),
        "season": season,
        "week": week,
        "cutoff_utc": zulu(cutoff_ts),
        "no_2027": True,
        "market_timing": market_timing,
        "market_documents": {
            role: {
                "role": role,
                "document_timestamp_utc": normalized_markets[role]["document_timestamp_utc"],
                "source": normalized_markets[role]["source"],
                "source_sha256": _canonical_sha256(markets[role]),
            }
            for role in ("monday", "early", "late")
        },
        "feature_inputs_sha256": _canonical_sha256(schedule_history_games),
        "raw_stats_quality": {
            "strict_no_missing_to_zero": True,
            "invalid_prior_rows": team_quality.get("invalid_row_count", 0),
            "missing_to_zero_used": False,
            "required_fields": team_quality.get("required_fields"),
        },
        "qb_stats_quality": {
            "strict_no_missing_to_zero": bool(strict_prospective),
            "historical_legacy_loader": not strict_prospective,
            "invalid_qb_rows": qb_quality.get("invalid_row_count", 0),
            "required_fields": qb_quality.get("required_fields"),
        },
        "rows": rows,
    }
    if command is not None:
        doc["command"] = list(command)
    return doc


def validate_feature_doc(doc, season=None, week=None):
    if not isinstance(doc, dict):
        raise FeatureError("feature document must be an object")
    if doc.get("version") != FEATURE_VERSION:
        raise FeatureError("feature version must be " + FEATURE_VERSION)
    if season is not None:
        if doc.get("season") != season or doc.get("week") != week:
            raise FeatureError("feature season/week mismatch")
    if doc.get("status") != STATUS_NO_BET or doc.get("research_only") is not True:
        raise FeatureError("feature document must be research-only NO BET")
    if not isinstance(doc.get("synthetic_only"), bool):
        raise FeatureError("synthetic_only must be boolean")
    rows = doc.get("rows")
    if not isinstance(rows, list) or len(rows) != 16:
        raise FeatureError("feature rows must contain exactly 16 games")
    seen = set()
    for r in rows:
        gid = r.get("game")
        if not isinstance(gid, str) or gid in seen:
            raise FeatureError("invalid or duplicate feature game: " + str(gid))
        seen.add(gid)
        if r.get("season") != doc.get("season") or r.get("week") != doc.get("week"):
            raise FeatureError("row season/week mismatch: " + gid)
        x = r.get("x")
        missing = r.get("missing_blocks")
        if not isinstance(x, dict) or not isinstance(missing, dict):
            raise FeatureError("row x/missing_blocks must be objects: " + gid)
        for block, vals in x.items():
            if block not in BLOCK_LENGTHS:
                raise FeatureError("unknown feature block: " + str(block))
            if block in missing:
                raise FeatureError("block cannot be both present and missing: " + gid + " " + block)
            if not isinstance(vals, list) or len(vals) != BLOCK_LENGTHS[block]:
                raise FeatureError("wrong block length: " + gid + " " + block)
            if not all(finite(v) for v in vals):
                raise FeatureError("non-finite feature value: " + gid + " " + block)
        for block, reason in missing.items():
            if block not in BLOCK_LENGTHS or not isinstance(reason, str) or not reason:
                raise FeatureError("invalid missing_blocks entry: " + gid)
        if set(r.get("blocks_present", [])) != set(x):
            raise FeatureError("blocks_present mismatch: " + gid)
        q = r.get("q")
        if q is not None:
            if not (isinstance(q, list) and len(q) == 3 and all(finite(v) for v in q)):
                raise FeatureError("invalid q: " + gid)
    return True


def verify_week16_features(feature_doc, reviewed_rows_path):
    """Compare all six feature blocks and quote against reviewed Week 16 rows."""
    validate_feature_doc(feature_doc, 2026, 16)
    reviewed = json.loads(Path(reviewed_rows_path).read_text(encoding="utf-8"))
    ref_rows = reviewed.get("rows", reviewed)
    ref_by = {r["game"]: r for r in ref_rows}
    mismatches = []
    blocks_checked = 0
    block_exact = defaultdict(int)
    max_abs_diff = 0.0
    for r in feature_doc["rows"]:
        gid = r["game"]
        ref = ref_by.get(gid)
        if ref is None:
            mismatches.append({"game": gid, "error": "missing_reference_row"})
            continue
        for block in BLOCK_LENGTHS:
            blocks_checked += 1
            expected = ref["x"].get(block)
            actual = r["x"].get(block)
            if expected is None or actual is None:
                if expected != actual:
                    mismatches.append({"game": gid, "block": block,
                                       "expected": expected, "actual": actual})
                continue
            if len(expected) != len(actual):
                mismatches.append({"game": gid, "block": block, "error": "length"})
                continue
            ok = True
            for i, (e, a) in enumerate(zip(expected, actual)):
                diff = abs(float(e) - float(a))
                max_abs_diff = max(max_abs_diff, diff)
                if diff > 1e-12:
                    ok = False
                    mismatches.append({
                        "game": gid, "block": block, "index": i,
                        "expected": e, "actual": a, "abs_diff": diff,
                    })
            if ok:
                block_exact[block] += 1
        if ref.get("q") != r.get("q"):
            mismatches.append({"game": gid, "block": "q",
                               "expected": ref.get("q"), "actual": r.get("q")})
    return {
        "version": "ats391-week16-feature-verification-1.1",
        "rows_checked": len(feature_doc["rows"]),
        "blocks_checked": blocks_checked,
        "block_exact_rows": {k: block_exact[k] for k in BLOCK_LENGTHS},
        "mismatches": mismatches,
        "max_abs_diff": max_abs_diff,
        "all_exact": not mismatches and len(feature_doc["rows"]) == 16,
    }


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 feature builder (NO BET)")
    p.add_argument("--season", type=int, default=SEASON)
    p.add_argument("--week", type=int, required=True)
    p.add_argument("--schedule", required=True)
    p.add_argument("--monday", required=True)
    p.add_argument("--early", required=True)
    p.add_argument("--late", required=True)
    p.add_argument("--schedule-history", required=True)
    p.add_argument("--raw-stats-dir", required=True)
    p.add_argument("--source-commit")
    p.add_argument("--synthetic", action="store_true")
    p.add_argument("--week16-reference", action="store_true")
    p.add_argument("--cutoff", help="required only for historical Week 16 reference")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    try:
        sdoc = json.loads(Path(a.schedule).read_text(encoding="utf-8"))
        sched = [g for g in sdoc.get("games", [])
                 if int(g.get("season", 0)) == a.season and int(g.get("week", 0)) == a.week]
        if a.week16_reference:
            cut = a.cutoff or min(g["kickoff_utc"] for g in sched)
        else:
            validate_scope(a.season, a.week)
            cut = cutoff_utc(a.season, a.week)
        hist_doc = json.loads(Path(a.schedule_history).read_text(encoding="utf-8"))
        markets = {
            role: json.loads(Path(getattr(a, role)).read_text(encoding="utf-8"))
            for role in ("monday", "early", "late")
        }
        doc = build_features(
            a.season, a.week, sched, markets, a.raw_stats_dir,
            hist_doc.get("games", hist_doc if isinstance(hist_doc, list) else []),
            cut, synthetic_only=a.synthetic, source_commit=a.source_commit,
            allow_historical_week16=a.week16_reference,
            command=["python", "-m", "ats39.features"] + list(argv or []),
        )
        validate_feature_doc(doc, a.season, a.week)
    except (FeatureError, MarketError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    missing_count = sum(len(r["missing_blocks"]) for r in doc["rows"])
    print(json.dumps({
        "status": "BUILT", "season": a.season, "week": a.week,
        "rows": len(doc["rows"]), "missing_blocks": missing_count,
        "out": str(out), "sha256": _sha256_file(out), "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
