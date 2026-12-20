#!/usr/bin/env python3
"""Integrated Pareto 3.2 first-lock, timestamp and independent review gate.

Research only. NO BET. No ATS work, paid services or production writes.

Flow:
  lock    Build the lock and handoff in memory, build the exact Pareto 3.1
          binding, atomically reserve season/week in Supabase
          pareto32_custody.reservations, then write the local artifacts once.
  verify  Require the immutable database reservation, verify the local bundle
          and source manifest, verify at least two distinct trusted RFC 3161
          receipts with original requests, and verify the independent GitHub
          reviewer commit plus server-timestamped commit comment.
  grade   Repeat the complete integrated verification with database server
          time at/after cutoff, then grade once with trial.grade.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import timestamp_custody as tc  # noqa: E402
import pilot_procedure as pilot  # noqa: E402
import trial  # noqa: E402
import first_lock  # noqa: E402
from custody_store import SupabaseCustodyStore  # noqa: E402

SEASON = 2026
MIN_RFC3161 = 2
REQUIRED_RECEIPT_KEYS = ("authority", "response", "request")


def _store(store: Any) -> Any:
    """Use the explicit test double or the restricted staging RPC store."""
    if store is None:
        return SupabaseCustodyStore.from_env()
    for method in ("server_time", "reserve", "require_binding"):
        if not callable(getattr(store, method, None)):
            raise tc.CustodyError("STORE_INVALID", f"store lacks callable {method}")
    return store


def _write_exclusive(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        import os
        os.fsync(handle.fileno())


def _validate_receipts(receipts: Any) -> List[Dict[str, str]]:
    if not isinstance(receipts, list) or len(receipts) < MIN_RFC3161:
        raise tc.CustodyError(
            "RECEIPT_MISSING", f"at least {MIN_RFC3161} distinct RFC 3161 receipts are required"
        )
    seen = set()
    normalized: List[Dict[str, str]] = []
    for item in receipts:
        if not isinstance(item, dict):
            raise tc.CustodyError("RECEIPT_INVALID", "each RFC 3161 receipt must be an object")
        if set(item) != set(REQUIRED_RECEIPT_KEYS):
            missing = sorted(set(REQUIRED_RECEIPT_KEYS) - set(item))
            extra = sorted(set(item) - set(REQUIRED_RECEIPT_KEYS))
            raise tc.CustodyError(
                "RECEIPT_INVALID", f"receipt keys differ; missing={missing} extra={extra}"
            )
        for key in REQUIRED_RECEIPT_KEYS:
            if not isinstance(item[key], str) or not item[key].strip():
                raise tc.CustodyError("RECEIPT_INVALID", f"receipt {key} must be a nonblank string")
        authority = item["authority"].strip()
        if authority in seen:
            raise tc.CustodyError("RECEIPT_DUPLICATE_AUTHORITY", f"duplicate RFC 3161 authority: {authority}")
        seen.add(authority)
        normalized.append({
            "authority": authority,
            "response": item["response"].strip(),
            "request": item["request"].strip(),
        })
    return normalized


def _binding_and_fields(directory: Path, week: int, commit: str) -> tuple[Path, Dict[str, Any], str, Dict[str, Any]]:
    binding_path = directory / "binding.json"
    if not binding_path.is_file():
        raise tc.CustodyError("BINDING_MISSING", f"binding file is missing: {binding_path}")
    binding = tc.load_binding(binding_path)
    if int(binding["week"]) != week:
        raise tc.CustodyError("BINDING_MISMATCH", "binding week differs from the requested week")
    if binding["season"] != SEASON:
        raise tc.CustodyError("BINDING_MISMATCH", "binding season differs from 2026")
    if binding["rehearsal"]:
        raise tc.CustodyError("REHEARSAL_BINDING", "rehearsal binding is rejected by the integrated gate")
    binding_sha = tc.sha256_file(binding_path)
    fields = first_lock.reservation_fields(binding, binding_sha, commit)
    return binding_path, binding, binding_sha, fields


def lock(directory: Path, repo: Path, commit: str, collector: str, reviewer: str,
         model_b: Path, model_b_commit: str, *, week: int = 16,
         store: Any = None) -> Dict[str, Any]:
    """Atomically reserve first lock, then write lock, handoff and binding once."""
    directory = Path(directory)
    repo = Path(repo)
    model_b = Path(model_b)
    if type(week) is not int or not 16 <= week <= 18:
        raise tc.CustodyError("INVALID_WEEK", "week must be 16, 17 or 18")
    lock_path = directory / f"pilot-{week}.json"
    handoff_path = directory / "handoff.json"
    binding_path = directory / "binding.json"
    existing = [
        str(p) for p in (
            lock_path, handoff_path, binding_path,
            directory / f"grade-{week}.json", directory / "missing-week.json",
        ) if p.exists()
    ]
    if existing:
        raise tc.CustodyError("DUPLICATE_OPERATION", f"refusing to overwrite existing files: {existing}")

    custody_store = _store(store)
    server_time = custody_store.server_time()
    server_now = tc.parse_utc(server_time, "server_time")

    built = pilot.build_pilot_lock(directory, repo, commit, collector, reviewer, week, now=server_now)

    with tempfile.TemporaryDirectory(prefix="pareto32-first-lock-") as tmp:
        staging = Path(tmp)
        staged_lock = staging / lock_path.name
        staged_handoff = staging / handoff_path.name
        _write_exclusive(staged_lock, built["lock_bytes"])
        _write_exclusive(staged_handoff, built["handoff_bytes"])
        binding = tc.make_binding(
            built["handoff"], lock_path=staged_lock, model_b_path=model_b,
            model_b_commit=model_b_commit, rehearsal=False,
        )
        binding_bytes = tc.binding_bytes(binding)
        binding_path_staged = staging / "binding.json"
        _write_exclusive(binding_path_staged, binding_bytes)
        binding_sha = tc.sha256_file(binding_path_staged)
        tc.verify_binding_materials(
            binding, handoff=built["handoff"], lock_path=staged_lock,
            model_b_path=model_b, manifest_path=built["manifest_path"],
            snapshot_dir=built["snapshot_dir"], now=server_now,
        )
        fields = first_lock.reservation_fields(binding, binding_sha, commit)
        record = custody_store.reserve(**fields)

        # Only the first transaction that inserted the unique season/week row
        # reaches this point. Reserve is permanent; failures after this point
        # consume the week and never release or overwrite the reservation.
        _write_exclusive(lock_path, built["lock_bytes"])
        _write_exclusive(handoff_path, built["handoff_bytes"])
        _write_exclusive(binding_path, binding_bytes)
        if tc.sha256_file(lock_path) != built["handoff"]["lock_sha256"]:
            raise tc.CustodyError("WRITE_MISMATCH", "written lock hash differs from handoff")
        if tc.sha256_file(binding_path) != binding_sha:
            raise tc.CustodyError("WRITE_MISMATCH", "written binding hash differs from reservation")

    return {
        "status": "LOCKED",
        "season": SEASON,
        "week": week,
        "locked": binding["locked"],
        "cutoff": binding["cutoff"],
        "lock_file": str(lock_path),
        "handoff_file": str(handoff_path),
        "binding_file": str(binding_path),
        "lock_sha256": binding["lock_sha256"],
        "canonical_digest": binding["canonical_digest"],
        "binding_sha256": binding_sha,
        "execution_commit": commit,
        "model_b_commit": model_b_commit,
        "model_b_sha256": binding["model_b_sha256"],
        "source_manifest_sha256": binding["source_manifest_sha256"],
        "snapshot_bundle_sha256": binding["snapshot_bundle_sha256"],
        "attempt_id": fields["attempt_id"],
        "reservation": record,
    }


def _verify_internal(directory: Path, repo: Path, commit: str, model_b: Path,
                     receipts: List[Dict[str, Any]], reviewer_repo: str,
                     reviewer_commit: str, reviewer_path: str, reviewer: str,
                     *, week: int, store: Any, phase: str,
                     api_base: str, token: Optional[str],
                     trust_dir: Optional[Path], trust_overrides: Optional[Dict[str, Dict[str, Any]]]) -> Dict[str, Any]:
    directory = Path(directory)
    repo = Path(repo)
    model_b = Path(model_b)
    if type(week) is not int or not 16 <= week <= 18:
        raise tc.CustodyError("INVALID_WEEK", "week must be 16, 17 or 18")
    if phase not in ("VERIFY", "GRADE"):
        raise tc.CustodyError("INVALID_PHASE", "phase must be VERIFY or GRADE")
    if (directory / "missing-week.json").exists():
        raise tc.CustodyError("MISSING_WEEK", "missing week cannot be certified")
    if phase == "GRADE" and (directory / f"grade-{week}.json").exists():
        raise tc.CustodyError("DUPLICATE_GRADE", "grade file already exists; refusing duplicate grade")

    binding_path, binding, binding_sha, fields = _binding_and_fields(directory, week, commit)
    custody_store = _store(store)
    record = custody_store.require_binding(**fields, phase=phase)
    server_now = tc.parse_utc(record["server_now"], "server_now")
    if record.get("phase") != phase:
        raise tc.CustodyError("STORE_RESPONSE_INVALID", "reservation phase differs from requested phase")

    lock_doc, handoff, bundle = pilot.verify_local_bundle(directory, week, commit, server_now, repo)
    if handoff.get("reviewer") != reviewer:
        raise tc.CustodyError("REVIEWER_MISMATCH", "handoff reviewer differs from the requested reviewer")
    receipt_list = _validate_receipts(receipts)

    timestamp = tc.verify_timestamp_bundle(
        binding_path,
        rfc3161=receipt_list,
        require_rfc3161=MIN_RFC3161,
        require_ots=False,
        allow_rehearsal=False,
        trust_dir=trust_dir,
        trust_overrides=trust_overrides,
        now=server_now,
        handoff=handoff,
        lock_path=directory / f"pilot-{week}.json",
        model_b_path=model_b,
        manifest_path=directory / "source_snapshot_manifest.csv",
        snapshot_dir=directory / "source_snapshots",
    )
    if timestamp.get("status") != "TIMESTAMP_CUSTODY_VERIFIED":
        raise tc.CustodyError("TIMESTAMP_POLICY", "timestamp verification did not return TIMESTAMP_CUSTODY_VERIFIED")
    verified_authorities = {item["authority"] for item in timestamp.get("rfc3161", [])}
    if len(verified_authorities) < MIN_RFC3161 or verified_authorities != {r["authority"] for r in receipt_list}:
        raise tc.CustodyError("TIMESTAMP_POLICY", "dual distinct RFC 3161 authority verification is required")

    review = pilot.verify_receipt_pilot(
        directory, repo, week, commit, reviewer_repo, reviewer_commit, reviewer_path,
        reviewer, now=server_now, api_base=api_base, token=token,
    )
    if review.get("status") != "INDEPENDENT_RECEIPT_VERIFIED":
        raise tc.CustodyError("REVIEWER_POLICY", "independent reviewer receipt was not verified")

    return {
        "status": "INTEGRATED_VERIFIED",
        "season": SEASON,
        "week": week,
        "phase": phase,
        "binding_sha256": binding_sha,
        "attempt_id": fields["attempt_id"],
        "server_now": record["server_now"],
        "reservation": record,
        "bundle": bundle,
        "binding": binding,
        "lock": lock_doc,
        "handoff": handoff,
        "timestamp": timestamp,
        "review": review,
    }


def verify(directory: Path, repo: Path, commit: str, model_b: Path,
           receipts: List[Dict[str, Any]], reviewer_repo: str,
           reviewer_commit: str, reviewer_path: str, reviewer: str, *,
           week: int = 16, store: Any = None, api_base: str = "https://api.github.com",
           token: Optional[str] = None, trust_dir: Optional[Path] = None,
           trust_overrides: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    result = _verify_internal(
        directory, repo, commit, model_b, receipts, reviewer_repo, reviewer_commit,
        reviewer_path, reviewer, week=week, store=store, phase="VERIFY",
        api_base=api_base, token=token, trust_dir=trust_dir, trust_overrides=trust_overrides,
    )
    return {key: value for key, value in result.items() if key not in ("lock", "handoff", "binding")}


def grade(directory: Path, repo: Path, commit: str, model_b: Path,
          receipts: List[Dict[str, Any]], reviewer_repo: str,
          reviewer_commit: str, reviewer_path: str, reviewer: str, finals: Path, *,
          week: int = 16, store: Any = None, api_base: str = "https://api.github.com",
          token: Optional[str] = None, trust_dir: Optional[Path] = None,
          trust_overrides: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    result = _verify_internal(
        directory, repo, commit, model_b, receipts, reviewer_repo, reviewer_commit,
        reviewer_path, reviewer, week=week, store=store, phase="GRADE",
        api_base=api_base, token=token, trust_dir=trust_dir, trust_overrides=trust_overrides,
    )
    directory = Path(directory)
    server_now = tc.parse_utc(result["server_now"], "server_now")
    grade_path = directory / f"grade-{week}.json"
    if grade_path.exists():
        raise tc.CustodyError("DUPLICATE_GRADE", "grade file already exists; refusing duplicate grade")
    finals_path = Path(finals)
    if not finals_path.is_file():
        raise pilot.CustodyError("finals file is missing")
    finals_doc = pilot.load_json_unique(finals_path, "finals")
    if not isinstance(finals_doc, dict):
        raise pilot.CustodyError("finals must be an object")
    # Tighten the final gap: the exact bytes on disk must still match the
    # reservation and the lock object that trial.grade will hash.
    lock_path = directory / f"pilot-{week}.json"
    binding_path = directory / "binding.json"
    if tc.sha256_file(binding_path) != result["binding_sha256"]:
        raise tc.CustodyError("BINDING_TAMPERED", "binding changed before grading")
    if tc.sha256_file(lock_path) != result["handoff"]["lock_sha256"]:
        raise tc.CustodyError("LOCK_REPLACED_OR_TAMPERED", "lock changed before grading")
    # Close the verify-to-grade TOCTOU window: re-read and re-verify Model B,
    # the lock/handoff/binding, and the full source manifest + snapshot bundle
    # immediately before trial.grade. The grade file is created exclusively.
    binding_now = tc.load_binding(binding_path)
    tc.verify_binding_materials(
        binding_now, handoff=result["handoff"], lock_path=lock_path,
        model_b_path=model_b, manifest_path=directory / "source_snapshot_manifest.csv",
        snapshot_dir=directory / "source_snapshots", now=server_now,
    )
    graded = trial.grade(result["lock"], result["review"]["receipt_for_trial"], finals_doc, server_now)
    try:
        trial.write_once(grade_path, graded)
    except FileExistsError as exc:
        raise tc.CustodyError("DUPLICATE_GRADE", "grade file already exists; refusing duplicate grade") from exc
    return {
        "status": "GRADED",
        "season": SEASON,
        "week": week,
        "grade_file": str(grade_path),
        "grade": graded,
        "binding_sha256": result["binding_sha256"],
        "attempt_id": result["attempt_id"],
        "server_now": result["server_now"],
        "reservation": result["reservation"],
        "timestamp": result["timestamp"],
        "review": result["review"],
        "source_manifest_sha256": result["handoff"]["source_manifest_sha256"],
        "snapshot_bundle_sha256": result["handoff"]["snapshot_bundle_sha256"],
    }
