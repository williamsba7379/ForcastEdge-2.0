"""ATS 3.7 final operational certification tests (research only, NO BET)."""
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from ats34 import archive as a34
from ats34.protocol import EVIDENCE_CLASSES, parse_utc, zulu
from ats36 import protocol as p36
from ats37 import operational, path_archive, protocol as p37
from ats37 import rehearse, remote_reservation, timestamp_audit, week16_build, week16_ops


class ATS37Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rehearsal = rehearse.run_rehearsal()

    def test_01_protocol_fixed_window_and_no_2027(self):
        self.assertEqual(p37.WINDOW_OPEN_UTC, "2026-12-22T04:30:00.000Z")
        self.assertEqual(p37.TARGET_COMPLETION_UTC, "2026-12-23T15:30:00.000Z")
        self.assertEqual(p37.CUTOFF_UTC, "2026-12-23T16:00:00.000Z")
        self.assertEqual(p37.EARLIEST_SCORE_CAPTURE_UTC, "2026-12-29T04:30:00.000Z")
        self.assertEqual(p37.WINDOW_OPEN_ET, "2026-12-21T23:30:00-05:00")
        self.assertEqual(p37.TARGET_COMPLETION_ET, "2026-12-23T10:30:00-05:00")
        self.assertEqual(p37.CUTOFF_ET, "2026-12-23T11:00:00-05:00")
        self.assertEqual(p37.NO_BET, "NO BET")
        self.assertEqual(p37.SEASON, 2026)
        self.assertEqual(p37.WEEK, 16)
        self.assertNotIn(p37.PATH_MODEL, p37.SECONDARY_MODELS)
        self.assertEqual(p37.PATH_MODEL, "path")
        self.assertIn(p37.PATH_MODEL, p37.RESEARCH_MODELS)
        self.assertEqual(len(p37.SECONDARY_MODELS), 4)
        self.assertEqual(len(p37.RESEARCH_MODELS), 5)
        self.assertEqual(p37.REMOTE_TEST_REF_PREFIX, "refs/ats37-synthetic-tests")
        self.assertEqual(p37.PATH_TIMESTAMP_PURPOSE,
                         "PATH_RESEARCH_ARCHIVE_TIMESTAMP_PROOF_NOT_A_LOCK")
        self.assertNotEqual(p37.PATH_TIMESTAMP_PURPOSE, "PROSPECTIVE_PREDICTION_LOCK")
        self.assertNotIn("2027", json.dumps(p36.WINDOW_OPEN_UTC))

    def test_02_synthetic_full_operational_rehearsal_passes(self):
        r = self.rehearsal
        self.assertEqual(r["status"], "PASS", [k for k, v in r["checks"].items() if not v])
        self.assertEqual(r["checks_passed"], r["check_count"])
        self.assertGreaterEqual(r["check_count"], 30)
        self.assertTrue(r["synthetic_only"])
        self.assertTrue(r["no_real_lock_created"])
        self.assertEqual(r["no_bet"], "NO BET")
        self.assertEqual(r["grade"]["clv"], "unavailable")
        self.assertFalse(r["grade"]["executable_odds_verified"])
        self.assertFalse(r["grade"]["path_shadow_graded"])
        self.assertEqual(r["grade"]["results_rows"], 128)
        self.assertEqual(len(r["grade"]["metrics"]), 8)
        self.assertEqual(r["lock"]["path_shadow_sha256"],
                         r["path_archive"]["path_shadow_sha256"])
        self.assertNotEqual(r["lock"]["lock_sha256"],
                            r["path_archive"]["binding_sha256"])
        self.assertTrue(r["checks"]["path_not_graded"])
        self.assertTrue(r["checks"]["path_archive_verified_separately"])
        self.assertTrue(r["checks"]["secondary_fallback_two_distinct_operators"])
        self.assertTrue(r["checks"]["path_archive_fallback_two_distinct_operators"])
        self.assertTrue(r["checks"]["unavailable_custody_fails_closed"])
        self.assertTrue(r["checks"]["incomplete_scores_rejected"])
        self.assertTrue(r["checks"]["early_scores_rejected"])
        self.assertTrue(r["checks"]["missing_evidence_class_rejected"])
        self.assertTrue(r["checks"]["interrupted_publication_missing_bundle_detected"])
        self.assertTrue(r["checks"]["duplicate_lock_rejected"])
        self.assertTrue(r["checks"]["human_review_not_claimed"])

    def test_03_week16_runbook_commands_exact_and_no_force(self):
        cmd = week16_ops._check_commands(week16_ops.DEFAULT_COMMANDS)
        self.assertTrue(cmd["all_checks_passed"],
                        [k for k, v in cmd["checks"].items() if not v])
        self.assertEqual(cmd["stage_count"], 6)
        self.assertGreaterEqual(cmd["command_count"], 20)
        self.assertTrue(cmd["checks"]["commands_no_force"])
        self.assertTrue(cmd["checks"]["commands_no_placeholder_tokens"])
        self.assertTrue(cmd["checks"]["commands_deadlines_exact"])
        self.assertTrue(cmd["checks"]["commands_required_steps_present"])
        self.assertTrue(cmd["checks"]["commands_paths_under_scratch"])
        joined = "\n".join(
            x for s in cmd["stages"] for x in s["commands"])
        self.assertIn("ats37.operational gate", joined)
        self.assertIn("ats37.operational publish", joined)
        self.assertIn("ats37.path_archive publish", joined)
        self.assertIn("ats37.operational capture-scores", joined)
        self.assertIn("ats36.lock verify-grade", joined)
        self.assertNotIn("--force", joined)
        self.assertNotIn("http://", joined)

    def test_04_official_bounds_cannot_be_changed(self):
        with self.assertRaises(operational.OperationalGateError):
            operational._bounds(True, "2026-12-20T00:00:00.000Z",
                                "2026-12-23T16:00:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational._bounds(True, p37.WINDOW_OPEN_UTC,
                                "2026-12-24T16:00:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational._bounds(False, "2026-12-24T00:00:00Z",
                                "2026-12-23T00:00:00Z")
        o, c = operational._bounds(True)
        self.assertEqual(zulu(o), p37.WINDOW_OPEN_UTC)
        self.assertEqual(zulu(c), p37.CUTOFF_UTC)

    def test_05_window_fails_closed_before_open_and_at_cutoff(self):
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                "2026-12-22T04:29:59.999Z", "2026-12-22T04:30:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                p37.CUTOFF_UTC, "2026-12-23T15:30:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                "2026-12-23T16:00:00.000Z", "2026-12-23T15:30:00.000Z")
        out = operational.require_operation_window(
            "2026-12-22T04:30:00.000Z", "2026-12-22T04:30:00.000Z")
        self.assertFalse(out["deadline_extension_allowed"])
        self.assertFalse(out["retrospective_lock_allowed"])

    def test_06_retrospective_and_future_locked_at_rejected(self):
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                "2026-12-22T05:00:00.000Z", "2026-12-22T04:29:59.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                "2026-12-22T05:00:00.000Z", "2026-12-22T05:00:01.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.require_operation_window(
                "2026-12-22T05:00:00.000Z", p37.CUTOFF_UTC)

    def test_07_evidence_gate_rejects_missing_or_bad_manifest(self):
        payload = dict(cutoff_utc=p37.CUTOFF_UTC,
                       locked_at_utc="2026-12-22T12:00:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.validate_evidence_in_window(None, payload)
        with self.assertRaises(operational.OperationalGateError):
            operational.validate_evidence_in_window({}, payload)
        bad_cut = dict(payload, cutoff_utc="2026-12-23T16:00:01.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.validate_evidence_in_window({}, bad_cut)
        outside = dict(payload, locked_at_utc="2026-12-22T04:29:59.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.validate_evidence_in_window({}, outside)

    def test_08_week16_ready_gate_fails_closed(self):
        with self.assertRaises(operational.OperationalGateError):
            operational.assert_week16_ready({}, ".", "2026-12-22T04:29:59.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.assert_week16_ready(
                {"ready_for_real_lock": False, "window_state": "OPEN"},
                ".", "2026-12-22T12:00:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.assert_week16_ready(
                {"ready_for_real_lock": True, "window_state": "NOT_OPEN"},
                ".", "2026-12-22T12:00:00.000Z")
        with self.assertRaises(operational.OperationalGateError):
            operational.assert_week16_ready({}, ".", p37.CUTOFF_UTC)

    def test_09_grade_rejects_2027_missing_lock_digest_and_no_archive(self):
        with self.assertRaises(operational.OperationalGateError):
            operational.grade_strict(".", ".", {}, "a" * 64, season=2027)
        with self.assertRaises(operational.OperationalGateError):
            operational.grade_strict(".", ".", {}, "short", season=2026)
        with self.assertRaises((operational.OperationalGateError, ValueError)):
            operational.grade_strict(".", ".", {}, "a" * 64, season=2026)

    def test_10_path_archive_rejects_bad_record_and_purpose(self):
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.verify_path_record({})
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.verify_path_record(
                dict(version=p37.PATH_ARCHIVE_VERSION))
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.verify_path_custody(
                [], "a" * 64, p37.WINDOW_OPEN_UTC, p37.CUTOFF_UTC, {})
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.verify_path_receipt({}, "a" * 64,
                                             p37.WINDOW_OPEN_UTC,
                                             p37.CUTOFF_UTC, {})
        self.assertNotEqual(path_archive.PATH_TIMESTAMP_BUNDLE_VERSION,
                            p36.BUNDLE_VERSION)
        self.assertNotEqual(p37.PATH_ARCHIVE_VERSION, a34.VERSION)
        self.assertNotEqual(p37.PATH_BINDING_VERSION, p36.BINDING_VERSION)

    def test_11_path_archive_2027_and_grading_flags_forbidden(self):
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.build_path_record(
                {"season": 2027}, {"season": 2027, "week": 16},
                {"manifest_sha256": "a" * 64})
        bad = {
            "version": p37.PATH_ARCHIVE_VERSION,
            "archive": {"version": p37.PATH_ARCHIVE_VERSION, "model": "path",
                        "status": "NO BET", "season": 2027, "week": 16,
                        "included_in_grading": True},
            "archive_sha256": "a" * 64,
            "binding": {}, "binding_sha256": "b" * 64,
            "path_shadow": {}, "evidence_manifest": {},
        }
        with self.assertRaises(path_archive.PathArchiveError):
            path_archive.verify_path_record(bad)

    def test_12_week16_build_feature_validation(self):
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._schedule({"week16_slate": []})
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._feature_rows({"rows": []}, [{"game_id": "2026_16_x"}])
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._finite_vector("core", [1.0, 2.0], "g")
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._finite_vector("core", [1.0, 2.0, 3.0, float("nan")], "g")
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._finite_vector("core", [1.0, True, 3.0, 4.0], "g")
        good = week16_build._finite_vector("movement", [1, 2.5, -3], "g")
        self.assertEqual(good, [1.0, 2.5, -3.0])

    def test_13_week16_build_official_cutoff_fixed(self):
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build.build_week16_payload(
                {"week16_slate": []}, {}, {},
                "2026-12-22T12:00:00.000Z", "2026-12-23T16:00:01.000Z")

    def test_14_week16_build_requires_all_feature_blocks(self):
        gid = "2026_16_AAA_BBB"
        schedule = [{"game_id": gid, "home": "BBB", "away": "AAA",
                     "kickoff_utc": "2026-12-25T01:15:00.000Z"}]
        row = {"game": gid, "q": [-3.5, -110, -110], "x": {"core": [1, 2, 3, 4]}}
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._feature_rows({"rows": [row]}, schedule * 16)
        row["q"] = [-3.25, -110, -110]
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._feature_rows({"rows": [row] * 16}, schedule * 16)
        row["q"] = [-3.5, -105, -110]
        with self.assertRaises(week16_build.Week16BuildError):
            week16_build._feature_rows({"rows": [row] * 16}, schedule * 16)

    def test_15_timestamp_http_date_parser(self):
        raw, dt = timestamp_audit._parse_http_date(
            {"Date": "Sun, 20 Dec 2026 15:19:48 GMT", "Server": "x"})
        self.assertEqual(raw, "Sun, 20 Dec 2026 15:19:48 GMT")
        self.assertEqual(zulu(dt), "2026-12-20T15:19:48.000Z")
        self.assertEqual(timestamp_audit._parse_http_date({}), (None, None))
        self.assertEqual(timestamp_audit._parse_http_date({"Date": ""}), (None, None))

    def test_16_remote_test_ref_namespace_and_askpass_no_secret_print(self):
        self.assertTrue(p37.REMOTE_TEST_REF_PREFIX.startswith("refs/ats37-synthetic-tests"))
        self.assertNotIn("refs/heads", p37.REMOTE_TEST_REF_PREFIX)
        self.assertNotIn("refs/ats36-reservations", p37.REMOTE_TEST_REF_PREFIX)
        self.assertNotEqual(p37.REMOTE_TEST_REF_PREFIX, "refs/ats37-reservations")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "askpass.sh"
            remote_reservation._askpass_script(p)
            text = p.read_text()
            self.assertIn("ATS37_GIT_TOKEN", text)
            self.assertIn("ATS37_GIT_USER", text)
            self.assertNotIn("token=", text)
            self.assertEqual(p.stat().st_mode & 0o777, 0o700)
            env = remote_reservation._git_env(Path(td), "dummy-secret-value")
            self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
            self.assertEqual(env["ATS37_GIT_TOKEN"], "dummy-secret-value")

    def test_17_remote_artifact_version_and_checks_if_present(self):
        artifact = Path(__file__).resolve().parent / "remote_reservation_audit.json"
        if not artifact.exists():
            self.skipTest("live remote audit artifact not generated yet")
        doc = json.loads(artifact.read_text())
        self.assertEqual(doc["version"], p37.REMOTE_RESERVATION_AUDIT_VERSION)
        self.assertEqual(doc["status"], "PASS",
                         [k for k, v in doc["checks"].items() if not v])
        self.assertTrue(all(doc["checks"].values()))
        self.assertEqual(doc["execution_environment"]["physical_hosts"], 1)
        self.assertFalse(doc["execution_environment"]["physical_two_host_test_possible"])
        self.assertTrue(doc["synthetic_test_ref"].startswith(
            doc["remote_ref_prefix"] + "/"))
        self.assertTrue(doc["no_real_reservation_created"])
        self.assertTrue(all(w["status"] in ("created", "conflict", "error")
                            for w in doc["workers"]))
        self.assertEqual(sum(1 for w in doc["workers"] if w["status"] == "created"), 1)

    def test_18_live_timestamp_artifacts_if_present(self):
        root = Path(__file__).resolve().parent
        live = root / "live_timestamp_audit.json"
        path_live = root / "live_path_archive_audit.json"
        if not live.exists() or not path_live.exists():
            self.skipTest("live timestamp artifacts not generated yet")
        s = json.loads(live.read_text())
        p = json.loads(path_live.read_text())
        self.assertEqual(s["status"],
                         "PASS_FOUR_REMOTE_SERVER_TIMES_AND_RECEIPTS_VERIFIED")
        self.assertEqual(s["receipt_count"], 4)
        self.assertTrue(s["server_times_verified"])
        self.assertEqual(len(s["verified_authorities"]), 4)
        self.assertEqual(len(s["server_observations"]), 4)
        self.assertTrue(all(o["tsa_gen_within_local_request_window_with_skew"]
                            for o in s["server_observations"]))
        self.assertEqual(s["human_evidence_review_status"], "NOT_PERFORMED")
        self.assertFalse(s["independent_human_evidence_review"])
        self.assertEqual(p["status"],
                         "PASS_SEPARATE_SYNTHETIC_PATH_ARCHIVE_INDEPENDENTLY_TIMESTAMPED")
        self.assertTrue(p["synthetic_only"])
        self.assertFalse(p["included_in_grading"])
        self.assertEqual(p["distinct_authorities"], 2)
        self.assertEqual(p["distinct_operators"], 2)

    def test_19_locked_models_benchmarks_and_original_protocol_unchanged(self):
        root = Path(__file__).resolve().parents[1]
        expected = {
            "ats31/protocol_2027.md":
                "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
            "ats3/inputs.csv":
                "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
            "ats34/models.py":
                "c326db81627cd6c0c83fa1f2e5efc777fe1f929b67957fe961c1664afbe22088",
        }
        import hashlib
        for rel, sha in expected.items():
            self.assertEqual(
                hashlib.sha256((root / rel).read_bytes()).hexdigest(), sha, rel)
        forbidden = ["season=2027", "\"season\": 2027", "2027_01_", "2027_16_"]
        for p in (root / "ats37").glob("*.py"):
            if p.name == "test_ats37.py":
                continue
            text = p.read_text().lower()
            for token in forbidden:
                self.assertNotIn(token, text, p.name)
        self.assertTrue((root / "ats31/protocol_2027.md").exists())

    def test_20_ats37_is_isolated_and_no_real_week16_lock_in_research(self):
        root = Path(__file__).resolve().parents[1]
        for rel in ("ats3", "ats31", "ats32", "ats33", "ats34", "ats35", "ats36"):
            self.assertTrue((root / rel).is_dir())
        self.assertTrue((root / "ats37/operational.py").exists())
        real_locks = list((root / "ats37").glob("**/lock.json"))
        self.assertEqual(real_locks, [])
        # ATS 3.7 production module files must not contain 2027 geometry.
        self.assertNotIn("season=2027", (root / "ats37/protocol.py").read_text())


if __name__ == "__main__":
    unittest.main()
