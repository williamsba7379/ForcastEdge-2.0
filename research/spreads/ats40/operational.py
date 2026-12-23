"""ATS 4.0 actual publication, Path publication and grading execution path.

This module is the operational entry point. It calls the ATS 4.0 mandatory
preflight gates before any reservation or network request, requires actual
OpenSSL RFC 3161 receipt verification before any immutable write, rejects
timezone-naive timestamps and unauthorized Path grading, and uses week-specific
grading deadlines and verified final-game completion.
"""
from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path

from ats34 import archive as a34_archive
from ats34 import grade as grade_mod
from ats36 import binding as b36
from ats36 import custody
from ats36 import fallback
from ats36 import reservation as resmod
from ats37 import path_archive as pa
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import crypto, runtime
from ats40 import protocol as p40
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu


class OperationalGateError(runtime.RuntimeGateError):
    """Raised when the operational publication/grading path fails closed."""


def _canon_sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise OperationalGateError(label + ": " + str(exc)) from exc


def _strict_scan(obj, label):
    try:
        validate_utc_fields(obj, label)
    except TimestampError as exc:
        raise OperationalGateError(str(exc)) from exc


def _require(condition, message):
    if not condition:
        raise OperationalGateError(str(message))


def _synthetic_document(payload):
    return (payload.get("synthetic_only") is True or
            payload.get("synthetic_rehearsal") is True)


def _prepare_payload_for_publication(payload, *, season, week, now_utc,
                                     window_open_utc, cutoff_utc, official):
    """Return a copy with complete synthetic window metadata where allowed."""
    _require(isinstance(payload, dict), "publication payload must be an object")
    if any(v is None or v == "" for v in
           (season, week, now_utc, window_open_utc, cutoff_utc)):
        raise OperationalGateError(
            "complete publication season, week, now, window_open and cutoff are required")
    if isinstance(season, bool) or isinstance(week, bool):
        raise OperationalGateError("season/week must be integers")
    season, week = int(season), int(week)
    try:
        p40.week_config(season, week)
    except ValueError as exc:
        raise OperationalGateError(str(exc)) from exc
    doc = copy.deepcopy(payload)
    synthetic = _synthetic_document(doc)
    if official:
        if synthetic:
            raise OperationalGateError(
                "official publication must not use a synthetic-marked payload")
    else:
        if not synthetic:
            raise OperationalGateError(
                "non-official publication requires an explicit synthetic_only or "
                "synthetic_rehearsal marker")
        open_s = zulu(_strict_parse(window_open_utc, "window_open_utc"))
        cut_s = zulu(_strict_parse(cutoff_utc, "cutoff_utc"))
        if "synthetic_window_open_utc" in doc:
            _require(_strict_parse(doc["synthetic_window_open_utc"],
                                   "synthetic_window_open_utc") ==
                     parse_utc(open_s),
                     "payload synthetic_window_open_utc differs from gate timing")
        else:
            doc["synthetic_window_open_utc"] = open_s
        if "synthetic_window_cutoff_utc" in doc:
            _require(_strict_parse(doc["synthetic_window_cutoff_utc"],
                                   "synthetic_window_cutoff_utc") ==
                     parse_utc(cut_s),
                     "payload synthetic_window_cutoff_utc differs from gate timing")
        else:
            doc["synthetic_window_cutoff_utc"] = cut_s
    return doc


def _claims_document(payload_doc, independent_human_evidence_review,
                     human_evidence_review_status):
    doc = dict(payload_doc)
    doc["no_bet"] = p40.NO_BET
    doc["research_only"] = payload_doc.get("research_only")
    doc["no_2027"] = payload_doc.get("no_2027")
    doc["retrospective_policy_application"] = False
    doc["deadline_extension"] = False
    doc["independent_human_evidence_review"] = independent_human_evidence_review
    doc["human_evidence_review_status"] = human_evidence_review_status
    return doc


def _write_ats40_lock(archive_root, payload, manifest, receipts, path_shadow,
                      cutoff_utc, schedule_games, anchors, prepared,
                      reservation, custody_summary, claims):
    """Exclusive immutable write of shadow, lock, archive manifest, timestamp bundle."""
    root = Path(archive_root)
    try:
        a34_archive.validate_payload(payload, cutoff_utc=cutoff_utc,
                                     schedule_games=schedule_games)
    except ValueError as exc:
        raise OperationalGateError("lock payload validation failed: " + str(exc)) from exc
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise OperationalGateError("must not lock 2027 or later")
    try:
        custody._check_manifest(manifest, payload, evidence_store=None)
        custody.validate_path_shadow(path_shadow, payload)
    except custody.CustodyError as exc:
        raise OperationalGateError("archive component validation failed: " + str(exc)) from exc
    lock_sha = h38.sha256_bytes(h38.canonical_json_bytes(payload) + b"\n")
    shadow_sha = h38.sha256_bytes(b36.path_shadow_bytes(path_shadow))
    binding, binding_sha = archive40.build_binding(
        payload, manifest, shadow_sha, b36.model_versions())
    if (prepared.get("lock_sha256") != lock_sha or
            prepared.get("path_shadow_sha256") != shadow_sha or
            prepared.get("binding_sha256") != binding_sha or
            prepared.get("binding") != binding or
            prepared.get("binding_sha256") != binding_sha):
        raise OperationalGateError("prepared binding does not match current components")
    if reservation is not None:
        try:
            resmod.validate_record(reservation, season, week)
        except resmod.ReservationError as exc:
            raise OperationalGateError("reservation invalid: " + str(exc)) from exc
        if reservation.get("lock_sha256") != lock_sha:
            raise OperationalGateError("reservation lock digest does not match lock")
    existing = custody._duplicate_exists(root, season, week)
    if existing is not None:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    # Write Path shadow first with exclusive create, then lock, then bundle.
    custody._write_new(root / custody._shadow_rel(season, week),
                       b36.path_shadow_bytes(path_shadow).decode("utf-8"))
    try:
        written = a34_archive.write_lock(root, payload, cutoff_utc=cutoff_utc,
                                         schedule_games=schedule_games)
    except a34_archive.DuplicateLockError as exc:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; first lock is immutable") from exc
    if written["lock_sha256"] != lock_sha:
        raise OperationalGateError("written lock digest differs from prepared digest")
    bundle = dict(
        version=p40.SECONDARY_BUNDLE_VERSION,
        season=season, week=week,
        lock_path=custody._lock_rel(season, week),
        path_shadow_path=custody._shadow_rel(season, week),
        lock_sha256=lock_sha,
        path_shadow_sha256=shadow_sha,
        locked_at_utc=payload["locked_at_utc"],
        cutoff_utc=payload["cutoff_utc"],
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
    custody._write_new(root / custody._ts_rel(season, week),
                       h38.canonical_json_bytes(bundle).decode("utf-8") + "\n")
    return dict(
        lock_path=str(root / custody._lock_rel(season, week)),
        path_shadow_path=str(root / custody._shadow_rel(season, week)),
        lock_sha256=lock_sha,
        path_shadow_sha256=shadow_sha,
        binding_sha256=binding_sha,
        timestamps_path=str(root / custody._ts_rel(season, week)),
        bundle_sha256=bundle["bundle_sha256"],
        custody=custody_summary,
        reservation=reservation,
        written_at_utc=None,
    )


def publish_strict(archive_root, payload, manifest, path_shadow, cutoff_utc,
                   schedule_games, anchors, registry, holder, *, season, week,
                   now_utc, window_open_utc, official=True, evidence_store=None,
                   preferred=None, timeout=30, retries=2, retry_delay=0.0,
                   issuer=None, endpoints=None,
                   independent_human_evidence_review=False,
                   human_evidence_review_status="NOT_PERFORMED"):
    """Actual ATS 4.0 publication path: preflight -> reserve -> receipts -> gate -> write."""
    _require(registry is not None,
             "atomic first-lock reservation registry is required")
    payload_doc = _prepare_payload_for_publication(
        payload, season=season, week=week, now_utc=now_utc,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_utc, official=official)
    season, week = int(season), int(week)
    now_s = zulu(_strict_parse(now_utc, "now_utc"))
    open_s = zulu(_strict_parse(window_open_utc, "window_open_utc"))
    cut_s = zulu(_strict_parse(cutoff_utc, "cutoff_utc"))
    try:
        a34_archive.validate_payload(
            payload_doc, cutoff_utc=cut_s, schedule_games=schedule_games)
    except ValueError as exc:
        raise OperationalGateError("lock payload validation failed: " + str(exc)) from exc
    _require(len(schedule_games) == 16,
             "approved schedule must contain exactly 16 games")
    prefix = f"{season}_{week:02d}_"
    _require(all(str(g.get("game_id", "")).startswith(prefix) for g in schedule_games),
             "schedule game IDs must match publication season/week")
    claims = {
        "independent_human_evidence_review": independent_human_evidence_review,
        "human_evidence_review_status": human_evidence_review_status,
    }
    gate_doc = _claims_document(payload_doc, **claims)
    try:
        preflight = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=now_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official)
        evidence_gate = runtime.validate_evidence_in_window(
            manifest, payload_doc, season=season, week=week,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s,
            official=official, evidence_store=evidence_store)
        runtime.reject_unauthorized_grading(payload_doc, "publication_payload")
        runtime.reject_unauthorized_grading(path_shadow, "publication_path_shadow")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    if official:
        try:
            production_anchors = custody.load_anchors()
        except custody.CustodyError as exc:
            raise OperationalGateError("official production anchors unavailable: " +
                                       str(exc)) from exc
        if not isinstance(anchors, dict) or set(anchors) != set(production_anchors):
            raise OperationalGateError(
                "official publication requires the pinned production anchors")
        for aid, anchor in anchors.items():
            pinned = production_anchors[aid]
            for key in ("operator", "endpoint", "root_der_sha256"):
                if anchor.get(key) != pinned.get(key):
                    raise OperationalGateError(
                        "official publication anchor mismatch for " + aid + ": " + key)
    else:
        _require(isinstance(anchors, dict) and anchors,
                 "synthetic publication requires explicit ephemeral anchors")
    existing = custody._duplicate_exists(archive_root, season, week)
    if existing is not None:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    try:
        prepared = custody.prepare_ats36_lock(
            payload_doc, manifest, path_shadow, evidence_store=evidence_store)
    except ValueError as exc:
        raise OperationalGateError("complete binding preparation failed: " + str(exc)) from exc
    # Reservation is created only after all preflight gates pass.
    reservation_outcome = None
    reservation_record = None
    if registry is not None:
        try:
            outcome = registry.reserve(
                season, week, prepared["lock_sha256"], holder,
                metadata=dict(binding_sha256=prepared["binding_sha256"],
                              path_shadow_sha256=prepared["path_shadow_sha256"]),
                now_utc=now_s)
        except resmod.ReservationError as exc:
            raise OperationalGateError("reservation failed closed: " + str(exc)) from exc
        reservation_record = outcome["record"]
        reservation_outcome = dict(created=outcome["created"], retry=outcome["retry"],
                                   conflict=False)
    # Issue receipts with fallback; actual OpenSSL verification occurs below.
    try:
        fb = fallback.issue_with_fallback(
            prepared["binding_sha256"], anchors, payload_doc["locked_at_utc"],
            cut_s, now_utc=now_s, preferred=preferred,
            minimum_authorities=2, minimum_operators=2, timeout=timeout,
            retries=retries, retry_delay=retry_delay, issuer=issuer,
            endpoints=endpoints, purpose=p40.PRIMARY_TIMESTAMP_PURPOSE)
    except Exception:
        raise
    gate_doc["independent_timestamp_proof"] = True
    try:
        post_gate = runtime.publication_gate(
            gate_doc, season=season, week=week, now_utc=now_s,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            binding_sha256=prepared["binding_sha256"],
            receipts=fb["receipts"], anchors=anchors,
            purpose=p40.PRIMARY_TIMESTAMP_PURPOSE, official=official)
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    written = _write_ats40_lock(
        archive_root, payload_doc, manifest, fb["receipts"], path_shadow, cut_s,
        schedule_games, anchors, prepared, reservation_record, fb["custody"],
        claims)
    written["written_at_utc"] = now_s
    written["reservation_outcome"] = reservation_outcome
    written["fallback"] = dict(
        used=fb["fallback_used"],
        failed_authorities=fb["failed_authorities"],
        attempts=fb["attempts"],
        verified_authorities=fb["verified_authorities"],
        verified_operators=fb["verified_operators"],
        retries=fb["retries"],
        preferred_order=fb["preferred_order"],
    )
    written["operational_gate"] = {
        "preflight": preflight,
        "evidence": evidence_gate,
        "post_receipt_crypto": post_gate,
    }
    written["independent_timestamp_proof"] = True
    written["cryptographic_receipt_verification"] = True
    written["boolean_only_timestamp_proof_accepted"] = False
    written["independent_human_evidence_review"] = (
        claims["independent_human_evidence_review"])
    written["human_evidence_review_status"] = claims["human_evidence_review_status"]
    written["no_bet"] = p40.NO_BET
    # Full generalized archive verification after write.
    try:
        verification = archive40.verify_archive_root(
            archive_root, anchors, season=season, week=week,
            expected_digest=written["lock_sha256"],
            evidence_store=evidence_store, allow_synthetic=not official,
            require_reservation=True, now_utc=now_s)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError("post-write archive verification failed: " +
                                   str(exc)) from exc
    written["verification"] = verification
    return written


def publish_path_strict(path_archive_root, path_shadow, payload, manifest,
                        cutoff_utc, anchors, registry, holder, *, season, week,
                        now_utc, window_open_utc, official=True,
                        evidence_store=None, preferred=None, timeout=30,
                        retries=2, retry_delay=0.0, issuer=None, endpoints=None,
                        warning=None,
                        independent_human_evidence_review=False,
                        human_evidence_review_status="NOT_PERFORMED"):
    """Actual separate Path archive publication with strict gates and no grading."""
    _require(registry is not None, "atomic Path reservation registry is required")
    payload_doc = _prepare_payload_for_publication(
        payload, season=season, week=week, now_utc=now_utc,
        window_open_utc=window_open_utc, cutoff_utc=cutoff_utc, official=official)
    season, week = int(season), int(week)
    now_s = zulu(_strict_parse(now_utc, "now_utc"))
    open_s = zulu(_strict_parse(window_open_utc, "window_open_utc"))
    cut_s = zulu(_strict_parse(cutoff_utc, "cutoff_utc"))
    claims = {
        "independent_human_evidence_review": independent_human_evidence_review,
        "human_evidence_review_status": human_evidence_review_status,
    }
    gate_doc = _claims_document(payload_doc, **claims)
    try:
        preflight = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=now_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official)
        evidence_gate = runtime.validate_evidence_in_window(
            manifest, payload_doc, season=season, week=week,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s,
            official=official, evidence_store=evidence_store)
        runtime.reject_unauthorized_grading(payload_doc, "path_publication_payload")
        runtime.reject_unauthorized_grading(path_shadow, "path_shadow")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    if not isinstance(path_shadow, dict):
        raise OperationalGateError("path shadow must be an object")
    if int(path_shadow.get("season", -1)) != season or int(path_shadow.get("week", -1)) != week:
        raise OperationalGateError("path shadow season/week mismatch")
    synthetic = _synthetic_document(payload_doc)
    path_synthetic = bool(synthetic)
    if official and path_synthetic:
        raise OperationalGateError("official Path publication must not be synthetic")
    if not official and not path_synthetic:
        raise OperationalGateError(
            "non-official Path publication requires explicit synthetic marker")
    if not isinstance(anchors, dict) or not anchors:
        raise OperationalGateError("pinned anchors are required for Path publication")
    if official:
        try:
            production_anchors = custody.load_anchors()
        except custody.CustodyError as exc:
            raise OperationalGateError("official production anchors unavailable: " +
                                       str(exc)) from exc
        if set(anchors) != set(production_anchors):
            raise OperationalGateError(
                "official Path publication requires the pinned production anchors")
        for aid, anchor in anchors.items():
            if anchor.get("root_der_sha256") != production_anchors[aid].get("root_der_sha256"):
                raise OperationalGateError("official Path anchor mismatch for " + aid)
    try:
        record = pa.build_path_record(
            path_shadow, payload_doc, manifest, synthetic_only=path_synthetic,
            warning=warning if warning is not None else pa.WARNING)
    except (pa.PathArchiveError, ValueError) as exc:
        raise OperationalGateError("Path archive record failed: " + str(exc)) from exc
    runtime.reject_unauthorized_grading(record, "path_archive_record")
    root = Path(path_archive_root)
    archive_path = root / str(season) / f"week-{week:02d}" / "path_archive.json"
    ts_path = root / str(season) / f"week-{week:02d}" / "timestamps.json"
    if archive_path.exists() or ts_path.exists():
        raise pa.DuplicatePathArchiveError(
            "duplicate Path archive rejected; first files are immutable")
    try:
        outcome = registry.reserve(
            season, week, record["binding_sha256"], holder,
            metadata=dict(archive_sha256=record["archive_sha256"],
                          path_shadow_sha256=record["archive"]["path_shadow_sha256"],
                          purpose=p40.PATH_TIMESTAMP_PURPOSE,
                          separate_research_archive=True,
                          synthetic_only=bool(path_synthetic)),
            now_utc=now_s)
    except resmod.ReservationError as exc:
        raise OperationalGateError("Path reservation failed closed: " + str(exc)) from exc
    reservation_record = outcome["record"]
    try:
        fb = pa.issue_path_with_fallback(
            record["binding_sha256"], anchors, payload_doc["locked_at_utc"],
            cut_s, now_utc=now_s, preferred=preferred, retries=retries,
            retry_delay=retry_delay, issuer=issuer, timeout=timeout,
            endpoints=endpoints)
    except Exception:
        raise
    bundle = dict(
        version=p40.PATH_BUNDLE_VERSION,
        purpose=p40.PATH_TIMESTAMP_PURPOSE,
        season=season, week=week,
        archive_sha256=record["archive_sha256"],
        binding_sha256=record["binding_sha256"],
        written_at_utc=now_s,
        receipts=fb["receipts"],
        custody=fb["custody"],
        attempts=fb["attempts"],
        failed_authorities=fb["failed_authorities"],
        reservation=reservation_record,
        anchors=anchors,
        independent_timestamp_proof=True,
        independent_human_evidence_review=claims["independent_human_evidence_review"],
        human_evidence_review_status=claims["human_evidence_review_status"],
        no_bet=p40.NO_BET,
        note=("Separate Path research archive custody. Path is not graded and the "
              "original 2027 validation protocol is preserved."),
    )
    bundle["bundle_sha256"] = pa._bundle_digest(bundle)
    gate_doc["independent_timestamp_proof"] = True
    try:
        post_gate = runtime.publication_gate(
            gate_doc, season=season, week=week, now_utc=now_s,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            binding_sha256=record["binding_sha256"], receipts=fb["receipts"],
            anchors=anchors, purpose=p40.PATH_TIMESTAMP_PURPOSE, official=official)
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    pa._write_new(archive_path, json.dumps(record, indent=2, sort_keys=True) + "\n")
    pa._write_new(ts_path, json.dumps(bundle, indent=2, sort_keys=True) + "\n")
    try:
        verified = archive40.verify_path_archive_root(
            root, anchors, season=season, week=week,
            source_payload=payload_doc, store_root=evidence_store,
            now_utc=now_s, require_reservation=True)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError("post-write Path verification failed: " +
                                   str(exc)) from exc
    return {
        "archive_path": str(archive_path),
        "timestamps_path": str(ts_path),
        "archive_sha256": record["archive_sha256"],
        "binding_sha256": record["binding_sha256"],
        "path_shadow_sha256": record["archive"]["path_shadow_sha256"],
        "bundle_sha256": bundle["bundle_sha256"],
        "path_predictions": 32,
        "path_shadow_graded": False,
        "included_in_grading": False,
        "graded": False,
        "reservation": reservation_record,
        "reservation_outcome": dict(created=outcome["created"], retry=outcome["retry"]),
        "fallback": dict(
            used=fb["fallback_used"],
            failed_authorities=fb["failed_authorities"],
            verified_authorities=fb["verified_authorities"],
            verified_operators=[r["operator"] for r in fb["receipts"]],
            attempts=fb["attempts"],
        ),
        "operational_gate": {
            "preflight": preflight,
            "evidence": evidence_gate,
            "post_receipt_crypto": post_gate,
        },
        "verification": verified,
        "independent_timestamp_proof": True,
        "cryptographic_receipt_verification": True,
        "boolean_only_timestamp_proof_accepted": False,
        "independent_human_evidence_review": claims["independent_human_evidence_review"],
        "human_evidence_review_status": claims["human_evidence_review_status"],
        "no_bet": p40.NO_BET,
        "no_2027": True,
    }


def verify_strict(archive_root, anchors, *, season=None, week=None,
                  expected_digest=None, evidence_store=None, root_pems=None,
                  now_utc=None, allow_synthetic=True, require_reservation=True):
    """Verify custody archive with generalized Weeks 16-18 checks."""
    try:
        return archive40.verify_archive_root(
            archive_root, anchors, season=season, week=week,
            expected_digest=expected_digest, evidence_store=evidence_store,
            root_pems=root_pems, now_utc=now_utc,
            allow_synthetic=allow_synthetic,
            require_reservation=require_reservation)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError(str(exc)) from exc


def grade_strict(archive_root, store_root, scores_record, expected_lock_sha256,
                 anchors, *, season, week, graded_at_utc, official=True,
                 completion_buffer_minutes=195, earliest_score_utc=None,
                 evidence_store=None, root_pems=None):
    """Week-specific grading with verified final-game completion and no Path."""
    _require(isinstance(expected_lock_sha256, str) and len(expected_lock_sha256) == 64,
             "expected lock SHA-256 is required for final grading")
    if isinstance(season, bool) or isinstance(week, bool):
        raise OperationalGateError("season/week must be integers")
    season, week = int(season), int(week)
    if season >= 2027:
        raise OperationalGateError("ATS 4.0 must not grade 2027 or later outcomes")
    try:
        p40.week_config(season, week)
    except ValueError as exc:
        raise OperationalGateError(str(exc)) from exc
    graded_dt = _strict_parse(graded_at_utc, "graded_at_utc")
    _require(isinstance(expected_lock_sha256, str) and
             all(c in "0123456789abcdef" for c in expected_lock_sha256),
             "expected lock SHA-256 invalid")
    # Full archive check covers actual receipts, Path shadow no-grading and manifest.
    try:
        archive40.verify_archive_root(
            archive_root, anchors, season=season, week=week,
            expected_digest=expected_lock_sha256,
            evidence_store=evidence_store, root_pems=root_pems,
            now_utc=zulu(graded_dt), allow_synthetic=not official,
            require_reservation=True)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError("archive verification failed before grading: " +
                                   str(exc)) from exc
    # Reject any stray Path archive grading claim in the archive directory.
    for path in Path(archive_root).glob("**/path_archive.json"):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise OperationalGateError("unreadable Path archive in grade root: " +
                                       str(exc)) from exc
        try:
            runtime.reject_unauthorized_grading(doc, "path_archive", True)
        except runtime.RuntimeGateError as exc:
            raise OperationalGateError(str(exc)) from exc
    try:
        payload, lock_sha = a34_archive.load_lock(
            archive_root, season, week, expected_digest=expected_lock_sha256)
    except ValueError as exc:
        raise OperationalGateError("archive lock load failed: " + str(exc)) from exc
    if lock_sha != expected_lock_sha256:
        raise OperationalGateError("archive lock digest does not match expected digest")
    try:
        archive40.validate_lock_payload(
            payload, allow_synthetic=not official,
            season=season, week=week)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError("lock payload validation failed: " + str(exc)) from exc
    try:
        scores, meta = grade_mod.read_scores_capture(
            store_root, scores_record, season, week)
    except ValueError as exc:
        raise OperationalGateError("score capture failed: " + str(exc)) from exc
    game_ids = {g["game_id"] for g in payload["games"]}
    if len(game_ids) != 16:
        raise OperationalGateError("verified final-game completion requires 16 lock games")
    missing = sorted(game_ids - set(scores))
    if missing:
        raise OperationalGateError(
            "incomplete final scores: missing " + str(len(missing)) + " games: " +
            ",".join(missing[:5]))
    # All final scores must be usable integers for the lock games.
    for gid in sorted(game_ids):
        try:
            hs, as_ = scores[gid]
            int(hs), int(as_)
        except (TypeError, ValueError, KeyError) as exc:
            raise OperationalGateError("invalid final score for " + gid) from exc
    last_kick = max(_strict_parse(g.get("kickoff_utc"), "lock game kickoff")
                    for g in payload["games"])
    retrieved_s = meta.get("retrieved_at_utc")
    if not isinstance(retrieved_s, str):
        raise OperationalGateError("scores capture retrieved_at_utc missing")
    try:
        gate = runtime.grade_gate(
            season, week, zulu(graded_dt),
            scores_retrieved_at_utc=retrieved_s,
            last_kickoff_utc=zulu(last_kick),
            total_games=len(game_ids),
            final_scores_present=len(game_ids & set(scores)),
            completion_buffer_minutes=completion_buffer_minutes,
            official=official,
            earliest_score_capture_utc=earliest_score_utc)
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    try:
        graded_out = grade_mod.grade_archive(
            archive_root, season, week, store_root, scores_record,
            graded_at_utc=zulu(graded_dt),
            expected_lock_sha256=expected_lock_sha256,
            completion_buffer_minutes=completion_buffer_minutes)
    except ValueError as exc:
        raise OperationalGateError("grade archive failed: " + str(exc)) from exc
    return {
        "grade_sha256": graded_out["grade_sha256"],
        "grade_path": graded_out["grade_path"],
        "grade": graded_out["grade"],
        "operational_gate": gate,
        "path_shadow_graded": False,
        "graded": False,
        "included_in_grading": False,
        "independent_human_evidence_review": False,
        "human_evidence_review_status": "NOT_PERFORMED",
        "no_bet": p40.NO_BET,
        "no_2027": True,
        "verified_final_game_completion": True,
    }
