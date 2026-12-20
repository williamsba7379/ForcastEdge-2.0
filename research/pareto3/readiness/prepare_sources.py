#!/usr/bin/env python3
"""Build the hash-bound source snapshot bundle in a dedicated pilot directory.

Copies every primary source used by the validated adapter into
``<pilot-dir>/source_snapshots/`` and writes ``source_snapshot_manifest.csv``.
It refuses to run outside the 24-hour window, refuses to overwrite files, and
does not create a lock. The independent reviewer still must inspect the
snapshots and attest the manifest hash before cutoff. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from live_adapter import iso_z, parse_utc, pilot_window, verify_cache_manifest
from snapshot_manifest import build_manifest, verify_manifest, write_manifest_csv

DEFAULT_REPO_URL = "https://github.com/williamsba7379/ForcastEdge-2.0"
ESPN_SCHEDULE_URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
OPEN_METEO_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
NFLVERSE_BASE = "https://github.com/nflverse/nflverse-data/releases/download/"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_source_bundle(
    pilot_dir: Path,
    cache_dir: Path,
    model_b_path: Path,
    schedule_path: Path,
    reviewer: str,
    *,
    now: Optional[datetime] = None,
    evidence_path: Optional[Path] = None,
    execution_commit: Optional[str] = None,
    model_b_commit: Optional[str] = None,
    model_b_repo_path: Optional[str] = None,
) -> Dict[str, Any]:
    pilot_dir = Path(pilot_dir)
    cache_dir = Path(cache_dir)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    window_start, cutoff = pilot_window(16)
    if not (window_start <= now < cutoff):
        raise ValueError(
            f"source bundle outside window: now={iso_z(now)} "
            f"start={iso_z(window_start)} cutoff={iso_z(cutoff)}"
        )
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("reviewer identity is required")
    reviewer = reviewer.strip()
    for name in ("slate.json", "feed.json", "adapter_report.json"):
        if not (pilot_dir / name).is_file():
            raise ValueError(f"adapter output is missing: {pilot_dir / name}")
    report = json.loads((pilot_dir / "adapter_report.json").read_text(encoding="utf-8"))
    if report.get("status") != "INPUTS_VALIDATED":
        raise ValueError("adapter report is not INPUTS_VALIDATED")
    model_b_path = Path(model_b_path)
    schedule_path = Path(schedule_path)
    if not model_b_path.is_file() or model_b_path.is_symlink():
        raise ValueError("frozen Model B archive path is missing or unsafe")
    if not schedule_path.is_file() or schedule_path.is_symlink():
        raise ValueError("approved schedule path is missing or unsafe")
    if report.get("frozen_model_b", {}).get("sha256") != _sha256(model_b_path):
        raise ValueError("frozen Model B file does not match the adapter report")
    cache_info = verify_cache_manifest(cache_dir, now, window_start, require_window=True)
    manifest_doc = json.loads((cache_dir / "input_manifest.json").read_text(encoding="utf-8"))
    entries_by_name = {
        str(e.get("name")): e for e in manifest_doc.get("files", []) if isinstance(e, dict)
    }
    weather_path = cache_dir / cache_info["weather_file"]
    if report.get("weather", {}).get("sha256") != _sha256(weather_path):
        raise ValueError("weather file does not match the adapter report")
    schedule_doc = json.loads(schedule_path.read_text(encoding="utf-8"))
    weather_doc = json.loads(weather_path.read_text(encoding="utf-8"))
    model_b_doc = json.loads(model_b_path.read_text(encoding="utf-8"))

    snapshot_dir = pilot_dir / "source_snapshots"
    manifest_path = pilot_dir / "source_snapshot_manifest.csv"
    if snapshot_dir.exists() or manifest_path.exists():
        raise ValueError("refusing to overwrite existing source snapshots or manifest")
    snapshot_dir.mkdir()
    capture = iso_z(now)

    if model_b_commit and model_b_repo_path:
        model_b_url = f"{DEFAULT_REPO_URL}/blob/{model_b_commit}/{model_b_repo_path.lstrip('/')}"
    else:
        model_b_url = DEFAULT_REPO_URL
    plan: List[Dict[str, Any]] = [
        {
            "source_id": "approved_espn_schedule_snapshot",
            "file": "approved_schedule.json",
            "src": schedule_path,
            "url": ESPN_SCHEDULE_URL,
            "published": str(schedule_doc.get("updatedAt") or ""),
            "type": "approved_schedule_snapshot",
            "notes": "Approved ESPN schedule snapshot used by the adapter.",
        },
        {
            "source_id": "original_frozen_model_b_archive",
            "file": "frozen_model_b_archive.json",
            "src": model_b_path,
            "url": model_b_url,
            "published": str(model_b_doc.get("frozenAt") or ""),
            "type": "frozen_model_b_archive",
            "notes": "Original immutable production archive; not recomputed or backfilled.",
        },
        {
            "source_id": "cache_input_manifest",
            "file": "cache_input_manifest.json",
            "src": cache_dir / "input_manifest.json",
            "url": DEFAULT_REPO_URL,
            "published": "",
            "type": "input_manifest",
            "notes": "Hash manifest binding all cache inputs and the weather file.",
        },
        {
            "source_id": "captured_weather_snapshot",
            "file": "weather_pregame.json",
            "src": weather_path,
            "url": OPEN_METEO_URL,
            "published": str(weather_doc.get("generated_at_utc") or ""),
            "type": "weather_snapshot",
            "notes": "Archived pre-cutoff weather selected by the pinned lead rule.",
        },
    ]
    for entry in sorted(manifest_doc.get("files", []), key=lambda e: str(e.get("name"))):
        name = str(entry["name"])
        src = cache_dir / name
        if not src.is_file() or src.is_symlink():
            raise ValueError(f"cache file missing or unsafe: {name}")
        url = str(entry.get("url") or "")
        if not url.startswith("https://"):
            tag = str(entry.get("tag") or "")
            url = NFLVERSE_BASE + f"{tag}/{name}" if tag else DEFAULT_REPO_URL
        plan.append({
            "source_id": f"nflverse_{name}",
            "file": f"cache_{name}",
            "src": src,
            "url": url,
            "published": str(entry.get("github_asset_updated_at_utc") or ""),
            "type": "nflverse_cache_input",
            "notes": f"Raw nflverse release asset; sha256={entry.get('sha256')}.",
        })
    if evidence_path is not None:
        evidence_path = Path(evidence_path)
        if not evidence_path.is_file() or evidence_path.is_symlink():
            raise ValueError("reviewed evidence file is missing or unsafe")
        plan.append({
            "source_id": "reviewed_qb_ol_evidence_file",
            "file": "reviewed_evidence.json",
            "src": evidence_path,
            "url": DEFAULT_REPO_URL,
            "published": "",
            "type": "reviewed_qb_ol_evidence",
            "notes": "Optional reviewed evidence file; unknown sides stay null.",
        })

    manifest_rows: List[Dict[str, Any]] = []
    for item in plan:
        target = snapshot_dir / item["file"]
        shutil.copyfile(item["src"], target)
        if _sha256(target) != _sha256(item["src"]):
            raise ValueError(f"copied snapshot hash mismatch: {item['file']}")
        manifest_rows.append({
            "source_id": item["source_id"],
            "team": "",
            "game": "",
            "evidence_type": item["type"],
            "source_url": item["url"],
            "source_published_utc": item["published"],
            "captured_utc": capture,
            "snapshot_file": item["file"],
            "sha256": "",
            "reviewer_id": reviewer,
            "reviewed_official": "false",
            "notes": item["notes"] + " Machine-captured raw snapshot; independent reviewer review is required.",
        })
    rows = build_manifest(snapshot_dir, manifest_rows)
    write_manifest_csv(manifest_path, rows)
    verified = verify_manifest(
        manifest_path, snapshot_dir, window_start=window_start, cutoff=cutoff, now=now,
    )
    return {
        "status": "SOURCE_BUNDLE_READY",
        "captured_utc": capture,
        "pilot_dir": str(pilot_dir),
        "snapshot_dir": str(snapshot_dir),
        "manifest_file": str(manifest_path),
        "manifest_sha256": verified["manifest_sha256"],
        "bundle_sha256": verified["bundle_sha256"],
        "entry_count": verified["entry_count"],
        "reviewer": reviewer,
        "reviewed_official": False,
        "note": "Independent reviewer must inspect these raw snapshots and attest the manifest hash before lock.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot-dir", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--model-b", type=Path, required=True)
    parser.add_argument("--schedule", type=Path, required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--evidence-file", type=Path, default=None)
    parser.add_argument("--execution-commit", default=None)
    parser.add_argument("--model-b-commit", default=None)
    parser.add_argument("--model-b-repo-path", default=None)
    args = parser.parse_args()
    try:
        result = build_source_bundle(
            args.pilot_dir, args.cache_dir, args.model_b, args.schedule,
            args.reviewer, evidence_path=args.evidence_file,
            execution_commit=args.execution_commit,
            model_b_commit=args.model_b_commit,
            model_b_repo_path=args.model_b_repo_path,
        )
    except Exception as exc:
        print(json.dumps({"status": "REJECTED", "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
