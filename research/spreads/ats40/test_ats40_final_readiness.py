"""Targeted ATS 4.0 final-readiness tests for ATS40-01 through ATS40-05."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from ats36 import reservation
from ats40 import (
    authority,
    readiness,
    recovery,
    repair_anchor_checks,
    repair_deadline_checks,
    repair_readiness_checks,
    repair_recovery_checks,
    repair_reservation_checks,
    reservations,
)
from ats40.timeparse import TimestampError

PACKAGE_DIR = Path(__file__).resolve().parent
SPREADS = PACKAGE_DIR.parent

_CACHE = {}


def _run(name, fn):
    if name not in _CACHE:
        _CACHE[name] = fn()
    return _CACHE[name]


def _matrix(name, fn):
    result = _run(name, fn)
    assert result["status"] == "PASS", (name, result["failed_checks"])
    return result


class ATS40DeadlineCrossingTests(unittest.TestCase):
    def test_deadline_crossing_after_network_and_before_write_rejected(self):
        result = _matrix("deadline", repair_deadline_checks.run_deadline_crossing_checks)
        for key in (
                "primary_deadline_crossing_after_reservation_rejected",
                "primary_deadline_crossing_after_network_rejected",
                "primary_deadline_crossing_before_write_rejected",
                "path_deadline_crossing_after_network_rejected",
                "path_deadline_crossing_before_write_rejected"):
            self.assertTrue(result["checks"][key], key)

    def test_actual_publication_time_recorded_primary_and_path(self):
        result = _matrix("deadline", repair_deadline_checks.run_deadline_crossing_checks)
        for key in (
                "primary_valid_actual_publication_time_recorded",
                "path_valid_actual_publication_time_recorded",
                "naive_trusted_clock_rejected"):
            self.assertTrue(result["checks"][key], key)


class ATS40SigkillRecoveryTests(unittest.TestCase):
    def test_sigkill_recovery_matrix_all_stages(self):
        result = _matrix("recovery", repair_recovery_checks.run_sigkill_recovery_checks)
        self.assertEqual(result["checks_passed"], result["check_count"])
        self.assertGreaterEqual(result["check_count"], 42)
        for stage in ("before_shadow", "after_shadow",
                      "after_lock_before_manifest", "after_manifest"):
            self.assertTrue(result["checks"][
                f"primary_{stage}.recovered_complete_verified"], stage)
            self.assertTrue(result["checks"][
                f"primary_{stage}.existing_frozen_files_unchanged"], stage)
            self.assertTrue(result["checks"][
                f"primary_{stage}.second_recovery_already_complete"], stage)
        for stage in ("path_before_archive",
                      "path_after_archive_before_bundle"):
            self.assertTrue(result["checks"][
                f"path_{stage}.recovered_complete_verified"], stage)
            self.assertTrue(result["checks"][
                f"path_{stage}.existing_frozen_files_unchanged"], stage)
        self.assertTrue(result["checks"][
            "tampered_frozen_shadow_recovery_rejected"])
        path_detail = result["details"][
            "path_path_after_archive_before_bundle"]["frozen_before"]
        self.assertIn("2026/week-17/path_archive.json", path_detail)

    def test_recovery_journal_rejects_naive_timestamp(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "journal.json"
            path.write_text(json.dumps({
                "version": "ats40-recovery-journal-1.0", "kind": "primary",
                "publication_time_utc": "2026-12-29T05:00:00",
            }))
            with self.assertRaises(recovery.RecoveryError):
                recovery.load_journal(path)


class ATS40RemoteReservationTests(unittest.TestCase):
    def test_official_publication_requires_shared_remote_atomic_registry(self):
        result = _matrix(
            "reservation", repair_reservation_checks.run_remote_reservation_checks)
        for key in (
                "local_registry_not_shared_remote",
                "git_ref_registry_is_shared_remote",
                "official_local_registry_rejected_by_policy",
                "primary_publication_official_local_registry_rejected"
                if "primary_publication_official_local_registry_rejected"
                in result["checks"] else
                "operational_primary_official_local_registry_rejected",
                "operational_path_official_local_registry_rejected",
                "operational_primary_official_git_registry_passes_registry_gate",
                "operational_path_official_git_registry_passes_registry_gate"):
            self.assertTrue(result["checks"][key], key)

    def test_multiworker_remote_reservation_race_exactly_one_winner(self):
        result = _matrix(
            "reservation", repair_reservation_checks.run_remote_reservation_checks)
        for key in (
                "multiworker_six_process_remote_race_one_winner",
                "remote_same_holder_same_digest_retry_idempotent",
                "remote_different_holder_conflict",
                "remote_different_digest_same_holder_conflict",
                "remote_single_ref_not_overwritten",
                "multiworker_same_holder_race_all_idempotent_one_ref"):
            self.assertTrue(result["checks"][key], key)
        race = result["details"]["week17_race"]
        self.assertEqual(race["created"], 1)
        self.assertEqual(race["conflicts"], 5)
        self.assertEqual(len(race["refs"]), 1)


class ATS40AnchorParityTests(unittest.TestCase):
    def test_primary_and_path_identical_pinned_operator_endpoint_root_checks(self):
        result = _matrix("anchors", repair_anchor_checks.run_anchor_parity_checks)
        self.assertEqual(result["checks_passed"], result["check_count"])
        self.assertGreaterEqual(result["check_count"], 20)
        for name in ("missing_authority", "extra_authority",
                     "operator_changed", "endpoint_changed", "root_changed",
                     "authority_id_field_changed",
                     "endpoint_override_changed"):
            self.assertTrue(result["checks"][
                f"primary_and_path_{name}_identical_rejection"], name)
        for field in ("operator", "endpoint", "anchor_root_der_sha256",
                      "anchor_operator"):
            self.assertTrue(result["checks"][
                f"receipt_{field}_mismatch_rejected"], field)

    def test_shared_anchor_validator_rejects_bad_shape(self):
        with self.assertRaises(authority.AuthorityError):
            authority.validate_pinned_anchors(
                {}, official=True, production_anchors={"a": {}})
        with self.assertRaises(authority.AuthorityError):
            authority.validate_pinned_anchors(
                {"a": {"authority_id": "a", "operator": "op",
                       "endpoint": "ftp://bad", "root_der_sha256": "0" * 64}},
                official=False)


class ATS40RunbookReadinessTests(unittest.TestCase):
    def test_week17_week18_runbook_and_gates(self):
        result = _matrix(
            "readiness", repair_readiness_checks.run_week_readiness_checks)
        self.assertEqual(result["checks_passed"], result["check_count"])
        for key in (
                "plan_week17_exact_deadlines", "plan_week18_exact_deadlines",
                "plan_week17_complete_gate_stages",
                "plan_week18_complete_gate_stages",
                "week17_eligible_evidence_open_accepted",
                "week17_pre_window_evidence_rejected",
                "week18_pre_window_evidence_rejected",
                "runbook_exists_and_has_all_required_gates",
                "week17_before_window_waiting_no_lock_created",
                "week17_at_open_requires_prior_completion_no_lock",
                "week17_at_cutoff_publication_closed",
                "week17_at_grading_deadline_grading_phase",
                "prior_week_missing_grade_blocks_week18",
                "prior_week_verified_grade_allows_next_publication"):
            self.assertTrue(result["checks"][key], key)

    def test_week17_readiness_cli_plan_no_lock(self):
        cmd = [sys.executable, "-m", "ats40.readiness", "plan", "--week", "17"]
        env = dict(__import__("os").environ)
        env["PYTHONPATH"] = str(SPREADS)
        proc = subprocess.run(cmd, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["week"], 17)
        self.assertFalse(out["premature_lock_created"])
        self.assertEqual(out["timeline_utc"]["window_open_utc"],
                         "2026-12-29T04:30:00.000Z")
        self.assertEqual(out["timeline_utc"]["cutoff_utc"],
                         "2026-12-30T16:00:00.000Z")

    def test_reservation_policy_error_type_and_naive_eligibility(self):
        try:
            reservations.require_reservation_registry(
                reservation.LocalFileRegistry(tempfile.mkdtemp()), official=True)
            self.fail("expected ReservationPolicyError")
        except reservations.ReservationPolicyError:
            pass
        with self.assertRaises(readiness.ReadinessError):
            readiness.validate_evidence_capture_eligibility(
                2026, 17, "2026-12-29T04:30:00",
                "2026-12-29T04:31:00.000Z", "2026-12-29T05:00:00.000Z")


if __name__ == "__main__":
    unittest.main()
