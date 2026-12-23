"""Adversarial commitment-security tests for ATS 4.0 repair.

Research only, NO BET. All resources are temporary files, temporary bare Git
repositories, or temporary synthetic RFC3161 TSAs. No real Week 17/18 lock,
grade, or 2027 artifact is created.

Coverage:
- real SIGKILL at every critical commitment boundary for primary and Path
  (draft journal, remote acceptance record, readback/head, post-commit clock,
  existence proof, remote acceptance proof, authorization, final journal);
- real SIGKILL at remaining publication boundaries (before/after frozen
  timestamp bundle, Path after frozen bundle);
- real network delay that pushes remote acceptance past hard cutoff;
- real network delay that pushes RFC3161 proof issuance past hard cutoff;
- backdated trusted publication clock rejected before journal/archive write;
- replay of another journal's authorization proof and tampering of proof
  blocks/statements recomputed with valid outer hashes;
- failed abort writes at post-commit cutoff and after proof issuance failure.
"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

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

PACKAGE_DIR = Path(__file__).resolve().parent
SPREADS = PACKAGE_DIR.parent

_COMMIT_STAGES = (
    "commit_before_draft_journal",
    "commit_after_draft_journal",
    "commit_before_remote_record",
    "commit_after_remote_record",
    "commit_after_readback",
    "commit_after_post_commit_clock",
    "commit_after_existence_proof",
    "commit_after_acceptance_proof",
    "commit_after_authorization_built",
    "commit_after_final_journal",
)

_CHILD_SCRIPT = r'''
import os, signal, subprocess, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import operational, rehearsals
from ats40 import protocol as p40

stage, base_s, mode, store_mode = sys.argv[1:5]
base = Path(base_s)
with synthetic_tsa.SyntheticTSA("cs40_tsa_a", "Commit Security Operator A",
                                directory=base / "tsa_a") as tsa_a, \
     synthetic_tsa.SyntheticTSA("cs40_tsa_b", "Commit Security Operator B",
                                directory=base / "tsa_b") as tsa_b:
    tsas = [tsa_a, tsa_b]
    real_now = datetime.now(timezone.utc).replace(microsecond=0)
    now_dt = real_now + timedelta(seconds=10)
    lock_dt = now_dt - timedelta(minutes=5)
    open_dt = lock_dt - timedelta(hours=2)
    cutoff_dt = now_dt + timedelta(hours=6)
    inputs = rehearsals.make_week_inputs(
        base / "inputs", 17, tsas, now_dt, lock_dt, open_dt, cutoff_dt)
    journal = base / "journal.json"
    if store_mode == "remote":
        bare = base / "registry.git"
        subprocess.run(["git", "init", "--bare", "-q", str(bare)], check=True)
        registry = reservation.GitRefReservationRegistry(
            bare, ref_prefix="refs/test-commit-security-reservations")
    else:
        registry = reservation.LocalFileRegistry(base / "registry")
    preferred = [t.authority_id for t in tsas]

    def hook(name):
        if name == stage:
            os.kill(os.getpid(), signal.SIGKILL)

    if mode == "primary":
        operational.publish_strict(
            base / "archive", inputs["payload"], inputs["manifest"],
            inputs["path_shadow"], inputs["cutoff_s"], inputs["schedule"],
            inputs["anchors"], registry, "cs-" + mode, season=2026, week=17,
            now_utc=inputs["now_s"], window_open_utc=inputs["open_s"],
            official=False, evidence_store=inputs["store_root"],
            preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(tsas),
            fault_hook=hook, recovery_journal=str(journal))
    else:
        operational.publish_path_strict(
            base / "path_archive", inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
            registry, "cs-" + mode, season=2026, week=17,
            now_utc=inputs["now_s"], window_open_utc=inputs["open_s"],
            official=False, evidence_store=inputs["store_root"],
            preferred=preferred, retries=1,
            issuer=rehearsals.make_synthetic_issuer(
                tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC ATS 4.0 COMMITMENT SECURITY TEST. NO BET.",
            fault_hook=hook, recovery_journal=str(journal))
'''


class _SequenceClock:
    def __init__(self, values):
        self.values = list(values)
        self.index = 0
        self.last = self.values[-1]

    def __call__(self):
        if self.index < len(self.values):
            self.last = self.values[self.index]
            self.index += 1
        return self.last


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _archive_files(root):
    root = Path(root)
    if not root.exists():
        return []
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def _refs(bare):
    proc = subprocess.run(
        ["git", "--git-dir", str(bare), "for-each-ref", "--format=%(refname)"],
        capture_output=True, text=True, check=True)
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def _make_remote(path):
    subprocess.run(["git", "init", "--bare", "-q", str(path)], check=True)
    return str(path)


def _child_env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SPREADS)
    return env


def _run_child(stage, base, mode, store_mode="remote"):
    code = "import sys\n" + _CHILD_SCRIPT
    proc = subprocess.run(
        [sys.executable, "-c", code, stage, str(base), mode, store_mode],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=_child_env(),
        text=True, timeout=120)
    return proc


class ATS40CommitmentSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory(prefix="ats40_cs_tsas_")
        root = Path(cls._td.name)
        cls.tsa_a = synthetic_tsa.SyntheticTSA(
            "cs40_tsa_a", "Commit Security Operator A", directory=root / "a")
        cls.tsa_b = synthetic_tsa.SyntheticTSA(
            "cs40_tsa_b", "Commit Security Operator B", directory=root / "b")
        cls.tsa_a.__enter__()
        cls.tsa_b.__enter__()
        cls.tsas = [cls.tsa_a, cls.tsa_b]
        cls.preferred = [t.authority_id for t in cls.tsas]

    @classmethod
    def tearDownClass(cls):
        cls.tsa_b.__exit__(None, None, None)
        cls.tsa_a.__exit__(None, None, None)
        cls._td.cleanup()

    def _inputs(self, base, *, now_dt=None, lock_minutes=5,
                cutoff_delta=timedelta(hours=6)):
        real_now = datetime.now(timezone.utc).replace(microsecond=0)
        if now_dt is None:
            now_dt = real_now + timedelta(seconds=10)
        lock_dt = now_dt - timedelta(minutes=lock_minutes)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + cutoff_delta
        return rehearsals.make_week_inputs(
            base / "inputs", 17, self.tsas, now_dt, lock_dt, open_dt, cutoff_dt)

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
                inputs["anchors"], registry, "cs-primary",
                issuer=issuer or rehearsals.make_synthetic_issuer(self.tsas),
                **common)
        return operational.publish_path_strict(
            base / "path_archive", inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
            registry, "cs-path",
            issuer=issuer or rehearsals.make_synthetic_issuer(
                self.tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="SYNTHETIC ATS 4.0 COMMITMENT SECURITY TEST. NO BET.",
            **common)

    def _recover(self, mode, base, journal, *, pinned_remote=None, **kwargs):
        return recovery.recover_from_journal(
            journal, evidence_store=base / "inputs/store",
            pinned_remote=pinned_remote, **kwargs)

    # ------------------------------------------------------------------
    # Real SIGKILL at every critical commitment boundary (remote).
    # ------------------------------------------------------------------
    def test_real_sigkill_at_every_commitment_boundary_primary_and_path(self):
        with tempfile.TemporaryDirectory(prefix="ats40_cs_kill_") as td:
            root = Path(td)
            for mode in ("primary", "path"):
                for stage in _COMMIT_STAGES:
                    with self.subTest(mode=mode, stage=stage):
                        base = root / f"{mode}_{stage}"
                        base.mkdir(parents=True)
                        proc = _run_child(stage, base, mode, "remote")
                        self.assertEqual(proc.returncode, -9,
                                         "child was not killed by SIGKILL: " +
                                         proc.stderr[-300:])
                        archive_root = base / (
                            "archive" if mode == "primary" else "path_archive")
                        journal = base / "journal.json"
                        bare = base / "registry.git"
                        self.assertEqual(_archive_files(archive_root), [])
                        if stage == "commit_before_draft_journal":
                            self.assertFalse(journal.exists())
                            self.assertNotIn(
                                f"refs/ats40-recovery-commitments/2026/week-17/{mode}",
                                _refs(bare))
                            continue
                        self.assertTrue(journal.exists())
                        doc = recovery.load_journal(journal)
                        ref_name = (f"refs/ats40-recovery-commitments/2026/week-17/"
                                    f"{mode}")
                        if stage in ("commit_after_draft_journal",
                                     "commit_before_remote_record"):
                            self.assertNotIn(ref_name, _refs(bare))
                            self.assertNotIn("authorization", doc)
                        else:
                            self.assertIn(ref_name, _refs(bare))
                        if stage == "commit_after_final_journal":
                            self.assertIn("authorization", doc)
                            result = self._recover(
                                mode, base, journal, pinned_remote=bare)
                            self.assertEqual(result["status"], "recovered")
                            self.assertTrue(result["verification"]["verified"])
                            verification = result["commitment_verification"]
                            self.assertTrue(
                                verification["separate_existence_and_acceptance_proofs"])
                            self.assertTrue(
                                verification["commitment_existence_precutoff"])
                            self.assertTrue(
                                verification["remote_acceptance_precutoff"])
                            self.assertFalse(
                                verification["self_reported_git_commit_time_used"])
                            self.assertFalse(
                                verification["absence_of_abort_marker_used_as_authorization"])
                            self.assertTrue(
                                verification["pinned_shared_remote_verified"])
                            second = self._recover(
                                mode, base, journal, pinned_remote=bare)
                            self.assertEqual(second["status"], "already_complete")
                            self.assertTrue(_archive_files(archive_root))
                        else:
                            with self.assertRaises(recovery.RecoveryError):
                                self._recover(mode, base, journal,
                                              pinned_remote=bare)
                            self.assertEqual(_archive_files(archive_root), [])

    # ------------------------------------------------------------------
    # Real SIGKILL at remaining publication boundaries.
    # ------------------------------------------------------------------
    def test_real_sigkill_at_remaining_publication_boundaries(self):
        cases = (("primary", "before_timestamps"),
                 ("primary", "after_timestamps"),
                 ("path", "path_after_bundle"))
        with tempfile.TemporaryDirectory(prefix="ats40_cs_kill_pub_") as td:
            root = Path(td)
            for mode, stage in cases:
                with self.subTest(mode=mode, stage=stage):
                    base = root / f"{mode}_{stage}"
                    proc = _run_child(stage, base, mode, "local")
                    self.assertEqual(proc.returncode, -9,
                                     proc.stderr[-300:])
                    journal = base / "journal.json"
                    self.assertTrue(journal.exists())
                    archive_root = base / (
                        "archive" if mode == "primary" else "path_archive")
                    result = self._recover(mode, base, journal)
                    self.assertIn(result["status"],
                                  ("recovered", "already_complete"))
                    self.assertTrue(
                        (result.get("verification") or {}).get("verified", True))
                    second = self._recover(mode, base, journal)
                    self.assertEqual(second["status"], "already_complete")
                    # Recovered bytes are present and exact hashes reported.
                    if mode == "primary":
                        self.assertTrue(
                            (archive_root / "2026/week-17/lock.json").is_file())
                        self.assertTrue(
                            (archive_root / "2026/week-17/timestamps.json").is_file())
                    else:
                        self.assertTrue(
                            (archive_root / "2026/week-17/path_archive.json").is_file())
                        self.assertTrue(
                            (archive_root / "2026/week-17/timestamps.json").is_file())

    # ------------------------------------------------------------------
    # Network delay: remote record accepted after hard cutoff.
    # ------------------------------------------------------------------
    def test_network_delay_late_remote_acceptance_aborts_primary_and_path(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_cs_delay_record_") as td:
                base = Path(td)
                real_now = datetime.now(timezone.utc).replace(microsecond=0)
                now_dt = real_now + timedelta(seconds=3)
                inputs = self._inputs(
                    base, now_dt=now_dt, lock_minutes=5,
                    cutoff_delta=timedelta(seconds=2))
                cutoff_dt = now_dt + timedelta(seconds=2)
                bare = _make_remote(base / "registry.git")
                registry = reservation.GitRefReservationRegistry(
                    bare, ref_prefix="refs/test-delay-reservations")
                journal = base / "journal.json"
                original = reservations.GitRefCommitmentRegistry.record

                def delayed_record(store_self, *args, **kwargs):
                    while datetime.now(timezone.utc) < cutoff_dt + timedelta(
                            milliseconds=250):
                        time.sleep(0.05)
                    return original(store_self, *args, **kwargs)

                with mock.patch.object(
                        reservations.GitRefCommitmentRegistry, "record",
                        delayed_record):
                    with self.assertRaises(operational.OperationalGateError) as cm:
                        self._publish(mode, base, inputs, registry, journal)
                self.assertIn("cutoff", str(cm.exception).lower())
                self.assertFalse(journal.exists())
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(_archive_files(archive_root), [])
                refs = _refs(bare)
                self.assertTrue(any(f"{mode}-abort" in r for r in refs), refs)

    # ------------------------------------------------------------------
    # Network delay: RFC3161 recovery proof issued after hard cutoff.
    # ------------------------------------------------------------------
    def test_network_delay_late_proof_issuance_fails_closed_primary_and_path(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_cs_delay_proof_") as td:
                base = Path(td)
                real_now = datetime.now(timezone.utc).replace(microsecond=0)
                now_dt = real_now + timedelta(seconds=3)
                inputs = self._inputs(
                    base, now_dt=now_dt, lock_minutes=5,
                    cutoff_delta=timedelta(seconds=3))
                cutoff_dt = now_dt + timedelta(seconds=3)
                bare = _make_remote(base / "registry.git")
                registry = reservation.GitRefReservationRegistry(
                    bare, ref_prefix="refs/test-delay-proof-reservations")
                journal = base / "journal.json"
                purpose = (p40.PRIMARY_TIMESTAMP_PURPOSE if mode == "primary"
                           else p40.PATH_TIMESTAMP_PURPOSE)
                original_issuer = rehearsals.make_synthetic_issuer(
                    self.tsas, purpose=purpose)
                recovery_purposes = (
                    commitment_proof.COMMITMENT_EXISTENCE_PURPOSE,
                    commitment_proof.REMOTE_ACCEPTANCE_PURPOSE)

                def delayed_issuer(aid, binding, not_before, cutoff,
                                   anchors_arg, *args, **kwargs):
                    if kwargs.get("purpose") in recovery_purposes:
                        while datetime.now(timezone.utc) < cutoff_dt + timedelta(
                                milliseconds=250):
                            time.sleep(0.05)
                    return original_issuer(
                        aid, binding, not_before, cutoff, anchors_arg,
                        *args, **kwargs)

                with self.assertRaises(operational.OperationalGateError) as cm:
                    self._publish(mode, base, inputs, registry, journal,
                                  issuer=delayed_issuer)
                self.assertIn("authorization failed closed",
                              str(cm.exception).lower())
                self.assertFalse(journal.exists())
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(_archive_files(archive_root), [])
                self.assertTrue(any(
                    f"{mode}-abort" in r for r in _refs(bare)))

    # ------------------------------------------------------------------
    # Backdated trusted publication clock rejected before final journal.
    # ------------------------------------------------------------------
    def test_backdated_publication_clock_rejected_before_journal_and_archive(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_cs_backdate_") as td:
                base = Path(td)
                real_now = datetime.now(timezone.utc).replace(microsecond=0)
                now_dt = real_now + timedelta(seconds=10)
                inputs = self._inputs(base, now_dt=now_dt, lock_minutes=10)
                registry = reservation.LocalFileRegistry(base / "registry")
                journal = base / "journal.json"
                # Publication clock is inside the pre-cutoff window but before
                # the prediction receipts were actually issued.
                clock = _SequenceClock([
                    real_now - timedelta(seconds=120),
                    real_now - timedelta(seconds=110),
                    real_now - timedelta(seconds=100),
                ])
                with self.assertRaises(operational.OperationalGateError) as cm:
                    self._publish(mode, base, inputs, registry, journal,
                                  clock=clock)
                self.assertIn("predates prediction receipt",
                              str(cm.exception).lower())
                self.assertFalse(journal.exists())
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(_archive_files(archive_root), [])

    # ------------------------------------------------------------------
    # Replay and authorization tampering with recomputed outer hashes.
    # ------------------------------------------------------------------
    def test_replay_and_tampered_authorization_rejected_primary_and_path(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_cs_replay_") as td:
                base = Path(td)
                inputs = self._inputs(base, now_dt=(
                    datetime.now(timezone.utc).replace(microsecond=0) +
                    timedelta(seconds=10)))
                journals = []
                for tag in ("a", "b"):
                    run_base = base / tag
                    registry = reservation.LocalFileRegistry(
                        run_base / "registry")
                    journal = run_base / "journal.json"

                    def crash_after_final(stage):
                        if stage == "commit_after_final_journal":
                            raise RuntimeError("stop after final journal")

                    with self.assertRaises(RuntimeError):
                        self._publish(mode, run_base, inputs, registry,
                                      journal, fault_hook=crash_after_final)
                    self.assertTrue(journal.exists())
                    journals.append((run_base, journal))
                base_a, journal_a = journals[0]
                base_b, journal_b = journals[1]
                doc_a = recovery.load_journal(journal_a)
                doc_b = recovery.load_journal(journal_b)
                self.assertNotEqual(doc_a["journal_id"], doc_b["journal_id"])
                archive_b = base_b / (
                    "archive" if mode == "primary" else "path_archive")

                def rewrite(path, doc):
                    data = {k: v for k, v in doc.items()
                            if k not in ("version", "kind", "journal_sha256")}
                    recovery.write_journal(path, mode, data)

                # Replay journal A authorization into journal B.
                replay_doc = dict(doc_b)
                replay_doc["authorization"] = doc_a["authorization"]
                replay_path = base_b / "replay_journal.json"
                rewrite(replay_path, replay_doc)
                with self.assertRaises(recovery.RecoveryError) as cm:
                    self._recover(mode, base, replay_path)
                self.assertIn("journal identity", str(cm.exception).lower())
                self.assertEqual(_archive_files(archive_b), [])

                # Tamper existence receipt fields, recompute outer auth hash.
                tampered_receipt = json.loads(json.dumps(doc_b))
                auth = tampered_receipt["authorization"]
                auth["commitment_existence"]["receipts"][0]["gen_time_utc"] = (
                    "2020-01-01T00:00:00.000Z")
                body = {k: v for k, v in auth.items()
                        if k != "authorization_sha256"}
                auth["authorization_sha256"] = commitment_proof._canon_sha(body)
                tampered_path = base_b / "tampered_receipt_journal.json"
                rewrite(tampered_path, tampered_receipt)
                with self.assertRaises(recovery.RecoveryError):
                    self._recover(mode, base, tampered_path)
                self.assertEqual(_archive_files(archive_b), [])

                # Tamper acceptance statement, recompute all outer hashes.
                tampered_statement = json.loads(json.dumps(doc_b))
                auth2 = tampered_statement["authorization"]
                statement = auth2["remote_acceptance"]["statement"]
                if mode == "primary":
                    statement["local_store_root"] = str(base_b / "evil_store")
                else:
                    statement["local_store_root"] = str(base_b / "evil_store")
                statement_body = {k: v for k, v in statement.items()
                                  if k != "statement_sha256"}
                statement["statement_sha256"] = commitment_proof._canon_sha(
                    statement_body)
                auth2["remote_acceptance"]["binding_sha256"] = statement[
                    "statement_sha256"]
                auth_body = {k: v for k, v in auth2.items()
                             if k != "authorization_sha256"}
                auth2["authorization_sha256"] = commitment_proof._canon_sha(
                    auth_body)
                tampered_path2 = base_b / "tampered_statement_journal.json"
                rewrite(tampered_path2, tampered_statement)
                with self.assertRaises(recovery.RecoveryError) as cm2:
                    self._recover(mode, base, tampered_path2)
                self.assertIn("live pinned remote facts",
                              str(cm2.exception).lower())
                self.assertEqual(_archive_files(archive_b), [])

                # Missing acceptance proof block must fail closed.
                missing = json.loads(json.dumps(doc_b))
                missing["authorization"].pop("remote_acceptance", None)
                body = {k: v for k, v in missing["authorization"].items()
                        if k != "authorization_sha256"}
                missing["authorization"]["authorization_sha256"] = (
                    commitment_proof._canon_sha(body))
                missing_path = base_b / "missing_acceptance_journal.json"
                rewrite(missing_path, missing)
                with self.assertRaises(recovery.RecoveryError):
                    self._recover(mode, base, missing_path)
                self.assertEqual(_archive_files(archive_b), [])

    # ------------------------------------------------------------------
    # Failed abort writes at post-commit cutoff and proof failure.
    # ------------------------------------------------------------------
    def test_failed_abort_writes_fail_closed_primary_and_path(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_cs_abort_fail_") as td:
                base = Path(td)
                real_now = datetime.now(timezone.utc).replace(microsecond=0)
                now_dt = real_now + timedelta(seconds=10)
                inputs = self._inputs(base, now_dt=now_dt, lock_minutes=5)
                cutoff_dt = now_dt + timedelta(hours=6)
                bare = _make_remote(base / "registry.git")
                registry = reservation.GitRefReservationRegistry(
                    bare, ref_prefix="refs/test-abort-fail-reservations")
                journal = base / "journal.json"
                clock = _SequenceClock([
                    real_now + timedelta(seconds=6),
                    real_now + timedelta(seconds=7),
                    real_now + timedelta(seconds=8),
                    cutoff_dt,
                ])
                with mock.patch.object(
                        reservations.GitRefCommitmentRegistry, "abort",
                        side_effect=RuntimeError("simulated abort write failure")):
                    with self.assertRaises(operational.OperationalGateError) as cm:
                        self._publish(mode, base, inputs, registry, journal,
                                      clock=clock)
                self.assertIn("durable abort marker failed",
                              str(cm.exception).lower())
                self.assertTrue(journal.exists())
                markers = list(base.glob("abort-failed-*.marker"))
                self.assertEqual(len(markers), 1)
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(_archive_files(archive_root), [])
                self.assertFalse(any(
                    f"{mode}-abort" in r for r in _refs(bare)))
                with self.assertRaises(recovery.RecoveryError) as rec_cm:
                    self._recover(mode, base, journal, pinned_remote=bare)
                self.assertIn("durable abort failure marker",
                              str(rec_cm.exception).lower())
                self.assertEqual(_archive_files(archive_root), [])

            # Proof issuance failure with abort write failure also fails closed.
            with self.subTest(mode=mode, trigger="proof_failure"), \
                    tempfile.TemporaryDirectory(
                        prefix="ats40_cs_proof_abort_fail_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                bare = _make_remote(base / "registry.git")
                registry = reservation.GitRefReservationRegistry(
                    bare, ref_prefix="refs/test-proof-abort-fail-reservations")
                journal = base / "journal.json"
                purpose = (p40.PRIMARY_TIMESTAMP_PURPOSE if mode == "primary"
                           else p40.PATH_TIMESTAMP_PURPOSE)
                original_issuer = rehearsals.make_synthetic_issuer(
                    self.tsas, purpose=purpose)

                def failing_issuer(aid, binding, not_before, cutoff,
                                   anchors_arg, *args, **kwargs):
                    if kwargs.get("purpose") in (
                            commitment_proof.COMMITMENT_EXISTENCE_PURPOSE,
                            commitment_proof.REMOTE_ACCEPTANCE_PURPOSE):
                        raise RuntimeError("simulated proof TSA failure")
                    return original_issuer(
                        aid, binding, not_before, cutoff, anchors_arg,
                        *args, **kwargs)

                with mock.patch.object(
                        reservations.GitRefCommitmentRegistry, "abort",
                        side_effect=RuntimeError("simulated abort write failure")):
                    with self.assertRaises(operational.OperationalGateError) as cm2:
                        self._publish(mode, base, inputs, registry, journal,
                                      issuer=failing_issuer)
                self.assertIn("durable abort marker failed",
                              str(cm2.exception).lower())
                self.assertTrue(journal.exists())
                self.assertEqual(len(list(base.glob("abort-failed-*.marker"))), 1)
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")
                self.assertEqual(_archive_files(archive_root), [])
                with self.assertRaises(recovery.RecoveryError) as rec_cm2:
                    self._recover(mode, base, journal, pinned_remote=bare)
                self.assertIn("durable abort failure marker",
                              str(rec_cm2.exception).lower())
                self.assertEqual(_archive_files(archive_root), [])


if __name__ == "__main__":
    unittest.main()
