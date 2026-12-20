"""ATS 3.5 immutable lock archive with mandatory manifests and TSA custody.

The locked ATS 3.4 lock payload format and fixed research models are unchanged.
A lock is accepted only with a verified evidence manifest and at least two
verified RFC3161 receipts from distinct pinned operators, both strictly before
cutoff and at/after the lock creation time. First-lock protection never replaces
an existing lock or its receipt bundle.
"""
import json
from pathlib import Path

from ats34 import archive, evidence
from ats35 import tsa
from ats35.protocol import (
    CUSTODY_BUNDLE_VERSION,
    MIN_TSA_AUTHORITIES,
    MIN_TSA_OPERATORS,
    parse_utc,
    zulu,
)


class CustodyError(ValueError):
    pass


class DuplicateCustodiedLockError(archive.DuplicateLockError):
    pass


def _lock_rel(season, week):
    return f"{int(season)}/week-{int(week):02d}/lock.json"


def _timestamps_rel(season, week):
    return f"{int(season)}/week-{int(week):02d}/timestamps.json"


def _lock_bytes(payload):
    return archive.canonical_json_bytes(payload) + b"\n"


def _bundle_digest(bundle):
    body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    return tsa.sha256_bytes(tsa.canonical_json(body))


def _check_manifest(manifest, payload, evidence_store=None):
    cutoff_s, lock_s = payload["cutoff_utc"], payload["locked_at_utc"]
    cutoff = parse_utc(cutoff_s)
    lock_time = parse_utc(lock_s)
    if not lock_time < cutoff:
        raise CustodyError("lock time must be strictly before cutoff")
    try:
        evidence.validate_manifest(manifest, cutoff_utc=cutoff_s, lock_time_utc=lock_s)
    except ValueError as exc:
        raise CustodyError("mandatory evidence manifest verification failed: " + str(exc))
    if manifest.get("manifest_sha256") != payload.get("evidence_manifest_sha256"):
        raise CustodyError("lock evidence manifest digest does not match manifest")
    # ATS 3.5 strict cutoff: manifest as_of, every evidence capture and the
    # lock must all be strictly before the freeze cutoff; evidence must be
    # strictly before the lock time.
    as_of = parse_utc(manifest.get("as_of_utc"))
    if not as_of < cutoff:
        raise CustodyError("evidence manifest as_of is at or after cutoff")
    if as_of > lock_time:
        raise CustodyError("evidence manifest as_of is after lock time")
    for entry in manifest.get("entries", []):
        try:
            retrieved = parse_utc(entry["retrieved_at_utc"])
        except (KeyError, ValueError):
            raise CustodyError("evidence entry retrieved_at_utc invalid")
        if not retrieved < cutoff:
            raise CustodyError("evidence entry is at or after cutoff")
        if not retrieved < lock_time:
            raise CustodyError("evidence entry is at or after lock time")
    if evidence_store is not None:
        try:
            evidence.verify_manifest_against_store(
                evidence_store, manifest, cutoff_utc=cutoff_s)
        except ValueError as exc:
            raise CustodyError("evidence manifest does not match collector store: " + str(exc))
    return True


def _duplicate_exists(root, season, week):
    root = Path(root)
    if (root / _lock_rel(season, week)).exists():
        return True
    if (root / _timestamps_rel(season, week)).exists():
        return True
    manifest = root / "archive_manifest.jsonl"
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if (rec.get("season"), rec.get("week")) == (int(season), int(week)):
                return True
    return False


def write_custodied_lock(root, payload, manifest, receipts, cutoff_utc,
                         schedule_games, anchors, evidence_store=None,
                         now_utc=None, require_two=True):
    """Verify manifest and two TSA receipts, then write first immutable lock."""
    root = Path(root)
    try:
        archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                 schedule_games=schedule_games)
    except ValueError as exc:
        raise CustodyError("lock payload validation failed: " + str(exc))
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise CustodyError("ATS 3.5 must not lock 2027 or later")
    _check_manifest(manifest, payload, evidence_store=evidence_store)
    # First-lock protection is checked before receipt use and before write.
    if _duplicate_exists(root, season, week):
        raise DuplicateCustodiedLockError(
            "duplicate lock rejected; first lock and receipt bundle are immutable")
    lock_sha = tsa.sha256_bytes(_lock_bytes(payload))
    binding = tsa.binding_for_lock(
        lock_sha, manifest["manifest_sha256"], season, week,
        payload["locked_at_utc"], payload["cutoff_utc"])
    binding_sha = tsa.binding_digest(binding)
    try:
        custody = tsa.verify_custody(
            receipts, binding_sha, payload["locked_at_utc"], cutoff_utc, anchors,
            now_utc=now_utc, purpose="PROSPECTIVE_PREDICTION_LOCK",
            require_authorities=(MIN_TSA_AUTHORITIES if require_two else 1),
            require_operators=(MIN_TSA_OPERATORS if require_two else 1))
    except ValueError as exc:
        raise CustodyError("independent timestamp custody failed: " + str(exc))
    try:
        written = archive.write_lock(root, payload, cutoff_utc=cutoff_utc,
                                     schedule_games=schedule_games)
    except archive.DuplicateLockError:
        raise DuplicateCustodiedLockError(
            "duplicate lock rejected; first lock and receipt bundle are immutable")
    if written["lock_sha256"] != lock_sha:
        raise CustodyError("written lock digest differs from precomputed digest")
    bundle = dict(
        version=CUSTODY_BUNDLE_VERSION,
        season=season, week=week,
        lock_path=_lock_rel(season, week),
        lock_sha256=lock_sha,
        locked_at_utc=zulu(parse_utc(payload["locked_at_utc"])),
        cutoff_utc=zulu(parse_utc(payload["cutoff_utc"])),
        binding=binding,
        binding_sha256=binding_sha,
        evidence_manifest=manifest,
        receipts=receipts,
        custody=custody,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("TSA receipts prove independent timestamping of lock and manifest "
              "digests only. They do not prove independent human evidence review."),
    )
    bundle["bundle_sha256"] = _bundle_digest(bundle)
    ts_path = root / _timestamps_rel(season, week)
    try:
        with ts_path.open("x", encoding="utf-8") as f:
            f.write(archive.canonical_json_bytes(bundle).decode("utf-8") + "\n")
            f.flush()
    except FileExistsError:
        raise DuplicateCustodiedLockError(
            "receipt bundle already exists; first lock custody is immutable")
    return dict(lock_path=written["lock_path"], lock_sha256=lock_sha,
                timestamps_path=str(ts_path), bundle_sha256=bundle["bundle_sha256"],
                custody=custody)


def _verify_bundle(bundle, payload, lock_sha, anchors, evidence_store=None,
                   now_utc=None, require_authorities=MIN_TSA_AUTHORITIES,
                   require_operators=MIN_TSA_OPERATORS):
    if not isinstance(bundle, dict) or bundle.get("version") != CUSTODY_BUNDLE_VERSION:
        raise CustodyError("invalid custody bundle version")
    if bundle.get("bundle_sha256") != _bundle_digest(bundle):
        raise CustodyError("custody bundle hash mismatch")
    season, week = int(payload["season"]), int(payload["week"])
    if bundle.get("season") != season or bundle.get("week") != week:
        raise CustodyError("custody bundle season/week mismatch")
    if bundle.get("lock_path") != _lock_rel(season, week):
        raise CustodyError("custody bundle lock path mismatch")
    if bundle.get("lock_sha256") != lock_sha:
        raise CustodyError("custody bundle lock digest mismatch")
    manifest = bundle.get("evidence_manifest")
    _check_manifest(manifest, payload, evidence_store=evidence_store)
    binding = tsa.binding_for_lock(
        lock_sha, manifest["manifest_sha256"], season, week,
        payload["locked_at_utc"], payload["cutoff_utc"])
    binding_sha = tsa.binding_digest(binding)
    if bundle.get("binding") != binding or bundle.get("binding_sha256") != binding_sha:
        raise CustodyError("custody bundle binding mismatch")
    if bundle.get("locked_at_utc") != zulu(parse_utc(payload["locked_at_utc"])):
        raise CustodyError("custody bundle locked_at mismatch")
    if bundle.get("cutoff_utc") != zulu(parse_utc(payload["cutoff_utc"])):
        raise CustodyError("custody bundle cutoff mismatch")
    try:
        custody = tsa.verify_custody(
            bundle.get("receipts"), binding_sha, payload["locked_at_utc"],
            payload["cutoff_utc"], anchors, now_utc=now_utc,
            purpose="PROSPECTIVE_PREDICTION_LOCK",
            require_authorities=require_authorities,
            require_operators=require_operators)
    except ValueError as exc:
        raise CustodyError("custody receipt verification failed: " + str(exc))
    if custody != bundle.get("custody"):
        raise CustodyError("custody summary mismatch with bundle")
    if bundle.get("independent_timestamp_proof") is not True:
        raise CustodyError("bundle must state independent_timestamp_proof=true")
    if bundle.get("independent_human_evidence_review") is not False:
        raise CustodyError("bundle must not claim independent human evidence review")
    return custody


def verify_custodied_archive(root, anchors, evidence_store=None,
                             expected_digests=None, now_utc=None,
                             require_authorities=MIN_TSA_AUTHORITIES,
                             require_operators=MIN_TSA_OPERATORS):
    root = Path(root)
    try:
        arch = archive.verify_archive(root, expected_digests=expected_digests)
    except ValueError as exc:
        raise CustodyError("archive verification failed: " + str(exc))
    locks = sorted(root.glob("*/week-*/lock.json"))
    summaries = []
    seen_ts = set()
    for lock_path in locks:
        rel = str(lock_path.relative_to(root)).replace("\\", "/")
        raw = lock_path.read_bytes()
        lock_sha = tsa.sha256_bytes(raw)
        payload = json.loads(raw.decode("utf-8"))
        season, week = int(payload["season"]), int(payload["week"])
        if rel != _lock_rel(season, week):
            raise CustodyError("lock path does not match season/week")
        ts_path = root / _timestamps_rel(season, week)
        if not ts_path.exists():
            raise CustodyError("missing timestamp receipt bundle for " + rel)
        try:
            bundle = json.loads(ts_path.read_text())
        except json.JSONDecodeError as exc:
            raise CustodyError("invalid timestamp receipt bundle: " + str(exc))
        custody = _verify_bundle(
            bundle, payload, lock_sha, anchors, evidence_store=evidence_store,
            now_utc=now_utc, require_authorities=require_authorities,
            require_operators=require_operators)
        seen_ts.add(str(ts_path.relative_to(root)).replace("\\", "/"))
        summaries.append(dict(
            season=season, week=week, lock_path=rel, lock_sha256=lock_sha,
            bundle_sha256=bundle["bundle_sha256"],
            distinct_authorities=custody["distinct_authorities"],
            distinct_operators=custody["distinct_operators"],
            receipt_count=custody["receipt_count"],
            gen_times=[r["gen_time_utc"] for r in custody["receipts"]],
        ))
    actual_ts = {str(p.relative_to(root)).replace("\\", "/")
                 for p in root.glob("*/week-*/timestamps.json")}
    if actual_ts != seen_ts:
        raise CustodyError("archive contains unlisted or missing timestamp bundles")
    return dict(
        records=arch["records"],
        locks=arch["locks"],
        manifest_head_sha256=arch["manifest_head_sha256"],
        timestamp_bundles=len(summaries),
        independent_timestamp_proof=(len(summaries) > 0),
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        verified_locks=summaries,
    )


def load_custodied_lock(root, season, week, anchors, evidence_store=None,
                        expected_lock_sha=None, now_utc=None,
                        require_authorities=MIN_TSA_AUTHORITIES,
                        require_operators=MIN_TSA_OPERATORS):
    root = Path(root)
    lock_path = root / _lock_rel(season, week)
    if not lock_path.exists():
        raise CustodyError("custodied lock missing")
    raw = lock_path.read_bytes()
    lock_sha = tsa.sha256_bytes(raw)
    if expected_lock_sha and lock_sha != expected_lock_sha:
        raise CustodyError("external expected lock digest mismatch")
    payload = json.loads(raw.decode("utf-8"))
    archive.validate_payload(payload)
    ts_path = root / _timestamps_rel(season, week)
    if not ts_path.exists():
        raise CustodyError("timestamp receipt bundle missing")
    bundle = json.loads(ts_path.read_text())
    custody = _verify_bundle(
        bundle, payload, lock_sha, anchors, evidence_store=evidence_store,
        now_utc=now_utc, require_authorities=require_authorities,
        require_operators=require_operators)
    return dict(lock=payload, lock_sha256=lock_sha, bundle=bundle,
                bundle_sha256=bundle["bundle_sha256"], custody=custody)
