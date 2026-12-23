"""ATS 4.0 operational hardening tests: ATS39-01..06, integration, rehearsals."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ats36 import reservation
from ats38 import hardening as h38
from ats40 import archive as archive40
from ats40 import crypto, operational, rehearsals, runtime
from ats40 import package_fixture, protocol as p40, verify_package
from ats40.timeparse import TimestampError, parse_utc, validate_utc_fields, zulu

SPREADS = Path(__file__).resolve().parent.parent
PACKAGE_SOURCE = Path(__file__).resolve().parent
CODE_REPO = str(Path(__file__).resolve().parents[3])
DEV_COMMIT = "56172bc365918d6ad22f077d93dd3721d8e86c8e"
POLICY = {"independent_human_evidence_review": False,
          "human_evidence_review_status": "NOT_PERFORMED"}


def _sha(obj):
    return h38.sha256_bytes(h38.canonical_json_bytes(obj))


def _synthetic_payload(week=17):
    cfg = p40.week_config(2026, week)
    now_dt = (datetime.now(timezone.utc) + timedelta(seconds=10)).replace(microsecond=0)
    lock_dt = now_dt - timedelta(minutes=5)
    cut_dt = now_dt + timedelta(hours=6)
    games = rehearsals._synthetic_week_games(week)
    schedule = [{"game_id": g["game_id"], "home": g["home"],
                 "away": g["away"], "kickoff_utc": g["kickoff_utc"]}
                for g in games]
    preds = []
    for model in p40.SECONDARY_MODELS:
        for mode in p40.MODES:
            for g in games:
                preds.append({"model": model, "mode": mode,
                              "game_id": g["game_id"], "p": 0.55,
                              "side": "HOME" if mode == "full" else "PASS"})
    payload = {
        "version": p40.EXPECTED_LOCK_VERSION, "season": 2026, "week": week,
        "cutoff_utc": zulu(cut_dt), "locked_at_utc": zulu(lock_dt),
        "status": p40.NO_BET, "research_only": True,
        "synthetic_rehearsal": True, "primary_validation_untouched": True,
        "no_2027": True, "models": list(p40.SECONDARY_MODELS),
        "evidence_manifest_sha256": "a" * 64,
        "feature_snapshot_sha256": "b" * 64,
        "schedule_sha256": _sha(schedule), "games": games,
        "predictions": preds,
    }
    return payload, schedule, games, now_dt, lock_dt, cut_dt


class ATS40FindingTests(unittest.TestCase):
    def test_01_complete_publication_timing_and_season_required(self):
        doc = {"season": 2026, "week": 17, "status": p40.NO_BET,
               "research_only": True, "no_2027": True, **POLICY}
        cfg = p40.week_config(2026, 17)
        open_dt = parse_utc(cfg["window_open_utc"])
        lock_s = zulu(open_dt + timedelta(minutes=30))
        ok_args = dict(season=2026, week=17,
                       now_utc=zulu(open_dt + timedelta(hours=1)),
                       locked_at_utc=lock_s,
                       window_open_utc=cfg["window_open_utc"],
                       cutoff_utc=cfg["cutoff_utc"], official=True)
        # All parameters present -> accepted.
        runtime.publication_preflight_gate(doc, **ok_args)
        for field, bad in (
                ("season", None), ("week", None), ("now_utc", None),
                ("locked_at_utc", None), ("window_open_utc", None),
                ("cutoff_utc", None), ("week", True)):
            args = dict(ok_args)
            args[field] = bad
            with self.assertRaises(runtime.RuntimeGateError):
                runtime.publication_preflight_gate(doc, **args)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_preflight_gate(
                doc, **{**ok_args, "now_utc": cfg["cutoff_utc"]})
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_preflight_gate(
                doc, **{**ok_args, "now_utc": zulu(open_dt - timedelta(seconds=1))})
        # Official mode requires fixed Week 17 window, not caller override.
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_preflight_gate(
                doc, **{**ok_args,
                        "cutoff_utc": zulu(parse_utc(cfg["cutoff_utc"]) +
                                           timedelta(hours=1))})

    def test_01_operational_publication_aborts_before_reservation(self):
        payload, schedule, games, now_dt, lock_dt, cut_dt = _synthetic_payload(17)
        cfg = p40.week_config(2026, 17)
        # Use official config window arguments with a synthetic marked payload:
        # official gate rejects synthetic, proving no reservation is made.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            registry = reservation.LocalFileRegistry(td / "registry")
            archive_root = td / "archive"
            with self.assertRaises(operational.OperationalGateError):
                operational.publish_strict(
                    archive_root, payload, {}, {"season": 2026, "week": 17,
                                                "model": "path"},
                    cfg["cutoff_utc"], schedule, {"synthetic": {}}, registry,
                    "probe", season=2026, week=17,
                    now_utc=zulu(parse_utc(cfg["window_open_utc"]) +
                                 timedelta(hours=1)),
                    window_open_utc=cfg["window_open_utc"], official=True,
                    retries=0, issuer=rehearsals.make_synthetic_issuer([]))
            self.assertEqual(registry.list_records(), [])
            self.assertFalse((archive_root / "2026/week-17").exists())
        # Directly force the real publication preflight gate to raise and
        # verify the actual operational path aborts before reservation/write.
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            registry = reservation.LocalFileRegistry(td / "registry")
            archive_root = td / "archive"
            with mock.patch.object(
                    runtime, "publication_preflight_gate",
                    side_effect=runtime.RuntimeGateError("forced preflight abort")):
                with self.assertRaises(operational.OperationalGateError) as ctx:
                    operational.publish_strict(
                        archive_root, payload, {}, {"season": 2026, "week": 17,
                                                    "model": "path"},
                        payload["cutoff_utc"], schedule, {"synthetic": {}},
                        registry, "probe", season=2026, week=17,
                        now_utc=zulu(now_dt), window_open_utc=zulu(lock_dt -
                                                                   timedelta(hours=2)),
                        official=False, retries=0,
                        issuer=rehearsals.make_synthetic_issuer([]))
            self.assertIn("forced preflight abort", str(ctx.exception))
            self.assertEqual(registry.list_records(), [])
            self.assertFalse((archive_root / "2026/week-17").exists())

    def test_02_boolean_timestamp_proof_insufficient_and_crypto_bound(self):
        doc = {"season": 2026, "week": 17, "status": p40.NO_BET,
               "research_only": True, "no_2027": True,
               "synthetic_rehearsal": True,
               "independent_timestamp_proof": True, **POLICY}
        cfg = p40.week_config(2026, 17)
        open_dt = parse_utc(cfg["window_open_utc"])
        now_s = zulu(open_dt + timedelta(hours=1))
        lock_s = zulu(open_dt + timedelta(minutes=30))
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_gate(
                doc, season=2026, week=17, now_utc=now_s,
                locked_at_utc=lock_s, window_open_utc=cfg["window_open_utc"],
                cutoff_utc=cfg["cutoff_utc"], binding_sha256=None,
                receipts=None, anchors=None, purpose=None, official=False)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.verification_gate(doc, label="boolean_probe",
                                      require_timestamp_proof=True)
        with self.assertRaises(crypto.CryptoReceiptError):
            crypto.verify_receipt_set(
                [], "a" * 64, p40.PRIMARY_TIMESTAMP_PURPOSE,
                {"freetsa": {"operator": "x", "root_der_sha256": "b" * 64}},
                locked_at_utc=lock_s, cutoff_utc=cfg["cutoff_utc"])

        class CryptoProbe(Exception):
            pass

        # The publication gate must call the actual crypto verifier when any
        # receipts are supplied; a Boolean claim never short-circuits it.
        with mock.patch.object(crypto, "verify_receipt_set",
                               side_effect=CryptoProbe("crypto verifier called")):
            with self.assertRaises(CryptoProbe):
                runtime.publication_gate(
                    doc, season=2026, week=17, now_utc=now_s,
                    locked_at_utc=lock_s, window_open_utc=cfg["window_open_utc"],
                    cutoff_utc=cfg["cutoff_utc"],
                    binding_sha256="a" * 64, receipts=[{"placeholder": True}],
                    anchors={"freetsa": {"operator": "x",
                                         "root_der_sha256": "b" * 64}},
                    purpose=p40.PRIMARY_TIMESTAMP_PURPOSE, official=False)

    def test_03_week_specific_deadlines_and_final_completion(self):
        d17 = p40.week_deadlines(2026, 17)
        d18 = p40.week_deadlines(2026, 18)
        self.assertNotEqual(d17["earliest_score_capture_utc"],
                            "2026-12-23T04:30:00.000Z")
        self.assertEqual(d17["earliest_score_capture_utc"],
                         "2027-01-05T04:30:00.000Z")
        self.assertEqual(d18["earliest_score_capture_utc"],
                         "2027-01-10T21:15:00.000Z")
        # Week 17 accepted at its own deadline, rejected at old Week 16 time.
        runtime.grade_gate(
            2026, 17, "2027-01-05T04:35:00.000Z",
            scores_retrieved_at_utc="2027-01-05T04:30:00.000Z",
            last_kickoff_utc=d17["last_kickoff_utc"],
            total_games=16, final_scores_present=16, official=True)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 17, "2026-12-23T04:35:00.000Z",
                scores_retrieved_at_utc="2026-12-23T04:30:00.000Z",
                last_kickoff_utc=d17["last_kickoff_utc"],
                total_games=16, final_scores_present=16, official=True)
        # Official last kickoff and deadline cannot be overridden.
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 18, "2027-01-10T21:20:00.000Z",
                scores_retrieved_at_utc=d18["earliest_score_capture_utc"],
                last_kickoff_utc=d18["last_kickoff_utc"],
                total_games=16, final_scores_present=16, official=True,
                earliest_score_capture_utc="2027-01-10T21:10:00.000Z")
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 17, "2027-01-05T04:35:00.000Z",
                scores_retrieved_at_utc=d17["earliest_score_capture_utc"],
                last_kickoff_utc="2027-01-05T01:00:00.000Z",
                total_games=16, final_scores_present=16, official=True)
        # Incomplete final scores and earlier completion floor fail closed.
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 17, "2027-01-05T04:35:00.000Z",
                scores_retrieved_at_utc=d17["earliest_score_capture_utc"],
                last_kickoff_utc=d17["last_kickoff_utc"],
                total_games=16, final_scores_present=15, official=False)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 17, "2027-01-05T04:35:00.000Z",
                scores_retrieved_at_utc="2027-01-05T04:29:59.000Z",
                last_kickoff_utc=d17["last_kickoff_utc"],
                total_games=16, final_scores_present=16, official=False)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(2027, 17, "2027-01-05T04:35:00.000Z",
                               scores_retrieved_at_utc=d17["earliest_score_capture_utc"],
                               last_kickoff_utc=d17["last_kickoff_utc"],
                               total_games=16, final_scores_present=16,
                               official=False)

    def test_04_path_graded_true_rejected_in_every_gate(self):
        for doc in (
                {"graded": True},
                {"included_in_grading": True},
                {"included_in_locked_ats34_archive_rows": True},
                {"nested": [{"graded": True}]},
                {"results": [{"graded": True}]}):
            with self.assertRaises(runtime.RuntimeGateError):
                runtime.reject_unauthorized_grading(doc, "probe")
            with self.assertRaises(runtime.RuntimeGateError):
                runtime.verification_gate(doc, label="probe")
        # Explicit false flags are accepted by the runtime gate.
        runtime.reject_unauthorized_grading(
            {"graded": False, "included_in_grading": False}, "probe")
        # Archive-level tamper rejection is checked against package fixtures
        # below; here confirm the Path archive validator rejects direct flags.

    def test_05_timezone_naive_timestamps_rejected(self):
        for text in (
                "2026-12-23T12:00:00",
                "2026-12-23 12:00:00",
                "2026-12-23T12:00:00.000",
                "2026-12-23"):
            with self.assertRaises(TimestampError):
                parse_utc(text)
        self.assertEqual(parse_utc("2026-12-23T12:00:00.000Z").tzinfo,
                         timezone.utc)
        # Explicit offsets are timezone-aware and normalize to UTC.
        self.assertEqual(parse_utc("2026-12-23T12:00:00+00:00").tzinfo,
                         timezone.utc)
        self.assertEqual(parse_utc("2026-12-23T07:00:00-05:00").hour, 12)
        with self.assertRaises(TimestampError):
            validate_utc_fields({"nested": {"locked_at_utc": "2026-12-23T12:00:00"}},
                                "probe")
        validate_utc_fields({"locked_at_utc": "2026-12-23T12:00:00.000Z"}, "probe")
        doc = {"season": 2026, "week": 17, "status": p40.NO_BET,
               "research_only": True, "no_2027": True,
               "synthetic_rehearsal": True, **POLICY}
        cfg = p40.week_config(2026, 17)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.publication_preflight_gate(
                doc, season=2026, week=17, now_utc="2026-12-23T12:00:00",
                locked_at_utc="2026-12-23T11:00:00.000Z",
                window_open_utc="2026-12-23T04:30:00.000Z",
                cutoff_utc=cfg["cutoff_utc"], official=False)
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.verification_gate({"as_of_utc": "2026-12-23T12:00:00"},
                                      label="naive")
        with self.assertRaises(runtime.RuntimeGateError):
            runtime.grade_gate(
                2026, 17, "2027-01-05T04:35:00.000Z",
                scores_retrieved_at_utc="2027-01-05T04:30:00",
                last_kickoff_utc=cfg["last_kickoff_utc"],
                total_games=16, final_scores_present=16, official=False)

    def test_06_verifier_generalized_and_ats39_reproduction_evidence(self):
        # Protocol configs explicitly cover Weeks 16-18 and no ATS 4.0 module
        # contains a hardcoded Week 16 archive path.
        for wk in (16, 17, 18):
            self.assertEqual(p40.week_config(2026, wk)["week"], wk)
        for name in ("protocol.py", "runtime.py", "archive.py", "operational.py",
                     "verify_package.py", "rehearsals.py", "crypto.py"):
            text = (PACKAGE_SOURCE / name).read_text()
            self.assertNotIn("artifacts/archive/2026/week-16", text)
            self.assertNotIn("artifacts/path_archive/2026/week-16", text)
        evidence_path = PACKAGE_SOURCE / "evidence/ats39_findings_reproduced.json"
        self.assertTrue(evidence_path.is_file())
        evidence = json.loads(evidence_path.read_text())
        self.assertTrue(evidence.get("all_six_reproduced"))
        self.assertEqual(len(evidence.get("findings", {})), 6)


class ATS40SyntheticPackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="ats40_tests_")
        cls.base = Path(cls.tmp.name)
        cls.week17 = package_fixture.build_synthetic_package(
            cls.base / "package_w17", cls.base / "roots_w17", 17,
            CODE_REPO, DEV_COMMIT)
        cls.week18 = package_fixture.build_synthetic_package(
            cls.base / "package_w18", cls.base / "roots_w18", 18,
            CODE_REPO, DEV_COMMIT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _verify(self, info, week=None):
        return verify_package.verify_live_package(
            info["package"], info["roots_out"], CODE_REPO, DEV_COMMIT,
            season=2026, week=week or info["week"],
            root_overrides=info["root_overrides"])

    def test_generalized_verifier_weeks17_and_18_pass(self):
        for info, week in ((self.week17, 17), (self.week18, 18)):
            report = self._verify(info)
            self.assertTrue(report["summary"]["all_passed"],
                            report["summary"]["failed_checks"])
            self.assertEqual(report["season"], 2026)
            self.assertEqual(report["week"], week)
            self.assertEqual(report["week_rel"], f"2026/week-{week:02d}")
            self.assertGreaterEqual(report["summary"]["checks_total"], 25)
            checks = {c["name"]: c for c in report["checks"]}
            self.assertTrue(checks["archive_root.week_specific_custody"]["ok"])
            self.assertTrue(checks["path_archive.week_specific_and_not_graded"]["ok"])
            self.assertTrue(checks["receipts.secondary_week_crypto_verification"]["ok"])
            self.assertTrue(checks["schedule.weeks17_18_isolated_coverage"]["ok"])

    def test_generalized_verifier_rejects_wrong_week(self):
        bad = self._verify(self.week17, week=18)
        self.assertFalse(bad["summary"]["all_passed"])
        names = {c["name"] for c in bad["summary"]["failed_checks"]}
        self.assertIn("package.load", names)
        load = next(c for c in bad["summary"]["failed_checks"]
                    if c["name"] == "package.load")
        self.assertIn("week-18", load["detail"]["error"])
        # Week 18 package similarly rejects a Week 17 path request.
        bad18 = self._verify(self.week18, week=17)
        self.assertFalse(bad18["summary"]["all_passed"])
        load18 = next(c for c in bad18["summary"]["failed_checks"]
                      if c["name"] == "package.load")
        self.assertIn("week-17", load18["detail"]["error"])

    def test_path_graded_true_tamper_rejected_by_archive_verifier(self):
        info = self.week17
        package = Path(info["package"])
        tmproot = self.base / "tampered_path"
        shutil.rmtree(tmproot, ignore_errors=True)
        shutil.copytree(package, tmproot)
        prec_path = tmproot / "artifacts/path_archive/2026/week-17/path_archive.json"
        rec = json.loads(prec_path.read_text())
        rec["archive"]["graded"] = True
        rec["binding"]["graded"] = True
        rec["archive_sha256"] = _sha(rec["archive"])
        rec["binding"]["archive_sha256"] = rec["archive_sha256"]
        rec["binding_sha256"] = _sha(rec["binding"])
        prec_path.write_text(json.dumps(rec, indent=2, sort_keys=True) + "\n")
        lock = json.loads(
            (tmproot / "artifacts/archive/2026/week-17/lock.json").read_text())
        # Load anchors and ephemeral roots from the fixture.
        anchors_doc = json.loads(
            (tmproot / "artifacts/anchors/anchors.json").read_text())
        anchors = {a["authority_id"]: a for a in anchors_doc["anchors"]}
        roots = {}
        for aid, path in info["root_overrides"].items():
            roots[aid] = path
        with self.assertRaises(archive40.ArchiveVerificationError) as ctx:
            archive40.verify_path_archive_root(
                tmproot / "artifacts/path_archive", anchors,
                season=2026, week=17, source_payload=lock,
                store_root=tmproot / "artifacts/store", root_pems=roots,
                now_utc=zulu(datetime.now(timezone.utc)))
        self.assertIn("graded", str(ctx.exception).lower())

    def test_generalized_verifier_cli_uses_explicit_week(self):
        info = self.week18
        cmd = [
            sys.executable, "-m", "ats40.verify_package", "verify-package",
            "--package", info["package"], "--roots-dir", info["roots_out"],
            "--code-repo", CODE_REPO, "--dev-commit", DEV_COMMIT,
            "--season", "2026", "--week", "18",
        ]
        for aid, path in info["root_overrides"].items():
            cmd += ["--root", f"{aid}={path}"]
        env = dict(os.environ)
        env["PYTHONPATH"] = str(SPREADS)
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["season"], 2026)
        self.assertEqual(out["week"], 18)
        self.assertTrue(out["summary"]["all_passed"])


class ATS40RehearsalTests(unittest.TestCase):
    def test_week17_and_week18_operational_rehearsals(self):
        from ats40 import rehearsals as reh
        for week in (17, 18):
            result = reh.run_week_rehearsal(week)
            self.assertEqual(result["status"], "PASS",
                             result["failed_checks"])
            self.assertEqual(result["failed_checks"], [])
            self.assertGreaterEqual(result["check_count"], 38)
            checks = result["checks"]
            for key in (
                    "missing_evidence_rejected",
                    "expired_publication_deadline_rejected",
                    "duplicate_reservation_conflict_rejected",
                    "duplicate_path_reservation_rejected",
                    "boolean_timestamp_proof_rejected_publication",
                    "false_timestamp_claim_rejected_before_write",
                    "tampered_receipt_bundle_rejected",
                    "archive_wrong_week_rejected",
                    "path_graded_true_rejected_explicitly",
                    "runtime_gate_rejects_graded_true",
                    "path_shadow_graded_true_publication_rejected",
                    "grading_premature_rejected",
                    "grading_old_week_deadline_rejected",
                    "grading_missing_final_score_rejected",
                    "grading_week_deadline_and_completion_verified",
                    "week_deadline_rejects_when_completion_floor_met",
                    "actual_publication_path_invoked_complete_ats40_gates",
                    "actual_path_publication_path_invoked_complete_ats40_gates",
                    "grade_has_no_path_and_no_bet",
                    "duplicate_grade_rejected"):
                self.assertTrue(checks[key], f"Week {week} check failed: {key}")


if __name__ == "__main__":
    unittest.main()
