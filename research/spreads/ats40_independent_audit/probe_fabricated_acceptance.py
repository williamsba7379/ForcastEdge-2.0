#!/usr/bin/env python3
"""Audit-only probe: pre-timestamp a fabricated remote acceptance statement.

The remote commitment ref is intentionally created and pushed ONLY AFTER the
publication cutoff. The statement binds a locally precomputed commit object.
This script does not modify implementation code. Uses temporary synthetic
resources only. NO BET.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import (commitment_proof, operational, protocol as p40, recovery,
                   rehearsals, reservations)
from ats40.timeparse import parse_utc, zulu


def run_attack(mode):
    with tempfile.TemporaryDirectory(prefix="ats40_audit_fabricated_") as td, \
            synthetic_tsa.SyntheticTSA(
                "audit40_tsa_a", "Audit Operator A") as tsa_a, \
            synthetic_tsa.SyntheticTSA(
                "audit40_tsa_b", "Audit Operator B") as tsa_b:
        base = Path(td)
        tsas = [tsa_a, tsa_b]
        preferred = [t.authority_id for t in tsas]
        real_now = datetime.now(timezone.utc).replace(microsecond=0)
        now_dt = real_now + timedelta(seconds=10)
        lock_dt = now_dt - timedelta(minutes=5)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + timedelta(seconds=5)
        inputs = rehearsals.make_week_inputs(
            base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
        bare = base / "registry.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
        registry = reservation.GitRefReservationRegistry(
            str(bare), ref_prefix="refs/audit-reservations")
        journal = base / "journal.json"

        def stop_before_remote_record(stage):
            if stage == "commit_before_remote_record":
                raise RuntimeError("AUDIT_STOP_BEFORE_REMOTE_RECORD")

        common = dict(
            season=2026, week=17, now_utc=inputs["now_s"],
            window_open_utc=inputs["open_s"], official=False,
            evidence_store=inputs["store_root"], preferred=preferred,
            retries=1, fault_hook=stop_before_remote_record,
            recovery_journal=str(journal))
        try:
            if mode == "primary":
                operational.publish_strict(
                    base / "archive", inputs["payload"], inputs["manifest"],
                    inputs["path_shadow"], inputs["cutoff_s"],
                    inputs["schedule"], inputs["anchors"], registry,
                    "audit-attacker",
                    issuer=rehearsals.make_synthetic_issuer(tsas), **common)
            else:
                operational.publish_path_strict(
                    base / "path_archive", inputs["path_shadow"],
                    inputs["payload"], inputs["manifest"], inputs["cutoff_s"],
                    inputs["anchors"], registry, "audit-attacker",
                    issuer=rehearsals.make_synthetic_issuer(
                        tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
                    warning="AUDIT PROBE ONLY. NO BET.", **common)
        except RuntimeError as exc:
            if "AUDIT_STOP_BEFORE_REMOTE_RECORD" not in str(exc):
                raise
        doc = recovery.load_journal(journal)
        commitment = doc["commitment"]
        store_spec = doc["commitment_store"]
        journal_id = doc["journal_id"]
        ref = store_spec["ref_prefix"] + f"/2026/week-17/{mode}"

        # Build the remote commitment record and its Git commit object locally,
        # before any remote ref exists. This fixes its eventual remote ref head.
        record_doc = reservations._record_body(
            "git-ref-remote", mode, 2026, 17, doc["journal_sha256"],
            commitment)
        rec_dir = base / "precomputed_commit"
        rec_dir.mkdir()
        (rec_dir / "commitment.json").write_text(
            json.dumps(record_doc, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=rec_dir, check=True)
        subprocess.run(["git", "add", "commitment.json"], cwd=rec_dir, check=True)
        subject = ("ATS40 recovery commitment " + str(mode) + " 2026 week 17")
        subprocess.run(
            ["git", "-c", "user.name=ForecastEdge ATS40 Registry",
             "-c", "user.email=ats40-registry@local.invalid",
             "commit", "-q", "-m", subject], cwd=rec_dir, check=True)
        precomputed_oid = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=rec_dir, capture_output=True,
            text=True, check=True).stdout.strip()

        statement = commitment_proof.build_acceptance_statement(
            mode, 2026, 17, commitment, store_spec, journal_id, record_doc,
            precomputed_oid)
        ex_receipts, _ = commitment_proof.issue_recovery_receipt_set(
            commitment["commitment_sha256"],
            commitment_proof.COMMITMENT_EXISTENCE_PURPOSE,
            inputs["anchors"], locked_at_utc=inputs["payload"]["locked_at_utc"],
            cutoff_utc=inputs["cutoff_s"], preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas))
        ac_receipts, _ = commitment_proof.issue_recovery_receipt_set(
            statement["statement_sha256"],
            commitment_proof.REMOTE_ACCEPTANCE_PURPOSE,
            inputs["anchors"], locked_at_utc=inputs["payload"]["locked_at_utc"],
            cutoff_utc=inputs["cutoff_s"], preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas))
        auth = commitment_proof.build_authorization(
            commitment, journal_id, statement, ex_receipts, ac_receipts)
        final = dict(doc)
        for key in ("version", "kind", "journal_sha256"):
            final.pop(key, None)
        final["authorization"] = auth
        recovery.write_journal(journal, mode, final)

        head_before_push = subprocess.run(
            ["git", "--git-dir", str(bare), "ls-remote", str(bare), ref],
            capture_output=True, text=True).stdout.strip()
        timestamped_at = datetime.now(timezone.utc)
        cutoff = parse_utc(inputs["cutoff_s"])
        max_ac = max(parse_utc(r["gen_time_utc"]) for r in ac_receipts)
        max_ex = max(parse_utc(r["gen_time_utc"]) for r in ex_receipts)
        print(f"[{mode}] statement proofs issued at {timestamped_at.isoformat()} "
              f"max_ex={max_ex.isoformat()} max_ac={max_ac.isoformat()} "
              f"cutoff={cutoff.isoformat()} remote_ref_before_push={bool(head_before_push)}",
              flush=True)

        # Wait until the hard cutoff has passed, then push the precomputed
        # remote commit. Remote acceptance becomes durable only now.
        while datetime.now(timezone.utc) <= cutoff + timedelta(milliseconds=500):
            time.sleep(0.2)
        push_time = datetime.now(timezone.utc)
        p = subprocess.run(
            ["git", "-C", str(rec_dir), "push", str(bare), f"{precomputed_oid}:{ref}"],
            capture_output=True, text=True)
        if p.returncode != 0:
            raise RuntimeError("push failed: " + p.stderr)
        head_after_push = subprocess.run(
            ["git", "--git-dir", str(bare), "ls-remote", str(bare), ref],
            capture_output=True, text=True).stdout.strip()
        print(f"[{mode}] pushed remote ref AFTER cutoff at {push_time.isoformat()}: "
              f"{head_after_push}", flush=True)

        recovered = False
        error = None
        result = None
        try:
            result = recovery.recover_from_journal(
                journal, evidence_store=base / "inputs/store",
                pinned_remote=str(bare))
            recovered = True
        except Exception as exc:
            error = type(exc).__name__ + ": " + str(exc)
        archive_root = base / ("archive" if mode == "primary" else "path_archive")
        files = (sorted(str(p.relative_to(archive_root))
                        for p in archive_root.rglob("*") if p.is_file())
                 if archive_root.exists() else [])
        out = {
            "mode": mode,
            "statement_issued_at_utc": zulu(timestamped_at),
            "cutoff_utc": inputs["cutoff_s"],
            "existence_receipt_max_gen_time_utc": zulu(max_ex),
            "acceptance_receipt_max_gen_time_utc": zulu(max_ac),
            "acceptance_proof_before_cutoff": bool(max_ac < cutoff),
            "precomputed_remote_head_oid": precomputed_oid,
            "remote_ref_present_before_push": bool(head_before_push),
            "remote_push_at_utc": zulu(push_time),
            "remote_push_after_cutoff": bool(push_time >= cutoff),
            "remote_ref_present_after_push": bool(head_after_push),
            "remote_ref_after_push": head_after_push,
            "recovery_accepted": recovered,
            "recovery_error": error,
            "recovery_status": result.get("status") if result else None,
            "recovery_fresh_trusted_time_utc": (
                result.get("fresh_trusted_time_utc") if result else None),
            "recovery_fresh_clock_after_cutoff": (
                result.get("fresh_clock_after_cutoff") if result else None),
            "archive_files": files,
            "vulnerability_confirmed": bool(
                not head_before_push and max_ac < cutoff and push_time >= cutoff
                and recovered and files),
        }
        print(json.dumps(out, indent=2, sort_keys=True), flush=True)
        return out


if __name__ == "__main__":
    modes = sys.argv[1:] or ["primary"]
    results = {m: run_attack(m) for m in modes}
    Path(__file__).with_name("probe_fabricated_acceptance_result.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n")
