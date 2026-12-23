"""Independently verifiable RFC 3161 custody for ATS 4.0 recovery commitments.

The canonical recovery commitment is built first without any proof fields, so
there is no circular hash dependency. Two separate proofs are then obtained:

* commitment existence proof: RFC 3161 receipts over the exact canonical
  commitment digest, binding journal identity, frozen bundle digests,
  prediction receipt digests, reservation identity, pinned remote destination
  and cutoff;
* remote acceptance proof: RFC 3161 receipts over a statement that binds the
  commitment digest to the live pinned remote ref, observed remote head and
  exact remote commitment record digest after the remote ref was read back.

Existence is not acceptance. Recovery requires both independent proofs before
cutoff. Missing, wrong, late, replayed or tampered evidence fails closed.
"""
from __future__ import annotations

import hashlib
import time

from ats35 import tsa
from ats38 import hardening as h38
from ats40 import crypto, reservations
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields

AUTHORIZATION_VERSION = "ats40-recovery-authorization-1.0"
ACCEPTANCE_STATEMENT_VERSION = "ats40-recovery-remote-acceptance-1.0"
COMMITMENT_EXISTENCE_PURPOSE = "ATS40_RECOVERY_COMMITMENT"
REMOTE_ACCEPTANCE_PURPOSE = "ATS40_RECOVERY_REMOTE_ACCEPTANCE"
MIN_AUTHORITIES = 2
MIN_OPERATORS = 2


class CommitmentProofError(ValueError):
    """Raised when recovery authorization custody fails closed."""


def _require(condition, message):
    if not condition:
        raise CommitmentProofError(str(message))


def _canon_sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _strict_parse(value, label):
    try:
        return parse_utc(value)
    except TimestampError as exc:
        raise CommitmentProofError(label + ": " + str(exc)) from exc


def _hex64(value):
    return h38.is_hex64(value)


def build_acceptance_statement(kind, season, week, commitment,
                               commitment_store, journal_id, remote_record,
                               remote_head_oid):
    """Build the canonical remote acceptance statement.

    This statement is not part of the commitment digest. It binds the already
    computed commitment digest to the live durable acceptance observation.
    """
    if kind not in ("primary", "path"):
        raise CommitmentProofError("recovery kind must be primary or path")
    if not isinstance(commitment, dict) or not _hex64(commitment.get("commitment_sha256")):
        raise CommitmentProofError("canonical commitment is required")
    if not isinstance(commitment_store, dict):
        raise CommitmentProofError("commitment store spec is required")
    if not _hex64(journal_id):
        raise CommitmentProofError("journal_id must be lowercase 64-character hex")
    if not isinstance(remote_record, dict):
        raise CommitmentProofError("durable commitment record is required")
    store_type = commitment_store.get("type")
    if store_type == "git-ref-remote":
        remote = reservations.normalize_remote(commitment_store.get("remote"))
        ref_prefix = (commitment_store.get("ref_prefix") or
                      "refs/ats40-recovery-commitments").rstrip("/")
        ref = f"{ref_prefix}/{int(season)}/week-{int(week):02d}/{kind}"
        local_root = None
        if not isinstance(remote_head_oid, str) or not remote_head_oid.strip():
            raise CommitmentProofError(
                "remote acceptance requires the observed pinned remote ref head")
        scope = "durable_pinned_remote_acceptance"
    elif store_type == "local-file-synthetic":
        remote = None
        ref = None
        local_root = reservations.normalize_destination(commitment_store.get("root"))
        if remote_head_oid is not None:
            raise CommitmentProofError("local synthetic acceptance cannot claim a remote head")
        scope = "local_synthetic_durable_record"
    else:
        raise CommitmentProofError(
            "unsupported commitment store type: " + str(store_type))
    if remote_record.get("kind") != kind or \
            int(remote_record.get("season", -1)) != int(season) or \
            int(remote_record.get("week", -1)) != int(week):
        raise CommitmentProofError("durable record season/week/kind mismatch")
    if remote_record.get("journal_id") != journal_id:
        raise CommitmentProofError("durable record journal identity mismatch")
    if remote_record.get("commitment_sha256") != commitment["commitment_sha256"] or \
            remote_record.get("commitment") != commitment:
        raise CommitmentProofError("durable record commitment mismatch")
    body = {
        "version": ACCEPTANCE_STATEMENT_VERSION,
        "kind": kind,
        "season": int(season),
        "week": int(week),
        "journal_id": journal_id,
        "commitment_sha256": commitment["commitment_sha256"],
        "commitment_store_sha256": _canon_sha(commitment_store),
        "store_type": store_type,
        "pinned_remote_destination": remote,
        "remote_ref": ref,
        "local_store_root": local_root,
        "remote_record_sha256": _canon_sha(remote_record),
        "remote_head_oid": remote_head_oid,
        "acceptance_scope": scope,
    }
    body["statement_sha256"] = _canon_sha(body)
    return body


def _ordered_authorities(anchors, preferred):
    if not isinstance(anchors, dict) or not anchors:
        raise CommitmentProofError("pinned anchors are required")
    if preferred is None:
        order = list(anchors)
    else:
        order = list(preferred)
        for aid in order:
            if aid not in anchors:
                raise CommitmentProofError(
                    "recovery proof order contains unpinned authority: " + str(aid))
        for aid in anchors:
            if aid not in order:
                order.append(aid)
    return order


def issue_recovery_receipt_set(binding_sha256, purpose, anchors, *,
                               locked_at_utc, cutoff_utc, now_utc=None,
                               preferred=None, timeout=30, retries=2,
                               retry_delay=0.0, issuer=None, endpoints=None,
                               root_pems=None, minimum_authorities=MIN_AUTHORITIES,
                               minimum_operators=MIN_OPERATORS):
    """Issue and verify independent RFC 3161 receipts for recovery evidence.

    This uses the same pinned TSA roots and OpenSSL verification as prediction
    receipts, with a distinct purpose string so proofs cannot be swapped.
    """
    _require(_hex64(binding_sha256),
             "recovery proof binding SHA-256 invalid")
    _require(isinstance(purpose, str) and purpose,
             "recovery proof purpose is required")
    order = _ordered_authorities(anchors, preferred)
    receipts = []
    verified = []
    verified_authorities = set()
    verified_operators = set()
    response_hashes = set()
    attempts = []
    started_ns = time.monotonic()
    for aid in order:
        if (len(receipts) >= minimum_authorities and
                len(verified_operators) >= minimum_operators):
            break
        anchor = anchors[aid]
        if aid in verified_authorities:
            continue
        if anchor.get("operator") in verified_operators:
            attempts.append(dict(authority_id=aid, operator=anchor.get("operator"),
                                 status="skipped_same_operator", attempt=0,
                                 error="operator already verified; not independent"))
            continue
        accepted = None
        for attempt in range(1, max(1, int(retries)) + 1):
            entry = dict(authority_id=aid, operator=anchor.get("operator"),
                         attempt=attempt, status="failed", error=None)
            try:
                if issuer is not None:
                    rec = issuer(
                        aid, binding_sha256, locked_at_utc, cutoff_utc,
                        anchors, purpose=purpose, now_utc=now_utc,
                        timeout=timeout, endpoints=endpoints)
                else:
                    rec = tsa.issue_receipt(
                        aid, binding_sha256, locked_at_utc, cutoff_utc,
                        anchors, purpose=purpose, now_utc=now_utc,
                        timeout=timeout, endpoints=endpoints)
                meta = crypto.verify_receipt_cryptographic(
                    rec, binding_sha256, purpose, anchors, root_pems=root_pems,
                    locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc)
                _require(rec.get("authority_id") == aid,
                         "recovery issuer returned wrong authority")
                _require(meta.get("operator") == anchor.get("operator"),
                         "recovery issuer returned wrong operator")
                _require(meta.get("operator") not in verified_operators,
                         "recovery proof operator is not independent")
                _require(rec.get("response_sha256") not in response_hashes,
                         "duplicate recovery timestamp response bytes")
                accepted = rec
                accepted_meta = meta
                entry.update(status="verified",
                             gen_time_utc=meta.get("gen_time_utc"),
                             serial=meta.get("serial"))
                attempts.append(entry)
                break
            except Exception as exc:
                entry["error"] = type(exc).__name__ + ": " + str(exc)
                attempts.append(entry)
                if attempt < max(1, int(retries)) and retry_delay > 0:
                    time.sleep(retry_delay)
        if accepted is not None:
            receipts.append(accepted)
            verified.append(accepted_meta)
            verified_authorities.add(aid)
            verified_operators.add(anchor.get("operator"))
            response_hashes.add(accepted.get("response_sha256"))
    if (len(receipts) < minimum_authorities or
            len(verified_operators) < minimum_operators):
        raise CommitmentProofError(
            "recovery RFC3161 custody failed: got %d authorities and %d operators; "
            "need %d and %d" % (len(receipts), len(verified_operators),
                                minimum_authorities, minimum_operators))
    # Each receipt was verified with OpenSSL above. Recovery re-verifies the
    # complete raw set from scratch; here avoid a duplicate OpenSSL pass.
    proof = {
        "version": "ats40-cryptographic-receipt-verification-1.0",
        "verified": True,
        "cryptographic": True,
        "openssl_rfc3161_verified": True,
        "boolean_only_rejected": True,
        "binding_sha256": binding_sha256,
        "purpose": purpose,
        "locked_at_utc": locked_at_utc,
        "cutoff_utc": cutoff_utc,
        "distinct_authorities": len(verified_authorities),
        "distinct_operators": len(verified_operators),
        "receipt_count": len(verified),
        "receipts": verified,
        "attempts": attempts,
        "elapsed_seconds": round(time.monotonic() - started_ns, 6),
    }
    return receipts, proof


def build_authorization(commitment, journal_id, acceptance_statement,
                        existence_receipts, acceptance_receipts):
    """Assemble separate existence and remote acceptance custody evidence."""
    if not isinstance(commitment, dict) or not _hex64(commitment.get("commitment_sha256")):
        raise CommitmentProofError("canonical commitment required for authorization")
    if not _hex64(journal_id):
        raise CommitmentProofError("journal_id required for authorization")
    if not isinstance(acceptance_statement, dict) or \
            not _hex64(acceptance_statement.get("statement_sha256")):
        raise CommitmentProofError("remote acceptance statement required")
    if acceptance_statement.get("commitment_sha256") != commitment["commitment_sha256"]:
        raise CommitmentProofError("acceptance statement commitment mismatch")
    if acceptance_statement.get("journal_id") != journal_id:
        raise CommitmentProofError("acceptance statement journal identity mismatch")
    if not isinstance(existence_receipts, list) or not existence_receipts:
        raise CommitmentProofError("commitment existence receipts required")
    if not isinstance(acceptance_receipts, list) or not acceptance_receipts:
        raise CommitmentProofError("remote acceptance receipts required")
    body = {
        "version": AUTHORIZATION_VERSION,
        "journal_id": journal_id,
        "commitment_sha256": commitment["commitment_sha256"],
        "commitment_existence": {
            "purpose": COMMITMENT_EXISTENCE_PURPOSE,
            "binding_sha256": commitment["commitment_sha256"],
            "receipts": existence_receipts,
        },
        "remote_acceptance": {
            "purpose": REMOTE_ACCEPTANCE_PURPOSE,
            "binding_sha256": acceptance_statement["statement_sha256"],
            "statement": acceptance_statement,
            "receipts": acceptance_receipts,
        },
        "separate_existence_and_acceptance_proofs": True,
        "self_reported_git_commit_time_used": False,
        "absence_of_abort_marker_used_as_authorization": False,
    }
    body["authorization_sha256"] = _canon_sha(body)
    return body


def _validate_proof_block(block, *, purpose, binding_sha256, name):
    if not isinstance(block, dict):
        raise CommitmentProofError("recovery " + name + " proof missing")
    if block.get("purpose") != purpose:
        raise CommitmentProofError("recovery " + name + " purpose mismatch")
    if block.get("binding_sha256") != binding_sha256:
        raise CommitmentProofError("recovery " + name + " binding mismatch")
    receipts = block.get("receipts")
    if not isinstance(receipts, list) or not receipts:
        raise CommitmentProofError("recovery " + name + " receipts missing")
    return receipts


def verify_authorization(authorization, *, commitment, journal_id,
                         expected_acceptance_statement, anchors,
                         locked_at_utc, cutoff_utc, prediction_gen_times_utc,
                         publication_time_utc, root_pems=None):
    """Independently verify both proofs and all chronology constraints."""
    if not isinstance(authorization, dict) or \
            authorization.get("version") != AUTHORIZATION_VERSION:
        raise CommitmentProofError(
            "recovery journal authorization missing or invalid version")
    body = {k: v for k, v in authorization.items() if k != "authorization_sha256"}
    stored_sha = authorization.get("authorization_sha256")
    if not isinstance(stored_sha, str) or stored_sha != _canon_sha(body):
        raise CommitmentProofError("recovery authorization digest mismatch")
    if authorization.get("journal_id") != journal_id:
        raise CommitmentProofError("recovery authorization journal identity mismatch")
    if authorization.get("commitment_sha256") != commitment.get("commitment_sha256"):
        raise CommitmentProofError("recovery authorization commitment mismatch")
    if authorization.get("separate_existence_and_acceptance_proofs") is not True:
        raise CommitmentProofError("recovery authorization must separate proofs")
    if authorization.get("self_reported_git_commit_time_used") is not False:
        raise CommitmentProofError("self-reported Git commit time cannot authorize recovery")
    if authorization.get("absence_of_abort_marker_used_as_authorization") is not False:
        raise CommitmentProofError("absence of abort marker cannot authorize recovery")

    existence_block = authorization.get("commitment_existence")
    existence_receipts = _validate_proof_block(
        existence_block, purpose=COMMITMENT_EXISTENCE_PURPOSE,
        binding_sha256=commitment["commitment_sha256"],
        name="commitment existence")
    acceptance_block = authorization.get("remote_acceptance")
    if not isinstance(acceptance_block, dict):
        raise CommitmentProofError("recovery remote acceptance proof missing")
    acceptance_statement = acceptance_block.get("statement")
    if not isinstance(acceptance_statement, dict):
        raise CommitmentProofError("recovery remote acceptance statement missing")
    statement_body = {k: v for k, v in acceptance_statement.items()
                      if k != "statement_sha256"}
    if acceptance_statement.get("statement_sha256") != _canon_sha(statement_body):
        raise CommitmentProofError("recovery remote acceptance statement digest mismatch")
    if acceptance_statement != expected_acceptance_statement:
        raise CommitmentProofError(
            "recovery remote acceptance statement differs from live pinned remote facts")
    acceptance_sha = acceptance_statement["statement_sha256"]
    acceptance_receipts = _validate_proof_block(
        acceptance_block, purpose=REMOTE_ACCEPTANCE_PURPOSE,
        binding_sha256=acceptance_sha, name="remote acceptance")

    try:
        existing = crypto.verify_receipt_set(
            existence_receipts, commitment["commitment_sha256"],
            COMMITMENT_EXISTENCE_PURPOSE, anchors,
            locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc,
            root_pems=root_pems)
        accepted = crypto.verify_receipt_set(
            acceptance_receipts, acceptance_sha,
            REMOTE_ACCEPTANCE_PURPOSE, anchors,
            locked_at_utc=locked_at_utc, cutoff_utc=cutoff_utc,
            root_pems=root_pems)
    except crypto.CryptoReceiptError as exc:
        raise CommitmentProofError(
            "recovery authorization RFC3161 verification failed: " + str(exc)) from exc

    locked_dt = _strict_parse(locked_at_utc, "locked_at_utc")
    cutoff_dt = _strict_parse(cutoff_utc, "cutoff_utc")
    pub_dt = _strict_parse(publication_time_utc, "publication_time_utc")
    try:
        validate_utc_fields(authorization, "recovery_authorization")
    except TimestampError as exc:
        raise CommitmentProofError(
            "recovery authorization timestamp rejected: " + str(exc)) from exc
    if not (locked_dt <= pub_dt < cutoff_dt):
        raise CommitmentProofError(
            "recovery publication time must be at/after lock and before cutoff")
    pred_gens = sorted(_strict_parse(x, "prediction_receipt_gen_time_utc")
                       for x in prediction_gen_times_utc)
    if not pred_gens:
        raise CommitmentProofError("prediction receipt genTimes are required")
    if pub_dt < max(pred_gens):
        raise CommitmentProofError(
            "recovery publication time predates prediction receipt issuance")
    ex_map = {r["authority_id"]: _strict_parse(r["gen_time_utc"],
                                               "existence_gen_time_utc")
              for r in existing["receipts"]}
    ac_map = {r["authority_id"]: _strict_parse(r["gen_time_utc"],
                                               "acceptance_gen_time_utc")
              for r in accepted["receipts"]}
    if min(ex_map.values()) < max(pred_gens):
        raise CommitmentProofError(
            "recovery commitment existence receipt predates prediction receipt issuance")
    for aid in sorted(set(ex_map) & set(ac_map)):
        if ac_map[aid] < ex_map[aid]:
            raise CommitmentProofError(
                "recovery remote acceptance receipt predates existence receipt for " + aid)
    if min(ac_map.values()) < max(ex_map.values()):
        raise CommitmentProofError(
            "recovery remote acceptance receipt predates commitment existence proof")
    # A remote acceptance proof must be for a pinned remote and observed ref
    # head; the statement already binds those values.
    if acceptance_statement.get("store_type") == "git-ref-remote":
        if not acceptance_statement.get("pinned_remote_destination") or \
                not acceptance_statement.get("remote_ref") or \
                not acceptance_statement.get("remote_head_oid"):
            raise CommitmentProofError(
                "remote acceptance proof missing pinned remote, ref or head")
    return {
        "version": AUTHORIZATION_VERSION,
        "verified": True,
        "separate_proofs": True,
        "commitment_existence": dict(
            existing,
            proof_kind="commitment_existence",
            does_not_prove_remote_acceptance=True),
        "remote_acceptance": dict(
            accepted,
            proof_kind="durable_remote_acceptance",
            statement=acceptance_statement,
            pinned_remote_destination=acceptance_statement.get("pinned_remote_destination"),
            remote_ref=acceptance_statement.get("remote_ref"),
            remote_head_oid=acceptance_statement.get("remote_head_oid"),
            remote_record_sha256=acceptance_statement.get("remote_record_sha256"),
            does_not_prove_commitment_existence_alone=True),
        "commitment_existence_precutoff": True,
        "remote_acceptance_precutoff": True,
        "self_reported_git_commit_time_used": False,
        "absence_of_abort_marker_used_as_authorization": False,
    }
