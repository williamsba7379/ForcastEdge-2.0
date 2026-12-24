"""Documented pre-cutoff market snapshots for ATS 3.9.1.

Every market snapshot must carry an explicit ISO-8601 UTC timestamp at the
document level and on every game row. Missing timestamps are rejected; a
snapshot or row at/after the fixed cutoff, after capture time, at/after
kickoff, or outside the original Monday/early/late windows is rejected.

Original ATS 3.1 timing rules enforced here:
- Monday cut-off: Monday 11:00 America/New_York (two days before the
  Wednesday 11:00 ET freeze).
- Early snapshot: inside the original 40-hour pre-freeze window
  (freeze - 40 hours <= early), at/before the original Tuesday 14:59:59 UTC
  cutoff, and strictly before the late snapshot.
- Late snapshot: strictly after early and at/before the original Wednesday
  14:59:59 UTC cutoff.
- Monday-to-early interval: strictly greater than zero and strictly less than
  36 hours.

This module also converts free nfldata games.csv consensus snapshots into the
documented schema and provides exact manual collection commands that use the
current UTC clock and fail closed outside the role window. Research only.
NO BET.
"""
import argparse
import csv
import hashlib
import json
import math
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .protocol import (
    ET,
    MARKET_ROLES,
    MARKET_VERSION,
    STATUS_NO_BET,
    cutoff_utc,
    parse_utc,
    validate_scope,
    zulu,
)

HEX64 = set("0123456789abcdef")
TIMING_VERSION = "ats391-market-timing-1.0"
MONDAY_TO_EARLY_MAX_HOURS = 36
EARLY_WINDOW_HOURS = 40
NFD_GAMES_RAW = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
NFD_COMMIT_API = (
    "https://api.github.com/repos/nflverse/nfldata/commits"
    "?path=data/games.csv&per_page=1"
)
SCHEDULE_REFERENCE = "ats39/data/schedule_2026_weeks17_18.json"


class MarketError(ValueError):
    pass


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _parse_number(value, kind):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v):
        return None
    if kind == "line":
        if not (2.0 * v).is_integer():
            return None
        return v
    if not v.is_integer() or abs(v) < 100:
        return None
    return int(v)


def normalize_market_values(line, home_price, away_price):
    line_v = _parse_number(line, "line")
    hp_v = _parse_number(home_price, "price")
    ap_v = _parse_number(away_price, "price")
    if line_v is None or hp_v is None or ap_v is None:
        return {"market_status": "missing", "market_line": None,
                "home_price": None, "away_price": None}
    return {"market_status": "ok", "market_line": line_v,
            "home_price": hp_v, "away_price": ap_v}


def timing_windows(season, week, allow_historical_week16=False):
    """Return the exact original ATS 3.1 Monday/early/late snapshot windows."""
    if allow_historical_week16 and season == 2026 and week == 16:
        freeze = (
            datetime(season, 9, 9, 11, tzinfo=ET) + timedelta(weeks=week - 1)
        ).astimezone(timezone.utc)
    else:
        validate_scope(season, week)
        freeze = cutoff_utc(season, week)
    freeze_local = freeze.astimezone(ET)
    day = freeze.date()
    monday_cutoff = (
        (freeze_local - timedelta(days=2))
        .replace(hour=11, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
    )
    early_cutoff = (
        datetime(day.year, day.month, day.day, 14, 59, 59, tzinfo=timezone.utc)
        - timedelta(days=1)
    )
    late_cutoff = datetime(
        day.year, day.month, day.day, 14, 59, 59, tzinfo=timezone.utc
    )
    early_window_start = freeze - timedelta(hours=EARLY_WINDOW_HOURS)
    monday_to_early_max = timedelta(hours=MONDAY_TO_EARLY_MAX_HOURS)
    # Planning lower bound that guarantees the <36h interval for any early
    # snapshot at/before the original Tuesday cutoff.
    monday_plan_start = early_cutoff - monday_to_early_max
    return {
        "version": TIMING_VERSION,
        "season": season,
        "week": week,
        "freeze_utc": zulu(freeze),
        "monday_cutoff_utc": zulu(monday_cutoff),
        "monday_cutoff_local": "Monday 11:00 America/New_York",
        "monday_plan_start_utc": zulu(monday_plan_start),
        "early_window_hours": EARLY_WINDOW_HOURS,
        "early_window_start_utc": zulu(early_window_start),
        "early_cutoff_utc": zulu(early_cutoff),
        "early_cutoff_local": "Tuesday 14:59:59 UTC",
        "late_cutoff_utc": zulu(late_cutoff),
        "late_cutoff_local": "Wednesday 14:59:59 UTC",
        "monday_to_early_max_hours": MONDAY_TO_EARLY_MAX_HOURS,
        "monday_to_early_strictly_less_than_max": True,
        "rules": {
            "monday": "monday document/rows <= Monday 11:00 ET cutoff",
            "early": "freeze - 40h <= early <= Tuesday 14:59:59Z cutoff",
            "late": "early < late <= Wednesday 14:59:59Z cutoff",
            "monday_to_early": "0 < early document timestamp - monday document timestamp < 36h",
        },
        "original_sources": [
            "research/spreads/ats31/protocol_2027.md",
            "research/spreads/ats31/build_data.py",
            "research/spreads/ats31/models.py",
            "audit/ats31/independent_audit.py",
        ],
    }


def _validate_role_timestamp(role, ts, season, week, label,
                             allow_historical_week16=False):
    w = timing_windows(
        season, week, allow_historical_week16=allow_historical_week16)
    if role == "monday":
        limit = parse_utc(w["monday_cutoff_utc"])
        if ts > limit:
            raise MarketError(
                f"{label} Monday market snapshot must be at or before the "
                f"original Monday 11:00 ET cutoff {w['monday_cutoff_utc']}")
    elif role == "early":
        start = parse_utc(w["early_window_start_utc"])
        limit = parse_utc(w["early_cutoff_utc"])
        if ts < start:
            raise MarketError(
                f"{label} early market snapshot must be inside the original "
                f"40-hour pre-freeze window (>= {w['early_window_start_utc']}); "
                f"got {zulu(ts)}")
        if ts > limit:
            raise MarketError(
                f"{label} early market snapshot must be at or before the "
                f"original Tuesday 14:59:59Z cutoff {w['early_cutoff_utc']}; "
                f"got {zulu(ts)}")
    elif role == "late":
        limit = parse_utc(w["late_cutoff_utc"])
        if ts > limit:
            raise MarketError(
                f"{label} late market snapshot must be at or before the "
                f"original Wednesday 14:59:59Z cutoff {w['late_cutoff_utc']}; "
                f"got {zulu(ts)}")
    else:
        raise MarketError("market role must be monday, early or late")


def _timing_summary(timestamps, season, week, allow_historical_week16=False):
    windows = timing_windows(
        season, week, allow_historical_week16=allow_historical_week16)
    checks = {
        "monday_at_or_before_monday_cutoff": True,
        "early_inside_original_40_hour_pre_freeze_window": True,
        "early_at_or_before_early_cutoff": True,
        "late_at_or_before_late_cutoff": True,
    }
    out = {
        "version": TIMING_VERSION,
        "season": season,
        "week": week,
        "windows": windows,
        "role_document_timestamps_utc": {
            role: zulu(ts) for role, ts in timestamps.items()
        },
        "checks": checks,
    }
    if "monday" in timestamps:
        out["checks"]["monday_at_or_before_monday_cutoff"] = (
            timestamps["monday"] <= parse_utc(windows["monday_cutoff_utc"]))
    if "early" in timestamps:
        e = timestamps["early"]
        out["checks"]["early_inside_original_40_hour_pre_freeze_window"] = (
            e >= parse_utc(windows["early_window_start_utc"]))
        out["checks"]["early_at_or_before_early_cutoff"] = (
            e <= parse_utc(windows["early_cutoff_utc"]))
    if "late" in timestamps:
        out["checks"]["late_at_or_before_late_cutoff"] = (
            timestamps["late"] <= parse_utc(windows["late_cutoff_utc"]))
    if "monday" in timestamps and "early" in timestamps:
        seconds = (timestamps["early"] - timestamps["monday"]).total_seconds()
        out["monday_to_early_seconds"] = seconds
        out["monday_to_early_hours"] = seconds / 3600.0
        out["checks"]["monday_strictly_before_early"] = seconds > 0
        out["checks"]["monday_to_early_strictly_less_than_36_hours"] = (
            0 < seconds < MONDAY_TO_EARLY_MAX_HOURS * 3600)
    if "early" in timestamps and "late" in timestamps:
        out["checks"]["late_strictly_after_early"] = (
            timestamps["late"] > timestamps["early"])
    if all(role in timestamps for role in MARKET_ROLES):
        out["checks"]["monday_strictly_before_early_strictly_before_late"] = (
            timestamps["monday"] < timestamps["early"] < timestamps["late"])
    out["all_checks_pass"] = all(checks.values())
    return out


def build_market_from_nfldata(csv_path, season, week, captured_at_utc, source,
                              role="late", synthetic_only=False,
                              source_commit=None, schedule_path=None):
    """Build a documented market snapshot from a free nfldata games.csv copy."""
    validate_scope(season, week)
    if role not in MARKET_ROLES:
        raise MarketError("role must be monday, early or late")
    captured = parse_utc(captured_at_utc)
    cutoff = cutoff_utc(season, week)
    if captured >= cutoff:
        raise MarketError("market snapshot timestamp must be strictly before cutoff")
    _validate_role_timestamp(role, captured, season, week, "document")
    schedule_by_id = {}
    if schedule_path:
        sdoc = json.loads(Path(schedule_path).read_text(encoding="utf-8"))
        for g in sdoc.get("games", []):
            if int(g.get("season", 0)) == season and int(g.get("week", 0)) == week:
                schedule_by_id[g["game_id"]] = g
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    games = []
    for r in rows:
        if str(r.get("season")) != str(season) or str(r.get("week")) != str(week):
            continue
        if str(r.get("game_type", "REG")) not in ("REG", ""):
            continue
        gid = r.get("game_id") or ""
        away = r.get("away_team") or ""
        home = r.get("home_team") or ""
        if not gid:
            gid = f"{season}_{week:02d}_{away}_{home}"
        gameday = r.get("gameday") or ""
        kick = None
        if gid in schedule_by_id:
            kick = schedule_by_id[gid].get("kickoff_utc")
        elif gameday and r.get("gametime"):
            # nfldata gametime is US Eastern; convert using schedule reference when possible.
            kick = None
        if not kick:
            raise MarketError("missing schedule kickoff for game " + gid)
        vals = normalize_market_values(r.get("spread_line"), r.get("home_spread_odds"),
                                       r.get("away_spread_odds"))
        games.append({
            "game_id": gid, "home": home, "away": away,
            "kickoff_utc": zulu(parse_utc(kick)),
            "gameday": gameday,
            "captured_at_utc": zulu(captured),
            "home_qb_id": (r.get("home_qb_id") or "").strip(),
            "away_qb_id": (r.get("away_qb_id") or "").strip(),
            "market_line": vals["market_line"],
            "home_price": vals["home_price"],
            "away_price": vals["away_price"],
            "market_status": vals["market_status"],
        })
    if len(games) != 16:
        raise MarketError("nfldata snapshot must contain exactly 16 games for target week")
    games.sort(key=lambda g: g["game_id"])
    if source_commit is not None:
        if not isinstance(source_commit, str) or len(source_commit) != 40 or any(
                c not in HEX64 for c in source_commit):
            raise MarketError("source_commit must be 40-char lowercase hex")
    return {
        "version": MARKET_VERSION,
        "status": STATUS_NO_BET,
        "research_only": True,
        "synthetic_only": bool(synthetic_only),
        "season": season,
        "week": week,
        "role": role,
        "captured_at_utc": zulu(captured),
        "cutoff_utc": zulu(cutoff),
        "source": source,
        "source_commit": source_commit,
        "source_csv_sha256": _sha256(csv_path),
        "games": games,
    }


def validate_market_doc(doc, season, week, schedule_games, cutoff,
                        captured_at=None, require_synthetic=None,
                        require_role=None, allow_historical_week16=False):
    """Validate a documented market snapshot. Return normalized maps.

    All timestamps must be present, parseable with UTC offset, strictly before
    cutoff, not after capture time and not at/after kickoff. The document and
    row timestamps must also satisfy the original role windows.
    """
    if allow_historical_week16 and season == 2026 and week == 16:
        pass
    else:
        validate_scope(season, week)
    if not isinstance(doc, dict):
        raise MarketError("market document must be an object")
    if doc.get("version") != MARKET_VERSION:
        raise MarketError("market version must be " + MARKET_VERSION)
    if doc.get("season") != season or doc.get("week") != week:
        raise MarketError("market season/week mismatch")
    if not isinstance(doc.get("synthetic_only"), bool):
        raise MarketError("market synthetic_only must be boolean")
    if require_synthetic is not None and doc["synthetic_only"] != require_synthetic:
        raise MarketError(
            "market synthetic_only flag does not match capture/rehearsal mode")
    if doc.get("role") not in MARKET_ROLES:
        raise MarketError("market role must be one of " + ",".join(MARKET_ROLES))
    if require_role is not None and doc.get("role") != require_role:
        raise MarketError("market role must be " + require_role)
    if not isinstance(doc.get("source"), str) or not doc["source"].strip():
        raise MarketError("market source documentation is required")
    doc_ts_raw = doc.get("captured_at_utc")
    if not doc_ts_raw:
        raise MarketError("market document requires captured_at_utc")
    doc_ts = parse_utc(doc_ts_raw)
    if doc_ts >= cutoff:
        raise MarketError("market document captured_at_utc must be before cutoff")
    _validate_role_timestamp(
        doc["role"], doc_ts, season, week, "document",
        allow_historical_week16=allow_historical_week16)
    if captured_at is not None and doc_ts > captured_at:
        raise MarketError("market document captured_at_utc is after capture time")
    rows = doc.get("games")
    if not isinstance(rows, list):
        raise MarketError("market document games must be a list")
    schedule_ids = {g["game_id"] for g in schedule_games}
    by_id = {}
    for row in rows:
        if not isinstance(row, dict):
            raise MarketError("market row must be an object")
        gid = row.get("game_id")
        if gid not in schedule_ids:
            raise MarketError("market file has unknown game_id: " + str(gid))
        if gid in by_id:
            raise MarketError("duplicate market game_id: " + str(gid))
        row_ts_raw = row.get("captured_at_utc")
        if not row_ts_raw:
            raise MarketError("market row " + str(gid) + " requires captured_at_utc")
        row_ts = parse_utc(row_ts_raw)
        if row_ts >= cutoff:
            raise MarketError("market row timestamp must be before cutoff: " + str(gid))
        if row_ts > doc_ts:
            raise MarketError("market row timestamp is after document timestamp: " + str(gid))
        _validate_role_timestamp(
            doc["role"], row_ts, season, week, "row " + str(gid),
            allow_historical_week16=allow_historical_week16)
        if captured_at is not None and row_ts > captured_at:
            raise MarketError("market row timestamp is after capture time: " + str(gid))
        by_id[gid] = (row, row_ts)
    missing_games = sorted(schedule_ids - set(by_id))
    if missing_games:
        raise MarketError("market file missing schedule games: " + ",".join(missing_games))
    out = {}
    for g in schedule_games:
        gid = g["game_id"]
        row, row_ts = by_id[gid]
        kick = parse_utc(g["kickoff_utc"])
        if row_ts >= kick:
            raise MarketError("market row timestamp is at/after kickoff: " + gid)
        if doc.get("home") is not None and row.get("home") is not None and row["home"] != g["home"]:
            raise MarketError("market home mismatch: " + gid)
        if doc.get("away") is not None and row.get("away") is not None and row["away"] != g["away"]:
            raise MarketError("market away mismatch: " + gid)
        kick_row = row.get("kickoff_utc")
        if kick_row is not None and parse_utc(kick_row) != kick:
            raise MarketError("market kickoff mismatch: " + gid)
        vals = normalize_market_values(row.get("market_line"), row.get("home_price"),
                                       row.get("away_price"))
        gameday = row.get("gameday")
        if gameday is not None:
            try:
                from datetime import date
                date.fromisoformat(str(gameday))
            except ValueError as exc:
                raise MarketError("invalid market gameday: " + gid) from exc
        out[gid] = {
            **vals,
            "captured_at_utc": zulu(row_ts),
            "home_qb_id": (row.get("home_qb_id") or "").strip(),
            "away_qb_id": (row.get("away_qb_id") or "").strip(),
            "gameday": str(gameday) if gameday is not None else None,
        }
    return {
        "document_timestamp_utc": zulu(doc_ts),
        "source": doc["source"],
        "role": doc.get("role"),
        "games": out,
    }


def validate_market_roles(docs, roles, season, week, schedule_games, cutoff,
                          captured_at=None, require_synthetic=None,
                          allow_historical_week16=False):
    """Validate one to three role snapshots and their timing relationships.

    Cross-role rules:
    - monday strictly before early;
    - Monday-to-early interval strictly less than 36 hours;
    - early strictly before late.
    """
    if not isinstance(docs, dict):
        raise MarketError("market documents must be a role-to-document object")
    roles = tuple(roles)
    if any(r not in MARKET_ROLES for r in roles):
        raise MarketError("market roles must be monday, early or late")
    normalized = {}
    timestamps = {}
    for role in roles:
        if role not in docs:
            raise MarketError("missing market document role: " + role)
        normalized[role] = validate_market_doc(
            docs[role], season, week, schedule_games, cutoff,
            captured_at=captured_at, require_synthetic=require_synthetic,
            require_role=role, allow_historical_week16=allow_historical_week16)
        timestamps[role] = parse_utc(normalized[role]["document_timestamp_utc"])
    if "monday" in timestamps and "early" in timestamps:
        seconds = (timestamps["early"] - timestamps["monday"]).total_seconds()
        if seconds <= 0:
            raise MarketError(
                "Monday snapshot must be strictly before early snapshot")
        if seconds >= MONDAY_TO_EARLY_MAX_HOURS * 3600:
            raise MarketError(
                f"Monday-to-early market snapshot interval must be strictly less "
                f"than 36 hours; got {seconds / 3600.0:.4f} hours")
    if "early" in timestamps and "late" in timestamps:
        if timestamps["late"] <= timestamps["early"]:
            raise MarketError(
                "late market snapshot must be strictly after early snapshot")
    timing = _timing_summary(
        timestamps, season, week,
        allow_historical_week16=allow_historical_week16)
    if not timing["all_checks_pass"]:
        raise MarketError(
            "market timing checks failed: " +
            ",".join(k for k, v in timing["checks"].items() if not v))
    return {"roles": normalized, "timing": timing}


def validate_market_sequence(monday_doc, early_doc, late_doc, season, week,
                             schedule_games, cutoff, captured_at=None,
                             require_synthetic=None,
                             allow_historical_week16=False):
    """Validate all three snapshots and enforce every original timing rule."""
    return validate_market_roles(
        {"monday": monday_doc, "early": early_doc, "late": late_doc},
        ("monday", "early", "late"), season, week, schedule_games, cutoff,
        captured_at=captured_at, require_synthetic=require_synthetic,
        allow_historical_week16=allow_historical_week16)


def build_schedule_history_from_nfldata(csv_path, season):
    with Path(csv_path).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    games = []
    for r in rows:
        if str(r.get("season")) != str(season):
            continue
        if str(r.get("game_type", "REG")) not in ("REG", ""):
            continue
        games.append({
            "game_id": r.get("game_id") or "",
            "season": season,
            "week": int(r["week"]),
            "gameday": r.get("gameday") or "",
            "home": r.get("home_team") or "",
            "away": r.get("away_team") or "",
        })
    return {
        "version": "ats391-schedule-history-1.0",
        "season": season,
        "source": "nfldata games.csv",
        "source_csv_sha256": _sha256(csv_path),
        "games": games,
    }


def _fetch_bytes(url, timeout=45):
    req = urllib.request.Request(url, headers={
        "User-Agent": "ats391-manual-market-research-no-bet/1.0",
        "Accept": "application/vnd.github+json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(), resp.status


def _load_schedule_games(schedule_path, season, week):
    sdoc = json.loads(Path(schedule_path).read_text(encoding="utf-8"))
    games = [g for g in sdoc.get("games", [])
             if int(g.get("season", 0)) == season and int(g.get("week", 0)) == week]
    if len(games) != 16:
        raise MarketError("schedule must contain exactly 16 games for target week")
    return games


def collect_market_snapshot(season, week, role, schedule_path, out_path, source,
                            raw_evidence_dir=None, captured_at_utc=None,
                            synthetic_only=False, offline_csv=None,
                            source_commit=None, monday_path=None,
                            early_path=None, command=None):
    """Collect one documented role snapshot from free nfldata games.csv.

    Real collection uses the system UTC clock, never an override, and fails if
    the current time is outside the original role window. Test mode accepts
    --synthetic plus an offline CSV and explicit captured_at so exact commands
    can be rehearsed without creating real-looking snapshots.
    """
    validate_scope(season, week)
    if role not in MARKET_ROLES:
        raise MarketError("role must be monday, early or late")
    if captured_at_utc is not None and not synthetic_only:
        raise MarketError(
            "--captured-at is allowed only with --synthetic; real collection "
            "uses the current UTC clock")
    if offline_csv is not None and not synthetic_only:
        raise MarketError(
            "--offline-csv is allowed only with --synthetic test mode")
    if synthetic_only and not captured_at_utc:
        raise MarketError("--synthetic collection requires --captured-at for a deterministic test clock")
    out = Path(out_path)
    if out.exists():
        raise MarketError("output market snapshot already exists; collection is immutable")
    started = datetime.now(timezone.utc)
    status = None
    raw_bytes = None
    commit_meta = None
    if offline_csv is not None:
        raw_bytes = Path(offline_csv).read_bytes()
        raw_sha = _sha256_bytes(raw_bytes)
        status = 0
        commit_meta = {
            "offline_test_fixture": True,
            "source_commit_provided": source_commit,
        }
        if source_commit is None:
            raise MarketError("offline synthetic collection requires --source-commit")
    else:
        try:
            raw_bytes, status = _fetch_bytes(NFD_GAMES_RAW)
        except (urllib.error.URLError, OSError) as exc:
            raise MarketError("cannot fetch free nfldata games.csv: " + str(exc)) from exc
        raw_sha = _sha256_bytes(raw_bytes)
        try:
            api_bytes, _ = _fetch_bytes(NFD_COMMIT_API)
            commits = json.loads(api_bytes.decode("utf-8"))
            if not isinstance(commits, list) or not commits:
                raise ValueError("empty commit list")
            c = commits[0]
            commit_meta = {
                "sha": c.get("sha"),
                "commit_time_utc": c.get("commit", {}).get("committer", {}).get("date"),
                "message": c.get("commit", {}).get("message", "").splitlines()[0],
                "api_url": NFD_COMMIT_API,
            }
            if source_commit is None:
                source_commit = commit_meta["sha"]
        except Exception as exc:
            raise MarketError(
                "cannot fetch free nfldata commit provenance: " + str(exc)) from exc
    finished = datetime.now(timezone.utc)
    captured = parse_utc(captured_at_utc) if synthetic_only else finished
    if captured < started and not synthetic_only:
        captured = finished
    if captured > finished and not synthetic_only:
        captured = finished
    if source_commit is None:
        raise MarketError("source_commit is required for documented provenance")
    if not isinstance(source_commit, str) or len(source_commit) != 40 or any(
            ch not in HEX64 for ch in source_commit):
        raise MarketError("source_commit must be 40-char lowercase hex")
    _validate_role_timestamp(role, captured, season, week, "document")
    schedule_games = _load_schedule_games(schedule_path, season, week)
    cutoff = cutoff_utc(season, week)
    tmp_csv = None
    try:
        if offline_csv is not None:
            csv_path = Path(offline_csv)
        else:
            tmp = tempfile.NamedTemporaryFile(
                mode="wb", suffix=".csv", delete=False)
            tmp.write(raw_bytes)
            tmp.close()
            tmp_csv = Path(tmp.name)
            csv_path = tmp_csv
        doc = build_market_from_nfldata(
            csv_path, season, week, captured, source, role=role,
            synthetic_only=synthetic_only, source_commit=source_commit,
            schedule_path=schedule_path)
    finally:
        if tmp_csv is not None and tmp_csv.exists():
            tmp_csv.unlink()
    doc["source_provenance"] = {
        "url": NFD_GAMES_RAW if offline_csv is None else "offline synthetic test fixture",
        "http_status": status,
        "raw_csv_sha256": raw_sha,
        "raw_csv_bytes": len(raw_bytes),
        "github_commit": commit_meta,
        "retrieved_started_utc": zulu(started),
        "retrieved_finished_utc": zulu(finished),
        "captured_at_utc": zulu(captured),
        "offline_test_fixture": offline_csv is not None,
        "synthetic_only": bool(synthetic_only),
    }
    # Validate the single snapshot and any earlier role snapshots supplied.
    docs = {role: doc}
    roles = [role]
    for prior_role, prior_path in (("monday", monday_path), ("early", early_path)):
        if prior_path is not None:
            docs[prior_role] = json.loads(Path(prior_path).read_text(encoding="utf-8"))
            roles.append(prior_role)
    role_order = [r for r in MARKET_ROLES if r in docs]
    if role == "early" and "monday" not in docs:
        raise MarketError(
            "--monday is required for early collection to enforce the "
            "Monday-to-early <36h interval")
    if role == "late" and not all(r in docs for r in ("monday", "early")):
        raise MarketError(
            "--monday and --early are required for late collection to enforce "
            "the full Monday/early/late timing sequence")
    validation = validate_market_roles(
        docs, role_order, season, week, schedule_games, cutoff,
        captured_at=(captured if synthetic_only else finished),
        require_synthetic=bool(synthetic_only))
    doc["timing"] = validation["timing"]
    if command is not None:
        doc["command"] = list(command)
    # Raw evidence is saved only after timing and content validation pass.
    if raw_evidence_dir:
        ev = Path(raw_evidence_dir)
        ev.mkdir(parents=True, exist_ok=True)
        raw_name = f"{role}_nfldata_games_raw.csv"
        (ev / raw_name).write_bytes(raw_bytes)
        (ev / f"{role}_meta.json").write_text(
            json.dumps({
                "role": role, "season": season, "week": week,
                "url": doc["source_provenance"]["url"],
                "http_status": status,
                "raw_csv_sha256": raw_sha,
                "raw_csv_bytes": len(raw_bytes),
                "github_commit": commit_meta,
                "retrieved_started_utc": zulu(started),
                "retrieved_finished_utc": zulu(finished),
                "captured_at_utc": zulu(captured),
                "synthetic_only": bool(synthetic_only),
                "offline_test_fixture": offline_csv is not None,
                "no_bet": STATUS_NO_BET,
            }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return doc, validation["timing"]


def collection_plan(season, week):
    """Return exact manual collection commands and UTC windows for one week."""
    validate_scope(season, week)
    windows = timing_windows(season, week)
    base = f"ats39/manual_markets/{season}_week{week:02d}"
    raw_ev = f"ats39/results/raw_evidence/manual_markets/{season}_week{week:02d}"
    commands = {}
    role_dates = {}
    for role in MARKET_ROLES:
        if role == "monday":
            date = windows["monday_cutoff_utc"][:10]
            window = {
                "planning_start_utc": windows["monday_plan_start_utc"],
                "latest_utc": windows["monday_cutoff_utc"],
                "rule": "after planning_start and <= Monday 11:00 ET cutoff; "
                        "the early collection command checks Monday-to-early <36h",
            }
        elif role == "early":
            date = windows["early_cutoff_utc"][:10]
            window = {
                "earliest_utc": windows["early_window_start_utc"],
                "latest_utc": windows["early_cutoff_utc"],
                "rule": "inside original 40-hour pre-freeze window and <= Tuesday 14:59:59Z cutoff",
            }
        else:
            date = windows["late_cutoff_utc"][:10]
            window = {
                "earliest_utc": "strictly after the actual early snapshot",
                "latest_utc": windows["late_cutoff_utc"],
                "rule": "after early and <= Wednesday 14:59:59Z cutoff",
            }
        cmd = [
            "python3", "-m", "ats39.market", "collect",
            "--season", str(season), "--week", str(week), "--role", role,
            "--schedule", SCHEDULE_REFERENCE,
            "--out", f"{base}/{role}_market.json",
            "--raw-evidence-dir", raw_ev,
            "--source", f"nfldata games.csv raw GitHub copy ({role} {season} Week {week})",
        ]
        if role == "early":
            cmd += ["--monday", f"{base}/monday_market.json"]
        elif role == "late":
            cmd += [
                "--monday", f"{base}/monday_market.json",
                "--early", f"{base}/early_market.json",
            ]
        commands[role] = cmd
        role_dates[role] = {
            "date_utc": date,
            "date_et": {
                "monday": "Monday",
                "early": "Tuesday",
                "late": "Wednesday",
            }[role],
            "window": window,
            "shell_command": " ".join(cmd),
        }
    return {
        "version": "ats392-manual-market-plan-1.0",
        "status": STATUS_NO_BET,
        "research_only": True,
        "season": season,
        "week": week,
        "timing_windows": windows,
        "roles": role_dates,
        "commands": commands,
        "preconditions": {
            "collect_uses_current_system_utc": True,
            "no_clock_override_for_real_collection": True,
            "immutable_no_overwrite": True,
            "requires_previous_role_snapshot": True,
            "market_only_collection_does_not_require_prediction_go": True,
            "does_not_generate_predictions": True,
            "does_not_authorize_capture": True,
            "no_autonomous_activation": True,
            "no_paid_services": True,
            "no_bet": STATUS_NO_BET,
        },
        "gate_clarification": {
            "market_only_collection": {
                "allowed_without_prediction_go": True,
                "requires": [
                    "current system UTC inside the original role display window",
                    "no --captured-at, --offline-csv or backdating for real collection",
                    "16 scheduled games with documented free source and source commit",
                    "new immutable output path",
                ],
                "does_not_generate_predictions": True,
                "does_not_authorize_capture": True,
                "does_not_change_football_data_readiness_go_no_go": True,
                "no_bet": STATUS_NO_BET,
            },
            "prediction_authorization": {
                "requires_prediction_readiness_go": True,
                "requires_all_three_market_roles": True,
                "requires_completed_prior_week_team_stats": True,
                "requires_valid_prior_week_qb_stats_and_denominator_aware_history": True,
                "requires_strict_16_game_pressure_and_frozen_outputs": True,
                "no_backdating": True,
                "no_bet": STATUS_NO_BET,
            },
        },
        "post_collection": {
            "feature_command": (
                "python3 -m ats39.features --season 2026 --week "
                f"{week} --schedule ats39/data/schedule_2026_weeks17_18.json "
                f"--monday {base}/monday_market.json "
                f"--early {base}/early_market.json "
                f"--late {base}/late_market.json "
                "--schedule-history <verified_schedule_history.json> "
                "--raw-stats-dir <audited_raw_stats_through_prior_week> "
                "--source-commit <40_char_commit> "
                f"--out <out/week{week}_features.json>"
            ),
            "note": "Market-only collection is allowed inside the role window even "
                    "when football-data readiness is NO-GO; it creates no prediction "
                    "and does not authorize capture. Do not run features, predictions "
                    "or capture unless the separate prediction gate is GO. Features "
                    "require all three role snapshots and a complete prior-week "
                    "stats window; missing data stays missing.",
        },
    }


def _load_schedule_and_market(args, role):
    sdoc = json.loads(Path(args.schedule).read_text(encoding="utf-8"))
    games = [g for g in sdoc.get("games", [])
             if int(g.get("season", 0)) == args.season and int(g.get("week", 0)) == args.week]
    doc = json.loads(Path(getattr(args, role)).read_text(encoding="utf-8"))
    return games, doc


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9.1 documented market snapshot tools (NO BET)")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("from-nfldata", help="build documented market snapshot from nfldata games.csv")
    b.add_argument("--csv", required=True)
    b.add_argument("--schedule", required=True)
    b.add_argument("--season", type=int, required=True)
    b.add_argument("--week", type=int, required=True)
    b.add_argument("--captured-at", required=True)
    b.add_argument("--role", default="late", choices=list(MARKET_ROLES))
    b.add_argument("--source", required=True)
    b.add_argument("--source-commit")
    b.add_argument("--synthetic", action="store_true")
    b.add_argument("--out", required=True)
    h = sub.add_parser("schedule-history", help="build schedule history for rest-difference features")
    h.add_argument("--csv", required=True)
    h.add_argument("--season", type=int, required=True)
    h.add_argument("--out", required=True)
    c = sub.add_parser("collect", help="collect one role snapshot from live free nfldata games.csv")
    c.add_argument("--season", type=int, required=True)
    c.add_argument("--week", type=int, required=True)
    c.add_argument("--role", required=True, choices=list(MARKET_ROLES))
    c.add_argument("--schedule", required=True)
    c.add_argument("--out", required=True)
    c.add_argument("--raw-evidence-dir")
    c.add_argument("--source", required=True)
    c.add_argument("--captured-at", help="synthetic test clock only; requires --synthetic")
    c.add_argument("--synthetic", action="store_true")
    c.add_argument("--offline-csv", help="synthetic offline fixture only; requires --synthetic")
    c.add_argument("--source-commit", help="required for offline synthetic fixture")
    c.add_argument("--monday", help="Monday snapshot path (required for early/late)")
    c.add_argument("--early", help="early snapshot path (required for late)")
    pl = sub.add_parser("plan", help="print exact manual collection commands and UTC windows")
    pl.add_argument("--season", type=int, default=2026)
    pl.add_argument("--week", type=int, required=True)
    pl.add_argument("--out")
    vs = sub.add_parser("validate-sequence", help="validate Monday/early/late snapshots and timing")
    vs.add_argument("--season", type=int, default=2026)
    vs.add_argument("--week", type=int, required=True)
    vs.add_argument("--schedule", required=True)
    vs.add_argument("--monday", required=True)
    vs.add_argument("--early", required=True)
    vs.add_argument("--late", required=True)
    vs.add_argument("--captured-at")
    vs.add_argument("--synthetic", action="store_true")
    vs.add_argument("--out")
    a = p.parse_args(argv)
    try:
        if a.cmd == "from-nfldata":
            doc = build_market_from_nfldata(
                a.csv, a.season, a.week, a.captured_at, a.source, role=a.role,
                synthetic_only=a.synthetic, source_commit=a.source_commit,
                schedule_path=a.schedule)
        elif a.cmd == "schedule-history":
            doc = build_schedule_history_from_nfldata(a.csv, a.season)
        elif a.cmd == "collect":
            command = ["python3", "-m", "ats39.market"] + list(argv or [])
            doc, timing = collect_market_snapshot(
                a.season, a.week, a.role, a.schedule, a.out, a.source,
                raw_evidence_dir=a.raw_evidence_dir,
                captured_at_utc=a.captured_at, synthetic_only=a.synthetic,
                offline_csv=a.offline_csv, source_commit=a.source_commit,
                monday_path=a.monday, early_path=a.early, command=command)
            print(json.dumps({
                "status": "COLLECTED", "season": a.season, "week": a.week,
                "role": a.role, "synthetic_only": bool(a.synthetic),
                "out": a.out, "sha256": _sha256(a.out),
                "timing": timing, "no_bet": STATUS_NO_BET,
            }, indent=2, sort_keys=True))
            return 0
        elif a.cmd == "plan":
            doc = collection_plan(a.season, a.week)
            if a.out:
                out = Path(a.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
            print(json.dumps(doc, indent=2, sort_keys=True))
            return 0
        else:
            sdoc = json.loads(Path(a.schedule).read_text(encoding="utf-8"))
            games = [g for g in sdoc.get("games", [])
                     if int(g.get("season", 0)) == a.season and int(g.get("week", 0)) == a.week]
            docs = {
                "monday": json.loads(Path(a.monday).read_text(encoding="utf-8")),
                "early": json.loads(Path(a.early).read_text(encoding="utf-8")),
                "late": json.loads(Path(a.late).read_text(encoding="utf-8")),
            }
            result = validate_market_roles(
                docs, MARKET_ROLES, a.season, a.week, games,
                cutoff_utc(a.season, a.week),
                captured_at=(parse_utc(a.captured_at) if a.captured_at else None),
                require_synthetic=(True if a.synthetic else None))
            doc = {
                "version": "ats391-market-sequence-validation-1.0",
                "status": "VALID",
                "research_only": True,
                "no_bet": STATUS_NO_BET,
                "timing": result["timing"],
                "roles": sorted(result["roles"]),
            }
            if a.out:
                out = Path(a.out)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n",
                               encoding="utf-8")
            print(json.dumps(doc, indent=2, sort_keys=True))
            return 0
    except (MarketError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2, sort_keys=True))
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"status": "BUILT", "out": str(out),
                      "sha256": _sha256(out), "no_bet": "NO BET"},
                     indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
