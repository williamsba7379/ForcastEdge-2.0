#!/usr/bin/env python3
"""Demonstrate separate pre-cutoff proof custody and durable remote acceptance.

Research only. NO BET. Uses only temporary synthetic RFC3161 TSAs, temporary
bare Git repositories and temporary archives. No real lock or grade is made.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import (
    commitment_proof,
    operational,
    protocol as p40,
    recovery,
    rehearsals,
    reservations,
)
from ats40.timeparse import parse_utc, zulu

HERE = Path(__file__).resolve().parent
EXISTENCE_PURPOSE = commitment_proof.COMMITMENT_EXISTENCE_PURPOSE
ACCEPTANCE_PURPOSE = commitment_proof.REMOTE_ACCEPTANCE_PURPOSE


class StopAfterFinal(Exception):
    pass


class SequenceClock:
    def __init__(self, values):
        self.values = list(values)
        self.index = 0
        self.last = self.values[-1]

    def __call__(self):
        if self.index < len(self.values):
            self.last = self.values[self.index]
            self.index += 1
        return self.last


def _make_remote(path):
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return str(path)


def _archive_files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file())


def _receipt_summary(receipts):
    return [{
        "authority_id": r.get("authority_id"),
        "operator": r.get("operator"),
        "endpoint": r.get("endpoint"),
        "purpose": r.get("purpose"),
        "gen_time_utc": r.get("gen_time_utc"),
        "serial": r.get("serial"),
        "response_sha256": r.get("response_sha256"),
        "signer_cert_der_sha256": r.get("signer_cert_der_sha256"),
        "anchor_root_der_sha256": r.get("anchor_root_der_sha256"),
        "openssl_ts_verify": r.get("openssl_ts_verify"),
        "openssl_signer_verify": r.get("openssl_signer_verify"),
    } for r in receipts]


def _publish_and_hold_final(mode, base, inputs, registry, journal, tsas,
                            preferred):
    def hook(stage):
        if stage == "commit_after_final_journal":
            raise StopAfterFinal("journal final, archive not written yet")

    common = dict(
        season=2026, week=17, now_utc=inputs["now_s"],
        window_open_utc=inputs["open_s"], official=False,
        evidence_store=inputs["store_root"], preferred=preferred, retries=1,
        recovery_journal=str(journal), fault_hook=hook)
    try:
        if mode == "primary":
            operational.publish_strict(
                base / "archive", inputs["payload"], inputs["manifest"],
                inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"],
                inputs["anchors"], registry, "demo-primary",
                issuer=rehearsals.make_synthetic_issuer(tsas), **common)
        else:
            operational.publish_path_strict(
                base / "path_archive", inputs["path_shadow"], inputs["payload"],
                inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
                registry, "demo-path",
                issuer=rehearsals.make_synthetic_issuer(
                    tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                warning="SYNTHETIC ATS 4.0 AUTHORIZATION DEMO. NO BET.",
                **common)
    except StopAfterFinal:
        pass
    return recovery.load_journal(journal)


def _positive_case(mode, base, tsas, preferred):
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=10)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = now_dt + timedelta(hours=6)
    inputs = rehearsals.make_week_inputs(
        base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    bare = _make_remote(base / "registry.git")
    registry = reservation.GitRefReservationRegistry(
        bare, ref_prefix="refs/demo-reservations")
    journal = base / "journal.json"
    doc = _publish_and_hold_final(mode, base, inputs, registry, journal,
                                  tsas, preferred)
    kind = mode
    season = int(inputs["payload"]["season"])
    week = int(inputs["payload"]["week"])
    commitment = doc["commitment"]
    journal_id = doc["journal_id"]
    store = reservations.commitment_registry_for_spec(
        doc["commitment_store"])
    live_record = store.read(kind, season, week)
    live_head = store.observed_head(kind, season, week)
    abort = store.read_abort(kind, season, week)
    acceptance_expected = commitment_proof.build_acceptance_statement(
        kind, season, week, commitment, doc["commitment_store"], journal_id,
        live_record, live_head)
    auth = doc["authorization"]
    verified_auth = commitment_proof.verify_authorization(
        auth, commitment=commitment, journal_id=journal_id,
        expected_acceptance_statement=acceptance_expected,
        anchors=doc["anchors"],
        locked_at_utc=inputs["payload"]["locked_at_utc"],
        cutoff_utc=doc["cutoff_utc"],
        prediction_gen_times_utc=[
            r["gen_time_utc"] for r in doc["receipts"]],
        publication_time_utc=doc["publication_time_utc"])
    ex_receipts = auth["commitment_existence"]["receipts"]
    ac_receipts = auth["remote_acceptance"]["receipts"]
    statement = auth["remote_acceptance"]["statement"]
    pred_gen = sorted(parse_utc(r["gen_time_utc"]) for r in doc["receipts"])
    ex_gen = sorted(parse_utc(r["gen_time_utc"]) for r in ex_receipts)
    ac_gen = sorted(parse_utc(r["gen_time_utc"]) for r in ac_receipts)
    pub_dt = parse_utc(doc["publication_time_utc"])
    cut_dt = parse_utc(doc["cutoff_utc"])
    chronology = {
        "prediction_receipt_count": len(pred_gen),
        "publication_time_utc": doc["publication_time_utc"],
        "publication_not_before_prediction_receipts":
            bool(pub_dt >= max(pred_gen)),
        "existence_receipt_count": len(ex_gen),
        "existence_not_before_prediction_receipts":
            bool(min(ex_gen) >= max(pred_gen)),
        "remote_acceptance_receipt_count": len(ac_gen),
        "remote_acceptance_not_before_existence":
            bool(min(ac_gen) >= max(ex_gen)),
        "all_proofs_strictly_before_cutoff":
            bool(max(ex_gen + ac_gen) < cut_dt),
        "cutoff_utc": doc["cutoff_utc"],
    }
    proof_checks = {
        "existence_binding_equals_commitment_sha256":
            bool(auth["commitment_existence"]["binding_sha256"] ==
                 commitment["commitment_sha256"]),
        "acceptance_binding_equals_statement_sha256":
            bool(auth["remote_acceptance"]["binding_sha256"] ==
                 statement["statement_sha256"]),
        "existence_purpose_correct":
            bool(auth["commitment_existence"]["purpose"] ==
                 EXISTENCE_PURPOSE),
        "acceptance_purpose_correct":
            bool(auth["remote_acceptance"]["purpose"] ==
                 ACCEPTANCE_PURPOSE),
        "distinct_purposes":
            bool(EXISTENCE_PURPOSE != ACCEPTANCE_PURPOSE and
                 auth["commitment_existence"]["binding_sha256"] !=
                 auth["remote_acceptance"]["binding_sha256"]),
        "separate_existence_and_acceptance_proofs":
            bool(auth["separate_existence_and_acceptance_proofs"] is True),
        "self_reported_git_commit_time_used":
            auth["self_reported_git_commit_time_used"],
        "absence_of_abort_marker_used_as_authorization":
            auth["absence_of_abort_marker_used_as_authorization"],
        "verified_independently_by_commitment_proof":
            bool(verified_auth.get("verified") is True),
        "verified_existence_set_by_openssl":
            bool(verified_auth["commitment_existence"].get(
                "openssl_rfc3161_verified") is True),
        "verified_acceptance_set_by_openssl":
            bool(verified_auth["remote_acceptance"].get(
                "openssl_rfc3161_verified") is True),
    }
    remote_checks = {
        "store_type": doc["commitment_store"]["type"],
        "pinned_remote_destination": commitment["pinned_remote_destination"],
        "commitment_ref": commitment["commitment_ref"],
        "observed_remote_head_oid": live_head,
        "statement_remote_head_oid": statement["remote_head_oid"],
        "statement_remote_ref": statement["remote_ref"],
        "statement_pinned_remote": statement["pinned_remote_destination"],
        "statement_remote_record_sha256": statement["remote_record_sha256"],
        "statement_local_store_root": statement["local_store_root"],
        "statement_acceptance_scope": statement["acceptance_scope"],
        "durable_remote_record_present": live_record is not None,
        "remote_record_journal_id_matches": bool(
            live_record is not None and
            live_record.get("journal_id") == journal_id),
        "remote_record_commitment_matches": bool(
            live_record is not None and
            live_record.get("commitment") == commitment),
        "remote_head_matches_statement": bool(
            live_head == statement["remote_head_oid"]),
        "abort_ref_absent": abort is None,
    }
    # Negative: existence proof alone (acceptance block missing) must reject.
    bad = json.loads(json.dumps(doc))
    bad["authorization"].pop("remote_acceptance")
    body = {k: v for k, v in bad["authorization"].items()
            if k != "authorization_sha256"}
    bad["authorization"]["authorization_sha256"] = \
        commitment_proof._canon_sha(body)
    data = {k: v for k, v in bad.items()
            if k not in ("version", "kind", "journal_sha256")}
    missing_journal = base / "missing_acceptance_journal.json"
    recovery.write_journal(missing_journal, mode, data)
    archive_root = base / ("archive" if mode == "primary" else "path_archive")
    try:
        recovery.recover_from_journal(
            missing_journal, evidence_store=inputs["store_root"],
            pinned_remote=bare)
        missing_rejected = False
        missing_error = None
    except recovery.RecoveryError as exc:
        missing_rejected = True
        missing_error = str(exc)
    missing_files = _archive_files(archive_root)
    # Positive recovery from the authorized final journal.
    recovered = recovery.recover_from_journal(
        journal, evidence_store=inputs["store_root"], pinned_remote=bare)
    cv = recovered.get("commitment_verification", {})
    return {
        "mode": mode,
        "journal_id": journal_id,
        "commitment_version": commitment["version"],
        "commitment_sha256": commitment["commitment_sha256"],
        "commitment_fields_bound": {
            "journal_id": commitment["journal_id"],
            "manifest_sha256": commitment["manifest_sha256"],
            "lock_sha256": commitment["lock_sha256"],
            "path_shadow_sha256": commitment["path_shadow_sha256"],
            "archive_sha256": commitment["archive_sha256"],
            "binding_sha256": commitment["binding_sha256"],
            "bundle_sha256": commitment["bundle_sha256"],
            "reservation_identity_sha256":
                commitment["reservation_identity_sha256"],
            "prediction_receipt_response_sha256s_count":
                len(commitment["prediction_receipt_response_sha256s"]),
            "commitment_store_sha256":
                commitment["commitment_store_sha256"],
            "pinned_remote_destination":
                commitment["pinned_remote_destination"],
            "commitment_ref": commitment["commitment_ref"],
            "cutoff_utc": commitment["cutoff_utc"],
            "schedule_games_sha256": commitment["schedule_games_sha256"],
        },
        "existence_proof": {
            "purpose": auth["commitment_existence"]["purpose"],
            "receipts": _receipt_summary(ex_receipts),
            "distinct_authorities":
                verified_auth["commitment_existence"]["distinct_authorities"],
            "distinct_operators":
                verified_auth["commitment_existence"]["distinct_operators"],
        },
        "remote_acceptance_proof": {
            "purpose": auth["remote_acceptance"]["purpose"],
            "receipts": _receipt_summary(ac_receipts),
            "distinct_authorities":
                verified_auth["remote_acceptance"]["distinct_authorities"],
            "distinct_operators":
                verified_auth["remote_acceptance"]["distinct_operators"],
            "statement": statement,
        },
        "chronology": chronology,
        "proof_checks": proof_checks,
        "remote_checks": remote_checks,
        "existence_alone_rejected": {
            "rejected": missing_rejected,
            "error": missing_error,
            "archive_files": missing_files,
        },
        "authorized_recovery": {
            "status": recovered.get("status"),
            "verification_verified":
                bool(recovered.get("verification", {}).get("verified") is True),
            "commitment_verification_flags": {
                "separate_existence_and_acceptance_proofs":
                    cv.get("separate_existence_and_acceptance_proofs"),
                "commitment_existence_precutoff":
                    cv.get("commitment_existence_precutoff"),
                "remote_acceptance_precutoff":
                    cv.get("remote_acceptance_precutoff"),
                "self_reported_git_commit_time_used":
                    cv.get("self_reported_git_commit_time_used"),
                "absence_of_abort_marker_used_as_authorization":
                    cv.get("absence_of_abort_marker_used_as_authorization"),
                "pinned_shared_remote_verified":
                    cv.get("pinned_shared_remote_verified"),
                "commitment_store_type":
                    cv.get("commitment_store_type"),
            },
            "archive_files": _archive_files(archive_root),
        },
    }


def _late_acceptance_case(mode, base, tsas, preferred):
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=10)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = now_dt + timedelta(hours=6)
    inputs = rehearsals.make_week_inputs(
        base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    bare = _make_remote(base / "registry.git")
    registry = reservation.GitRefReservationRegistry(
        bare, ref_prefix="refs/demo-late-reservations")
    journal = base / "journal.json"
    clock = SequenceClock([
        real_now + timedelta(seconds=6),
        real_now + timedelta(seconds=7),
        real_now + timedelta(seconds=8),
        cutoff_dt,
    ])
    common = dict(
        season=2026, week=17, now_utc=inputs["now_s"],
        window_open_utc=inputs["open_s"], official=False,
        evidence_store=inputs["store_root"], preferred=preferred, retries=1,
        clock=clock, recovery_journal=str(journal))
    try:
        if mode == "primary":
            operational.publish_strict(
                base / "archive", inputs["payload"], inputs["manifest"],
                inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"],
                inputs["anchors"], registry, "demo-late-primary",
                issuer=rehearsals.make_synthetic_issuer(tsas), **common)
        else:
            operational.publish_path_strict(
                base / "path_archive", inputs["path_shadow"], inputs["payload"],
                inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
                registry, "demo-late-path",
                issuer=rehearsals.make_synthetic_issuer(
                    tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                warning="SYNTHETIC ATS 4.0 LATE ACCEPTANCE DEMO. NO BET.",
                **common)
        rejected = False
        error = None
    except operational.OperationalGateError as exc:
        rejected = True
        error = str(exc)
    archive_root = base / ("archive" if mode == "primary" else "path_archive")
    p = subprocess.run(
        ["git", "--git-dir", bare, "for-each-ref", "--format=%(refname)"],
        capture_output=True, text=True, check=True)
    refs = [x.strip() for x in p.stdout.splitlines() if x.strip()]
    store = reservations.GitRefCommitmentRegistry(
        bare, ref_prefix="refs/ats40-recovery-commitments")
    record = store.read(mode, 2026, 17)
    abort = store.read_abort(mode, 2026, 17)
    return {
        "mode": mode,
        "trusted_post_commit_time_at_cutoff": zulu(cutoff_dt),
        "rejected": rejected,
        "error": error,
        "journal_removed": not journal.exists(),
        "archive_files": _archive_files(archive_root),
        "remote_commitment_record_present": record is not None,
        "remote_abort_ref_present": abort is not None,
        "remote_refs": refs,
        "no_late_archive_created": bool(
            rejected and not journal.exists() and
            _archive_files(archive_root) == [] and abort is not None),
        "no_final_authorization_proof_created": bool(
            rejected and not journal.exists()),
    }


def main():
    results = {"positive": {}, "late_acceptance": {}}
    with tempfile.TemporaryDirectory(prefix="ats40_auth_demo_") as td, \
            synthetic_tsa.SyntheticTSA(
                "demo40_tsa_a", "Demo Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA(
                "demo40_tsa_b", "Demo Operator B") as tsa_b:
        tsas = [tsa_a, tsa_b]
        preferred = [t.authority_id for t in tsas]
        base = Path(td)
        for mode in ("primary", "path"):
            results["positive"][mode] = _positive_case(
                mode, base / f"positive_{mode}", tsas, preferred)
        for mode in ("primary", "path"):
            results["late_acceptance"][mode] = _late_acceptance_case(
                mode, base / f"late_{mode}", tsas, preferred)
    out = {
        "version": "ats40-commitment-authorization-demo-1.0",
        "generated_at_utc": zulu(datetime.now(timezone.utc)),
        "research_only": True,
        "no_bet": "NO BET",
        "synthetic_only": True,
        "no_real_lock_or_grade_created": True,
        "results": results,
    }
    (HERE / "commitment_authorization_demo.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n")
    for mode in ("primary", "path"):
        p = results["positive"][mode]
        print("POSITIVE", mode, p["authorized_recovery"]["status"],
              "verified", p["authorized_recovery"]["verification_verified"],
              "proofs", p["proof_checks"],
              "existence_only_rejected",
              p["existence_alone_rejected"]["rejected"])
        l = results["late_acceptance"][mode]
        print("LATE", mode, "rejected", l["rejected"],
              "no_late_archive", l["no_late_archive_created"],
              "journal_removed", l["journal_removed"],
              "abort_ref", l["remote_abort_ref_present"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
