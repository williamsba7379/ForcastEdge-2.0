#!/usr/bin/env python3
"""Research 2.6 authentic evidence acquisition entry point.

Research only. NO BET. Uses only free public sources (no API key, no paid
service):
- nflverse-data GitHub releases for schedules, team stats, player stats, snap
  counts, and injuries (raw bytes stored unchanged, SHA-256 and published
  digest/size checked by scripts/model_b_research2_fetch.py);
- Open-Meteo Previous Runs API for archived forecasts with explicit lead time;
- Wednesday 11:00 America/New_York freeze validation from the unchanged
  Research 2.1 code.

This wrapper calls the unchanged fetch and prepare scripts. It does not modify
production data, production models, or frozen picks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))
sys.path.insert(0, str(REPO_ROOT / "research" / "selective-cohort-2.1"))

import analyze_selective_cohort as r21  # noqa: E402
import model_b_research2_fetch as fetch  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_cached_manifest(cache_dir: Path) -> Dict[str, Any]:
    manifest_path = cache_dir / "input_manifest.json"
    if not manifest_path.exists():
        raise RuntimeError(f"missing input manifest: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    checked = 0
    mismatches: List[str] = []
    for entry in manifest.get("files", []):
        path = cache_dir / entry["name"]
        if not path.exists():
            mismatches.append(f"missing:{entry['name']}")
            continue
        if sha256_file(path) != entry.get("sha256"):
            mismatches.append(f"sha256:{entry['name']}")
        checked += 1
    weather_name = manifest.get("weather_file")
    if weather_name:
        weather_path = cache_dir / weather_name
        if not weather_path.exists():
            mismatches.append(f"missing:{weather_name}")
        elif sha256_file(weather_path) != manifest.get("weather_file_sha256"):
            mismatches.append(f"sha256:{weather_name}")
        else:
            checked += 1
    if mismatches:
        raise RuntimeError(f"cached input manifest verification failed: {mismatches}")
    return {
        "manifest_sha256": sha256_file(manifest_path),
        "files_verified": checked,
        "mismatches": mismatches,
        "weather_games": manifest.get("weather_games"),
        "weather_source": manifest.get("weather_source"),
    }


def acquire_weather_week(cache_dir: Path, out_dir: Path, season: int, week: int) -> Dict[str, Any]:
    games = r21.load_research_games(cache_dir)
    targets = [
        g for g in games
        if int(g["season"]) == season and int(g["week"]) == week
        and g.get("home_score") in (None, "") and g.get("away_score") in (None, "")
    ]
    if not targets:
        raise RuntimeError(f"no unplayed games found for {season} week {week}")
    targets.sort(key=lambda g: (g["date"], str(g["game_id"])))
    weather = r21.fetch_wednesday_weather(targets)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"weather_{season}_week{week:02d}_live.json"
    out_path.write_text(json.dumps(weather, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    available_before_freeze = 0
    for game in targets:
        row = weather.get("games", {}).get(str(game["game_id"]))
        if row and row.get("available_at_utc"):
            available_before_freeze += 1
    return {
        "season": season,
        "week": week,
        "target_games": len(targets),
        "weather_games": len(weather.get("games", {})),
        "weather_available_before_freeze": available_before_freeze,
        "outcomes_empty": all(g.get("home_score") in (None, "") and g.get("away_score") in (None, "") for g in targets),
        "model": weather.get("model"),
        "source": weather.get("source"),
        "lead_time_rule": weather.get("lead_time_rule"),
        "retrieval_log_entries": len(weather.get("retrieval_log") or []),
        "weather_file": str(out_path),
        "weather_file_sha256": sha256_file(out_path),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, required=True,
                        help="Directory for raw free public inputs (nflverse + Open-Meteo)")
    parser.add_argument("--out-dir", type=Path, required=True,
                        help="Directory for prepared pregame/outcomes metadata")
    parser.add_argument("--refresh-weather", action="store_true",
                        help="Refetch the full Open-Meteo Previous Runs weather cache")
    parser.add_argument("--skip-fetch", action="store_true",
                        help="Verify the existing raw cache manifest instead of calling fetch")
    parser.add_argument("--skip-prepare", action="store_true",
                        help="Skip the timestamp-verified pregame/outcomes preparation step")
    parser.add_argument("--weather-week", nargs=2, type=int, metavar=("SEASON", "WEEK"),
                        help="Fetch authentic archived Open-Meteo Previous Runs weather for an unplayed week")
    args = parser.parse_args(argv)

    cache_dir = args.cache_dir.resolve()
    out_dir = args.out_dir.resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    fetch_ran = False
    if args.skip_fetch:
        cache_verification = verify_cached_manifest(cache_dir)
    else:
        fetch_args = ["--cache-dir", str(cache_dir)]
        if args.refresh_weather:
            fetch_args.append("--refresh-weather")
        rc = fetch.main(fetch_args)
        if rc != 0:
            return int(rc)
        fetch_ran = True
        cache_verification = verify_cached_manifest(cache_dir)

    prepare_ran = False
    prepare_meta: Optional[Dict[str, Any]] = None
    if not args.skip_prepare:
        rc = prep.main([
            "--cache-dir", str(cache_dir),
            "--out-pregame", str(out_dir / "pregame.json"),
            "--out-outcomes", str(out_dir / "outcomes.json"),
            "--metadata-out", str(out_dir / "prepare_metadata.json"),
        ])
        if rc != 0:
            return int(rc)
        prepare_ran = True
        prepare_meta = json.loads((out_dir / "prepare_metadata.json").read_text(encoding="utf-8"))

    weather_week_meta = None
    if args.weather_week:
        weather_week_meta = acquire_weather_week(
            cache_dir, out_dir, int(args.weather_week[0]), int(args.weather_week[1])
        )

    summary = {
        "analysis": "Research 2.6 authentic evidence acquisition",
        "research_only": True,
        "wager": "NO BET",
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "cache_dir": str(cache_dir),
        "out_dir": str(out_dir),
        "fetch_ran": fetch_ran,
        "cache_manifest_verification": cache_verification,
        "prepare_ran": prepare_ran,
        "prepare_metadata": prepare_meta,
        "weather_week": weather_week_meta,
        "free_public_sources_only": True,
        "paid_services_used": False,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
