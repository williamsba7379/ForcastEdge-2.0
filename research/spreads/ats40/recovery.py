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
from ats40 import crypto
from ats40 import protocol as p40
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

ZERO_HASH = "0" * 64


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
    """Atomically write a non-frozen recovery journal outside the archive."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = dict(version="ats40-recovery-journal-1.0", kind=kind, **data)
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
    if not isinstance(doc, dict) or doc.get("version") != "ats40-recovery-journal-1.0":
        raise RecoveryError("invalid recovery journal version")
    if doc.get("kind") not in ("primary", "path"):
        raise RecoveryError("invalid recovery journal kind")
    try:
        validate_utc_fields(doc, "recovery_journal")
    except TimestampError as exc:
        raise RecoveryError("recovery journal timestamp rejected: " + str(exc)) from exc
    return doc


def recover_from_journal(journal_path, *, anchors=None, root_pems=None,
                         evidence_store=None, fault_hook=None):
    """Recover an interrupted publication from its saved journal and inputs."""
    doc = load_journal(journal_path)
    anchors = anchors if anchors is not None else doc.get("anchors")
    if not isinstance(anchors, dict) or not anchors:
        raise RecoveryError("recovery requires pinned anchors")
    pub_time = doc.get("publication_time_utc")
    if not isinstance(pub_time, str):
        raise RecoveryError("recovery journal publication_time_utc missing")
    claims = doc.get("claims") or {
        "independent_human_evidence_review": False,
        "human_evidence_review_status": "NOT_PERFORMED",
    }
    evidence_store = evidence_store or doc.get("evidence_store")
    official = bool(doc.get("official", False))
    if doc["kind"] == "primary":
        artifacts = build_primary_artifacts(
            doc["payload"], doc["manifest"], doc["path_shadow"],
            doc["receipts"], anchors, doc.get("reservation"),
            doc.get("custody"), claims, pub_time, doc["cutoff_utc"],
            doc["schedule_games"])
        return recover_primary(
            doc["archive_root"], artifacts, doc["cutoff_utc"],
            doc["schedule_games"], anchors=anchors, official=official,
            evidence_store=evidence_store, root_pems=root_pems,
            fault_hook=fault_hook)
    artifacts = build_path_artifacts(
        doc["path_shadow"], doc["payload"], doc["manifest"],
        doc["receipts"], anchors, doc.get("reservation"),
        doc.get("custody"), claims, pub_time, doc["cutoff_utc"],
        warning=doc.get("warning"))
    return recover_path(
        doc["path_archive_root"], artifacts, anchors=anchors,
        official=official, store_root=evidence_store, root_pems=root_pems,
        now_utc=pub_time, fault_hook=fault_hook)
