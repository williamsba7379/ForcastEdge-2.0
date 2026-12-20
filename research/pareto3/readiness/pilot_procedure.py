#!/usr/bin/env python3
"""Complete fail-closed operational procedure for the Pareto 3.0 pilot.

Commands:
  lock            Build and write the first lock plus reviewer handoff.
  verify-receipt  Verify the independent GitHub receipt for an existing lock.
  grade           Verify local lock, snapshot manifest and independent receipt,
                  then grade with trial.grade and write grade-<week>.json.
  missing         Record a missing week without creating or backfilling a lock.

No network call is made by lock/missing. Only verify-receipt and grade contact
the reviewer-owned GitHub repository. Research only. NO BET.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from live_adapter import REPO_ROOT, P3, pilot_window, write_json_once  # noqa: E402
from custody import (  # noqa: E402
    COLLECTOR_REPO, CustodyError, iso_z, load_json_unique, make_handoff,
    parse_time, sha256_file, verify_independent_receipt, verify_lock_against_handoff,
)
from snapshot_manifest import verify_manifest  # noqa: E402
import trial  # noqa: E402


def repo_head(repo: Path) -> str:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"], stderr=subprocess.STDOUT, text=True
        ).strip()
    except Exception as exc:
        raise CustodyError(f"cannot read execution commit from git: {exc}") from exc
    if len(out) != 40 or any(c not in "0123456789abcdef" for c in out):
        raise CustodyError("git HEAD is not a lowercase 40-character SHA")
    return out


def check_execution_commit(repo: Path, expected: str) -> str:
    if not isinstance(expected, str) or len(expected) != 40 or any(c not in "0123456789abcdef" for c in expected):
        raise CustodyError("execution commit must be a lowercase 40-character SHA")
    head = repo_head(repo)
    if head != expected:
        raise CustodyError(f"execution commit mismatch: repo HEAD {head} != expected {expected}")
    return head


def _require_absent(paths: list[Path]) -> None:
    existing = [str(p) for p in paths if p.exists()]
    if existing:
        raise CustodyError(f"refusing duplicate or overwriting operation; files already exist: {existing}")


def _load_lock_inputs(directory: Path, week: int) -> tuple[Dict[str, Any], Dict[str, Any]]:
    slate = load_json_unique(directory / "slate.json", "slate.json")
    feed = load_json_unique(directory / "feed.json", "feed.json")
    if not isinstance(slate, dict) or not isinstance(feed, dict):
        raise CustodyError("slate.json and feed.json must be objects")
    return slate, feed


def lock_pilot(directory: Path, repo: Path, execution_commit: str, collector: str,
               reviewer: str, week: int = 16, now: Optional[datetime] = None) -> Dict[str, Any]:
    directory = Path(directory)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    window_start, cutoff = pilot_window(week)
    if not (window_start <= now < cutoff):
        raise CustodyError(
            f"lock refused outside the capture window: now={iso_z(now)} start={iso_z(window_start)} cutoff={iso_z(cutoff)}"
        )
    check_execution_commit(Path(repo), execution_commit)
    lock_path = directory / f"pilot-{week}.json"
    handoff_path = directory / "handoff.json"
    grade_path = directory / f"grade-{week}.json"
    missing_path = directory / "missing-week.json"
    _require_absent([lock_path, handoff_path, grade_path, missing_path])
    slate, feed = _load_lock_inputs(directory, week)
    lock = trial.build(slate, feed, now)
    manifest_path = directory / "source_snapshot_manifest.csv"
    snapshot_dir = directory / "source_snapshots"
    manifest_info = verify_manifest(
        manifest_path, snapshot_dir, window_start=window_start, cutoff=cutoff, now=now,
    )
    # Final pre-write validation of the numbered trailer positions.
    handoff = make_handoff(lock_path, lock, execution_commit, manifest_info, collector, reviewer)
    trial.write_once(lock_path, lock)
    if sha256_file(lock_path) != handoff["lock_sha256"]:
        raise CustodyError("written lock hash differs from handoff lock hash")
    handoff["manifest_path_at_grade"] = manifest_path.name
    trial.write_once(handoff_path, handoff)
    return {
        "status": "LOCKED",
        "week": week,
        "locked": lock["locked"],
        "cutoff": lock["cut"],
        "lock_file": str(lock_path),
        "lock_sha256": handoff["lock_sha256"],
        "canonical_digest": handoff["canonical_digest"],
        "handoff_file": str(handoff_path),
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
        "execution_commit": execution_commit,
    }


def _load_handoff(directory: Path) -> Dict[str, Any]:
    handoff = load_json_unique(directory / "handoff.json", "handoff.json")
    if not isinstance(handoff, dict):
        raise CustodyError("handoff.json must be an object")
    return handoff


def verify_local_bundle(directory: Path, week: int, expected_commit: str,
                        now: datetime, repo: Path = REPO_ROOT) -> tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    directory = Path(directory)
    window_start, cutoff = pilot_window(week)
    handoff = _load_handoff(directory)
    lock_path = directory / f"pilot-{week}.json"
    lock = verify_lock_against_handoff(lock_path, handoff)
    lock_sha = sha256_file(lock_path)
    if handoff["execution_commit"] != expected_commit:
        raise CustodyError("handoff execution commit differs from the requested commit")
    check_execution_commit(Path(repo), expected_commit)
    if int(handoff["week"]) != week:
        raise CustodyError("handoff week differs from the requested week")
    manifest_file = handoff.get("manifest_path_at_grade", handoff.get("source_manifest_file"))
    if not isinstance(manifest_file, str) or Path(manifest_file).name != manifest_file:
        raise CustodyError("handoff manifest filename is unsafe")
    manifest_path = directory / manifest_file
    snapshot_dir = directory / str(handoff.get("snapshot_dir", ""))
    if not snapshot_dir.is_dir() or snapshot_dir.resolve().parent != directory.resolve():
        raise CustodyError("handoff snapshot directory is missing or unsafe")
    manifest_info = verify_manifest(
        manifest_path, snapshot_dir, window_start=window_start, cutoff=cutoff, now=now,
    )
    if manifest_info["manifest_sha256"] != handoff["source_manifest_sha256"]:
        raise CustodyError("TAMPERED_MANIFEST: source manifest hash differs from handoff")
    if manifest_info["bundle_sha256"] != handoff["snapshot_bundle_sha256"]:
        raise CustodyError("TAMPERED_SNAPSHOT: snapshot bundle hash differs from handoff")
    return lock, handoff, {"lock_sha256": lock_sha, "manifest": manifest_info}


def verify_receipt_pilot(directory: Path, repo: Path, week: int, expected_commit: str,
                         receipt_repo: str, receipt_commit: str, receipt_path: str,
                         expected_reviewer: str, now: Optional[datetime] = None,
                         api_base: str = "https://api.github.com",
                         token: Optional[str] = None) -> Dict[str, Any]:
    directory = Path(directory)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    _, handoff, bundle = verify_local_bundle(directory, week, expected_commit, now, Path(repo))
    verified = verify_independent_receipt(
        handoff, bundle["lock_sha256"], expected_commit, receipt_repo, receipt_commit,
        receipt_path, expected_reviewer, now, api_base=api_base, token=token,
    )
    return verified


def _legacy_grade_pilot(directory: Path, finals_path: Path, repo: Path, week: int,
                expected_commit: str, receipt_repo: str, receipt_commit: str,
                receipt_path: str, expected_reviewer: str,
                now: Optional[datetime] = None,
                api_base: str = "https://api.github.com",
                token: Optional[str] = None) -> Dict[str, Any]:
    directory = Path(directory)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    _, cutoff = pilot_window(week)
    grade_path = directory / f"grade-{week}.json"
    _require_absent([directory / "missing-week.json", grade_path])
    if not (directory / "handoff.json").is_file():
        raise CustodyError("handoff.json is missing; no independent custody record")
    if not Path(finals_path).is_file():
        raise CustodyError("finals file is missing")
    lock, handoff, bundle = verify_local_bundle(directory, week, expected_commit, now, Path(repo))
    verified = verify_independent_receipt(
        handoff, bundle["lock_sha256"], expected_commit, receipt_repo, receipt_commit,
        receipt_path, expected_reviewer, now, api_base=api_base, token=token,
    )
    finals = load_json_unique(Path(finals_path), "finals")
    if not isinstance(finals, dict):
        raise CustodyError("finals must be an object")
    result = trial.grade(lock, verified["receipt_for_trial"], finals, now)
    trial.write_once(grade_path, result)
    return {
        "status": "GRADED",
        "grade_file": str(grade_path),
        "grade": result,
        "receipt_metadata": verified["metadata"],
        "source_manifest_sha256": handoff["source_manifest_sha256"],
        "snapshot_bundle_sha256": handoff["snapshot_bundle_sha256"],
    }


def grade_pilot(*args, **kwargs):
    raise CustodyError('Legacy grading disabled on Pareto 3.2; integrated custody required')


def record_missing(directory: Path, week: int, reason: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    directory = Path(directory)
    if now is None:
        now = datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise CustodyError("now must be timezone-aware")
    if type(week) is not int or not 16 <= week <= 18:
        raise CustodyError("week must be 16, 17 or 18")
    if not isinstance(reason, str) or not reason.strip():
        raise CustodyError("missing-week reason is required")
    lock_path = directory / f"pilot-{week}.json"
    handoff_path = directory / "handoff.json"
    missing_path = directory / "missing-week.json"
    _require_absent([lock_path, handoff_path, missing_path])
    record = {
        "status": "MISSING_WEEK",
        "week": week,
        "recorded": iso_z(now),
        "reason": reason.strip(),
        "no_lock_created": True,
        "note": "No extension or backfill. This week is recorded missing for the prospective pilot.",
    }
    directory.mkdir(parents=True, exist_ok=True)
    trial.write_once(missing_path, record)
    return record


def _token_from_env() -> Optional[str]:
    return os.environ.get("GH_RECEIPT_TOKEN") or None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_lock = sub.add_parser("lock")
    p_lock.add_argument("--dir", type=Path, required=True)
    p_lock.add_argument("--execution-commit", required=True)
    p_lock.add_argument("--collector", required=True)
    p_lock.add_argument("--reviewer", required=True)
    p_lock.add_argument("--week", type=int, default=16)

    p_ver = sub.add_parser("verify-receipt")
    p_ver.add_argument("--dir", type=Path, required=True)
    p_ver.add_argument("--week", type=int, default=16)
    p_ver.add_argument("--execution-commit", required=True)
    p_ver.add_argument("--receipt-repo", required=True)
    p_ver.add_argument("--receipt-commit", required=True)
    p_ver.add_argument("--receipt-path", required=True)
    p_ver.add_argument("--reviewer", required=True)

    p_grade = sub.add_parser("grade")
    p_grade.add_argument("--dir", type=Path, required=True)
    p_grade.add_argument("--finals", type=Path, required=True)
    p_grade.add_argument("--week", type=int, default=16)
    p_grade.add_argument("--execution-commit", required=True)
    p_grade.add_argument("--receipt-repo", required=True)
    p_grade.add_argument("--receipt-commit", required=True)
    p_grade.add_argument("--receipt-path", required=True)
    p_grade.add_argument("--reviewer", required=True)

    p_missing = sub.add_parser("missing")
    p_missing.add_argument("--dir", type=Path, required=True)
    p_missing.add_argument("--week", type=int, default=16)
    p_missing.add_argument("--reason", required=True)

    args = parser.parse_args()
    try:
        if args.command == "lock":
            result = lock_pilot(
                args.dir, REPO_ROOT, args.execution_commit, args.collector,
                args.reviewer, args.week,
            )
        elif args.command == "verify-receipt":
            result = verify_receipt_pilot(
                args.dir, REPO_ROOT, args.week, args.execution_commit,
                args.receipt_repo, args.receipt_commit, args.receipt_path,
                args.reviewer, token=_token_from_env(),
            )
        elif args.command == "grade":
            result = grade_pilot(
                args.dir, args.finals, REPO_ROOT, args.week, args.execution_commit,
                args.receipt_repo, args.receipt_commit, args.receipt_path,
                args.reviewer, token=_token_from_env(),
            )
        else:
            result = record_missing(args.dir, args.week, args.reason)
    except Exception as exc:
        print(json.dumps({"status": "REJECTED", "command": args.command, "reason": str(exc)}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
