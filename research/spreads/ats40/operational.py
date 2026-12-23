"""ATS 4.0 actual publication, Path publication and grading execution path.

This module is the operational entry point. It calls the ATS 4.0 mandatory
preflight gates before any reservation or network request, requires actual
OpenSSL RFC 3161 receipt verification before any immutable write, rejects
timezone-naive timestamps and unauthorized Path grading, rechecks trusted time
after network work and immediately before immutable writes, requires shared
remote atomic reservations for official publication, applies identical pinned
authority checks to primary and Path publication, uses week-specific grading
deadlines and verified final-game completion, and supports safe interrupted
multi-file recovery.
"""
from __future__ import annotations

import copy
import json
import os
from datetime import datetime, timezone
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
from ats40 import (authority, commitment_proof, crypto, readiness, recovery,
                   reservations, runtime, trusted_time)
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


def _sample_publication_time(clock, *, label, locked_at_utc, window_open_utc,
                             cutoff_utc):
    try:
        sampled = trusted_time.sample_trusted_time(clock, label)
        return trusted_time.validate_publication_instant(
            sampled, locked_at_utc=locked_at_utc,
            window_open_utc=window_open_utc, cutoff_utc=cutoff_utc,
            label=label)
    except trusted_time.TrustedTimeError as exc:
        raise OperationalGateError(str(exc)) from exc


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


def _production_anchors_or_error():
    try:
        return custody.load_anchors()
    except custody.CustodyError as exc:
        raise OperationalGateError(
            "official production anchors unavailable: " + str(exc)) from exc


def _validate_anchor_gate(anchors, *, official, endpoints, label,
                          production_anchors=None):
    try:
        return authority.validate_pinned_anchors(
            anchors, official=official, production_anchors=production_anchors,
            endpoints=endpoints, label=label)
    except authority.AuthorityError as exc:
        raise OperationalGateError(str(exc)) from exc


def _validate_registry_gate(registry, *, official, label):
    try:
        return reservations.require_reservation_registry(
            registry, official=official, label=label)
    except reservations.ReservationPolicyError as exc:
        raise OperationalGateError(str(exc)) from exc


def _commitment_store_for(registry, *, official, label):
    if isinstance(registry, resmod.GitRefReservationRegistry):
        return reservations.git_commitment_store_spec(registry.remote)
    if isinstance(registry, resmod.LocalFileRegistry) and not official:
        return reservations.local_commitment_store_spec(
            Path(registry.root) / "recovery-commitments")
    raise OperationalGateError(
        label + ": recovery journal requires a supported commitment destination")


def _reservation_registry_spec(registry):
    if isinstance(registry, resmod.GitRefReservationRegistry):
        return {"kind": "git-ref-remote-atomic",
                "remote": reservations.normalize_remote(registry.remote),
                "ref_prefix": registry.ref_prefix}
    if isinstance(registry, resmod.LocalFileRegistry):
        return {"kind": "local-file-not-remote-synthetic",
                "root": reservations.normalize_destination(registry.root),
                "ref_prefix": None}
    return {"kind": reservations.registry_kind(registry),
            "remote": None, "root": None, "ref_prefix": None}


def _abort_failure_marker_path(journal_path, journal_id):
    return Path(journal_path).parent / ("abort-failed-" + journal_id + ".marker")


def _write_abort_failure_marker(journal_path, journal_id, reason):
    path = _abort_failure_marker_path(journal_path, journal_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (".abort-marker-" + journal_id + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            f.write({"reason": str(reason),
                     "journal_id": journal_id}.__repr__() + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass


def _fail_closed_abort(store, store_spec, journal_path, kind, season, week,
                       journal_sha256, journal_id, reason, label):
    """Attempt durable abort; if abort itself fails, keep a local tombstone."""
    aborted_at = zulu(datetime.now(timezone.utc))
    try:
        store.abort(kind, season, week, journal_sha256, str(reason), aborted_at)
    except Exception as abort_exc:
        _write_abort_failure_marker(journal_path, journal_id,
                                    str(reason) + "; abort error: " + str(abort_exc))
        raise OperationalGateError(
            label + ": recovery aborted fail-closed after " + str(reason) +
            "; durable abort marker failed: " + str(abort_exc)) from abort_exc
    try:
        Path(journal_path).unlink()
    except FileNotFoundError:
        pass
    raise OperationalGateError(label + ": recovery aborted after " + str(reason))


def _commit_recovery_journal(journal_path, kind, data, store_spec, *, clock,
                             locked_at_utc, window_open_utc, cutoff_utc, label,
                             anchors, preferred=None, timeout=30, retries=2,
                             retry_delay=0.0, issuer=None, endpoints=None,
                             fault_hook=None):
    """Write draft journal, accept remote record, then obtain both proofs.

    Existence proof and remote acceptance proof are RFC 3161 timestamped
    separately before cutoff. Recovery refuses a draft journal with no valid
    proof. Abort write failures are fail-closed and never swallowed.
    """
    def hook(stage):
        if fault_hook is not None:
            fault_hook(stage)

    hook("commit_before_draft_journal")
    try:
        doc = recovery.write_journal(journal_path, kind, data)
    except recovery.RecoveryError as exc:
        raise OperationalGateError(str(exc)) from exc
    hook("commit_after_draft_journal")
    store = reservations.commitment_registry_for_spec(store_spec)
    season = doc["commitment"]["season"]
    week = doc["commitment"]["week"]
    journal_id = doc["commitment"]["journal_id"]
    hook("commit_before_remote_record")
    try:
        record = store.record(
            kind, season, week, doc["journal_sha256"], doc["commitment"],
            publication_time_utc=doc["publication_time_utc"],
            cutoff_utc=doc["cutoff_utc"])
        hook("commit_after_remote_record")
        live_record = store.read(kind, season, week)
        if live_record is None:
            raise reservations.CommitmentUnavailable(
                "durable commitment record missing after record call")
        if (live_record.get("journal_id") != journal_id or
                live_record.get("commitment_sha256") !=
                doc["commitment"]["commitment_sha256"] or
                live_record.get("commitment") != doc["commitment"]):
            raise reservations.CommitmentTampered(
                "durable commitment record readback differs from journal commitment")
        if store_spec.get("type") == "git-ref-remote":
            observed_head = store.observed_head(kind, season, week)
        else:
            observed_head = None
        hook("commit_after_readback")
    except reservations.CommitmentError as exc:
        try:
            Path(journal_path).unlink()
        except FileNotFoundError:
            pass
        raise OperationalGateError(
            label + ": recovery commitment failed closed: " + str(exc)) from exc
    post_commit_s = None
    if store_spec.get("pinned_shared_remote"):
        raw = None
        try:
            raw = trusted_time.sample_trusted_time(
                clock, label + " post-commitment")
            post_commit_s = trusted_time.validate_publication_instant(
                raw, locked_at_utc=locked_at_utc,
                window_open_utc=window_open_utc, cutoff_utc=cutoff_utc,
                label=label + " post-commitment")
        except trusted_time.TrustedTimeError as exc:
            _fail_closed_abort(
                store, store_spec, journal_path, kind, season, week,
                doc["journal_sha256"], journal_id, str(exc) + " [post-commitment]",
                label)
    hook("commit_after_post_commit_clock")
    # Both proofs are obtained only after remote acceptance is observed and
    # the post-commit trusted-time check passed. No archive write occurs before
    # both RFC 3161 proof sets verify pre-cutoff.
    try:
        acceptance_statement = commitment_proof.build_acceptance_statement(
            kind, season, week, doc["commitment"], store_spec, journal_id,
            live_record, observed_head)
        existence_receipts, _existence_proof = \
            commitment_proof.issue_recovery_receipt_set(
                doc["commitment"]["commitment_sha256"],
                commitment_proof.COMMITMENT_EXISTENCE_PURPOSE,
                anchors, locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc,
                now_utc=None, preferred=preferred,
                timeout=timeout, retries=retries, retry_delay=retry_delay,
                issuer=issuer, endpoints=endpoints)
        hook("commit_after_existence_proof")
        acceptance_receipts, _acceptance_proof = \
            commitment_proof.issue_recovery_receipt_set(
                acceptance_statement["statement_sha256"],
                commitment_proof.REMOTE_ACCEPTANCE_PURPOSE,
                anchors, locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc,
                now_utc=None, preferred=preferred,
                timeout=timeout, retries=retries, retry_delay=retry_delay,
                issuer=issuer, endpoints=endpoints)
        hook("commit_after_acceptance_proof")
        authorization = commitment_proof.build_authorization(
            doc["commitment"], journal_id, acceptance_statement,
            existence_receipts, acceptance_receipts)
        hook("commit_after_authorization_built")
        commitment_proof.verify_authorization(
            authorization, commitment=doc["commitment"], journal_id=journal_id,
            expected_acceptance_statement=acceptance_statement,
            anchors=anchors, locked_at_utc=locked_at_utc,
            cutoff_utc=cutoff_utc,
            prediction_gen_times_utc=[
                r["gen_time_utc"] for r in data["receipts"]],
            publication_time_utc=doc["publication_time_utc"])
        final_data = dict(data)
        final_data["journal_id"] = journal_id
        final_data["authorization"] = authorization
        doc = recovery.write_journal(journal_path, kind, final_data)
        hook("commit_after_final_journal")
    except (commitment_proof.CommitmentProofError,
            recovery.RecoveryError) as exc:
        _fail_closed_abort(
            store, store_spec, journal_path, kind, season, week,
            doc["journal_sha256"], journal_id,
            "recovery authorization failed closed: " + str(exc), label)
    return doc, record, post_commit_s


def _write_ats40_lock(archive_root, artifacts, cutoff_utc, schedule_games,
                      fault_hook=None):
    """Exclusive immutable write of final pre-validated frozen bytes."""
    try:
        return recovery.write_new_primary(
            archive_root, artifacts, cutoff_utc, schedule_games,
            fault_hook=fault_hook)
    except recovery.RecoveryError as exc:
        raise OperationalGateError(str(exc)) from exc


def publish_strict(archive_root, payload, manifest, path_shadow, cutoff_utc,
                   schedule_games, anchors, registry, holder, *, season, week,
                   now_utc, window_open_utc, official=True, evidence_store=None,
                   preferred=None, timeout=30, retries=2, retry_delay=0.0,
                   issuer=None, endpoints=None,
                   independent_human_evidence_review=False,
                   human_evidence_review_status="NOT_PERFORMED",
                   clock=None, fault_hook=None, recovery_journal=None,
                   primary_archive_root=None):
    """Actual ATS 4.0 publication path with time rechecks and remote reservations."""
    registry_policy = _validate_registry_gate(
        registry, official=official, label="primary publication")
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
    production_anchors = _production_anchors_or_error() if official else None
    authority_gate = _validate_anchor_gate(
        anchors, official=official, endpoints=endpoints,
        production_anchors=production_anchors, label="primary publication")
    if official and not recovery_journal:
        raise OperationalGateError(
            "official primary publication requires a mandatory recovery journal")
    prior_gate = None
    if official and week > 16:
        root_for_prior = primary_archive_root or archive_root
        try:
            prior_gate = readiness.prior_week_completion_gate(
                root_for_prior, season, week, now_utc=now_s, anchors=anchors,
                evidence_store=evidence_store, allow_synthetic=False)
        except (readiness.ReadinessError, ValueError) as exc:
            raise OperationalGateError(
                "prior-week completion gate failed: " + str(exc)) from exc
    existing = custody._duplicate_exists(archive_root, season, week)
    if existing is not None:
        raise custody.DuplicateCustodiedLockError(
            "duplicate lock rejected; existing first-lock file: " + existing)
    try:
        prepared = custody.prepare_ats36_lock(
            payload_doc, manifest, path_shadow, evidence_store=evidence_store)
    except ValueError as exc:
        raise OperationalGateError("complete binding preparation failed: " + str(exc)) from exc
    reservation_outcome = None
    reservation_record = None
    try:
        outcome = registry.reserve(
            season, week, prepared["lock_sha256"], holder,
            metadata=dict(binding_sha256=prepared["binding_sha256"],
                          path_shadow_sha256=prepared["path_shadow_sha256"],
                          reservation_registry_kind=registry_policy["registry_kind"],
                          shared_remote_atomic=registry_policy["shared_remote_atomic"]),
            now_utc=now_s)
    except resmod.ReservationError as exc:
        raise OperationalGateError("reservation failed closed: " + str(exc)) from exc
    reservation_record = outcome["record"]
    reservation_outcome = dict(created=outcome["created"], retry=outcome["retry"],
                               conflict=False)
    # Trusted time recheck immediately after reservation/network work.
    post_reservation_s = _sample_publication_time(
        clock, label="post-reservation", locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    try:
        post_reservation_gate = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=post_reservation_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official,
            label="post-reservation")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    # Network operation: TSA receipt issuance with fallback.
    fb = fallback.issue_with_fallback(
        prepared["binding_sha256"], anchors, payload_doc["locked_at_utc"],
        cut_s, now_utc=now_s, preferred=preferred,
        minimum_authorities=2, minimum_operators=2, timeout=timeout,
        retries=retries, retry_delay=retry_delay, issuer=issuer,
        endpoints=endpoints, purpose=p40.PRIMARY_TIMESTAMP_PURPOSE)
    # Trusted time recheck immediately after TSA network work and crypto gate.
    post_network_s = _sample_publication_time(
        clock, label="post-network", locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    gate_doc["independent_timestamp_proof"] = True
    try:
        post_gate = runtime.publication_gate(
            gate_doc, season=season, week=week, now_utc=post_network_s,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            binding_sha256=prepared["binding_sha256"],
            receipts=fb["receipts"], anchors=anchors,
            purpose=p40.PRIMARY_TIMESTAMP_PURPOSE, official=official)
    except (runtime.RuntimeGateError, crypto.CryptoReceiptError) as exc:
        raise OperationalGateError(str(exc)) from exc
    pre_write_s = _sample_publication_time(
        clock, label="pre-write", locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    try:
        prewrite_gate = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=pre_write_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official,
            label="pre-write publication")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    try:
        artifacts = recovery.build_primary_artifacts(
            payload_doc, manifest, path_shadow, fb["receipts"], anchors,
            reservation_record, fb["custody"], claims, pre_write_s, cut_s,
            schedule_games, prepared=prepared)
    except recovery.RecoveryError as exc:
        raise OperationalGateError(str(exc)) from exc
    commitment_doc = None
    post_commit_s = None
    reservation_registry_spec = _reservation_registry_spec(registry)
    if recovery_journal:
        store_spec = _commitment_store_for(
            registry, official=official, label="primary publication")
        commitment = recovery.build_commitment(
            "primary", destination_root=archive_root, artifacts=artifacts,
            reservation=reservation_record, receipts=fb["receipts"],
            anchors=anchors, payload=payload_doc,
            publication_time_utc=pre_write_s, cutoff_utc=cut_s,
            commitment_store=store_spec,
            reservation_registry=reservation_registry_spec,
            schedule_games=schedule_games)
        commitment_doc, _record, post_commit_s = _commit_recovery_journal(
            recovery_journal, "primary",
            dict(archive_root=str(archive_root), payload=payload_doc,
                 manifest=manifest, path_shadow=path_shadow,
                 receipts=fb["receipts"], anchors=anchors,
                 reservation=reservation_record, custody=fb["custody"],
                 claims=claims, cutoff_utc=cut_s, schedule_games=schedule_games,
                 publication_time_utc=pre_write_s, official=bool(official),
                 evidence_store=str(evidence_store) if evidence_store else None,
                 commitment=commitment, commitment_store=store_spec,
                 reservation_registry=reservation_registry_spec),
            store_spec, clock=clock,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            label="primary publication", anchors=anchors,
            preferred=preferred, timeout=timeout, retries=retries,
            retry_delay=retry_delay, issuer=issuer, endpoints=endpoints,
            fault_hook=fault_hook)
    written = _write_ats40_lock(
        archive_root, artifacts, cut_s, schedule_games, fault_hook=fault_hook)
    if recovery_journal:
        try:
            Path(recovery_journal).unlink()
        except FileNotFoundError:
            pass
    actual_pub_s = artifacts["publication_time_utc"]
    written = dict(written)
    written.update({
        "custody": fb["custody"], "reservation": reservation_record,
        "written_at_utc": actual_pub_s, "published_at_utc": actual_pub_s,
        "prewrite_gate": prewrite_gate,
    })
    written["reservation_outcome"] = reservation_outcome
    written["reservation_policy"] = registry_policy
    written["authority_gate"] = authority_gate
    written["prior_week_completion"] = prior_gate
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
        "post_reservation": post_reservation_gate,
        "post_receipt_crypto": post_gate,
        "pre_write": written["prewrite_gate"],
    }
    rechecks = {
        "initial_gate_time_utc": now_s,
        "post_reservation_recheck_at_utc": post_reservation_s,
        "post_network_recheck_at_utc": post_network_s,
        "pre_write_recheck_at_utc": pre_write_s,
        "actual_publication_time_utc": actual_pub_s,
        "trusted_clock_rechecks": 5 if post_commit_s is not None else 4,
    }
    if post_commit_s is not None:
        rechecks["post_commitment_recheck_at_utc"] = post_commit_s
    written["trusted_time_rechecks"] = rechecks
    if commitment_doc is not None:
        written["recovery_journal_sha256"] = commitment_doc["journal_sha256"]
        written["recovery_commitment_sha256"] = (
            commitment_doc["commitment"]["commitment_sha256"])
    written["actual_publication_time_utc"] = actual_pub_s
    written["independent_timestamp_proof"] = True
    written["cryptographic_receipt_verification"] = True
    written["boolean_only_timestamp_proof_accepted"] = False
    written["independent_human_evidence_review"] = (
        claims["independent_human_evidence_review"])
    written["human_evidence_review_status"] = claims["human_evidence_review_status"]
    written["no_bet"] = p40.NO_BET
    try:
        verification = archive40.verify_archive_root(
            archive_root, anchors, season=season, week=week,
            expected_digest=written["lock_sha256"],
            evidence_store=evidence_store, allow_synthetic=not official,
            require_reservation=True, now_utc=actual_pub_s)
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
                        human_evidence_review_status="NOT_PERFORMED",
                        clock=None, fault_hook=None, recovery_journal=None,
                        primary_archive_root=None):
    """Actual separate Path archive publication with strict gates and no grading."""
    registry_policy = _validate_registry_gate(
        registry, official=official, label="Path publication")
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
    production_anchors = _production_anchors_or_error() if official else None
    authority_gate = _validate_anchor_gate(
        anchors, official=official, endpoints=endpoints,
        production_anchors=production_anchors, label="Path publication")
    if official and not recovery_journal:
        raise OperationalGateError(
            "official Path publication requires a mandatory recovery journal")
    prior_gate = None
    if official and week > 16:
        if primary_archive_root is None:
            raise OperationalGateError(
                "official Path publication requires primary_archive_root for the "
                "prior-week completion gate")
        try:
            prior_gate = readiness.prior_week_completion_gate(
                primary_archive_root, season, week, now_utc=now_s,
                anchors=anchors, evidence_store=evidence_store,
                allow_synthetic=False)
        except (readiness.ReadinessError, ValueError) as exc:
            raise OperationalGateError(
                "prior-week completion gate failed: " + str(exc)) from exc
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
                          synthetic_only=bool(path_synthetic),
                          reservation_registry_kind=registry_policy["registry_kind"],
                          shared_remote_atomic=registry_policy["shared_remote_atomic"]),
            now_utc=now_s)
    except resmod.ReservationError as exc:
        raise OperationalGateError("Path reservation failed closed: " + str(exc)) from exc
    reservation_record = outcome["record"]
    post_reservation_s = _sample_publication_time(
        clock, label="Path post-reservation",
        locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    try:
        post_reservation_gate = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=post_reservation_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official,
            label="Path post-reservation")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    fb = pa.issue_path_with_fallback(
        record["binding_sha256"], anchors, payload_doc["locked_at_utc"],
        cut_s, now_utc=now_s, preferred=preferred, retries=retries,
        retry_delay=retry_delay, issuer=issuer, timeout=timeout,
        endpoints=endpoints)
    post_network_s = _sample_publication_time(
        clock, label="Path post-network",
        locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    gate_doc["independent_timestamp_proof"] = True
    try:
        post_gate = runtime.publication_gate(
            gate_doc, season=season, week=week, now_utc=post_network_s,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            binding_sha256=record["binding_sha256"], receipts=fb["receipts"],
            anchors=anchors, purpose=p40.PATH_TIMESTAMP_PURPOSE, official=official)
    except (runtime.RuntimeGateError, crypto.CryptoReceiptError) as exc:
        raise OperationalGateError(str(exc)) from exc
    path_claims = dict(claims,
                       attempts=fb["attempts"],
                       failed_authorities=fb["failed_authorities"])
    pre_write_s = _sample_publication_time(
        clock, label="Path pre-write", locked_at_utc=payload_doc["locked_at_utc"],
        window_open_utc=open_s, cutoff_utc=cut_s)
    try:
        prewrite_gate = runtime.publication_preflight_gate(
            gate_doc, season=season, week=week, now_utc=pre_write_s,
            locked_at_utc=payload_doc.get("locked_at_utc"),
            window_open_utc=open_s, cutoff_utc=cut_s, official=official,
            label="Path pre-write publication")
    except runtime.RuntimeGateError as exc:
        raise OperationalGateError(str(exc)) from exc
    try:
        artifacts = recovery.build_path_artifacts(
            path_shadow, payload_doc, manifest, fb["receipts"], anchors,
            reservation_record, fb["custody"], path_claims, pre_write_s, cut_s,
            warning=warning,
            prepared=dict(archive_sha256=record["archive_sha256"],
                          binding_sha256=record["binding_sha256"]))
    except recovery.RecoveryError as exc:
        raise OperationalGateError(str(exc)) from exc
    commitment_doc = None
    post_commit_s = None
    reservation_registry_spec = _reservation_registry_spec(registry)
    if recovery_journal:
        store_spec = _commitment_store_for(
            registry, official=official, label="Path publication")
        commitment = recovery.build_commitment(
            "path", destination_root=path_archive_root, artifacts=artifacts,
            reservation=reservation_record, receipts=fb["receipts"],
            anchors=anchors, payload=payload_doc,
            publication_time_utc=pre_write_s, cutoff_utc=cut_s,
            commitment_store=store_spec,
            reservation_registry=reservation_registry_spec)
        commitment_doc, _record, post_commit_s = _commit_recovery_journal(
            recovery_journal, "path",
            dict(path_archive_root=str(path_archive_root),
                 payload=payload_doc, manifest=manifest, path_shadow=path_shadow,
                 receipts=fb["receipts"], anchors=anchors,
                 reservation=reservation_record, custody=fb["custody"],
                 claims=path_claims, cutoff_utc=cut_s,
                 publication_time_utc=pre_write_s, official=bool(official),
                 evidence_store=str(evidence_store) if evidence_store else None,
                 warning=warning, commitment=commitment,
                 commitment_store=store_spec,
                 reservation_registry=reservation_registry_spec),
            store_spec, clock=clock,
            locked_at_utc=payload_doc["locked_at_utc"],
            window_open_utc=open_s, cutoff_utc=cut_s,
            label="Path publication", anchors=anchors,
            preferred=preferred, timeout=timeout, retries=retries,
            retry_delay=retry_delay, issuer=issuer, endpoints=endpoints,
            fault_hook=fault_hook)
    try:
        written = recovery.write_new_path(root, artifacts, fault_hook=fault_hook)
    except recovery.RecoveryError as exc:
        raise OperationalGateError(str(exc)) from exc
    if recovery_journal:
        try:
            Path(recovery_journal).unlink()
        except FileNotFoundError:
            pass
    actual_pub_s = pre_write_s
    try:
        verified = archive40.verify_path_archive_root(
            root, anchors, season=season, week=week,
            source_payload=payload_doc, store_root=evidence_store,
            now_utc=actual_pub_s, require_reservation=True)
    except archive40.ArchiveVerificationError as exc:
        raise OperationalGateError("post-write Path verification failed: " +
                                   str(exc)) from exc
    return {
        "archive_path": written["archive_path"],
        "timestamps_path": written["timestamps_path"],
        "archive_sha256": written["archive_sha256"],
        "binding_sha256": written["binding_sha256"],
        "path_shadow_sha256": record["archive"]["path_shadow_sha256"],
        "bundle_sha256": written["bundle_sha256"],
        "path_predictions": 32,
        "path_shadow_graded": False,
        "included_in_grading": False,
        "graded": False,
        "reservation": reservation_record,
        "reservation_outcome": dict(created=outcome["created"], retry=outcome["retry"]),
        "reservation_policy": registry_policy,
        "authority_gate": authority_gate,
        "prior_week_completion": prior_gate,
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
            "post_reservation": post_reservation_gate,
            "post_receipt_crypto": post_gate,
            "pre_write": prewrite_gate,
        },
        "trusted_time_rechecks": dict({
            "initial_gate_time_utc": now_s,
            "post_reservation_recheck_at_utc": post_reservation_s,
            "post_network_recheck_at_utc": post_network_s,
            "pre_write_recheck_at_utc": pre_write_s,
            "actual_publication_time_utc": actual_pub_s,
            "trusted_clock_rechecks": 5 if post_commit_s is not None else 4,
        }, **(({"post_commitment_recheck_at_utc": post_commit_s})
               if post_commit_s is not None else {})),
        "recovery_journal_sha256": (commitment_doc["journal_sha256"]
                                    if commitment_doc is not None else None),
        "recovery_commitment_sha256": (
            commitment_doc["commitment"]["commitment_sha256"]
            if commitment_doc is not None else None),
        "actual_publication_time_utc": actual_pub_s,
        "written_at_utc": actual_pub_s,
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
