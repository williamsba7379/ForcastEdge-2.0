#!/usr/bin/env python3
"""Verify the live adapter's exact historical reproduction on the frozen ledger.

Read-only. Rebuilds Wednesday-freeze features for every 2026 Week 3-14 ledger
row from the cached nflverse/weather inputs and compares against the historical
ledger and study.features() trend values. No ledger file is modified.

Research only. NO BET.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

from live_adapter import (  # noqa: E402
    REPO_ROOT, build_history, compute_targets, load_player_sack_totals,
    parse_utc, sha256_file, static_features,
)
import analyze_selective_cohort as r21  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402
import study  # noqa: E402


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def verify_history(cache_dir: Path, weather_path: Path, ledger_path: Path,
                   form_path: Path) -> Dict[str, Any]:
    # Use the historical study.features() generator to extract expected trend
    # and feature values for the 2026 rows. It reads the unchanged ledger/form.
    expected = {}
    for row, x in study.features():
        if str(row.get("season")) == "2026":
            expected[str(row["id"])] = x
    with ledger_path.open("r", encoding="utf-8", newline="") as handle:
        ledger_2026 = [
            row for row in csv.DictReader(handle) if str(row.get("season")) == "2026"
        ]
    if len(ledger_2026) != 175:
        raise RuntimeError(f"expected 175 ledger rows for 2026, got {len(ledger_2026)}")
    ledger_by_id = {str(r["id"]): r for r in ledger_2026}
    if set(expected) != set(ledger_by_id):
        raise RuntimeError("study.features() 2026 IDs do not match ledger IDs")

    games = r21.load_research_games(cache_dir)
    completed = [
        g for g in games
        if g.get("home_score") not in (None, "") and g.get("away_score") not in (None, "")
    ]
    by_gid = {str(g["game_id"]): g for g in games}
    weather = json.loads(weather_path.read_text(encoding="utf-8"))
    team_stats = prep.load_team_stats(cache_dir, r21.SEASONS)
    player_stats = prep.load_player_stats(cache_dir, r21.SEASONS)
    snap_counts = prep.load_snap_counts(cache_dir, r21.SEASONS)
    injuries = prep.load_injuries(cache_dir, r21.SEASONS)
    qb_totals = load_player_sack_totals(cache_dir, r21.SEASONS)

    expected_fields = ("B", "FO", "SO", "Select", "margin", "protection",
                       "disruption", "schedule_delta", "trend")
    mismatch_counts = {field: 0 for field in expected_fields + ("matchup", "rest")}
    mismatches: List[Dict[str, Any]] = []
    disagreement_count = 0
    checked = 0
    rows_summary = []
    for gid in sorted(ledger_by_id):
        ledger_row = ledger_by_id[gid]
        x = expected[gid]
        target = by_gid.get(gid)
        if target is None:
            raise RuntimeError(f"target missing from cache: {gid}")
        freeze = parse_utc(str(ledger_row["freeze"]))
        if parse_utc(str(target["wednesday_freeze_utc"])) != freeze:
            raise RuntimeError(f"freeze mismatch for {gid}")
        rec = compute_targets(
            [target], completed, weather, team_stats, player_stats, snap_counts, injuries,
            qb_totals, {gid: int(ledger_row["B"])}, freeze,
        )[0]
        actual = rec["features"]
        for field in expected_fields:
            a, e = actual[field], x[field]
            if field in ("B", "FO", "SO", "Select"):
                ok = int(a) == int(e)
            else:
                ok = abs(float(a) - float(e)) <= 1e-9
            if not ok:
                mismatch_counts[field] += 1
                if len(mismatches) < 20:
                    mismatches.append({"game_id": gid, "field": field, "actual": a, "expected": e})
        if int(actual["B"]) != int(actual["FO"]):
            disagreement_count += 1
            for field in ("matchup", "rest"):
                a, e = float(rec[field]), float(ledger_row[field])
                if abs(a - e) > 1e-9:
                    mismatch_counts[field] += 1
                    if len(mismatches) < 20:
                        mismatches.append({"game_id": gid, "field": field, "actual": a, "expected": e})
        checked += 1
        if len(rows_summary) < 5:
            rows_summary.append({
                "game_id": gid,
                "week": int(ledger_row["week"]),
                "features": actual,
                "matchup": rec["matchup"],
                "rest": rec["rest"],
            })

    cache_meta = {}
    manifest = cache_dir / "input_manifest.json"
    if manifest.is_file():
        cache_meta["input_manifest_sha256"] = sha256_file(manifest)
    cache_meta["games_sha256"] = sha256_file(cache_dir / "games.csv.gz")
    cache_meta["weather_sha256"] = sha256_file(weather_path)
    cache_meta["ledger_sha256"] = sha256_file(ledger_path)
    cache_meta["form_sha256"] = sha256_file(form_path)
    status = "PASS" if checked == 175 and not mismatches and not any(mismatch_counts.values()) else "FAIL"
    return {
        "status": status,
        "analysis": "Adapter exact historical feature reproduction (2026 Week 3-14)",
        "warning": "Retrospective verification only. Not a live Week 16 input and not a substitute for frozen B.",
        "rows_checked": checked,
        "expected_rows": 175,
        "weeks": sorted({int(r["week"]) for r in ledger_2026}),
        "b_fo_disagreement_rows_checked_for_matchup_rest": disagreement_count,
        "fields_checked": list(expected_fields) + ["matchup", "rest (B!=FO only)"],
        "mismatch_counts": mismatch_counts,
        "mismatches": mismatches,
        "cache": {
            "dir": str(cache_dir),
            "hashes": cache_meta,
        },
        "sample_rows": rows_summary,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    workspace = REPO_ROOT.parents[1]
    parser.add_argument("--cache-dir", type=Path, default=workspace / "modelb_work" / "cache_r2")
    parser.add_argument("--weather-cache", type=Path, default=None)
    parser.add_argument("--ledger", type=Path, default=REPO_ROOT / "research" / "pareto2" / "output" / "ledger.csv")
    parser.add_argument("--form", type=Path, default=REPO_ROOT / "research" / "pareto2" / "form.csv")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    weather = args.weather_cache or (args.cache_dir / "weather_wednesday_1100et.json")
    result = verify_history(args.cache_dir, weather, args.ledger, args.form)
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(json.dumps({
        "status": result["status"],
        "rows_checked": result["rows_checked"],
        "b_fo_disagreement_rows_checked_for_matchup_rest": result["b_fo_disagreement_rows_checked_for_matchup_rest"],
        "mismatch_counts": result["mismatch_counts"],
        "out": str(args.out) if args.out else None,
    }, indent=2, sort_keys=True))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
