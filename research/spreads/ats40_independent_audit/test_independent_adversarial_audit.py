#!/usr/bin/env python3
"""Independent adversarial audit challenges for frozen commit a2e9d62.

Audit only. Does not modify implementation code. Uses temporary synthetic
resources. NO BET. The fabricated-acceptance test asserts that the confirmed
defect is reproducible; it is expected to PASS as a defect-confirmation test.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ats35 import synthetic_tsa
from ats36 import custody, reservation
from ats40 import (authority, commitment_proof, operational, protocol as p40,
                   recovery, rehearsals, reservations)
from ats40.timeparse import parse_utc
from ats40_independent_audit.probe_fabricated_acceptance import run_attack

SPREADS = Path(__file__).resolve().parents[1]

_CHILD = r'''
import os, signal, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals
from ats40 import protocol as p40

stage, base_s, mode = sys.argv[1:4]
base = Path(base_s)
with synthetic_tsa.SyntheticTSA("audit40_kill_a", "Audit Kill A", directory=base/"tsa_a") as a, \
     synthetic_tsa.SyntheticTSA("audit40_kill_b", "Audit Kill B", directory=base/"tsa_b") as b:
    tsas=[a,b]; preferred=[t.authority_id for t in tsas]
    real=datetime.now(timezone.utc).replace(microsecond=0)
    now=real+timedelta(seconds=10)
    lock=now-timedelta(minutes=5); opn=lock-timedelta(hours=2); cut=now+timedelta(hours=6)
    inp=rehearsals.make_week_inputs(base/"inputs",17,tsas,now,lock,opn,cut)
    bare=base/"registry.git"; subprocess.run(["git","init","--bare","-q",str(bare)],check=True)
    reg=reservation.GitRefReservationRegistry(bare, ref_prefix="refs/audit-kill-reservations")
    def hook(name):
        if name == stage: os.kill(os.getpid(), signal.SIGKILL)
    common=dict(season=2026,week=17,now_utc=inp["now_s"],window_open_utc=inp["open_s"],official=False,evidence_store=inp["store_root"],preferred=preferred,retries=1,clock=None,fault_hook=hook,recovery_journal=str(base/"journal.json"))
    if mode=="primary":
        operational.publish_strict(base/"archive",inp["payload"],inp["manifest"],inp["path_shadow"],inp["cutoff_s"],inp["schedule"],inp["anchors"],reg,"audit-kill",issuer=rehearsals.make_synthetic_issuer(tsas),**common)
    else:
        operational.publish_path_strict(base/"path_archive",inp["path_shadow"],inp["payload"],inp["manifest"],inp["cutoff_s"],inp["anchors"],reg,"audit-kill",issuer=rehearsals.make_synthetic_issuer(tsas,purpose=p40.PATH_TIMESTAMP_PURPOSE),warning="AUDIT KILL TEST. NO BET.",**common)
'''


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


def archive_files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(str(p.relative_to(root)) for p in root.rglob("*")
                  if p.is_file())


def refs(bare):
    p = subprocess.run(
        ["git", "--git-dir", str(bare), "for-each-ref", "--format=%(refname)"],
        capture_output=True, text=True, check=True)
    return [x.strip() for x in p.stdout.splitlines() if x.strip()]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class IndependentAdversarialAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory(prefix="ats40_audit_adv_tsas_")
        root = Path(cls._td.name)
        cls.tsa_a = synthetic_tsa.SyntheticTSA(
            "audit_adv_tsa_a", "Audit Adv Operator A", directory=root / "a")
        cls.tsa_b = synthetic_tsa.SyntheticTSA(
            "audit_adv_tsa_b", "Audit Adv Operator B", directory=root / "b")
        cls.tsa_a.__enter__()
        cls.tsa_b.__enter__()
        cls.tsas = [cls.tsa_a, cls.tsa_b]
        cls.preferred = [t.authority_id for t in cls.tsas]

    @classmethod
    def tearDownClass(cls):
        cls.tsa_b.__exit__(None, None, None)
        cls.tsa_a.__exit__(None, None, None)
        cls._td.cleanup()

    def _inputs(self, base, *, cutoff_delta=timedelta(hours=6)):
        real = datetime.now(timezone.utc).replace(microsecond=0)
        now = real + timedelta(seconds=10)
        lock = now - timedelta(minutes=5)
        opn = lock - timedelta(hours=2)
        cut = now + cutoff_delta
        return rehearsals.make_week_inputs(
            base / "inputs", 17, self.tsas, now, lock, opn, cut)

    def _publish(self, mode, base, inputs, registry, journal, *,
                 clock=None, fault_hook=None, issuer=None):
        common = dict(
            season=2026, week=17, now_utc=inputs["now_s"],
            window_open_utc=inputs["open_s"], official=False,
            evidence_store=inputs["store_root"], preferred=self.preferred,
            retries=1, clock=clock, recovery_journal=str(journal),
            fault_hook=fault_hook)
        if mode == "primary":
            return operational.publish_strict(
                base / "archive", inputs["payload"], inputs["manifest"],
                inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"],
                inputs["anchors"], registry, "audit-adv",
                issuer=issuer or rehearsals.make_synthetic_issuer(self.tsas),
                **common)
        return operational.publish_path_strict(
            base / "path_archive", inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
            registry, "audit-adv",
            issuer=issuer or rehearsals.make_synthetic_issuer(
                self.tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="AUDIT ADVERSARIAL TEST. NO BET.", **common)

    def _remote(self, base):
        bare = base / "registry.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
        return bare, reservation.GitRefReservationRegistry(
            str(bare), ref_prefix="refs/audit-adv-reservations")

    # 1. Late commitment creation before any journal must reject.
    def test_independent_late_commitment_creation_rejected_before_journal(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_late_journal_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                cutoff = parse_utc(inputs["cutoff_s"])
                real = datetime.now(timezone.utc).replace(microsecond=0)
                clock = SequenceClock([
                    real + timedelta(seconds=6),
                    real + timedelta(seconds=7),
                    cutoff,
                ])
                journal = base / "journal.json"
                registry = reservation.LocalFileRegistry(base / "registry")
                with self.assertRaises(operational.OperationalGateError) as cm:
                    self._publish(mode, base, inputs, registry, journal,
                                  clock=clock)
                self.assertIn("deadline", str(cm.exception).lower())
                self.assertFalse(journal.exists())
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(archive_files(archive_root), [])

    # 2. Late remote acceptance at post-commit clock must abort with no archive.
    def test_independent_late_remote_acceptance_aborts_with_no_archive(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_late_remote_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                cutoff = parse_utc(inputs["cutoff_s"])
                real = datetime.now(timezone.utc).replace(microsecond=0)
                clock = SequenceClock([
                    real + timedelta(seconds=6),
                    real + timedelta(seconds=7),
                    real + timedelta(seconds=8),
                    cutoff,
                ])
                bare, registry = self._remote(base)
                journal = base / "journal.json"
                with self.assertRaises(operational.OperationalGateError) as cm:
                    self._publish(mode, base, inputs, registry, journal,
                                  clock=clock)
                self.assertIn("cutoff", str(cm.exception).lower())
                self.assertFalse(journal.exists())
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(archive_files(archive_root), [])
                r = refs(bare)
                self.assertTrue(any(f"{mode}-abort" in x for x in r), r)
                self.assertIn(
                    f"refs/ats40-recovery-commitments/2026/week-17/{mode}", r)

    # 3. Failed abort write must keep journal, write marker, reject recovery.
    def test_independent_failed_abort_write_fails_closed(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_abort_fail_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                cutoff = parse_utc(inputs["cutoff_s"])
                real = datetime.now(timezone.utc).replace(microsecond=0)
                clock = SequenceClock([
                    real + timedelta(seconds=6),
                    real + timedelta(seconds=7),
                    real + timedelta(seconds=8),
                    cutoff,
                ])
                bare, registry = self._remote(base)
                journal = base / "journal.json"
                with mock.patch.object(
                        reservations.GitRefCommitmentRegistry, "abort",
                        side_effect=RuntimeError("AUDIT simulated abort fail")):
                    with self.assertRaises(
                            operational.OperationalGateError) as cm:
                        self._publish(mode, base, inputs, registry, journal,
                                      clock=clock)
                self.assertIn("durable abort marker failed",
                              str(cm.exception).lower())
                self.assertTrue(journal.exists())
                self.assertEqual(len(list(base.glob("abort-failed-*.marker"))), 1)
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(archive_files(archive_root), [])
                self.assertFalse(any(
                    f"{mode}-abort" in x for x in refs(bare)))
                with self.assertRaises(recovery.RecoveryError) as rc:
                    recovery.recover_from_journal(
                        journal, evidence_store=inputs["store_root"],
                        pinned_remote=str(bare))
                self.assertIn("durable abort failure marker",
                              str(rc.exception).lower())
                self.assertEqual(archive_files(archive_root), [])

    # 4. Real SIGKILL after remote record and after final journal.
    def test_independent_real_sigkill_boundaries_primary_and_path(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SPREADS)
        cases = (("commit_after_remote_record", False),
                 ("commit_after_final_journal", True))
        with tempfile.TemporaryDirectory(prefix="ats40_audit_kill_") as td:
            root = Path(td)
            for mode in ("primary", "path"):
                for stage, recoverable in cases:
                    with self.subTest(mode=mode, stage=stage):
                        base = root / f"{mode}_{stage}"
                        base.mkdir(parents=True)
                        proc = subprocess.run(
                            [sys.executable, "-c", _CHILD, stage, str(base),
                             mode],
                            capture_output=True, text=True, env=env,
                            timeout=120)
                        self.assertEqual(proc.returncode, -9,
                                         proc.stderr[-400:])
                        journal = base / "journal.json"
                        bare = base / "registry.git"
                        archive_root = base / (
                            "archive" if mode == "primary" else "path_archive")
                        self.assertTrue(journal.exists())
                        self.assertEqual(archive_files(archive_root), [])
                        self.assertIn(
                            f"refs/ats40-recovery-commitments/2026/week-17/{mode}",
                            refs(bare))
                        if recoverable:
                            result = recovery.recover_from_journal(
                                journal, evidence_store=base / "inputs/store",
                                pinned_remote=str(bare))
                            self.assertEqual(result["status"], "recovered")
                            self.assertTrue(result["verification"]["verified"])
                            self.assertTrue(archive_files(archive_root))
                        else:
                            with self.assertRaises(recovery.RecoveryError):
                                recovery.recover_from_journal(
                                    journal,
                                    evidence_store=base / "inputs/store",
                                    pinned_remote=str(bare))
                            self.assertEqual(archive_files(archive_root), [])

    # 5. Replay and tampered statement/receipts with recomputed outer hashes.
    def test_independent_replay_and_tamper_rejected(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_tamper_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                docs = []
                for tag in ("a", "b"):
                    run_base = base / tag
                    registry = reservation.LocalFileRegistry(
                        run_base / "registry")
                    journal = run_base / "journal.json"

                    def stop(stage):
                        if stage == "commit_after_final_journal":
                            raise RuntimeError("AUDIT_STOP_AFTER_FINAL")

                    with self.assertRaises(RuntimeError):
                        self._publish(mode, run_base, inputs, registry,
                                      journal, fault_hook=stop)
                    docs.append((run_base, journal,
                                 recovery.load_journal(journal)))
                (base_a, journal_a, doc_a), (base_b, journal_b, doc_b) = docs
                archive_b = base_b / (
                    "archive" if mode == "primary" else "path_archive")

                def rewrite(path, doc):
                    data = {k: v for k, v in doc.items()
                            if k not in ("version", "kind", "journal_sha256")}
                    recovery.write_journal(path, mode, data)

                # Replay journal A authorization into journal B.
                replay = dict(doc_b)
                replay["authorization"] = doc_a["authorization"]
                replay_path = base_b / "replay.json"
                rewrite(replay_path, replay)
                with self.assertRaises(recovery.RecoveryError) as cm:
                    recovery.recover_from_journal(
                        replay_path, evidence_store=inputs["store_root"])
                self.assertIn("journal identity", str(cm.exception).lower())
                self.assertEqual(archive_files(archive_b), [])

                # Tamper acceptance statement and recompute all outer hashes.
                tampered = json.loads(json.dumps(doc_b))
                auth = tampered["authorization"]
                st = auth["remote_acceptance"]["statement"]
                st["remote_record_sha256"] = "0" * 64
                st_body = {k: v for k, v in st.items()
                           if k != "statement_sha256"}
                st["statement_sha256"] = commitment_proof._canon_sha(st_body)
                auth["remote_acceptance"]["binding_sha256"] = st[
                    "statement_sha256"]
                auth_body = {k: v for k, v in auth.items()
                             if k != "authorization_sha256"}
                auth["authorization_sha256"] = commitment_proof._canon_sha(
                    auth_body)
                tampered_path = base_b / "tampered_statement.json"
                rewrite(tampered_path, tampered)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.recover_from_journal(
                        tampered_path, evidence_store=inputs["store_root"])
                self.assertEqual(archive_files(archive_b), [])

                # Tamper receipt genTime and recompute outer authorization hash.
                tampered2 = json.loads(json.dumps(doc_b))
                auth2 = tampered2["authorization"]
                auth2["remote_acceptance"]["receipts"][0]["gen_time_utc"] = (
                    "2020-01-01T00:00:00.000Z")
                body2 = {k: v for k, v in auth2.items()
                         if k != "authorization_sha256"}
                auth2["authorization_sha256"] = commitment_proof._canon_sha(
                    body2)
                tampered2_path = base_b / "tampered_receipt.json"
                rewrite(tampered2_path, tampered2)
                with self.assertRaises(recovery.RecoveryError):
                    recovery.recover_from_journal(
                        tampered2_path, evidence_store=inputs["store_root"])
                self.assertEqual(archive_files(archive_b), [])

    # 6. Official pinned authority and remote enforcement gates.
    def test_independent_official_pinned_authority_and_remote_gates(self):
        production = custody.load_anchors()
        self.assertEqual(set(production),
                         {"freetsa", "digicert", "sectigo", "globalsign"})
        expected_roots = {
            "freetsa": "a6379e7cecc05faa3cbf076013d745e327bbbaa38c0b9af22469d4701d18aabc",
            "digicert": "552f7bdcf1a7af9e6ce672017f4f12abf77240c78e761ac203d1d9d20ac89988",
            "sectigo": "e793c9b02fd8aa13e21c31228accb08119643b749c898964b1746d46c3d4cbd2",
            "globalsign": "2cabeafe37d06ca22aba7391c0033d25982952c453647349763a3ab5ad6ccf69",
        }
        for aid, root_sha in expected_roots.items():
            self.assertEqual(production[aid]["root_der_sha256"], root_sha)
        self.assertEqual(
            len({a["operator"] for a in production.values()}), 4)
        ok = authority.validate_pinned_anchors(
            production, official=True, production_anchors=production,
            label="audit official")
        self.assertTrue(ok["identical_primary_and_path_checks"])
        self.assertFalse(ok["endpoint_override_allowed"])
        synthetic = {}
        for t in self.tsas:
            synthetic.update(t.anchors())
        with self.assertRaises(authority.AuthorityError):
            authority.validate_pinned_anchors(
                synthetic, official=True, production_anchors=production,
                label="audit official")
        mutated = json.loads(json.dumps(production))
        mutated["freetsa"]["operator"] = "EVIL OPERATOR"
        with self.assertRaises(authority.AuthorityError):
            authority.validate_pinned_anchors(
                mutated, official=True, production_anchors=production,
                label="audit official")
        with self.assertRaises(operational.OperationalGateError):
            operational._validate_anchor_gate(
                synthetic, official=True, endpoints=None, label="audit",
                production_anchors=production)
        with tempfile.TemporaryDirectory(
                prefix="ats40_audit_official_gates_") as td:
            base = Path(td)
            local = reservation.LocalFileRegistry(base / "local-registry")
            with self.assertRaises(reservations.ReservationPolicyError):
                reservations.require_reservation_registry(
                    local, official=True, label="audit")
            bare, remote_reg = self._remote(base)
            policy = reservations.require_reservation_registry(
                remote_reg, official=True, label="audit")
            self.assertTrue(policy["shared_remote_atomic"])
            self.assertEqual(policy["registry_kind"],
                             "git-ref-remote-atomic")
            # A non-official synthetic marker is not official-ready.
            with self.assertRaises(operational.OperationalGateError):
                operational._prepare_payload_for_publication(
                    {"synthetic_only": True}, season=2026, week=17,
                    now_utc="2026-12-29T06:00:00.000Z",
                    window_open_utc="2026-12-29T04:30:00.000Z",
                    cutoff_utc="2026-12-30T16:00:00.000Z", official=True)

    # 7. Confirmed material defect: pre-timestamped claim + late remote push.
    def test_fabricated_precutoff_acceptance_accepted_after_late_remote_push(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode):
                out = run_attack(mode)
                self.assertTrue(
                    out["acceptance_proof_before_cutoff"],
                    "acceptance statement was not timestamped before cutoff")
                self.assertFalse(
                    out["remote_ref_present_before_push"],
                    "remote ref existed before the claimed acceptance time")
                self.assertTrue(
                    out["remote_push_after_cutoff"],
                    "remote push was not after cutoff")
                self.assertTrue(
                    out["recovery_accepted"],
                    "recovery rejected the fabricated acceptance; expected "
                    "defect not reproduced: " + str(out["recovery_error"]))
                self.assertTrue(
                    out["recovery_fresh_clock_after_cutoff"])
                self.assertTrue(out["archive_files"])
                self.assertTrue(out["vulnerability_confirmed"])


if __name__ == "__main__":
    unittest.main()
