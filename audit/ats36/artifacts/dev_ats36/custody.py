"""ATS 3.6 immutable custodied archive with complete-binding receipts.

Reuses the locked ATS 3.4 archive/evidence format and locked ATS 3.5 RFC 3161
verification. Adds:
* complete-archive binding (lock, manifest summary, model versions, game IDs,
  market snapshot, feature/schedule digests, Path shadow predictions digest),
* Path research-shadow prediction file bound into the custody bundle,
* strict first-lock protection across lock, manifest, receipt bundle and shadow,
* strict cutoff, manifest verification and two independent pinned operators.
"""
import json
import math
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive, evidence
from ats35 import tsa
from ats36 import binding as b36
from ats36 import protocol as p36

ROOT = Path(__file__).resolve().parent
ANCHORS_PATH = ROOT / "anchors.json"


class CustodyError(ValueError):
    pass


class DuplicateCustodiedLockError(archive.DuplicateLockError):
    pass


class IncompletePublicationError(CustodyError):
    pass


def load_anchors(path=None):
    try:
        return tsa.load_anchors(Path(path or ANCHORS_PATH))
    except Exception as exc:
        raise CustodyError("pinned anchor verification failed: " + str(exc))


def _lock_rel(season, week):
    return f"{int(season)}/week-{int(week):02d}/lock.json"


def _ts_rel(season, week):
    return f"{int(season)}/week-{int(week):02d}/timestamps.json"


def _shadow_rel(season, week):
    return f"{int(season)}/week-{int(week):02d}/path_shadow.json"


def _check_manifest(manifest, payload, evidence_store=None):
    if not isinstance(manifest, dict):
        raise CustodyError("mandatory evidence manifest missing")
    cutoff_s, lock_s = payload["cutoff_utc"], payload["locked_at_utc"]
    cutoff, lock_time = b36_parse(cutoff_s), b36_parse(lock_s)
    if not lock_time < cutoff:
        raise CustodyError("lock time must be strictly before cutoff")
    try:
        evidence.validate_manifest(manifest, cutoff_utc=cutoff_s,
                                   lock_time_utc=lock_s)
    except ValueError as exc:
        raise CustodyError("mandatory evidence manifest verification failed: " + str(exc))
    if manifest.get("manifest_sha256") != payload.get("evidence_manifest_sha256"):
        raise CustodyError("lock evidence manifest digest does not match manifest")
    try:
        as_of = b36_parse(manifest.get("as_of_utc"))
    except (TypeError, ValueError):
        raise CustodyError("evidence manifest as_of_utc invalid")
    if not as_of < cutoff:
        raise CustodyError("evidence manifest as_of is at or after cutoff")
    if as_of > lock_time:
        raise CustodyError("evidence manifest as_of is after lock time")
    for entry in manifest.get("entries", []):
        try:
            retrieved = b36_parse(entry["retrieved_at_utc"])
        except (KeyError, TypeError, ValueError):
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


def b36_parse(value):
    from ats34.protocol import parse_utc
    return parse_utc(value)


def validate_path_shadow(path_shadow, payload):
    """Validate the separate Path research-shadow prediction package."""
    if not isinstance(path_shadow, dict):
        raise CustodyError("path shadow must be a dict")
    if path_shadow.get("version") != p36.PATH_SHADOW_VERSION:
        raise CustodyError("invalid path shadow version")
    for key in ("season", "week", "model", "status", "research_only",
                "primary_validation_untouched", "original_2027_protocol_preserved",
                "predictions"):
        if key not in path_shadow:
            raise CustodyError("path shadow missing " + key)
    if int(path_shadow["season"]) != int(payload["season"]) or \
            int(path_shadow["week"]) != int(payload["week"]):
        raise CustodyError("path shadow season/week mismatch")
    if path_shadow["model"] != p36.PATH_MODEL:
        raise CustodyError("path shadow model must be path")
    if path_shadow["status"] != p36.NO_BET or path_shadow["research_only"] is not True:
        raise CustodyError("path shadow must be research only NO BET")
    if path_shadow["primary_validation_untouched"] is not True or \
            path_shadow["original_2027_protocol_preserved"] is not True:
        raise CustodyError("path shadow must preserve primary 2027 protocol")
    game_ids = {g["game_id"] for g in payload["games"]}
    preds = path_shadow["predictions"]
    if not isinstance(preds, list):
        raise CustodyError("path shadow predictions missing")
    expected = {(mode, gid) for mode in p36.MODES for gid in game_ids}
    seen = set()
    for pred in preds:
        if not isinstance(pred, dict):
            raise CustodyError("invalid path shadow prediction row")
        for key in ("model", "mode", "game_id", "p", "side"):
            if key not in pred:
                raise CustodyError("path shadow prediction missing " + key)
        if pred["model"] != p36.PATH_MODEL:
            raise CustodyError("path shadow prediction model mismatch")
        if pred["mode"] not in p36.MODES:
            raise CustodyError("path shadow prediction mode invalid")
        if pred["game_id"] not in game_ids:
            raise CustodyError("path shadow game not in lock schedule")
        if pred["side"] not in ("HOME", "AWAY", "PASS"):
            raise CustodyError("path shadow side invalid")
        pv = pred["p"]
        if pv is None:
            if pred["side"] != "PASS":
                raise CustodyError("path shadow pick requires a probability")
        else:
            if not isinstance(pv, (int, float)) or not math.isfinite(float(pv)) or \
                    not 0.0 <= float(pv) <= 1.0:
                raise CustodyError("path shadow probability invalid")
        key = (pred["mode"], pred["game_id"])
        if key in seen:
            raise CustodyError("duplicate path shadow prediction")
        seen.add(key)
    if seen != expected:
        raise CustodyError("path shadow must cover every mode and game exactly once")
    return True


def _duplicate_exists(root, season, week):
    root = Path(root)
    if (root / _lock_rel(season, week)).exists():
        return "lock"
    if (root / _ts_rel(season, week)).exists():
        return "timestamps"
    if (root / _shadow_rel(season, week)).exists():
        return "path_shadow"
    manifest = root / "archive_manifest.jsonl"
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if (rec.get("season"), rec.get("week")) == (int(season), int(week)):
                return "archive_manifest"
    return None


def prepare_ats36_lock(payload, manifest, path_shadow, evidence_store=None):
    """Validate complete binding inputs and return prepared digests without writes."""
    try:
        archive.validate_payload(payload)
    except ValueError as exc:
        raise CustodyError("lock payload validation failed: " + str(exc))
    if int(payload["season"]) >= 2027:
        raise CustodyError("ATS 3.6 must not lock 2027 or later")
    _check_manifest(manifest, payload, evidence_store=evidence_store)
    validate_path_shadow(path_shadow, payload)
    lock_sha = b36.sha256_bytes(b36.lock_bytes(payload))
    shadow_sha = b36.sha256_bytes(b36.path_shadow_bytes(path_shadow))
    binding, binding_sha = b36.make_binding(payload, manifest, shadow_sha)
    b36.verify_binding(binding, binding_sha, payload, manifest, shadow_sha)
    return dict(lock_sha256=lock_sha, path_shadow_sha256=shadow_sha,
                binding=binding, binding_sha256=binding_sha)


def _bundle_digest(bundle):
    body = {k: v for k, v in bundle.items() if k != "bundle_sha256"}
    return b36.sha256_bytes(b36.canonical_json_bytes(body))


def _write_new(path, data):
    """Atomically create a complete file; fail if it already exists."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (".tmp-" + uuid.uuid4().hex + ".part")
    try:
        with tmp.open("x", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise DuplicateCustodiedLockError(
                "duplicate publication rejected; first lock files are immutable: " + str(path))
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def write_ats36_lock(archive_root, payload, manifest, receipts, path_shadow,
                     cutoff_utc, schedule_games, anchors, evidence_store=None,
                     now_utc=None, require_two=True, reservation=None,
                     prepared=None):
    """Verify complete binding and receipts, then write first immutable lock."""
    root = Path(archive_root)
    try:
        archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                 schedule_games=schedule_games)
    except ValueError as exc:
        raise CustodyError("lock payload validation failed: " + str(exc))
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise CustodyError("ATS 3.6 must not lock 2027 or later")
    _check_manifest(manifest, payload, evidence_store=evidence_store)
    validate_path_shadow(path_shadow, payload)
    lock_sha = b36.sha256_bytes(b36.lock_bytes(payload))
    shadow_sha = b36.sha256_bytes(b36.path_shadow_bytes(path_shadow))
    binding, binding_sha = b36.make_binding(payload, manifest, shadow_sha)
    if prepared is not None:
        if (prepared.get("lock_sha256") != lock_sha or
                prepared.get("path_shadow_sha256") != shadow_sha or
                prepared.get("binding_sha256") != binding_sha or
                prepared.get("binding") != binding):
            raise CustodyError("prepared binding does not match current archive components")
    b36.verify_binding(binding, binding_sha, payload, manifest, shadow_sha)
    reservation_record = None
    if reservation is not None:
        from ats36 import reservation as resmod
        resmod.validate_record(reservation, season, week)
        if reservation["lock_sha256"] != lock_sha:
            raise CustodyError("reservation lock digest does not match lock")
        reservation_record = reservation
    existing = _duplicate_exists(root, season, week)
    if existing is not None:
        raise DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    try:
        custody = tsa.verify_custody(
            receipts, binding_sha, payload["locked_at_utc"], cutoff_utc, anchors,
            now_utc=now_utc, purpose="PROSPECTIVE_PREDICTION_LOCK",
            require_authorities=(p36.MIN_TSA_AUTHORITIES if require_two else 1),
            require_operators=(p36.MIN_TSA_OPERATORS if require_two else 1))
    except ValueError as exc:
        raise CustodyError("independent timestamp custody failed: " + str(exc))
    now = b36_parse(now_utc) if now_utc is not None else datetime.now(timezone.utc)
    ledger_time, cutoff_time = b36_parse(payload["locked_at_utc"]), b36_parse(cutoff_utc)
    if now >= cutoff_time:
        raise CustodyError("refusing lock write at or after cutoff (no deadline extension)")
    if now < ledger_time:
        raise CustodyError("refusing lock write before locked_at_utc")
    # Write Path shadow first with exclusive create, then the locked archive lock,
    # then the receipt bundle. Any interruption leaves a detectable partial state;
    # retries never replace a lock, shadow or receipt bundle.
    _write_new(root / _shadow_rel(season, week),
               b36.path_shadow_bytes(path_shadow).decode("utf-8"))
    try:
        written = archive.write_lock(root, payload, cutoff_utc=cutoff_utc,
                                     schedule_games=schedule_games)
    except archive.DuplicateLockError:
        # If another process won the lock race after our exclusive shadow create,
        # this process created an orphan shadow only when lock existed first.
        if (root / _lock_rel(season, week)).exists() and \
                b36.sha256_bytes((root / _shadow_rel(season, week)).read_bytes()) == shadow_sha:
            # Do not delete a shadow that may belong to the winning publication.
            pass
        raise DuplicateCustodiedLockError(
            "duplicate lock rejected; first lock is immutable")
    if written["lock_sha256"] != lock_sha:
        raise CustodyError("written lock digest differs from precomputed digest")
    bundle = dict(
        version=p36.BUNDLE_VERSION,
        season=season, week=week,
        lock_path=_lock_rel(season, week),
        path_shadow_path=_shadow_rel(season, week),
        lock_sha256=lock_sha,
        path_shadow_sha256=shadow_sha,
        locked_at_utc=payload["locked_at_utc"],
        cutoff_utc=payload["cutoff_utc"],
        binding=binding,
        binding_sha256=binding_sha,
        evidence_manifest=manifest,
        receipts=receipts,
        custody=custody,
        reservation=reservation_record,
        independent_timestamp_proof=True,
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        note=("TSA receipts bind the complete prediction archive, evidence "
              "manifest, model versions, game IDs, market snapshot, feature/"
              "schedule digests and Path research-shadow digest. They prove "
              "independent timestamping only; not independent human evidence review."),
    )
    bundle["bundle_sha256"] = _bundle_digest(bundle)
    _write_new(root / _ts_rel(season, week),
               b36.canonical_json_bytes(bundle).decode("utf-8") + "\n")
    return dict(lock_path=str(root / _lock_rel(season, week)),
                path_shadow_path=str(root / _shadow_rel(season, week)),
                lock_sha256=lock_sha, path_shadow_sha256=shadow_sha,
                binding_sha256=binding_sha,
                timestamps_path=str(root / _ts_rel(season, week)),
                bundle_sha256=bundle["bundle_sha256"], custody=custody,
                reservation=reservation_record)


def _verify_one_lock(root, lock_path, anchors, evidence_store=None,
                     now_utc=None, require_authorities=2, require_operators=2):
    root = Path(root)
    rel = str(lock_path.relative_to(root)).replace("\\", "/")
    raw = lock_path.read_bytes()
    lock_sha = b36.sha256_bytes(raw)
    payload = json.loads(raw.decode("utf-8"))
    season, week = int(payload["season"]), int(payload["week"])
    if rel != _lock_rel(season, week):
        raise CustodyError("lock path does not match season/week")
    ts_path = root / _ts_rel(season, week)
    shadow_path = root / _shadow_rel(season, week)
    if not ts_path.exists():
        raise IncompletePublicationError("partial publication: missing timestamp bundle for " + rel)
    if not shadow_path.exists():
        raise IncompletePublicationError("partial publication: missing Path shadow for " + rel)
    try:
        bundle = json.loads(ts_path.read_text())
        shadow = json.loads(shadow_path.read_text())
    except json.JSONDecodeError as exc:
        raise CustodyError("invalid custody publication JSON: " + str(exc))
    if not isinstance(bundle, dict) or bundle.get("version") != p36.BUNDLE_VERSION:
        raise CustodyError("invalid ATS 3.6 custody bundle version")
    if bundle.get("bundle_sha256") != _bundle_digest(bundle):
        raise CustodyError("custody bundle hash mismatch")
    if bundle.get("season") != season or bundle.get("week") != week:
        raise CustodyError("custody bundle season/week mismatch")
    if bundle.get("lock_path") != _lock_rel(season, week):
        raise CustodyError("custody bundle lock path mismatch")
    if bundle.get("lock_sha256") != lock_sha:
        raise CustodyError("custody bundle lock digest mismatch")
    if bundle.get("path_shadow_path") != _shadow_rel(season, week):
        raise CustodyError("custody bundle path shadow path mismatch")
    shadow_sha = b36.sha256_bytes(shadow_path.read_bytes())
    if bundle.get("path_shadow_sha256") != shadow_sha:
        raise CustodyError("custody bundle path shadow digest mismatch")
    validate_path_shadow(shadow, payload)
    manifest = bundle.get("evidence_manifest")
    _check_manifest(manifest, payload, evidence_store=evidence_store)
    b36.verify_binding(bundle.get("binding"), bundle.get("binding_sha256"),
                       payload, manifest, shadow_sha)
    if bundle.get("locked_at_utc") != payload["locked_at_utc"] or \
            bundle.get("cutoff_utc") != payload["cutoff_utc"]:
        raise CustodyError("custody bundle times mismatch")
    if bundle.get("reservation") is not None:
        from ats36 import reservation as resmod
        try:
            resmod.validate_record(bundle["reservation"], season, week)
        except resmod.ReservationError as exc:
            raise CustodyError("embedded reservation invalid: " + str(exc))
        if bundle["reservation"]["lock_sha256"] != lock_sha:
            raise CustodyError("embedded reservation lock digest mismatch")
    try:
        custody = tsa.verify_custody(
            bundle.get("receipts"), bundle.get("binding_sha256"),
            payload["locked_at_utc"], payload["cutoff_utc"], anchors,
            now_utc=now_utc, purpose="PROSPECTIVE_PREDICTION_LOCK",
            require_authorities=require_authorities,
            require_operators=require_operators)
    except ValueError as exc:
        raise CustodyError("complete-binding receipt custody failed: " + str(exc))
    if custody != bundle.get("custody"):
        raise CustodyError("custody summary mismatch with bundle")
    if bundle.get("independent_timestamp_proof") is not True:
        raise CustodyError("bundle must state independent_timestamp_proof=true")
    if bundle.get("independent_human_evidence_review") is not False:
        raise CustodyError("bundle must not claim independent human evidence review")
    return dict(
        season=season, week=week, lock_path=rel,
        lock_sha256=lock_sha, path_shadow_sha256=shadow_sha,
        bundle_sha256=bundle["bundle_sha256"],
        binding_sha256=bundle["binding_sha256"],
        distinct_authorities=custody["distinct_authorities"],
        distinct_operators=custody["distinct_operators"],
        receipt_count=custody["receipt_count"],
        gen_times=[r["gen_time_utc"] for r in custody["receipts"]],
        binding_components=dict(
            model_versions_sha256=bundle["binding"]["model_versions_sha256"],
            game_ids_sha256=bundle["binding"]["game_ids_sha256"],
            market_snapshot_sha256=bundle["binding"]["market_snapshot_sha256"],
            evidence_manifest_sha256=bundle["binding"]["evidence_manifest_sha256"],
            feature_snapshot_sha256=bundle["binding"]["feature_snapshot_sha256"],
            schedule_sha256=bundle["binding"]["schedule_sha256"],
            path_shadow_sha256=bundle["binding"]["path_shadow_sha256"],
        ),
    )


def verify_ats36_archive(root, anchors, evidence_store=None, expected_digests=None,
                         now_utc=None, require_authorities=2, require_operators=2):
    root = Path(root)
    try:
        arch = archive.verify_archive(root, expected_digests=expected_digests)
    except ValueError as exc:
        raise CustodyError("archive verification failed: " + str(exc))
    locks = sorted(root.glob("*/week-*/lock.json"))
    summaries = []
    seen_ts, seen_shadow = set(), set()
    for lock_path in locks:
        summary = _verify_one_lock(root, lock_path, anchors,
                                   evidence_store=evidence_store,
                                   now_utc=now_utc,
                                   require_authorities=require_authorities,
                                   require_operators=require_operators)
        summaries.append(summary)
        payload_week = summary["week"]
        seen_ts.add(_ts_rel(summary["season"], payload_week))
        seen_shadow.add(_shadow_rel(summary["season"], payload_week))
    actual_ts = {str(p.relative_to(root)).replace("\\", "/")
                 for p in root.glob("*/week-*/timestamps.json")}
    actual_shadow = {str(p.relative_to(root)).replace("\\", "/")
                     for p in root.glob("*/week-*/path_shadow.json")}
    if actual_shadow - seen_shadow:
        raise IncompletePublicationError(
            "partial publication: orphan or unlisted Path shadow file")
    if actual_ts != seen_ts:
        raise CustodyError("archive contains unlisted or missing timestamp bundles")
    if actual_shadow != seen_shadow:
        raise IncompletePublicationError("archive missing Path shadow files")
    return dict(
        records=arch["records"],
        locks=arch["locks"],
        manifest_head_sha256=arch["manifest_head_sha256"],
        timestamp_bundles=len(summaries),
        path_shadows=len(actual_shadow),
        complete_binding_verified=(len(summaries) > 0),
        independent_timestamp_proof=(len(summaries) > 0),
        independent_human_evidence_review=False,
        human_evidence_review_status="NOT_PERFORMED",
        verified_locks=summaries,
    )


def load_ats36_lock(root, season, week, anchors, evidence_store=None,
                    expected_lock_sha=None, now_utc=None,
                    require_authorities=2, require_operators=2):
    root = Path(root)
    lock_path = root / _lock_rel(season, week)
    if not lock_path.exists():
        raise CustodyError("custodied lock missing")
    raw = lock_path.read_bytes()
    lock_sha = b36.sha256_bytes(raw)
    if expected_lock_sha and lock_sha != expected_lock_sha:
        raise CustodyError("external expected lock digest mismatch")
    payload = json.loads(raw.decode("utf-8"))
    archive.validate_payload(payload)
    summary = _verify_one_lock(root, lock_path, anchors,
                               evidence_store=evidence_store, now_utc=now_utc,
                               require_authorities=require_authorities,
                               require_operators=require_operators)
    bundle = json.loads((root / _ts_rel(season, week)).read_text())
    shadow = json.loads((root / _shadow_rel(season, week)).read_text())
    return dict(lock=payload, lock_sha256=lock_sha, path_shadow=shadow,
                path_shadow_sha256=summary["path_shadow_sha256"],
                bundle=bundle, bundle_sha256=bundle["bundle_sha256"],
                binding=bundle["binding"], binding_sha256=bundle["binding_sha256"],
                summary=summary)
