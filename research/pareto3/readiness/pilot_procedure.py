#!/usr/bin/env python3
"""Fail-closed operational procedure for the Pareto 3.0 pilot (Pareto 3.2).

Pareto 3.2 uses ``research/pareto32/integration.py`` and
``pareto32_cli.py`` for the authoritative cross-host first lock, dual RFC 3161
verification and grading. The legacy local ``lock`` and ``grade`` commands in
this module are disabled and fail closed. Only read-only receipt verification
and missing-week recording remain here for compatibility.

Research only. NO BET.
"""
from __future__ import annotations

import argparse
import hashlib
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


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def build_pilot_lock(directory: Path, repo: Path, execution_commit: str, collector: str,
                     reviewer: str, week: int = 16, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Validate inputs and build the lock and handoff in memory without writing.

    Internal helper for Pareto 3.2 ``integration.lock``. It does not reserve
    the season/week and never writes authoritative artifacts; only
    ``integration.lock`` may write after the Supabase RPC reservation succeeds.
    """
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
    binding_path = directory / "binding.json"
    _require_absent([lock_path, handoff_path, grade_path, missing_path, binding_path])
    slate, feed = _load_lock_inputs(directory, week)
    lock = trial.build(slate, feed, now)
    manifest_path = directory / "source_snapshot_manifest.csv"
    snapshot_dir = directory / "source_snapshots"
    manifest_info = verify_manifest(
        manifest_path, snapshot_dir, window_start=window_start, cutoff=cutoff, now=now,
    )
    handoff = make_handoff(lock_path, lock, execution_commit, manifest_info, collector, reviewer)
    handoff["manifest_path_at_grade"] = manifest_path.name
    lock_bytes = _json_bytes(lock)
    handoff_bytes = _json_bytes(handoff)
    if hashlib.sha256(lock_bytes).hexdigest() != handoff["lock_sha256"]:
        raise CustodyError("built lock hash differs from handoff lock hash")
    return {
        "lock": lock,
        "handoff": handoff,
        "lock_bytes": lock_bytes,
        "handoff_bytes": handoff_bytes,
        "lock_path": lock_path,
        "handoff_path": handoff_path,
        "manifest_info": manifest_info,
        "manifest_path": manifest_path,
        "snapshot_dir": snapshot_dir,
        "window_start": window_start,
        "cutoff": cutoff,
    }


def _legacy_lock_disabled(*_args, **_kwargs) -> Dict[str, Any]:
    raise CustodyError(
        "LEGACY_LOCAL_LOCK_DISABLED: local first lock is disabled; "
        "use research/pareto32/pareto32_cli.py lock (Supabase atomic reservation)"
    )


# No local lock may be written without the atomic Supabase reservation.
lock_pilot = _legacy_lock_disabled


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


def _legacy_grading_disabled(*args, **kwargs):
    raise CustodyError(
        "LEGACY_GRADING_DISABLED: legacy pilot_procedure grading is disabled on Pareto 3.2; "
        "use the integrated gate with first-lock reservation, dual RFC 3161 timestamps, "
        "source manifest verification and independent reviewer receipt"
    )


# No legacy grading body remains in this module. Both public and private names
# fail closed; the integrated gate in research/pareto32/integration.py performs
# grading only after all custody checks succeed.
grade_pilot = _legacy_grading_disabled
_legacy_grade_pilot = _legacy_grading_disabled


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
