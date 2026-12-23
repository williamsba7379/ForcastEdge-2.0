#!/usr/bin/env python3
"""Independently written F3 security-property test (audit only).

Verifies the real F3 property separately from the original audit harness:
1. backdated publication chronology is rejected with no journal or archive;
2. valid publication chronology is accepted, with independent verification of
   prediction receipt <= publication <= existence <= remote acceptance < cutoff.

Uses temporary synthetic TSAs, temporary bare Git remotes and temporary files.
Research only. NO BET. Does not modify implementation code.
"""
from __future__ import annotations

import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats35 import synthetic_tsa
from ats36 import reservation
from ats40 import (commitment_proof, operational, protocol as p40, recovery,
                   rehearsals, reservations)
from ats40.timeparse import parse_utc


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


class IndependentF3SecurityPropertyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory(prefix="ats40_audit_f3_tsas_")
        root = Path(cls._td.name)
        cls.tsa_a = synthetic_tsa.SyntheticTSA(
            "audit_f3_tsa_a", "Audit F3 Operator A", directory=root / "a")
        cls.tsa_b = synthetic_tsa.SyntheticTSA(
            "audit_f3_tsa_b", "Audit F3 Operator B", directory=root / "b")
        cls.tsa_a.__enter__()
        cls.tsa_b.__enter__()
        cls.tsas = [cls.tsa_a, cls.tsa_b]
        cls.preferred = [t.authority_id for t in cls.tsas]

    @classmethod
    def tearDownClass(cls):
        cls.tsa_b.__exit__(None, None, None)
        cls.tsa_a.__exit__(None, None, None)
        cls._td.cleanup()

    def _inputs(self, base, *, lock_minutes=10):
        real_now = datetime.now(timezone.utc).replace(microsecond=0)
        now_dt = real_now + timedelta(seconds=10)
        lock_dt = now_dt - timedelta(minutes=lock_minutes)
        open_dt = lock_dt - timedelta(hours=2)
        cutoff_dt = now_dt + timedelta(hours=6)
        return rehearsals.make_week_inputs(
            base / "inputs", 17, self.tsas, now_dt, lock_dt, open_dt, cutoff_dt)

    def _publish(self, mode, base, inputs, registry, journal, *,
                 clock=None, fault_hook=None):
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
                inputs["anchors"], registry, "audit-f3",
                issuer=rehearsals.make_synthetic_issuer(self.tsas), **common)
        return operational.publish_path_strict(
            base / "path_archive", inputs["path_shadow"], inputs["payload"],
            inputs["manifest"], inputs["cutoff_s"], inputs["anchors"],
            registry, "audit-f3",
            issuer=rehearsals.make_synthetic_issuer(
                self.tsas, purpose=p40.PATH_TIMESTAMP_PURPOSE),
            warning="AUDIT INDEPENDENT F3 TEST. NO BET.", **common)

    def test_backdated_publication_rejected_without_archive_writes(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_f3_backdate_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                real_now = datetime.now(timezone.utc).replace(microsecond=0)
                registry = reservation.LocalFileRegistry(base / "registry")
                journal = base / "journal.json"
                # Publication clock is before the prediction receipts were
                # actually signed, though inside lock/cutoff.
                clock = SequenceClock([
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
                self.assertEqual(archive_files(archive_root), [])

    def test_valid_publication_chronology_accepted(self):
        for mode in ("primary", "path"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(
                    prefix="ats40_audit_f3_valid_") as td:
                base = Path(td)
                inputs = self._inputs(base)
                bare = base / "registry.git"
                subprocess.run(["git", "init", "--bare", "-q", str(bare)],
                               check=True)
                registry = reservation.GitRefReservationRegistry(
                    str(bare), ref_prefix="refs/audit-f3-reservations")
                journal = base / "journal.json"
                archive_root = base / (
                    "archive" if mode == "primary" else "path_archive")

                def stop_after_final(stage):
                    if stage == "commit_after_final_journal":
                        raise RuntimeError("AUDIT_STOP_AFTER_FINAL_JOURNAL")

                with self.assertRaises(RuntimeError):
                    self._publish(mode, base, inputs, registry, journal,
                                  fault_hook=stop_after_final)
                self.assertTrue(journal.exists())
                self.assertEqual(archive_files(archive_root), [])
                doc = recovery.load_journal(journal)
                commitment = doc["commitment"]
                store = reservations.commitment_registry_for_spec(
                    doc["commitment_store"])
                live_record = store.read(mode, 2026, 17)
                live_head = store.observed_head(mode, 2026, 17)
                self.assertIsNotNone(live_record)
                self.assertIsNotNone(live_head)
                expected_statement = \
                    commitment_proof.build_acceptance_statement(
                        mode, 2026, 17, commitment, doc["commitment_store"],
                        doc["journal_id"], live_record, live_head)
                auth = doc["authorization"]
                verified = commitment_proof.verify_authorization(
                    auth, commitment=commitment, journal_id=doc["journal_id"],
                    expected_acceptance_statement=expected_statement,
                    anchors=doc["anchors"],
                    locked_at_utc=inputs["payload"]["locked_at_utc"],
                    cutoff_utc=doc["cutoff_utc"],
                    prediction_gen_times_utc=[
                        r["gen_time_utc"] for r in doc["receipts"]],
                    publication_time_utc=doc["publication_time_utc"])
                self.assertTrue(verified["verified"])
                pred = [parse_utc(r["gen_time_utc"]) for r in doc["receipts"]]
                pub = parse_utc(doc["publication_time_utc"])
                ex = [parse_utc(r["gen_time_utc"])
                      for r in auth["commitment_existence"]["receipts"]]
                ac = [parse_utc(r["gen_time_utc"])
                      for r in auth["remote_acceptance"]["receipts"]]
                cutoff = parse_utc(doc["cutoff_utc"])
                self.assertTrue(pub >= max(pred))
                self.assertTrue(min(ex) >= max(pred))
                self.assertTrue(min(ac) >= max(ex))
                self.assertTrue(max(ex + ac) < cutoff)
                self.assertTrue(verified["commitment_existence_precutoff"])
                self.assertTrue(verified["remote_acceptance_precutoff"])
                self.assertTrue(verified["separate_proofs"])
                # Valid chronology must recover the interrupted archive.
                result = recovery.recover_from_journal(
                    journal, evidence_store=inputs["store_root"],
                    pinned_remote=str(bare))
                self.assertEqual(result["status"], "recovered")
                self.assertTrue(result["verification"]["verified"])
                flags = result["commitment_verification"]
                self.assertTrue(flags["separate_existence_and_acceptance_proofs"])
                self.assertTrue(flags["commitment_existence_precutoff"])
                self.assertTrue(flags["remote_acceptance_precutoff"])
                self.assertFalse(flags["self_reported_git_commit_time_used"])
                self.assertFalse(
                    flags["absence_of_abort_marker_used_as_authorization"])
                self.assertTrue(archive_files(archive_root))


if __name__ == "__main__":
    unittest.main()
