"""ATS 3.6 tests: live TSA proof, complete binding, first-lock concurrency,
atomic reservations, Week 16 readiness, schedule coverage and synthetic rehearsal.

Research only, NO BET. All synthetic tests use ephemeral test TSAs.
"""
import copy
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats34 import archive
from ats34.protocol import parse_utc
from ats35 import synthetic_tsa, tsa
from ats36 import (binding, concurrency, custody, fallback, lock, protocol,
                   publish, rehearse, reservation, schedule, week16)
from ats36.concurrency import make_synthetic_inputs

ROOT = Path(__file__).resolve().parent
SPREADS = ROOT.parent
CHAT_ROOT = SPREADS.parents[2]
SHA_INPUTS = "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37"
SHA_PROTOCOL_2027 = "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26"


def _sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _run_cli(args):
    p = subprocess.run([sys.executable, "-m", "ats36.lock"] + args,
                       cwd=str(SPREADS), capture_output=True, text=True, timeout=120)
    if p.returncode != 0:
        raise AssertionError("CLI failed: " + p.stderr[-1000:])
    return json.loads(p.stdout)


class ATS36Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ats36_tests_")
        cls.base = Path(cls.tmp.name)
        cls.tsa_a = synthetic_tsa.SyntheticTSA("synth_tsa_a", "Synthetic TSA Operator A")
        cls.tsa_b = synthetic_tsa.SyntheticTSA("synth_tsa_b", "Synthetic TSA Operator B")
        cls.tsa_c = synthetic_tsa.SyntheticTSA("synth_tsa_c", "Synthetic TSA Operator C")
        cls.tsa_d = synthetic_tsa.SyntheticTSA("synth_tsa_d", "Synthetic TSA Operator A")
        cls.tsas = {"synth_tsa_a": cls.tsa_a, "synth_tsa_b": cls.tsa_b,
                    "synth_tsa_c": cls.tsa_c, "synth_tsa_d": cls.tsa_d}
        cls.anchors = {}
        for t in cls.tsas.values():
            cls.anchors.update(t.anchors())
        cls.now = datetime.now(timezone.utc).replace(microsecond=0)
        cls.lock_dt = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
        if cls.now < cls.lock_dt:
            cls.lock_dt = cls.now - timedelta(minutes=5)
        cls.cutoff_dt = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
        cls.inputs = make_synthetic_inputs(
            cls.base / "unit_inputs", {"synth_tsa_a": cls.tsa_a, "synth_tsa_b": cls.tsa_b},
            cls.now, cls.lock_dt, cls.cutoff_dt)
        cls.rehearsal_dir = cls.base / "rehearsal"
        cls.rehearsal = rehearse.run_rehearsal(out_dir=cls.rehearsal_dir)
        cls.conc = concurrency.run_concurrency_audit(base_dir=cls.base / "conc")

    @classmethod
    def tearDownClass(cls):
        for t in cls.tsas.values():
            t.close()
        cls.tmp.cleanup()

    def _issuer(self, fail_aid=None, transient_aid=None):
        calls = {}
        def issuer(aid, bsha, not_before, cutoff, anchors_arg,
                   purpose="PROSPECTIVE_PREDICTION_LOCK", now_utc=None,
                   timeout=30, endpoints=None, **kw):
            calls[aid] = calls.get(aid, 0) + 1
            if aid == fail_aid:
                raise tsa.TSAError("simulated outage for " + aid)
            if aid == transient_aid and calls[aid] == 1:
                raise tsa.TSAError("simulated transient failure for " + aid)
            return synthetic_tsa.fresh_receipt(
                self.tsas[aid], bsha, purpose=purpose,
                not_before_utc=not_before, cutoff_utc=cutoff, now_utc=now_utc)
        return issuer, calls

    # --- protocol, anchors, live proof ---
    def test_01_protocol_and_fixed_window(self):
        p = protocol
        self.assertEqual(p.WINDOW_OPEN_ET, "2026-12-21T23:30:00-05:00")
        self.assertEqual(p.CUTOFF_ET, "2026-12-23T11:00:00-05:00")
        self.assertEqual(p.TARGET_COMPLETION_ET, "2026-12-23T10:30:00-05:00")
        self.assertEqual(p.WINDOW_OPEN_UTC, "2026-12-22T04:30:00.000Z")
        self.assertEqual(p.CUTOFF_UTC, "2026-12-23T16:00:00.000Z")
        self.assertEqual(p.TARGET_COMPLETION_UTC, "2026-12-23T15:30:00.000Z")
        self.assertEqual(parse_utc(p.WINDOW_OPEN_UTC).astimezone(p.ET).isoformat(timespec="seconds"),
                         p.WINDOW_OPEN_ET)
        self.assertEqual(parse_utc(p.CUTOFF_UTC).astimezone(p.ET).isoformat(timespec="seconds"),
                         p.CUTOFF_ET)
        self.assertEqual(parse_utc(p.TARGET_COMPLETION_UTC).astimezone(p.ET).isoformat(timespec="seconds"),
                         p.TARGET_COMPLETION_ET)
        self.assertEqual(p.SECONDARY_MODELS, (
            "movement", "ats33_market_disruption",
            "ats33_market_agreement_only", "ats32_market_trenches"))
        self.assertEqual(p.RESEARCH_MODELS[0], "path")
        self.assertEqual(len(p.RESEARCH_MODELS), 5)
        anchors = custody.load_anchors()
        self.assertEqual(sorted(anchors), ["digicert", "freetsa", "globalsign", "sectigo"])
        self.assertEqual(len({a["operator"] for a in anchors.values()}), 4)
        for a in anchors.values():
            self.assertTrue(Path(a["ca_path"]).exists())
            self.assertEqual(_sha_file(a["ca_path"]), a["ca_file_sha256"])
        self.assertEqual(p.NO_BET, "NO BET")

    def test_02_live_four_tsa_receipts(self):
        doc = json.loads((ROOT / "live_tsa_receipts.json").read_text())
        self.assertEqual(doc["status"], "PASS_FOUR_VERIFIED_AUTHORITIES")
        self.assertFalse(doc["independent_human_evidence_review"])
        self.assertEqual(doc["human_evidence_review_status"], "NOT_PERFORMED")
        self.assertTrue(doc["no_lock_created"] and doc["not_a_prediction_lock"])
        self.assertEqual(doc["purpose"], "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
        anchors = custody.load_anchors()
        custody_summary = tsa.verify_custody(
            doc["receipts"], doc["binding_sha256"],
            doc["probe_started_utc"], doc["probe_cutoff_utc"], anchors,
            now_utc=doc["probe_cutoff_utc"],
            purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
            require_authorities=2, require_operators=2)
        self.assertEqual(custody_summary["distinct_authorities"], 4)
        self.assertEqual(custody_summary["distinct_operators"], 4)
        self.assertEqual(sorted(doc["verified_authorities"]),
                         ["digicert", "freetsa", "globalsign", "sectigo"])
        self.assertEqual(doc["binding"]["purpose"], "TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
        self.assertFalse(self._has_real_archive(ROOT))

    def test_03_live_fallback_probe(self):
        doc = json.loads((ROOT / "live_fallback_probe.json").read_text())
        self.assertEqual(doc["status"], "PASS_FALLBACK_DISTINCT_OPERATORS")
        self.assertTrue(doc["used_fallback"])
        self.assertEqual(doc["failed_authorities"], ["freetsa"])
        self.assertEqual(doc["verified_authorities"], ["digicert", "sectigo"])
        self.assertEqual(len(set(doc["verified_operators"])), 2)
        self.assertNotIn("freetsa", doc["verified_authorities"])
        failed_a = [a for a in doc["attempts"]
                    if a["authority_id"] == "freetsa" and a["status"] == "failed"]
        self.assertEqual(len(failed_a), 2)
        anchors = custody.load_anchors()
        summary = tsa.verify_custody(
            doc["receipts"], doc["binding_sha256"],
            doc["probe_started_utc"], doc["probe_cutoff_utc"], anchors,
            now_utc=doc["probe_cutoff_utc"],
            purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK",
            require_authorities=2, require_operators=2)
        self.assertEqual(summary["distinct_authorities"], 2)
        self.assertEqual(summary["distinct_operators"], 2)
        self.assertTrue(doc["no_lock_created"])
        self.assertFalse(doc["independent_human_evidence_review"])

    # --- complete binding ---
    def test_04_complete_binding_fields_and_tamper(self):
        d = self.inputs
        prep = custody.prepare_ats36_lock(d["payload"], d["manifest"], d["path_shadow"],
                                          evidence_store=d["store_root"])
        build = prep["binding"]
        self.assertEqual(build["version"], "ats36-tsa-binding-1.0")
        self.assertEqual(build["lock_sha256"], prep["lock_sha256"])
        self.assertEqual(build["evidence_manifest_sha256"], d["manifest"]["manifest_sha256"])
        self.assertEqual(build["evidence_manifest_components"]["manifest_sha256"],
                         d["manifest"]["manifest_sha256"])
        self.assertEqual(build["game_count"], 16)
        self.assertEqual(len(build["game_ids"]), 16)
        self.assertEqual(len(build["market_snapshot"]), 16)
        self.assertEqual(build["path_shadow_sha256"], prep["path_shadow_sha256"])
        self.assertEqual([m["model"] for m in build["model_versions"]],
                         list(protocol.RESEARCH_MODELS))
        for m in build["model_versions"]:
            self.assertTrue(m["source_files"])
            for rel, h in m["source_files"].items():
                self.assertEqual(_sha_file(SPREADS / rel), h)
        self.assertTrue(build["primary_2027_protocol_preserved"])
        self.assertTrue(build["no_2027"])
        binding.verify_binding(build, prep["binding_sha256"], d["payload"],
                               d["manifest"], prep["path_shadow_sha256"])
        tamper_cases = []
        b = copy.deepcopy(build); b["model_versions"][0]["version"] = "tampered"; tamper_cases.append(b)
        b = copy.deepcopy(build); b["game_ids"][0] = "2026_16_XXX_YYY"; tamper_cases.append(b)
        b = copy.deepcopy(build); b["market_snapshot"][0]["market_line"] += 1.0; tamper_cases.append(b)
        b = copy.deepcopy(build); b["evidence_manifest_components"]["manifest_sha256"] = "0" * 64; tamper_cases.append(b)
        b = copy.deepcopy(build); b["path_shadow_sha256"] = "1" * 64; tamper_cases.append(b)
        b = copy.deepcopy(build); b["lock_sha256"] = "2" * 64; tamper_cases.append(b)
        for bad in tamper_cases:
            with self.assertRaises(binding.BindingError):
                binding.verify_binding(bad, prep["binding_sha256"], d["payload"],
                                       d["manifest"], prep["path_shadow_sha256"])
        # Wrong binding digest with untampered binding must also fail.
        with self.assertRaises(binding.BindingError):
            binding.verify_binding(build, "0" * 64, d["payload"], d["manifest"],
                                   prep["path_shadow_sha256"])

    def test_05_path_shadow_separate_and_2027_rejected(self):
        d = self.inputs
        bad_payload = copy.deepcopy(d["payload"])
        bad_payload["models"] = list(protocol.SECONDARY_MODELS) + ["path"]
        with self.assertRaises(ValueError):
            archive.validate_payload(bad_payload)
        payload_2027 = copy.deepcopy(d["payload"])
        payload_2027["season"] = 2027
        with self.assertRaises(custody.CustodyError):
            custody.prepare_ats36_lock(payload_2027, d["manifest"], d["path_shadow"])
        for mutate in (
                lambda s: s["predictions"].pop(),
                lambda s: s.__setitem__("status", "BET"),
                lambda s: s.__setitem__("model", "movement"),
                lambda s: s["predictions"][0].__setitem__("side", "OVER")):
            shadow = copy.deepcopy(d["path_shadow"])
            mutate(shadow)
            with self.assertRaises(custody.CustodyError):
                custody.validate_path_shadow(shadow, d["payload"])

    # --- fallback ---
    def test_06_fallback_stops_at_two_distinct_operators(self):
        issuer, calls = self._issuer()
        fb = fallback.issue_with_fallback(
            self.inputs["binding_sha256"], self.anchors,
            self.inputs["payload"]["locked_at_utc"], self.inputs["cutoff"],
            now_utc=self.inputs["now"],
            preferred=["synth_tsa_a", "synth_tsa_b", "synth_tsa_c"],
            retries=2, issuer=issuer)
        self.assertEqual([r["authority_id"] for r in fb["receipts"]],
                         ["synth_tsa_a", "synth_tsa_b"])
        self.assertFalse(fb["fallback_used"])
        self.assertEqual(calls, {"synth_tsa_a": 1, "synth_tsa_b": 1})

    def test_07_fallback_retries_primary_and_switches_operator(self):
        issuer, calls = self._issuer(fail_aid="synth_tsa_a")
        fb = fallback.issue_with_fallback(
            self.inputs["binding_sha256"], self.anchors,
            self.inputs["payload"]["locked_at_utc"], self.inputs["cutoff"],
            now_utc=self.inputs["now"],
            preferred=["synth_tsa_a", "synth_tsa_b", "synth_tsa_c"],
            retries=2, issuer=issuer)
        self.assertTrue(fb["fallback_used"])
        self.assertEqual(fb["failed_authorities"], ["synth_tsa_a"])
        self.assertEqual([r["authority_id"] for r in fb["receipts"]],
                         ["synth_tsa_b", "synth_tsa_c"])
        self.assertEqual(calls["synth_tsa_a"], 2)
        self.assertEqual(calls["synth_tsa_b"], 1)
        self.assertEqual(fb["custody"]["distinct_operators"], 2)

    def test_08_fallback_rejects_same_operator_and_total_outage(self):
        issuer, _ = self._issuer()
        anchors_same = {"synth_tsa_a": self.anchors["synth_tsa_a"],
                        "synth_tsa_d": self.anchors["synth_tsa_d"]}
        with self.assertRaises(tsa.TSAError):
            fallback.issue_with_fallback(
                self.inputs["binding_sha256"], anchors_same,
                self.inputs["payload"]["locked_at_utc"], self.inputs["cutoff"],
                now_utc=self.inputs["now"],
                preferred=["synth_tsa_a", "synth_tsa_d"], retries=1, issuer=issuer)
        def down(*args, **kwargs):
            raise tsa.TSAError("network down")
        with self.assertRaises(tsa.TSAError):
            fallback.issue_with_fallback(
                self.inputs["binding_sha256"], self.anchors,
                self.inputs["payload"]["locked_at_utc"], self.inputs["cutoff"],
                now_utc=self.inputs["now"],
                preferred=["synth_tsa_a", "synth_tsa_b", "synth_tsa_c"],
                retries=2, issuer=down)

    def test_09_fallback_refuses_at_cutoff(self):
        issuer, _ = self._issuer()
        with self.assertRaises((tsa.TSAError, ValueError)):
            fallback.issue_with_fallback(
                self.inputs["binding_sha256"], self.anchors,
                self.inputs["payload"]["locked_at_utc"], self.inputs["cutoff"],
                now_utc=self.inputs["cutoff"], retries=1, issuer=issuer)

    # --- atomic reservations ---
    def test_10_local_registry_atomic_conflict_corrupt(self):
        reg = reservation.LocalFileRegistry(self.base / "local_unit_reg")
        out = reg.reserve(2026, 16, "a" * 64, "holder-a", now_utc=self.inputs["now"])
        self.assertTrue(out["created"])
        self.assertEqual(reg.read(2026, 16)["lock_sha256"], "a" * 64)
        retry = reg.reserve(2026, 16, "a" * 64, "holder-a", now_utc=self.inputs["now"])
        self.assertTrue(retry["retry"])
        with self.assertRaises(reservation.ReservationConflict):
            reg.reserve(2026, 16, "a" * 64, "other-holder", now_utc=self.inputs["now"])
        with self.assertRaises(reservation.ReservationConflict):
            reg.reserve(2026, 16, "b" * 64, "holder-a", now_utc=self.inputs["now"])
        rec = reg.read(2026, 16)
        rec["lock_sha256"] = "c" * 64
        with self.assertRaises(reservation.ReservationCorrupt):
            reservation.validate_record(rec)
        self.assertEqual(len(reg.list_records()), 1)

    def test_11_git_registry_atomic_retry_conflict_outage(self):
        remote = self.base / "unit_remote.git"
        subprocess.run(["git", "init", "--bare", "-q", str(remote)], check=True)
        reg = reservation.GitRefReservationRegistry(remote)
        out = reg.reserve(2026, 16, "d" * 64, "holder-git", now_utc=self.inputs["now"])
        self.assertTrue(out["created"])
        self.assertTrue(reg.reserve(2026, 16, "d" * 64, "holder-git",
                                    now_utc=self.inputs["now"])["retry"])
        with self.assertRaises(reservation.ReservationConflict):
            reg.reserve(2026, 16, "e" * 64, "holder-git", now_utc=self.inputs["now"])
        with self.assertRaises(reservation.ReservationConflict):
            reg.reserve(2026, 16, "d" * 64, "other", now_utc=self.inputs["now"])
        refs = subprocess.run(["git", "--git-dir", str(remote), "for-each-ref",
                               "--format=%(refname)"], capture_output=True,
                              text=True).stdout.splitlines()
        self.assertEqual(len(refs), 1)
        self.assertTrue(refs[0].startswith("refs/ats36-reservations/2026/week-16"))
        with self.assertRaises(reservation.ReservationUnavailable):
            reservation.GitRefReservationRegistry(
                str(self.base / "missing.git")).reserve(2026, 16, "f" * 64, "x")
        self.assertEqual(reg.list_records()[0]["lock_sha256"], "d" * 64)

    # --- rehearsal, concurrency, archive negative ---
    def test_12_rehearsal_pass_all_checks(self):
        r = self.rehearsal
        self.assertEqual(r["status"], "PASS")
        self.assertEqual(r["check_count"], 32)
        self.assertEqual(r["checks_passed"], 32)
        for key in ("custody_verified", "archive_verified", "complete_binding_verified",
                    "five_model_execution_package", "fallback_used", "two_authorities",
                    "two_operators", "reservation_created", "reservation_conflict_rejected",
                    "duplicate_lock_rejected", "forged_receipt_rejected",
                    "duplicate_authority_rejected", "missing_receipt_rejected",
                    "replaced_receipt_rejected", "delayed_receipt_rejected",
                    "clock_manipulation_rejected", "invalid_trust_chain_rejected",
                    "model_version_tamper_rejected", "game_id_tamper_rejected",
                    "market_snapshot_tamper_rejected", "bad_manifest_rejected",
                    "partial_publication_detected", "interrupted_execution_detected",
                    "late_lock_rejected", "post_cutoff_evidence_rejected",
                    "network_outage_fail_closed", "pending_ots_not_completed",
                    "human_review_not_claimed", "post_cutoff_capture_rejected",
                    "grade_verified", "duplicate_grade_rejected",
                    "locked_benchmarks_unchanged"):
            self.assertTrue(r["checks"][key], key)
        self.assertTrue(r["timestamp_custody"]["independent_timestamp_proof"])
        self.assertFalse(r["timestamp_custody"]["independent_human_evidence_review"])
        self.assertEqual(r["timestamp_custody"]["human_evidence_review_status"], "NOT_PERFORMED")
        self.assertEqual(r["fallback"]["failed_authorities"], ["synth_tsa_a"])
        self.assertEqual(r["fallback"]["verified_authorities"], ["synth_tsa_b", "synth_tsa_c"])
        self.assertEqual(len(r["grade"]["metrics"]), 8)
        self.assertEqual(r["grade"]["path_shadow_predictions"], 32)
        self.assertFalse(r["grade"]["path_shadow_graded"])

    def test_13_concurrency_audit_pass(self):
        c = self.conc
        self.assertEqual(c["status"], "PASS")
        self.assertGreaterEqual(c["check_count"], 19)
        self.assertEqual(c["checks_passed"], c["check_count"])
        for key in ("local_registry_one_winner", "local_registry_retry_idempotent",
                    "local_registry_same_digest_different_holder_conflict",
                    "git_registry_one_winner", "git_registry_single_remote_ref",
                    "git_registry_retry_idempotent",
                    "git_registry_network_outage_fails_closed",
                    "concurrent_same_submission_one_winner",
                    "concurrent_same_archive_verifies",
                    "concurrent_conflicting_submission_one_winner",
                    "conflicting_archive_verifies_winner_only",
                    "duplicate_archive_copy_verifies_identically",
                    "duplicate_archive_tamper_rejected",
                    "replacement_attempt_rejected",
                    "conflicting_digest_reservation_rejected",
                    "network_outage_preserves_reservation_no_lock",
                    "conflict_blocked_after_failed_attempt",
                    "retry_after_outage_succeeds_same_reservation",
                    "transient_failure_retry_recovers"):
            self.assertTrue(c["checks"][key], key)
        self.assertTrue(c["separate_processes_tested"])
        self.assertTrue(c["separate_worktree_processes_tested"])
        self.assertFalse(c["physical_two_host_test_possible"])
        self.assertIn("not cross-host", c["local_registry_scope"])
        self.assertTrue(c["no_real_lock_created"])
        self.assertEqual(len(c["worktree_cwds"]), 2)

    def test_14_cli_verify_binding_manifest(self):
        # CLI verify of the persistent synthetic rehearsal archive.
        anchors = self.rehearsal_dir / "synthetic_tsa_anchors.json"
        out = _run_cli(["verify",
                        "--archive", str(self.rehearsal_dir / "archive"),
                        "--store", str(self.rehearsal_dir / "collector_store"),
                        "--anchors", str(anchors)])
        self.assertEqual(out["records"], 1)
        self.assertEqual(out["timestamp_bundles"], 1)
        self.assertTrue(out["complete_binding_verified"])
        self.assertTrue(out["independent_timestamp_proof"])
        self.assertFalse(out["independent_human_evidence_review"])
        # CLI binding matches the rehearsal bundle.
        archive_dir = self.rehearsal_dir / "archive"
        payload_path = archive_dir / "2026/week-16/lock.json"
        shadow_path = archive_dir / "2026/week-16/path_shadow.json"
        binding_out = _run_cli(["binding",
                                "--payload", str(payload_path),
                                "--manifest", str(self.rehearsal_dir / "evidence_manifest.json"),
                                "--path-shadow", str(shadow_path),
                                "--store", str(self.rehearsal_dir / "collector_store")])
        bundle = json.loads((archive_dir / "2026/week-16/timestamps.json").read_text())
        self.assertEqual(binding_out["binding_sha256"], bundle["binding_sha256"])
        self.assertEqual(binding_out["lock_sha256"], self.rehearsal["lock"]["lock_sha256"])
        # CLI manifest matches the unit synthetic manifest.
        d = self.inputs
        out_path = self.base / "cli_manifest.json"
        manifest_out = _run_cli([
            "manifest", "--store", d["store_root"],
            "--cutoff", d["payload"]["cutoff_utc"],
            "--as-of", d["payload"]["locked_at_utc"],
            "--out", str(out_path)])
        self.assertEqual(manifest_out["manifest_sha256"], d["manifest"]["manifest_sha256"])
        self.assertEqual(manifest_out["missing_classes"], [])
        self.assertEqual(sorted(manifest_out["captured_classes"]), sorted(
            ["market", "injury", "qb", "offensive_line", "defensive_disruption", "weather"]))

    def test_15_archive_incomplete_and_tamper_rejected(self):
        src = self.rehearsal_dir / "archive"
        anchors = custody.load_anchors(self.rehearsal_dir / "synthetic_tsa_anchors.json")
        store = self.rehearsal_dir / "collector_store"
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            # Missing timestamp bundle -> incomplete publication.
            missing_ts = tdp / "missing_ts"
            shutil.copytree(src, missing_ts)
            (missing_ts / "2026/week-16/timestamps.json").unlink()
            with self.assertRaises(custody.IncompletePublicationError):
                custody.verify_ats36_archive(missing_ts, anchors, evidence_store=store)
            # Missing Path shadow -> incomplete publication.
            missing_shadow = tdp / "missing_shadow"
            shutil.copytree(src, missing_shadow)
            (missing_shadow / "2026/week-16/path_shadow.json").unlink()
            with self.assertRaises(custody.IncompletePublicationError):
                custody.verify_ats36_archive(missing_shadow, anchors, evidence_store=store)
            # Orphan shadow only -> incomplete publication.
            orphan = tdp / "orphan"
            (orphan / "2026/week-16").mkdir(parents=True)
            shutil.copy2(src / "2026/week-16/path_shadow.json",
                         orphan / "2026/week-16/path_shadow.json")
            with self.assertRaises((custody.CustodyError, ValueError)):
                custody.verify_ats36_archive(orphan, anchors, evidence_store=store)
            # Tampered lock -> reject.
            tamper_lock = tdp / "tamper_lock"
            shutil.copytree(src, tamper_lock)
            p = tamper_lock / "2026/week-16/lock.json"
            p.write_text(p.read_text().replace('"NO BET"', '"BET"', 1))
            with self.assertRaises((custody.CustodyError, ValueError)):
                custody.verify_ats36_archive(tamper_lock, anchors, evidence_store=store)
            # Tampered timestamp bundle -> reject.
            tamper_ts = tdp / "tamper_ts"
            shutil.copytree(src, tamper_ts)
            p = tamper_ts / "2026/week-16/timestamps.json"
            p.write_text(p.read_text().replace('"NOT_PERFORMED"', '"DONE"', 1))
            with self.assertRaises((custody.CustodyError, ValueError)):
                custody.verify_ats36_archive(tamper_ts, anchors, evidence_store=store)
            # Tampered Path shadow -> reject.
            tamper_sh = tdp / "tamper_shadow"
            shutil.copytree(src, tamper_sh)
            p = tamper_sh / "2026/week-16/path_shadow.json"
            p.write_text(p.read_text() + " ")
            with self.assertRaises((custody.CustodyError, ValueError)):
                custody.verify_ats36_archive(tamper_sh, anchors, evidence_store=store)
            # Extra orphan shadow beside a valid lock -> reject.
            extra_sh = tdp / "extra_shadow"
            shutil.copytree(src, extra_sh)
            shutil.copy2(src / "2026/week-16/path_shadow.json",
                         extra_sh / "2026/week-17_path_shadow.json")
            (extra_sh / "2026/week-17").mkdir()
            shutil.copy2(src / "2026/week-16/path_shadow.json",
                         extra_sh / "2026/week-17/path_shadow.json")
            with self.assertRaises(custody.IncompletePublicationError):
                custody.verify_ats36_archive(extra_sh, anchors, evidence_store=store)

    # --- Week 16 readiness and schedule coverage ---
    def test_16_schedule_coverage_weeks_16_17_18(self):
        cov = json.loads((ROOT / "schedule_coverage.json").read_text())
        self.assertTrue(cov["no_2027_season_rows"])
        self.assertTrue(cov["isolated_coverage_prepared"])
        self.assertFalse(cov["production_schedule_modified"])
        self.assertEqual(cov["schedule_snapshot_weeks_present"], [15, 16])
        self.assertEqual(cov["schedule_snapshot_missing_weeks"], [17, 18])
        self.assertEqual(cov["weeks_covered"], [16, 17, 18])
        self.assertEqual(cov["total_games"], 48)
        self.assertEqual(cov["unique_game_ids"], 48)
        self.assertEqual(cov["unique_espn_ids"], 48)
        all_ids, all_espn = [], []
        for wk in (16, 17, 18):
            w = cov[f"week{wk}"]
            self.assertEqual(w["game_count"], 16)
            self.assertEqual(len(set(w["game_ids"])), 16)
            self.assertEqual(len(set(w["espn_ids"])), 16)
            self.assertEqual(w["teams_count"], 32)
            self.assertTrue(w["all_game_ids_valid"])
            self.assertTrue(w["all_espn_ids_valid"])
            for gid in w["game_ids"]:
                self.assertRegex(gid, rf"^2026_{wk:02d}_[A-Z]{{2,3}}_[A-Z]{{2,3}}$")
                self.assertFalse(gid.startswith("2027_"))
            for eid in w["espn_ids"]:
                self.assertTrue(str(eid).isdigit())
            all_ids += w["game_ids"]
            all_espn += w["espn_ids"]
        self.assertEqual(len(set(all_ids)), 48)
        self.assertEqual(len(set(all_espn)), 48)
        self.assertTrue(cov["week16"]["all_game_ids_match_schedule"])
        self.assertTrue(cov["week16"]["all_kickoffs_match_schedule"])
        self.assertTrue(cov["week16"]["all_espn_ids_match_schedule"])
        # Week 16 game IDs exactly match the frozen production schedule snapshot.
        sched = json.loads((SPREADS.parent.parent / "data/nfl-schedule.json").read_text())
        week_map = {int(w["week"]): w["games"] for w in sched["weeks"]}
        self.assertEqual(sorted(week_map), [15, 16])
        self.assertEqual(len(week_map[16]), 16)
        from ats35.week16 import TEAM_NAMES
        expected_ids = sorted(
            f"2026_16_{TEAM_NAMES[g['away']]}_{TEAM_NAMES[g['home']]}"
            for g in week_map[16])
        self.assertEqual(sorted(cov["week16"]["game_ids"]), expected_ids)

    def test_17_week16_readiness_pre_window(self):
        r = json.loads((ROOT / "week16_readiness.json").read_text())
        self.assertEqual(r["status"], "NOT_READY_PRE_WINDOW")
        self.assertFalse(r["ready_for_real_lock"])
        self.assertTrue(r["no_real_lock_created"])
        self.assertTrue(r["no_2027_rows"])
        self.assertEqual(r["no_bet"], "NO BET")
        self.assertEqual(r["window_state"], "NOT_OPEN")
        self.assertEqual(r["target_state"], "BEFORE_TARGET")
        ws = r["window_schedule"]
        self.assertEqual(ws["official_window_open_et"], "2026-12-21T23:30:00-05:00")
        self.assertEqual(ws["official_cutoff_et"], "2026-12-23T11:00:00-05:00")
        self.assertEqual(ws["official_target_completion_et"], "2026-12-23T10:30:00-05:00")
        self.assertEqual(ws["official_window_open_utc"], "2026-12-22T04:30:00.000Z")
        self.assertEqual(ws["official_cutoff_utc"], "2026-12-23T16:00:00.000Z")
        self.assertEqual(ws["target_completion_utc"], "2026-12-23T15:30:00.000Z")
        self.assertFalse(ws["deadline_extension_allowed"])
        self.assertFalse(ws["retrospective_lock_allowed"])
        self.assertFalse(ws["window_open"])
        self.assertEqual(len(r["week16_game_ids"]), 16)
        self.assertEqual(len(set(r["week16_game_ids"])), 16)
        self.assertTrue(all(g.startswith("2026_16_") for g in r["week16_game_ids"]))
        self.assertEqual(r["week15"]["week15_completed_games"], 3)
        self.assertEqual(r["week15"]["week15_games"], 16)
        self.assertFalse(r["week15"]["week15_complete"])
        text = " ".join(r["blockers"]).lower()
        for needle in ("before the week 16 evidence window", "week 15 is incomplete",
                       "pre-window", "weeks 17, 18" if "weeks 17, 18" in text else "17, 18",
                       "independent human evidence review", "multi-book odds"):
            self.assertIn(needle, text)
        self.assertEqual(r["evidence"]["missing_classes"], [])
        ref = r["refresh"]
        self.assertTrue(ref["locked_files_unchanged"])
        self.assertEqual(ref["refreshed_completed_week15_count"], 3)
        self.assertEqual(sorted(ref["refreshed_completed_week15_games"]),
                         ["2026_15_CHI_BUF", "2026_15_SEA_PHI", "2026_15_SF_LAC"])
        self.assertEqual(len(ref["week15_pending_games"]), 13)
        self.assertEqual(ref["locked_inputs_max_week"], 14)
        self.assertEqual(ref["locked_features_max_week"], 14)
        self.assertEqual(ref["locked_features33_max_week"], 14)
        self.assertTrue(ref["no_real_lock_created"])
        self.assertTrue(ref["no_2027_rows"])

    def test_18_execution_package_five_models(self):
        pkg = json.loads((ROOT / "week16_execution_package.json").read_text())
        self.assertEqual(pkg["status"], "PREPARED_NOT_EXECUTED_PRE_WINDOW")
        self.assertTrue(pkg["no_real_lock_created"])
        self.assertTrue(pkg["preserve_primary_2027_protocol"])
        self.assertTrue(pkg["no_2027_rows"])
        self.assertEqual([m["model"] for m in pkg["models"]],
                         ["path", "movement", "ats33_market_disruption",
                          "ats33_market_agreement_only", "ats32_market_trenches"])
        self.assertEqual(pkg["secondary_archive_models"], [
            "movement", "ats33_market_disruption",
            "ats33_market_agreement_only", "ats32_market_trenches"])
        self.assertEqual(pkg["research_models"], [
            "path", "movement", "ats33_market_disruption",
            "ats33_market_agreement_only", "ats32_market_trenches"])
        self.assertEqual(pkg["expected_archive_predictions"], 128)
        self.assertEqual(pkg["expected_path_shadow_predictions"], 32)
        self.assertEqual(pkg["expected_total_research_predictions"], 160)
        self.assertEqual(len(pkg["target_games"]["game_ids"]), 16)
        for m in pkg["models"]:
            self.assertEqual(m["target_game_count"], 16)
            self.assertEqual(m["expected_prediction_rows"], 32)
            self.assertEqual(m["modes"], ["full", "select"])
            self.assertTrue(m["source_files"])
            if m["model"] == "path":
                self.assertTrue(m["path_research_shadow"])
                self.assertFalse(m["in_locked_ats34_archive_rows"])
            else:
                self.assertFalse(m["path_research_shadow"])
                self.assertTrue(m["in_locked_ats34_archive_rows"])
        self.assertEqual(pkg["custody_requirements"]["minimum_authorities"], 2)
        self.assertEqual(pkg["custody_requirements"]["minimum_operators"], 2)
        self.assertTrue(pkg["custody_requirements"]["independent_timestamp_proof_only"])
        self.assertFalse(pkg["custody_requirements"]["independent_human_evidence_review"])
        steps = " ".join(pkg["execution_steps"])
        self.assertIn("2026-12-21 11:30 PM Eastern", steps)
        self.assertIn("2026-12-23T16:00:00Z", steps)
        self.assertIn("2026-12-23T15:30:00.000Z", steps)

    def test_19_locked_files_and_isolated_refresh(self):
        self.assertEqual(_sha_file(SPREADS / "ats31/protocol_2027.md"), SHA_PROTOCOL_2027)
        self.assertEqual(_sha_file(SPREADS / "ats3/inputs.csv"), SHA_INPUTS)
        # Isolated refresh must not add 2027 rows; locked copies stay at Week <=14.
        ref = json.loads((ROOT / "isolated_inputs/refreshed_inputs.json").read_text())
        self.assertTrue(ref["locked_files_unchanged"])
        self.assertEqual(ref["locked_inputs_max_week"], 14)
        self.assertTrue(ref["no_real_lock_created"])
        self.assertTrue(ref["no_2027_rows"])
        lines = (ROOT / "isolated_inputs/inputs_refreshed.csv").read_text().splitlines()
        out_weeks = []
        for line in lines[1:]:
            gid = line.split(",", 1)[0]
            season, week = gid.split("_")[:2]
            self.assertNotEqual(season, "2027")
            out_weeks.append((int(season), int(week)))
        self.assertEqual(max(w for s, w in out_weeks if s == 2026), 15)
        self.assertEqual(sum(1 for x in out_weeks if x == (2026, 15)), 3)
        for gid in ("2026_15_CHI_BUF", "2026_15_SEA_PHI", "2026_15_SF_LAC"):
            self.assertIn(gid, (ROOT / "isolated_inputs/inputs_refreshed.csv").read_text())

    def test_20_window_info_state_edges(self):
        open_dt = parse_utc(protocol.WINDOW_OPEN_UTC)
        cutoff_dt = parse_utc(protocol.CUTOFF_UTC)
        target_dt = parse_utc(protocol.TARGET_COMPLETION_UTC)
        def z(dt):
            return protocol.zulu(dt)
        pre = week16.window_info(z(open_dt - timedelta(seconds=1)))
        self.assertEqual(pre["window_state"], "NOT_OPEN")
        self.assertFalse(pre["window_open"])
        at_open = week16.window_info(z(open_dt))
        self.assertEqual(at_open["window_state"], "OPEN")
        self.assertTrue(at_open["window_open"])
        self.assertEqual(at_open["target_state"], "BEFORE_TARGET")
        at_target = week16.window_info(z(target_dt))
        self.assertEqual(at_target["window_state"], "OPEN")
        self.assertEqual(at_target["target_state"], "TARGET_PASSED_REVIEW_REQUIRED")
        at_cutoff = week16.window_info(z(cutoff_dt - timedelta(seconds=1)))
        self.assertTrue(at_cutoff["window_open"])
        self.assertEqual(at_cutoff["target_state"], "TARGET_PASSED_REVIEW_REQUIRED")
        after = week16.window_info(z(cutoff_dt))
        self.assertEqual(after["window_state"], "PASSED_DEADLINE")
        self.assertFalse(after["window_open"])
        self.assertFalse(after["deadline_extension_allowed"])
        self.assertFalse(after["retrospective_lock_allowed"])

    def test_21_no_real_lock_or_2027_artifacts(self):
        self.assertFalse(self._has_real_archive(ROOT))
        live = json.loads((ROOT / "live_tsa_receipts.json").read_text())
        fb = json.loads((ROOT / "live_fallback_probe.json").read_text())
        self.assertTrue(live["no_lock_created"])
        self.assertTrue(fb["no_lock_created"])
        cov = json.loads((ROOT / "schedule_coverage.json").read_text())
        self.assertTrue(cov["no_2027_season_rows"])
        for wk in (16, 17, 18):
            self.assertTrue(all(g.startswith(f"2026_{wk:02d}_")
                                for g in cov[f"week{wk}"]["game_ids"]))
        self.assertTrue(json.loads((ROOT / "week16_readiness.json").read_text())["no_2027_rows"])

    @staticmethod
    def _has_real_archive(root):
        for pat in ("**/lock.json", "**/timestamps.json", "**/path_shadow.json",
                    "**/grade.json", "**/archive_manifest.jsonl"):
            if list(Path(root).glob(pat)):
                return True
        return False


if __name__ == "__main__":
    unittest.main()
