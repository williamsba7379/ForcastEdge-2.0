"""Documented pre-cutoff market snapshots for ATS 3.9.1.

Every market snapshot must carry an explicit ISO-8601 UTC timestamp at the
document level and on every game row. Missing timestamps are rejected; a
snapshot or row at/after the fixed cutoff, after capture time, or at/after
kickoff is rejected. This module also converts free nfldata games.csv
consensus snapshots into the documented schema. Research only. NO BET.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path

from .protocol import (
    MARKET_ROLES,
    MARKET_VERSION,
    STATUS_NO_BET,
    cutoff_utc,
    parse_utc,
    validate_scope,
    zulu,
)

HEX64 = set("0123456789abcdef")


class MarketError(ValueError):
    pass


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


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
    cutoff, not after capture time and not at/after kickoff.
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
    a = p.parse_args(argv)
    try:
        if a.cmd == "from-nfldata":
            doc = build_market_from_nfldata(
                a.csv, a.season, a.week, a.captured_at, a.source, role=a.role,
                synthetic_only=a.synthetic, source_commit=a.source_commit,
                schedule_path=a.schedule)
        else:
            doc = build_schedule_history_from_nfldata(a.csv, a.season)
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
