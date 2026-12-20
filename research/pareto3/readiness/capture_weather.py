#!/usr/bin/env python3
"""Research-only pre-cutoff archived weather capture for the Pareto 3.0 pilot.

The production fetch script uses a fixed 24-hour weather lead. For Week 16 that
would issue forecasts after the Wednesday 11:00 ET Pareto cutoff. This tool uses
the pinned research lead rule (`analyze_selective_cohort.weather_lead_days`):
the smallest previous-day lead whose issue time is strictly before cutoff.

It fetches only the selected week from the free Open-Meteo Previous Runs API,
validates every game fail-closed, then replaces the cache weather file and
updates the verified input manifest. It never changes production data or
schedules. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from live_adapter import (  # noqa: E402
    REPO_ROOT, AdapterError, P3, iso_z, parse_utc, pilot_window,
    validate_weather_document, verify_cache_manifest,
)
import analyze_selective_cohort as r21  # noqa: E402


def _canonical_weather_hash(doc: Dict[str, Any]) -> str:
    canonical = json.dumps(
        doc.get("games", {}), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def capture_week_weather(cache_dir: Path, week: int = 16,
                         now: Optional[datetime] = None,
                         fetcher: Optional[Callable[[list], Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Fetch and install pre-cutoff archived weather for one pilot week."""
    cache_dir = Path(cache_dir)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise AdapterError("now must be timezone-aware")
    window_start, cutoff = pilot_window(week)
    if not (window_start <= now < cutoff):
        raise AdapterError(
            f"weather capture outside window: now={iso_z(now)} "
            f"start={iso_z(window_start)} cutoff={iso_z(cutoff)}"
        )
    manifest_before = verify_cache_manifest(cache_dir, now, window_start, require_window=True)
    games = r21.load_research_games(cache_dir)
    targets = [g for g in games if int(g["season"]) == 2026 and int(g["week"]) == week]
    if len(targets) != 16:
        raise AdapterError(f"cache must contain exactly 16 games for 2026 Week {week}")
    if len({str(g["game_id"]) for g in targets}) != 16:
        raise AdapterError("duplicate target game ID in cache")
    teams = set()
    schedule = {}
    for game in targets:
        gid = str(game["game_id"])
        if parse_utc(str(game["wednesday_freeze_utc"])) != cutoff:
            raise AdapterError(f"{gid}: Wednesday freeze does not equal pilot cutoff")
        if game.get("home_score") not in (None, "") or game.get("away_score") not in (None, ""):
            raise AdapterError(f"{gid}: target game already has an outcome")
        home, away = str(game["home"]), str(game["away"])
        if home == away or home in teams or away in teams:
            raise AdapterError(f"{gid}: duplicate team in target slate")
        teams.update([home, away])
        schedule[gid] = {
            "game_id": gid,
            "home": home,
            "away": away,
            "kickoff": parse_utc(str(game["date"])),
            "kickoff_utc": iso_z(parse_utc(str(game["date"]))),
        }
    if len(teams) != 32:
        raise AdapterError("target slate does not cover all 32 teams exactly once")
    fetch = fetcher or r21.fetch_wednesday_weather
    doc = fetch(targets)
    validate_weather_document(doc, schedule, cutoff, window_start=window_start, now=now)
    weather_file = manifest_before["weather_file"]
    weather_path = cache_dir / weather_file
    if weather_path.is_symlink() or not weather_path.is_file():
        raise AdapterError("verified cache weather path is missing or unsafe")
    manifest_path = cache_dir / "input_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise AdapterError("cache input manifest is not an object")
    old_weather = weather_path.read_bytes()
    old_manifest = manifest_path.read_bytes()
    weather_text = json.dumps(doc, indent=1, allow_nan=False) + "\n"
    weather_bytes = weather_text.encode("utf-8")
    manifest["weather_file"] = weather_file
    manifest["weather_file_bytes"] = len(weather_bytes)
    manifest["weather_file_sha256"] = hashlib.sha256(weather_bytes).hexdigest()
    manifest["weather_canonical_sha256"] = _canonical_weather_hash(doc)
    manifest["weather_games"] = len(doc["games"])
    manifest["weather_source"] = doc.get("source")
    manifest["weather_model"] = doc.get("model")
    manifest["weather_lead_time_hours"] = doc.get("lead_time_hours")
    manifest["weather_captured_at_utc"] = iso_z(now)
    manifest_text = json.dumps(manifest, indent=2, allow_nan=False) + "\n"
    tmp_weather = cache_dir / (weather_file + ".tmp")
    tmp_manifest = cache_dir / "input_manifest.json.tmp"
    try:
        tmp_weather.write_text(weather_text, encoding="utf-8")
        tmp_manifest.write_text(manifest_text, encoding="utf-8")
        tmp_weather.replace(weather_path)
        tmp_manifest.replace(manifest_path)
        manifest_after = verify_cache_manifest(cache_dir, now, window_start, require_window=True)
    except Exception:
        weather_path.write_bytes(old_weather)
        manifest_path.write_bytes(old_manifest)
        for path in (tmp_weather, tmp_manifest):
            if path.exists():
                path.unlink()
        raise
    lead_days = {gid: doc["games"][gid].get("lead_days") for gid in sorted(schedule)}
    return {
        "status": "WEATHER_CAPTURED",
        "week": week,
        "captured": iso_z(now),
        "cutoff": iso_z(cutoff),
        "weather_file": str(weather_path),
        "weather_sha256": manifest_after["weather_sha256"],
        "manifest_sha256": manifest_after["sha256"],
        "games": len(doc["games"]),
        "lead_days_by_game": lead_days,
        "max_lead_days": max(v for v in lead_days.values() if v is not None),
        "source": doc.get("source"),
        "model": doc.get("model"),
        "note": "Research-only archived forecast capture. No production change. NO BET.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--week", type=int, default=16)
    args = parser.parse_args()
    try:
        result = capture_week_weather(args.cache_dir, args.week)
    except Exception as exc:
        print(json.dumps({"status": "REJECTED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
