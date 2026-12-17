#!/usr/bin/env python3
"""Live free-source evidence self-test for Unified NFL Research 4.2.

Research only. NO BET. Fetches the two authentic Week 15 official team pages
recorded in Injury Intelligence 1.1 from their official team domains, and
verifies the committed staging evidence hashes. No paid service is used.

Usage:
  python3 research/unified-nfl-4.2/selftest_evidence.py [--nflverse-cache DIR]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent
if str(PKG) not in sys.path:
    sys.path.insert(0, str(PKG))

import datetime as dt  # noqa: E402
import evidence  # noqa: E402
from archive_base import canonical_json  # noqa: E402

FREEZE = "2026-12-16T16:00:00Z"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nflverse-cache", type=Path, default=None)
    args = parser.parse_args()

    committed = evidence.collect_committed_evidence()
    official_ev = committed["official_evidence"]
    fetch_rows = official_ev.get("source_fetches", [])
    jax_url = next((r["url"] for r in fetch_rows if "jaguars.com" in r.get("url", "")), None)
    hou_url = next((r["url"] for r in fetch_rows if "houstontexans.com" in r.get("url", "")), None)
    report = {
        "analysis": "Unified NFL Research Integration 4.2 live free-source evidence self-test",
        "research_only": True,
        "wager": "NO BET",
        "freeze_utc": FREEZE,
        "checked_at_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "committed_evidence": {
            "official_evidence_sha256": committed["official_evidence_sha256"],
            "snapshot_sha256": committed["snapshot_sha256"],
            "evidence_entries": len(committed["evidence_entries"]),
            "injury_triage_players": len(committed["injury_triage"]["players"]),
            "apply_to_engine": committed["injury_triage"]["apply_to_engine"],
            "engine_points_applied": committed["injury_triage"]["engine_points_applied"],
        },
        "live_sources": [],
        "errors": [],
    }
    snapshots_ok = (
        committed["official_evidence_sha256"] == "de3cb5b38c4d2ce6793f635a6920832895dccfe604aa34f8d2576e36fa61979d"
        and committed["snapshot_sha256"] == "0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156"
    )
    sources = []
    if jax_url:
        sources.append({"key": "official_jaguars_lawrence", "url": jax_url, "game": "2026_15_JAX_HOU",
                        "team": "JAX", "player": "Trevor Lawrence", "status": "conditional_backup"})
    if hou_url:
        sources.append({"key": "official_texans_lawrence", "url": hou_url, "game": "2026_15_JAX_HOU",
                        "team": "HOU", "player": "Trevor Lawrence", "status": "injury_dnp"})
    out = evidence.acquire_official_sources(sources, FREEZE, now_fn=lambda: dt.datetime.now(dt.timezone.utc))
    for rec in out["records"]:
        report["live_sources"].append({
            "key": rec.get("key"), "url": rec.get("source"), "final_url": rec.get("final_url"),
            "team": rec.get("team"), "player": rec.get("player"), "status": rec.get("status"),
            "http_status": rec.get("http_status"), "published": rec.get("published"),
            "retrieved_at": rec.get("retrieved_at"), "sha256": rec.get("sha256"), "bytes": rec.get("bytes"),
            "verification": rec.get("verification"), "reason": rec.get("reason"),
            "pre_freeze": rec.get("pre_freeze"),
        })
    report["errors"] = out["errors"]
    verified = [r for r in out["records"] if r.get("verification") == "VERIFIED"]
    late = [r for r in out["records"] if r.get("verification") == "REJECTED_LATE"]
    checks = {
        "committed_evidence_hashes_match": snapshots_ok,
        "two_live_official_pages_fetched": len(out["records"]) == 2 and not out["errors"],
        "jaguars_page_verified_pre_freeze": any(r.get("team") == "JAX" and r.get("verification") == "VERIFIED" for r in out["records"]),
        "texans_page_rejected_late": any(r.get("team") == "HOU" and r.get("verification") == "REJECTED_LATE" for r in out["records"]),
        "live_pages_not_used_as_engine_points": committed["injury_triage"]["engine_points_applied"] == 0.0,
    }
    report["verified_live_count"] = len(verified)
    report["rejected_late_live_count"] = len(late)
    report["checks"] = checks

    if args.nflverse_cache:
        try:
            cache_out = evidence.verify_nflverse_cache_manifest(args.nflverse_cache)
            report["nflverse_cache"] = {
                "cache_dir": str(args.nflverse_cache),
                "manifest_sha256": cache_out["manifest_sha256"],
                "files_verified": cache_out["files_verified"],
                "retrieved_at_utc": cache_out["retrieved_at_utc"],
                "entries": [
                    {"evidence_key": e["evidence_key"], "sha256": e["sha256"], "bytes": e["bytes"]}
                    for e in cache_out["entries"]
                ],
            }
            checks["nflverse_authentic_cache_manifest_verified"] = cache_out["files_verified"] > 0
        except Exception as exc:
            report["nflverse_cache"] = {"error": f"{getattr(exc, 'code', type(exc).__name__)}: {exc}"}
            checks["nflverse_authentic_cache_manifest_verified"] = False

    report["all_checks_passed"] = all(bool(v) for v in checks.values())
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["all_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
