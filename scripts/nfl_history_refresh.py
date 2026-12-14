#!/usr/bin/env python3
"""Refresh committed NFL final scores from ESPN. Append-only; conflicts fail loudly."""
import argparse
import datetime as dt
import json
import os
import tempfile
from pathlib import Path

from nfl_review_current_schedule import fetch_board
from nfl_archive_grades import refresh

DEFAULT = Path("data/nfl-historical-results.json")


def refreshed(history, fetch=fetch_board, now=None):
    season = int(history.get("season", 0))
    if season < 2000:
        raise ValueError("Invalid historical season")
    result = refresh(history, fetch)
    result["updatedAt"] = (now or dt.datetime.now(dt.timezone.utc)).isoformat()
    result["source"] = history.get("source") or "ESPN public NFL scoreboard final scores"
    result["seasons"] = history.get("seasons") or sorted({g["season"] for g in result["games"]})
    result["games"] = sorted(result["games"], key=lambda g: (g["date"], str(g["id"])))
    return result


def write_atomic(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(obj, indent=2) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".history-", suffix=".json")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def stale_diff(current, latest):
    current_by_id = {str(g["id"]): g for g in current.get("games", [])}
    latest_by_id = {str(g["id"]): g for g in latest.get("games", [])}
    missing = sorted(set(latest_by_id) - set(current_by_id))
    fields = ("season", "week", "date", "home", "away", "homeScore", "awayScore", "winner")
    mismatched = sorted(
        gid for gid, row in current_by_id.items()
        if gid in latest_by_id and any(row.get(f) != latest_by_id[gid].get(f) for f in fields)
    )
    return missing, mismatched


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--check", action="store_true", help="Exit 1 if committed history is stale")
    parser.add_argument("--warn-only", action="store_true", help="Network failure does not fail the run")
    args = parser.parse_args()
    history = json.loads(args.source.read_text())
    try:
        latest = refreshed(history)
    except Exception as exc:
        if args.warn_only and not args.check:
            print(f"HISTORY_REFRESH_UNAVAILABLE: {type(exc).__name__}: {exc}")
            return 0
        raise
    added = len(latest["games"]) - len(history["games"])
    print(f"History refresh: {len(history['games'])} -> {len(latest['games'])} games ({added:+d})")
    if args.check:
        missing, mismatched = stale_diff(history, latest)
        if missing or mismatched:
            print(f"STALE_HISTORY: missing={len(missing)} mismatched={len(mismatched)}")
            return 1
        print("HISTORY_CURRENT")
        return 0
    output = args.output or args.source
    write_atomic(output, latest)
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
