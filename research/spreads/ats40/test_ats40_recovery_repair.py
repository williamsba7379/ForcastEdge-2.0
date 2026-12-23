"""Targeted ATS 4.0 recovery deadline and commitment repair tests."""
from __future__ import annotations

import unittest

from ats40 import repair_recovery_commitment_checks

_CACHE = {}


def _matrix():
    if "result" not in _CACHE:
        result = repair_recovery_commitment_checks.run_recovery_commitment_checks()
        assert result["status"] == "PASS", result["failed_checks"]
        _CACHE["result"] = result
    return _CACHE["result"]


class ATS40RecoveryDeadlineBypassTests(unittest.TestCase):
    def test_deadline_crossing_creates_no_journal_and_no_late_files(self):
        result = _matrix()
        for mode in ("primary", "path"):
            for suffix in (
                    "cutoff_before_final_check_rejected",
                    "no_journal_created_at_cutoff_rejection",
                    "post_cutoff_recovery_of_rejected_publish_rejected",
                    "no_late_immutable_files_created"):
                key = f"{mode}_{suffix}"
                self.assertTrue(result["checks"][key], key)


class ATS40CommittedRecoveryTests(unittest.TestCase):
    def test_committed_precutoff_recovery_after_cutoff_uses_fresh_clock(self):
        result = _matrix()
        for mode in ("primary", "path"):
            for suffix in (
                    "committed_journal_written_before_crash",
                    "recovery_after_cutoff_completed",
                    "recovery_after_cutoff_used_fresh_clock",
                    "recovered_bundle_keeps_committed_precutoff_time",
                    "recovery_commitment_verification_reported"):
                key = f"{mode}_{suffix}"
                self.assertTrue(result["checks"][key], key)
        for key in (
                "recovery_naive_trusted_clock_rejected_before_write",
                "recovery_before_pub_trusted_clock_rejected_before_write"):
            self.assertTrue(result["checks"][key], key)

    def test_journal_bundle_consistency_and_tamper_rejection(self):
        result = _matrix()
        for mode in ("primary", "path"):
            for suffix in (
                    "journal_publication_time_matches_frozen_bundle",
                    "complete_consistent_recovery_already_complete",
                    "complete_recovery_bundle_bytes_unchanged",
                    "tampered_frozen_bundle_rejected_without_rewrite",
                    "tampered_journal_rejected_before_write",
                    "uncommitted_journal_rejected_before_write"):
                key = f"{mode}_{suffix}"
                self.assertTrue(result["checks"][key], key)


class ATS40PinnedRemoteCommitmentTests(unittest.TestCase):
    def test_pinned_shared_remote_commitment_and_abort(self):
        result = _matrix()
        for key in (
                "remote_post_commit_cutoff_rejected",
                "remote_post_commit_local_journal_removed",
                "remote_post_commit_abort_ref_written",
                "remote_recovery_rejects_wrong_pinned_remote",
                "remote_recovery_requires_pinned_shared_remote",
                "remote_pinned_commitment_recovery_after_cutoff_completed",
                "remote_commitment_evidence_verified_precutoff",
                "remote_recovered_bundle_keeps_committed_precutoff_time",
                "remote_aborted_journal_rejected",
                "remote_uncommitted_journal_rejected_before_write"):
            self.assertTrue(result["checks"][key], key)


class ATS40MandatoryOfficialJournalTests(unittest.TestCase):
    def test_official_primary_and_path_require_mandatory_journal(self):
        result = _matrix()
        for mode in ("primary", "path"):
            self.assertTrue(
                result["checks"][f"official_{mode}_requires_mandatory_recovery_journal"],
                mode)


class ATS40ActualSigkillRecoveryCommitmentTests(unittest.TestCase):
    def test_actual_sigkill_primary_and_path_recover_after_cutoff(self):
        result = _matrix()
        for mode in ("primary", "path"):
            for suffix in (
                    "actual_sigkill_child_killed",
                    "actual_sigkill_committed_journal_exists",
                    "actual_sigkill_recovered_after_cutoff",
                    "actual_sigkill_bundle_keeps_committed_precutoff_time"):
                key = f"{mode}_{suffix}"
                self.assertTrue(result["checks"][key], key)


if __name__ == "__main__":
    unittest.main()
