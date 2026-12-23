"""Safe multi-file ATS 4.0 publication and interrupted-archive recovery.

The archive publication uses several immutable files: Path shadow, lock,
archive manifest record and timestamp bundle. A crash after any file can leave
a detectable partial publication. Recovery only completes missing files whose
expected bytes match the frozen inputs; it never overwrites an existing frozen
file. Any mismatch fails closed and leaves the frozen bytes untouched.
"""
from __future__ import annotations

import json
import os
import secrets
import tempfile
import uuid
from pathlib import Path

from ats34 import archive as a34_archive
from ats36 import binding as b36
from ats36 import custody
from ats36 import reservation as resmod
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import commitment_proof, crypto
from ats40 import protocol as p40
from ats40 import reservations, trusted_time
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

ZERO_HASH = "0" * 64
JOURNAL_VERSION = "ats40-recovery-journal-2.0"
COMMITMENT_VERSION = reservations.COMMITMENT_VERSION


class RecoveryError(ValueError):
    """Raised when safe interrupted publication recovery fails closed."""


def _canon_sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _require(condition, message):
    if not condition:
        raise RecoveryError(str(message))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise RecoveryError(label + ": " + str(exc)) from exc


def _is_synthetic(payload):
    return (payload.get("synthetic_only") is True or
            payload.get("synthetic_rehearsal") is True)


def build_commitment(kind, *, destination_root, artifacts, reservation, receipts,
                     anchors, payload, publication_time_utc, cutoff_utc,
                     commitment_store, reservation_registry=None,
                     journal_id=None, schedule_games=None):
    """Build complete canonical commitment evidence without proof fields.

    The random journal identity is chosen before the commitment. Proof receipts
    are stored only outside this object, so no hash depends on its own proof.
    """
    if kind not in ("primary", "path"):
        raise RecoveryError("commitment kind must be primary or path")
    if journal_id is None:
        journal_id = secrets.token_hex(32)
    if not isinstance(journal_id, str) or len(journal_id) != 64 or \
            any(c not in "0123456789abcdef" for c in journal_id):
        raise RecoveryError("commitment journal_id must be lowercase 64-character hex")
    pub_dt = _strict_parse(publication_time_utc, "publication_time_utc")
    cut_dt = _strict_parse(cutoff_utc, "cutoff_utc")
    locked_dt = _strict_parse(payload.get("locked_at_utc"), "locked_at_utc")
    if not (locked_dt <= pub_dt < cut_dt):
        raise RecoveryError(
            "commitment publication time must be at/after locked_at and strictly before cutoff")
    season, week = int(payload["season"]), int(payload["week"])
    if kind == "primary":
        lock_sha = artifacts.get("lock_sha256")
        shadow_sha = artifacts.get("shadow_sha256")
        archive_sha = None
    else:
        archive_doc = artifacts.get("record", {}).get("archive", {})
        lock_sha = None
        shadow_sha = archive_doc.get("path_shadow_sha256")
        archive_sha = artifacts.get("archive_sha256")
    receipt_list = receipts if isinstance(receipts, list) else []
    gen_times = []
    response_digests = []
    for rec in receipt_list:
        if isinstance(rec, dict) and isinstance(rec.get("gen_time_utc"), str):
            _strict_parse(rec["gen_time_utc"], "receipt.gen_time_utc")
            gen_times.append(rec["gen_time_utc"])
        if isinstance(rec, dict) and isinstance(rec.get("response_sha256"), str):
            response_digests.append(rec["response_sha256"])
    store_spec = commitment_store if isinstance(commitment_store, dict) else {}
    store_type = store_spec.get("type")
    if store_type == "git-ref-remote":
        pinned_remote = reservations.normalize_remote(store_spec.get("remote"))
        ref_prefix = (store_spec.get("ref_prefix") or
                      "refs/ats40-recovery-commitments").rstrip("/")
        commitment_ref = f"{ref_prefix}/{season}/week-{week:02d}/{kind}"
    elif store_type == "local-file-synthetic":
        pinned_remote = None
        commitment_ref = None
    else:
        raise RecoveryError("commitment store destination type unsupported")
    reserv = reservation if isinstance(reservation, dict) else {}
    reservation_identity = {
        "season": season,
        "week": week,
        "holder": reserv.get("holder"),
        "lock_sha256": reserv.get("lock_sha256"),
        "reserved_at_utc": reserv.get("reserved_at_utc"),
        "reservation_sha256": reserv.get("reservation_sha256"),
    }
    manifest_doc = artifacts.get("manifest")
    if manifest_doc is None:
        manifest_sha = _canon_sha(None)
    else:
        manifest_sha = _canon_sha(manifest_doc)
    schedule_hash = _canon_sha(schedule_games)
    body = dict(
        version=COMMITMENT_VERSION,
        journal_id=journal_id,
        kind=kind,
        season=season,
        week=week,
        destination_root=reservations.normalize_destination(destination_root),
        locked_at_utc=zulu(locked_dt),
        cutoff_utc=zulu(cut_dt),
        publication_time_utc=zulu(pub_dt),
        manifest_sha256=manifest_sha,
        lock_sha256=lock_sha,
        path_shadow_sha256=shadow_sha,
        archive_sha256=archive_sha,
        binding_sha256=artifacts.get("binding_sha256"),
        bundle_sha256=artifacts.get("bundle_sha256"),
        reservation_sha256=reserv.get("reservation_sha256"),
        reservation_identity_sha256=_canon_sha(reservation_identity),
        receipts_sha256=_canon_sha(receipt_list),
        prediction_receipt_response_sha256s=sorted(response_digests),
        anchors_sha256=_canon_sha(anchors),
        receipt_gen_times_utc=sorted(gen_times),
        commitment_store_sha256=_canon_sha(store_spec),
        pinned_remote_destination=pinned_remote,
        commitment_ref=commitment_ref,
        reservation_registry_sha256=_canon_sha(reservation_registry or {}),
        schedule_games_sha256=schedule_hash,
    )
    body["commitment_sha256"] = _canon_sha(body)
    return body


def build_primary_artifacts(payload, manifest, path_shadow, receipts, anchors,
                            reservation, custody_summary, claims,
                            publication_time_utc, cutoff_utc, schedule_games,
                            prepared=None):
    """Build the exact expected primary publication bytes and digest links."""
    try:
        a34_archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                     schedule_games=schedule_games)
    except ValueError as exc:
        raise RecoveryError("lock payload validation failed: " + str(exc)) from exc
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise RecoveryError("must not lock 2027 or later")
    try:
        custody._check_manifest(manifest, payload, evidence_store=None)
        custody.validate_path_shadow(path_shadow, payload)
    except custody.CustodyError as exc:
        raise RecoveryError("archive component validation failed: " + str(exc)) from exc
    pub_dt = _strict_parse(publication_time_utc, "publication_time_utc")
    locked_dt = _strict_parse(payload["locked_at_utc"], "locked_at_utc")
    cut_dt = _strict_parse(cutoff_utc, "cutoff_utc")
    if not (locked_dt <= pub_dt < cut_dt):
        raise RecoveryError(
            "publication time must be at/after locked_at_utc and strictly before cutoff")
    lock_bytes = h38.canonical_json_bytes(payload) + b"\n"
    lock_sha = h38.sha256_bytes(lock_bytes)
    shadow_bytes = b36.path_shadow_bytes(path_shadow)
    shadow_sha = h38.sha256_bytes(shadow_bytes)
    binding, binding_sha = archive40.build_binding(
        payload, manifest, shadow_sha, b36.model_versions())
    if prepared is not None:
        if (prepared.get("lock_sha256") != lock_sha or
                prepared.get("path_shadow_sha256") != shadow_sha or
                prepared.get("binding_sha256") != binding_sha or
                prepared.get("binding") != binding):
            raise RecoveryError("prepared binding does not match current components")
    if reservation is not None:
        try:
            resmod.validate_record(reservation, season, week)
        except resmod.ReservationError as exc:
            raise RecoveryError("reservation invalid: " + str(exc)) from exc
        if reservation.get("lock_sha256") != lock_sha:
            raise RecoveryError("reservation lock digest does not match lock")
    bundle = dict(
        version=p40.SECONDARY_BUNDLE_VERSION,
        season=season, week=week,
        lock_path=custody._lock_rel(season, week),
        path_shadow_path=custody._shadow_rel(season, week),
        lock_sha256=lock_sha,
        path_shadow_sha256=shadow_sha,
        locked_at_utc=payload["locked_at_utc"],
        cutoff_utc=payload["cutoff_utc"],
        published_at_utc=zulu(pub_dt),
        binding=binding,
        binding_sha256=binding_sha,
        evidence_manifest=manifest,
        receipts=receipts,
        custody=custody_summary,
        reservation=reservation,
        independent_timestamp_proof=True,
        independent_human_evidence_review=claims["independent_human_evidence_review"],
        human_evidence_review_status=claims["human_evidence_review_status"],
        note=("TSA receipts bind the complete prediction archive, evidence manifest, "
              "model versions, game IDs, market snapshot, feature/schedule digests "
              "and Path research-shadow digest. Independent timestamp proof only; "
              "not independent human evidence review."),
    )
    bundle["bundle_sha256"] = _canon_sha(bundle)
    bundle_text = h38.canonical_json_bytes(bundle).decode("utf-8") + "\n"
    return {
        "season": season, "week": week, "payload": payload,
        "manifest": manifest, "path_shadow": path_shadow,
        "receipts": receipts, "anchors": anchors,
        "reservation": reservation, "claims": claims,
        "lock_bytes": lock_bytes, "lock_sha256": lock_sha,
        "shadow_bytes": shadow_bytes, "shadow_sha256": shadow_sha,
        "binding": binding, "binding_sha256": binding_sha,
        "bundle": bundle, "bundle_text": bundle_text,
        "bundle_sha256": bundle["bundle_sha256"],
        "publication_time_utc": zulu(pub_dt),
        "lock_rel": custody._lock_rel(season, week),
        "shadow_rel": custody._shadow_rel(season, week),
        "timestamp_rel": custody._ts_rel(season, week),
    }


def _read_manifest_lines(root):
    path = Path(root) / "archive_manifest.jsonl"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return []
    return text.splitlines()


def _manifest_state(root):
    lines = _read_manifest_lines(root)
    if not lines:
        return [], ZERO_HASH, 0
    try:
        chain = archive40.verify_archive_manifest_chain(lines)
    except archive40.ArchiveVerificationError as exc:
        raise RecoveryError("existing archive manifest is invalid: " + str(exc)) from exc
    return chain["records"], chain["head_sha256"], chain["record_count"]


def _manifest_record_for(root, payload, lock_sha256):
    season, week = int(payload["season"]), int(payload["week"])
    records, prev, count = _manifest_state(root)
    matches = [r for r in records
               if (r.get("season"), r.get("week")) == (season, week)]
    if matches:
        rec = matches[0]
        if rec.get("lock_sha256") != lock_sha256:
            raise RecoveryError("existing manifest record lock digest mismatch")
        return rec, False
    rec = dict(
        seq=count + 1,
        season=season, week=week,
        lock_path=custody._lock_rel(season, week),
        lock_sha256=lock_sha256,
        locked_at_utc=payload["locked_at_utc"],
        prev_record_sha256=prev,
    )
    rec["record_sha256"] = _canon_sha(rec)
    return rec, True


def _append_manifest_record(root, rec):
    manifest_path = Path(root) / "archive_manifest.jsonl"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n"
    with manifest_path.open("a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
        os.fsync(f.fileno())


def _hook(fault_hook, stage):
    if fault_hook is not None:
        fault_hook(stage)


def _write_new_exact(path, data, error_cls):
    try:
        custody._write_new(path, data)
    except custody.DuplicateCustodiedLockError as exc:
        raise error_cls(str(exc)) from exc
    except Exception as exc:
        if type(exc).__name__ == "DuplicateCustodiedLockError":
            raise error_cls(str(exc)) from exc
        raise


def _write_lock_new_staged(root, payload, lock_bytes, lock_sha, cutoff_utc,
                           schedule_games, fault_hook=None):
    """Write lock then manifest record with injectable crash stages."""
    root = Path(root)
    season, week = int(payload["season"]), int(payload["week"])
    lock_path = root / custody._lock_rel(season, week)
    try:
        a34_archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                     schedule_games=schedule_games)
    except ValueError as exc:
        raise RecoveryError("lock payload validation failed: " + str(exc)) from exc
    try:
        rec, needs_append = _manifest_record_for(root, payload, lock_sha)
        _require(needs_append,
                 "manifest already contains target week; refusing duplicate lock")
    except RecoveryError:
        raise
    if lock_path.exists():
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; first lock is immutable: " + str(lock_path))
    custody._write_new(lock_path, lock_bytes.decode("utf-8"))
    if h38.sha256_bytes(lock_path.read_bytes()) != lock_sha:
        raise RecoveryError("written lock digest differs from prepared digest")
    _hook(fault_hook, "after_lock_before_manifest")
    _append_manifest_record(root, rec)
    _hook(fault_hook, "after_manifest")
    return lock_path, rec


def write_new_primary(root, artifacts, cutoff_utc, schedule_games,
                      fault_hook=None):
    """Exclusive first publication of all primary immutable files."""
    root = Path(root)
    season, week = artifacts["season"], artifacts["week"]
    lock_path = root / artifacts["lock_rel"]
    shadow_path = root / artifacts["shadow_rel"]
    ts_path = root / artifacts["timestamp_rel"]
    existing = custody._duplicate_exists(root, season, week)
    if existing is not None:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    root.mkdir(parents=True, exist_ok=True)
    _hook(fault_hook, "before_shadow")
    custody._write_new(shadow_path, artifacts["shadow_bytes"].decode("utf-8"))
    _hook(fault_hook, "after_shadow")
    _write_lock_new_staged(
        root, artifacts["payload"], artifacts["lock_bytes"],
        artifacts["lock_sha256"], cutoff_utc, schedule_games, fault_hook)
    _hook(fault_hook, "before_timestamps")
    custody._write_new(ts_path, artifacts["bundle_text"])
    _hook(fault_hook, "after_timestamps")
    return {
        "lock_path": str(lock_path),
        "path_shadow_path": str(shadow_path),
        "timestamps_path": str(ts_path),
        "lock_sha256": artifacts["lock_sha256"],
        "path_shadow_sha256": artifacts["shadow_sha256"],
        "binding_sha256": artifacts["binding_sha256"],
        "bundle_sha256": artifacts["bundle_sha256"],
        "published_at_utc": artifacts["publication_time_utc"],
    }


def _safe_existing_bytes(path):
    path = Path(path)
    if not path.exists():
        return None
    return path.read_bytes()


def _validate_existing_equals(path, expected_bytes, label):
    raw = _safe_existing_bytes(path)
    if raw is not None and raw != expected_bytes:
        raise RecoveryError(
            "existing frozen " + label + " differs from expected bytes; refusing overwrite")
    return raw


def recover_primary(root, artifacts, cutoff_utc, schedule_games, *,
                    anchors, official=False, evidence_store=None,
                    root_pems=None, fault_hook=None, check_complete=True):
    """Complete a partial primary publication without overwriting frozen files."""
    root = Path(root)
    season, week = artifacts["season"], artifacts["week"]
    lock_path = root / artifacts["lock_rel"]
    shadow_path = root / artifacts["shadow_rel"]
    ts_path = root / artifacts["timestamp_rel"]
    actions = []
    if not root.exists():
        root.mkdir(parents=True, exist_ok=True)
    _validate_existing_equals(shadow_path, artifacts["shadow_bytes"], "Path shadow")
    _validate_existing_equals(lock_path, artifacts["lock_bytes"], "lock")
    _validate_existing_equals(
        ts_path, artifacts["bundle_text"].encode("utf-8"), "timestamp bundle")
    # Existing manifest prefix must stay byte-identical. New record is append-only.
    manifest_path = root / "archive_manifest.jsonl"
    manifest_prefix = manifest_path.read_bytes() if manifest_path.exists() else b""
    rec, needs_append = _manifest_record_for(
        root, artifacts["payload"], artifacts["lock_sha256"])
    if lock_path.exists() and needs_append is False:
        existing_record = rec
    elif lock_path.exists() and needs_append:
        existing_record = None
    else:
        existing_record = rec if not needs_append else None
    if ts_path.exists() and (not lock_path.exists() or not shadow_path.exists() or
                             needs_append):
        raise RecoveryError(
            "orphan timestamp bundle exists without complete lock/shadow/manifest; "
            "refusing overwrite")
    # Complete existing publication: verify and return untouched.
    if (check_complete and lock_path.exists() and shadow_path.exists() and
            ts_path.exists() and not needs_append):
        verification = archive40.verify_archive_root(
            root, anchors, season=season, week=week,
            expected_digest=artifacts["lock_sha256"],
            evidence_store=evidence_store, root_pems=root_pems,
            now_utc=artifacts["publication_time_utc"],
            allow_synthetic=not official, require_reservation=True)
        return {
            "status": "already_complete",
            "actions": [],
            "frozen_files_unchanged": True,
            "lock_sha256": artifacts["lock_sha256"],
            "bundle_sha256": verification["lock"]["bundle_sha256"],
            "verification": verification,
        }
    if not shadow_path.exists():
        custody._write_new(shadow_path, artifacts["shadow_bytes"].decode("utf-8"))
        actions.append("write_path_shadow")
    _hook(fault_hook, "recovery_after_shadow")
    if not lock_path.exists():
        _write_lock_new_staged(
            root, artifacts["payload"], artifacts["lock_bytes"],
            artifacts["lock_sha256"], cutoff_utc, schedule_games, fault_hook)
        actions.append("write_lock")
        actions.append("append_manifest_record")
    elif needs_append:
        _append_manifest_record(root, rec)
        actions.append("append_missing_manifest_record")
    _hook(fault_hook, "recovery_after_manifest")
    if not ts_path.exists():
        custody._write_new(ts_path, artifacts["bundle_text"])
        actions.append("write_timestamp_bundle")
    _hook(fault_hook, "recovery_after_timestamps")
    # Existing frozen bytes and manifest prefix must be unchanged.
    if manifest_path.exists() and not manifest_path.read_bytes().startswith(manifest_prefix):
        raise RecoveryError("recovery changed existing archive manifest bytes")
    verification = archive40.verify_archive_root(
        root, anchors, season=season, week=week,
        expected_digest=artifacts["lock_sha256"],
        evidence_store=evidence_store, root_pems=root_pems,
        now_utc=artifacts["publication_time_utc"],
        allow_synthetic=not official, require_reservation=True)
    return {
        "status": "recovered",
        "actions": actions,
        "frozen_files_preserved": True,
        "frozen_manifest_prefix_preserved": True,
        "lock_sha256": artifacts["lock_sha256"],
        "bundle_sha256": verification["lock"]["bundle_sha256"],
        "verification": verification,
    }


def build_path_artifacts(path_shadow, payload, manifest, receipts, anchors,
                         reservation, custody_summary, claims,
                         publication_time_utc, cutoff_utc, warning=None,
                         prepared=None):
    """Build exact expected separate Path archive record and bundle bytes."""
    pub_dt = _strict_parse(publication_time_utc, "publication_time_utc")
    locked_dt = _strict_parse(payload.get("locked_at_utc"), "locked_at_utc")
    cut_dt = _strict_parse(cutoff_utc, "cutoff_utc")
    if not (locked_dt <= pub_dt < cut_dt):
        raise RecoveryError(
            "Path publication time must be at/after locked_at and before cutoff")
    synthetic = _is_synthetic(payload)
    try:
        record = pa.build_path_record(
            path_shadow, payload, manifest, synthetic_only=synthetic,
            warning=warning if warning is not None else pa.WARNING)
    except (pa.PathArchiveError, ValueError) as exc:
        raise RecoveryError("Path archive record failed: " + str(exc)) from exc
    if prepared is not None:
        if (prepared.get("archive_sha256") != record["archive_sha256"] or
                prepared.get("binding_sha256") != record["binding_sha256"]):
            raise RecoveryError("prepared Path digest does not match current record")
    if reservation is not None:
        try:
            resmod.validate_record(reservation, record["archive"]["season"],
                                   record["archive"]["week"])
        except resmod.ReservationError as exc:
            raise RecoveryError("Path reservation invalid: " + str(exc)) from exc
        if reservation.get("lock_sha256") != record["binding_sha256"]:
            raise RecoveryError("Path reservation digest does not match binding")
    season, week = int(payload["season"]), int(payload["week"])
    bundle = dict(
        version=p40.PATH_BUNDLE_VERSION,
        purpose=p40.PATH_TIMESTAMP_PURPOSE,
        season=season, week=week,
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        written_at_utc=zulu(pub_dt),
        published_at_utc=zulu(pub_dt),
        receipts=receipts,
        custody=custody_summary,
        attempts=claims.get("attempts", []) if isinstance(claims, dict) else [],
        failed_authorities=(claims.get("failed_authorities", [])
                            if isinstance(claims, dict) else []),
        reservation=reservation,
        anchors=anchors,
        independent_timestamp_proof=True,
        independent_human_evidence_review=claims["independent_human_evidence_review"],
        human_evidence_review_status=claims["human_evidence_review_status"],
        no_bet=p40.NO_BET,
        note=("Separate Path research archive custody. Path is not graded and the "
              "original 2027 validation protocol is preserved."),
    )
    bundle["bundle_sha256"] = pa._bundle_digest(bundle)
    record_text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    bundle_text = json.dumps(bundle, indent=2, sort_keys=True) + "\n"
    return {
        "season": season, "week": week,
        "payload": payload, "manifest": manifest,
        "record": record, "bundle": bundle,
        "record_text": record_text, "bundle_text": bundle_text,
        "archive_sha256": record["archive_sha256"],
        "binding_sha256": record["binding_sha256"],
        "bundle_sha256": bundle["bundle_sha256"],
        "publication_time_utc": zulu(pub_dt),
        "archive_rel": f"{season}/week-{week:02d}/path_archive.json",
        "timestamp_rel": f"{season}/week-{week:02d}/timestamps.json",
    }


def write_new_path(root, artifacts, fault_hook=None):
    """Exclusive first publication of separate Path archive files."""
    root = Path(root)
    archive_path = root / artifacts["archive_rel"]
    ts_path = root / artifacts["timestamp_rel"]
    if archive_path.exists() or ts_path.exists():
        raise pa.DuplicatePathArchiveError(
            "duplicate Path archive rejected; first files are immutable")
    _hook(fault_hook, "path_before_archive")
    pa._write_new(archive_path, artifacts["record_text"])
    _hook(fault_hook, "path_after_archive_before_bundle")
    pa._write_new(ts_path, artifacts["bundle_text"])
    _hook(fault_hook, "path_after_bundle")
    return {
        "archive_path": str(archive_path),
        "timestamps_path": str(ts_path),
        "archive_sha256": artifacts["archive_sha256"],
        "binding_sha256": artifacts["binding_sha256"],
        "bundle_sha256": artifacts["bundle_sha256"],
        "published_at_utc": artifacts["publication_time_utc"],
    }


def recover_path(path_archive_root, artifacts, *, anchors, official=False,
                 store_root=None, root_pems=None, now_utc=None,
                 fault_hook=None):
    """Complete a partial Path archive without overwriting frozen records."""
    root = Path(path_archive_root)
    root.mkdir(parents=True, exist_ok=True)
    archive_path = root / artifacts["archive_rel"]
    ts_path = root / artifacts["timestamp_rel"]
    expected_record = artifacts["record_text"].encode("utf-8")
    _validate_existing_equals(archive_path, expected_record, "Path archive record")
    _validate_existing_equals(
        ts_path, artifacts["bundle_text"].encode("utf-8"), "Path timestamp bundle")
    if ts_path.exists() and not archive_path.exists():
        raise RecoveryError(
            "orphan Path timestamp bundle exists without archive record; refusing overwrite")
    if archive_path.exists() and ts_path.exists():
        verification = archive40.verify_path_archive_root(
            root, anchors, season=artifacts["season"], week=artifacts["week"],
            source_payload=artifacts["record"].get("_source_payload"),
            store_root=store_root, root_pems=root_pems,
            now_utc=now_utc or artifacts["publication_time_utc"],
            require_reservation=True)
        return {
            "status": "already_complete",
            "actions": [],
            "frozen_files_unchanged": True,
            "archive_sha256": artifacts["archive_sha256"],
            "bundle_sha256": verification["timestamp_custody"]["bundle_sha256"],
            "verification": verification,
        }
    actions = []
    if not archive_path.exists():
        pa._write_new(archive_path, artifacts["record_text"])
        actions.append("write_path_archive_record")
    _hook(fault_hook, "path_recovery_after_archive")
    if not ts_path.exists():
        pa._write_new(ts_path, artifacts["bundle_text"])
        actions.append("write_path_timestamp_bundle")
    _hook(fault_hook, "path_recovery_after_bundle")
    verification = archive40.verify_path_archive_root(
        root, anchors, season=artifacts["season"], week=artifacts["week"],
        source_payload=None, store_root=store_root, root_pems=root_pems,
        now_utc=now_utc or artifacts["publication_time_utc"],
        require_reservation=True)
    return {
        "status": "recovered",
        "actions": actions,
        "frozen_files_preserved": True,
        "archive_sha256": artifacts["archive_sha256"],
        "bundle_sha256": verification["timestamp_custody"]["bundle_sha256"],
        "verification": verification,
    }


def write_journal(path, kind, data):
    """Atomically write a recovery journal outside the archive.

    A draft journal may have no authorization proof yet. Recovery refuses any
    journal that lacks valid separately verifiable existence and remote
    acceptance custody. The proof is appended only after remote acceptance is
    observed and timestamped before cutoff.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(version=JOURNAL_VERSION, kind=kind, **data)
    if not isinstance(doc.get("commitment"), dict):
        raise RecoveryError("recovery journal commitment evidence is required")
    if not isinstance(doc.get("commitment_store"), dict):
        raise RecoveryError("recovery journal commitment destination is required")
    try:
        commit = reservations._validate_commitment(doc["commitment"])
    except reservations.CommitmentError as exc:
        raise RecoveryError("recovery journal commitment invalid: " + str(exc)) from exc
    journal_id = commit.get("journal_id")
    if "journal_id" in doc and doc["journal_id"] != journal_id:
        raise RecoveryError("recovery journal identity differs from commitment")
    doc["journal_id"] = journal_id
    if doc.get("publication_time_utc") != commit.get("publication_time_utc") or \
            doc.get("cutoff_utc") != commit.get("cutoff_utc") or \
            int(doc["payload"].get("season", -1)) != int(commit.get("season", -2)) or \
            int(doc["payload"].get("week", -1)) != int(commit.get("week", -2)):
        raise RecoveryError("recovery journal times or season/week differ from commitment")
    if doc.get("authorization") is not None and not isinstance(doc.get("authorization"), dict):
        raise RecoveryError("recovery journal authorization must be an object")
    body = {k: v for k, v in doc.items() if k != "journal_sha256"}
    doc["journal_sha256"] = _canon_sha(body)
    tmp = path.parent / (".journal-" + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            f.write(json.dumps(doc, indent=2, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    return doc


def load_journal(path):
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RecoveryError("cannot read recovery journal: " + str(exc)) from exc
    if not isinstance(doc, dict) or doc.get("version") != JOURNAL_VERSION:
        raise RecoveryError("invalid recovery journal version")
    if doc.get("kind") not in ("primary", "path"):
        raise RecoveryError("invalid recovery journal kind")
    try:
        validate_utc_fields(doc, "recovery_journal")
        validate_utc_fields(doc.get("commitment") or {}, "recovery_commitment")
    except TimestampError as exc:
        raise RecoveryError("recovery journal timestamp rejected: " + str(exc)) from exc
    body = {k: v for k, v in doc.items() if k != "journal_sha256"}
    stored = doc.get("journal_sha256")
    if not isinstance(stored, str) or stored != _canon_sha(body):
        raise RecoveryError("recovery journal tampered: journal_sha256 mismatch")
    try:
        commitment = reservations._validate_commitment(doc.get("commitment"))
    except reservations.CommitmentError as exc:
        raise RecoveryError("recovery journal commitment rejected: " + str(exc)) from exc
    journal_id = doc.get("journal_id")
    if not isinstance(journal_id, str) or len(journal_id) != 64 or \
            any(c not in "0123456789abcdef" for c in journal_id):
        raise RecoveryError("recovery journal missing valid journal_id")
    if journal_id != commitment.get("journal_id"):
        raise RecoveryError("recovery journal identity differs from commitment")
    if not isinstance(doc.get("commitment_store"), dict):
        raise RecoveryError("recovery journal commitment destination missing")
    if doc["kind"] == "primary":
        if not isinstance(doc.get("archive_root"), str) or not doc["archive_root"]:
            raise RecoveryError("primary recovery journal archive_root missing")
        for key in ("schedule_games",):
            if key not in doc:
                raise RecoveryError("primary recovery journal missing " + key)
    else:
        if not isinstance(doc.get("path_archive_root"), str) or not doc["path_archive_root"]:
            raise RecoveryError("Path recovery journal path_archive_root missing")
    for key in ("payload", "manifest", "path_shadow", "receipts", "anchors",
                "reservation", "custody", "cutoff_utc", "publication_time_utc",
                "commitment", "commitment_store", "reservation_registry"):
        if key not in doc:
            raise RecoveryError("recovery journal missing " + key)
    if doc["commitment"].get("kind") != doc["kind"]:
        raise RecoveryError("recovery journal commitment kind mismatch")
    return doc


def _fresh_recovery_time(*, clock, now_utc, label="recovery"):
    try:
        if clock is not None:
            dt = trusted_time.sample_trusted_time(clock, label)
        elif now_utc is not None:
            dt = parse_utc(now_utc)
        else:
            dt = trusted_time.system_clock()
        return parse_utc(dt)
    except (TimestampError, trusted_time.TrustedTimeError) as exc:
        raise RecoveryError(label + " trusted clock rejected: " + str(exc)) from exc


def _verify_commitment_destination(doc, *, kind, season, week, official,
                                   pinned_remote, commitment):
    spec = doc.get("commitment_store")
    if not isinstance(spec, dict):
        raise RecoveryError("uncommitted recovery journal: commitment destination missing")
    store_type = spec.get("type")
    journal_id = doc.get("journal_id")
    if store_type == "git-ref-remote":
        remote = reservations.normalize_remote(spec.get("remote"))
        if pinned_remote is None:
            raise RecoveryError(
                "recovery requires a pinned shared remote destination for remote commitment")
        try:
            pinned = reservations.normalize_remote(pinned_remote)
        except reservations.CommitmentError as exc:
            raise RecoveryError(str(exc)) from exc
        if pinned != remote:
            raise RecoveryError(
                "recovery journal shared remote destination differs from pinned remote")
        try:
            store = reservations.commitment_registry_for_spec(spec)
            record = store.read(kind, season, week)
        except reservations.CommitmentError as exc:
            raise RecoveryError("recovery commitment read failed: " + str(exc)) from exc
        if record is None:
            raise RecoveryError(
                "uncommitted recovery journal: shared remote commitment record missing")
        if (record.get("journal_id") != journal_id or
                record.get("commitment_sha256") != commitment.get("commitment_sha256") or
                record.get("commitment") != commitment):
            raise RecoveryError(
                "recovery journal commitment tampered: shared remote record mismatch")
        try:
            head = store.observed_head(kind, season, week)
        except reservations.CommitmentError as exc:
            raise RecoveryError(
                "pinned shared remote ref head read failed: " + str(exc)) from exc
        try:
            abort = store.read_abort(kind, season, week)
        except reservations.CommitmentError as exc:
            raise RecoveryError("recovery abort record rejected: " + str(exc)) from exc
        if abort is not None:
            raise RecoveryError(
                "recovery journal expired or aborted: shared remote abort marker exists")
        reg_spec = doc.get("reservation_registry") or {}
        if not isinstance(reg_spec, dict):
            raise RecoveryError("recovery journal reservation registry spec invalid")
        remote_reservation_verified = False
        if reg_spec.get("kind") == "git-ref-remote-atomic":
            try:
                reg_remote = reservations.normalize_remote(reg_spec.get("remote"))
            except reservations.CommitmentError as exc:
                raise RecoveryError(str(exc)) from exc
            if reg_remote != remote:
                raise RecoveryError(
                    "recovery journal reservation remote differs from pinned shared remote")
            try:
                reg = resmod.GitRefReservationRegistry(
                    pinned_remote,
                    ref_prefix=reg_spec.get("ref_prefix") or "refs/ats36-reservations")
                remote_record = reg.read(season, week)
            except resmod.ReservationError as exc:
                raise RecoveryError(
                    "pinned shared remote reservation read failed: " + str(exc)) from exc
            inline = doc.get("reservation") or {}
            if (remote_record is None or
                    remote_record.get("reservation_sha256") !=
                    inline.get("reservation_sha256")):
                raise RecoveryError(
                    "recovery journal reservation missing or differs on pinned shared remote")
            remote_reservation_verified = True
        elif official:
            raise RecoveryError(
                "official recovery requires a shared remote reservation registry")
        info = {
            "commitment_store_type": "git-ref-remote",
            "commitment_store_remote": remote,
            "commitment_ref": store.ref(kind, season, week),
            "abort_ref": store.abort_ref(kind, season, week),
            "commitment_record_sha256": record.get("record_sha256"),
            "pinned_shared_remote_verified": True,
            "shared_remote_reservation_verified": remote_reservation_verified,
            "synthetic_only_exemption": False,
            "committed_abort_absent": True,
        }
        return info, record, head
    if store_type == "local-file-synthetic":
        if official:
            raise RecoveryError(
                "official recovery journal requires a pinned shared remote commitment")
        try:
            store = reservations.commitment_registry_for_spec(spec)
            record = store.read(kind, season, week)
        except reservations.CommitmentError as exc:
            raise RecoveryError("recovery commitment read failed: " + str(exc)) from exc
        if record is None:
            raise RecoveryError(
                "uncommitted recovery journal: local synthetic commitment record missing")
        if (record.get("journal_id") != journal_id or
                record.get("commitment_sha256") != commitment.get("commitment_sha256") or
                record.get("commitment") != commitment):
            raise RecoveryError(
                "recovery journal commitment tampered: local commitment record mismatch")
        try:
            abort = store.read_abort(kind, season, week)
        except reservations.CommitmentError as exc:
            raise RecoveryError("recovery abort record rejected: " + str(exc)) from exc
        if abort is not None:
            raise RecoveryError(
                "recovery journal expired or aborted: local abort marker exists")
        info = {
            "commitment_store_type": "local-file-synthetic",
            "commitment_store_root": spec.get("root"),
            "commitment_record_sha256": record.get("record_sha256"),
            "pinned_shared_remote_verified": False,
            "shared_remote_reservation_verified": False,
            "synthetic_only_exemption": True,
            "committed_abort_absent": True,
        }
        return info, record, None
    raise RecoveryError("uncommitted recovery journal: unsupported commitment destination")


def recover_from_journal(journal_path, *, anchors=None, root_pems=None,
                         evidence_store=None, fault_hook=None, clock=None,
                         now_utc=None, pinned_remote=None, official=None):
    """Recover an interrupted publication from committed journal evidence."""
    doc = load_journal(journal_path)
    doc_official = doc.get("official")
    if not isinstance(doc_official, bool):
        raise RecoveryError("recovery journal official flag must be boolean")
    if official is not None and bool(official) != doc_official:
        raise RecoveryError(
            "recovery official flag mismatch: journal official=" + str(doc_official))
    official_flag = doc_official
    kind = doc["kind"]
    payload = doc["payload"]
    if official_flag:
        if _is_synthetic(payload):
            raise RecoveryError(
                "official recovery journal must not contain a synthetic payload")
    else:
        if not _is_synthetic(payload):
            raise RecoveryError(
                "non-official recovery journal requires an explicit synthetic payload")
    doc_anchors = doc.get("anchors")
    if not isinstance(doc_anchors, dict) or not doc_anchors:
        raise RecoveryError("recovery requires pinned anchors")
    anchors = doc_anchors if anchors is None else anchors
    if not isinstance(anchors, dict) or not anchors:
        raise RecoveryError("recovery requires pinned anchors")
    if _canon_sha(anchors) != _canon_sha(doc_anchors):
        raise RecoveryError("recovery anchors differ from committed journal anchors")
    pub_time = doc.get("publication_time_utc")
    if not isinstance(pub_time, str):
        raise RecoveryError("recovery journal publication_time_utc missing")
    claims = doc.get("claims") or {
        "independent_human_evidence_review": False,
        "human_evidence_review_status": "NOT_PERFORMED",
    }
    evidence_store = evidence_store or doc.get("evidence_store")
    try:
        if kind == "primary":
            artifacts = build_primary_artifacts(
                payload, doc["manifest"], doc["path_shadow"], doc["receipts"],
                anchors, doc.get("reservation"), doc.get("custody"), claims,
                pub_time, doc["cutoff_utc"], doc["schedule_games"])
            destination = doc["archive_root"]
            binding_sha = artifacts["binding_sha256"]
            purpose = p40.PRIMARY_TIMESTAMP_PURPOSE
        else:
            artifacts = build_path_artifacts(
                doc["path_shadow"], payload, doc["manifest"], doc["receipts"],
                anchors, doc.get("reservation"), doc.get("custody"), claims,
                pub_time, doc["cutoff_utc"], warning=doc.get("warning"))
            destination = doc["path_archive_root"]
            binding_sha = artifacts["binding_sha256"]
            purpose = p40.PATH_TIMESTAMP_PURPOSE
    except KeyError as exc:
        raise RecoveryError("recovery journal missing field: " + str(exc)) from exc
    commitment = doc["commitment"]
    marker = (Path(journal_path).parent /
              ("abort-failed-" + doc["journal_id"] + ".marker"))
    if marker.exists():
        raise RecoveryError(
            "recovery journal expired or aborted: durable abort failure marker exists")
    expected_commitment = build_commitment(
        kind, destination_root=destination, artifacts=artifacts,
        reservation=doc.get("reservation"), receipts=doc["receipts"],
        anchors=anchors, payload=payload, publication_time_utc=pub_time,
        cutoff_utc=doc["cutoff_utc"], commitment_store=doc["commitment_store"],
        reservation_registry=doc.get("reservation_registry"),
        journal_id=doc["journal_id"],
        schedule_games=doc.get("schedule_games") if kind == "primary" else None)
    if commitment != expected_commitment:
        raise RecoveryError(
            "recovery journal commitment mismatch or tampered frozen bytes")
    store_info, live_record, live_head = _verify_commitment_destination(
        doc, kind=kind, season=int(payload["season"]), week=int(payload["week"]),
        official=official_flag, pinned_remote=pinned_remote,
        commitment=commitment)
    # Independently verify actual pre-cutoff prediction receipts before any write.
    try:
        proof = crypto.verify_receipt_set(
            doc["receipts"], binding_sha, purpose, anchors,
            locked_at_utc=payload.get("locked_at_utc"),
            cutoff_utc=doc["cutoff_utc"], root_pems=root_pems)
    except crypto.CryptoReceiptError as exc:
        raise RecoveryError(
            "pre-cutoff commitment receipts rejected: " + str(exc)) from exc
    pre_cutoff = {
        "verified": proof.get("verified") is True,
        "openssl_rfc3161_verified": proof.get("openssl_rfc3161_verified") is True,
        "binding_sha256": proof.get("binding_sha256"),
        "purpose": proof.get("purpose"),
        "distinct_authorities": proof.get("distinct_authorities"),
        "distinct_operators": proof.get("distinct_operators"),
        "receipt_count": proof.get("receipt_count"),
        "receipt_gen_times_utc": sorted(
            r.get("gen_time_utc") for r in doc["receipts"]
            if isinstance(r, dict) and isinstance(r.get("gen_time_utc"), str)),
        "all_receipts_before_cutoff": True,
    }
    if not pre_cutoff["verified"] or not pre_cutoff["openssl_rfc3161_verified"]:
        raise RecoveryError("pre-cutoff commitment receipts did not verify")
    # Require both independent proofs: commitment existence and observed remote
    # acceptance, each timestamped before cutoff over non-circular statements.
    authorization = doc.get("authorization")
    if not isinstance(authorization, dict):
        raise RecoveryError(
            "recovery journal missing independently verifiable commitment and "
            "remote acceptance authorization evidence")
    try:
        expected_statement = commitment_proof.build_acceptance_statement(
            kind, int(payload["season"]), int(payload["week"]), commitment,
            doc["commitment_store"], doc["journal_id"], live_record, live_head)
        auth_proof = commitment_proof.verify_authorization(
            authorization, commitment=commitment, journal_id=doc["journal_id"],
            expected_acceptance_statement=expected_statement, anchors=anchors,
            locked_at_utc=payload.get("locked_at_utc"),
            cutoff_utc=doc["cutoff_utc"],
            prediction_gen_times_utc=[
                r["gen_time_utc"] for r in proof["receipts"]],
            publication_time_utc=pub_time, root_pems=root_pems)
    except commitment_proof.CommitmentProofError as exc:
        raise RecoveryError(
            "recovery authorization rejected: " + str(exc)) from exc
    # Fresh trusted clock at recovery invocation. It authorizes recovery but is
    # never used as a new publication time; frozen bytes keep the committed time.
    fresh_dt = _fresh_recovery_time(
        clock=clock, now_utc=now_utc, label="recovery")
    locked_dt = _strict_parse(payload.get("locked_at_utc"), "locked_at_utc")
    pub_dt = _strict_parse(pub_time, "publication_time_utc")
    cut_dt = _strict_parse(doc["cutoff_utc"], "cutoff_utc")
    if fresh_dt < locked_dt:
        raise RecoveryError("fresh recovery trusted clock predates locked_at_utc")
    if fresh_dt < pub_dt:
        raise RecoveryError(
            "fresh recovery trusted clock predates committed publication time")
    after_cutoff = fresh_dt >= cut_dt
    if kind == "primary":
        result = recover_primary(
            doc["archive_root"], artifacts, doc["cutoff_utc"],
            doc["schedule_games"], anchors=anchors, official=official_flag,
            evidence_store=evidence_store, root_pems=root_pems,
            fault_hook=fault_hook)
    else:
        result = recover_path(
            doc["path_archive_root"], artifacts, anchors=anchors,
            official=official_flag, store_root=evidence_store,
            root_pems=root_pems, now_utc=pub_time, fault_hook=fault_hook)
    result.update({
        "actual_publication_time_utc": artifacts["publication_time_utc"],
        "fresh_trusted_time_utc": zulu(fresh_dt),
        "fresh_clock_after_cutoff": bool(after_cutoff),
        "new_late_lock_created": False,
        "journal_sha256": doc["journal_sha256"],
        "commitment_sha256": commitment["commitment_sha256"],
        "commitment_verification": dict(
            store_info, pre_cutoff_evidence=pre_cutoff,
            commitment_existence_proof=auth_proof["commitment_existence"],
            remote_acceptance_proof=auth_proof["remote_acceptance"],
            commitment_existence_precutoff=True,
            remote_acceptance_precutoff=True,
            separate_existence_and_acceptance_proofs=True,
            self_reported_git_commit_time_used=False,
            absence_of_abort_marker_used_as_authorization=False,
            committed_publication_time_before_cutoff=True),
    })
    return result
