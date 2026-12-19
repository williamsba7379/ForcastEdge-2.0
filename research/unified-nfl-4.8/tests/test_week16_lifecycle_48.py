#!/usr/bin/env python3
"""Research 4.8 complete prospective Week 16 lifecycle with synthetic clock (local only)."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(BASE47), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48  # noqa: E402
from attestation import SourceAttestor  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, MutableClock, RECEIPT_KEY, WEEK16_DEADLINE, WEEK16_FREEZE,
    enqueue_week16_job, week16_fixture,
)
import prefreeze48  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402
import worker48  # noqa: E402
from worker import WorkerConfig  # noqa: E402


class Week16LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "lifecycle.sqlite3"
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.built = week16_fixture()
        self.backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock, attestation_key=ATTESTATION_KEY,
        )
        self.archive = GuardedArchive48(
            self.backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        self.job = enqueue_week16_job(self.backend, self.built)

    def tearDown(self):
        self.tmp.cleanup()

    def _config(self, worker_id, lease_seconds=30):
        return WorkerConfig(
            worker_id=worker_id, receipt_key=RECEIPT_KEY,
            live_acquisition=True, work_dir=Path(self.tmp.name),
            cache_dir=Path(self.tmp.name) / "cache",
            lease_seconds=lease_seconds,
        )

    def _worker(self, archive, worker_id, lease_seconds=30, acquisition_fn=None):
        return worker48.ResearchWorker48(
            archive, self._config(worker_id, lease_seconds), clock=self.clock,
            attestor=SourceAttestor(ATTESTATION_KEY),
            acquisition_fn=acquisition_fn,
        )

    @staticmethod
    def _no_live_acquisition(job):
        raise AssertionError("live acquisition must not run at or after freeze")

    def test_complete_week16_lifecycle_restart_lease_and_duplicate_prevention(self):
        # 1. Before cutoff: worker A claims and persists immutable pre-freeze inputs.
        worker_a = self._worker(self.archive, "worker-a", lease_seconds=30,
                                acquisition_fn=lambda job: self.built)
        intake = worker_a.run_once()
        self.assertEqual(intake["status"], "EVIDENCE_COMMITTED", intake.get("reason"))
        self.assertEqual(intake["committed"], 4)
        self.assertEqual(self.backend.get_job(self.job["id"])["status"], "CLAIMED")
        self.assertEqual(self.backend.get_job(self.job["id"])["claimed_by"], "worker-a")
        self.assertEqual(len(self.backend.get_prefreeze_inputs(self.job["id"])), 4)
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)
        bundle = self.backend.get_prefreeze_bundle(self.job["id"])
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle["input_count"], 4)

        # 2. At cutoff boundary: new evidence and new intake are rejected.
        self.clock.set(WEEK16_FREEZE)
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.commit_prospective_bundle(
                self.backend, self.job, self.built, SourceAuthenticator(),
                SourceAttestor(ATTESTATION_KEY), self.clock,
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")

        # 3. After freeze + expired lease: a fresh worker instance and fresh
        #    archive object (restart) recover the lease and publish only from
        #    persisted pre-freeze inputs. No live acquisition is permitted.
        self.clock.set("2026-12-23T16:05:00Z")
        restarted_backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock, attestation_key=ATTESTATION_KEY,
        )
        restarted_archive = GuardedArchive48(
            restarted_backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        worker_b = self._worker(
            restarted_archive, "worker-b", lease_seconds=300,
            acquisition_fn=self._no_live_acquisition,
        )
        published = worker_b.run_once()
        self.assertEqual(published["status"], "RESEARCH_ONLY", published.get("reason"))
        self.assertEqual(published["job_id"], self.job["id"])
        self.assertTrue(published["published_from_persisted_inputs"])
        self.assertFalse(published["acquisition_after_freeze"])
        self.assertEqual(published["bundle_sha256"], bundle["bundle_sha256"])
        self.assertEqual(published["count"], 16)
        self.assertEqual(published["selected_count"], 16)
        self.assertEqual(published["blocked_count"], 0)
        self.assertEqual(published["wager"], "NO BET")
        self.assertFalse(published["production_changes"])
        job_after = restarted_backend.get_job(self.job["id"])
        self.assertEqual(job_after["status"], "ARCHIVED")
        self.assertEqual(job_after["attempts"], 2)
        counts = restarted_backend.counts()
        self.assertEqual(counts["archive_cards"], 1)
        self.assertEqual(counts["archive_receipts"], 1)
        self.assertEqual(counts["evidence"], 4)
        self.assertTrue(restarted_backend.verify_receipt(published["receipt"])["verified"])

        # 4. Card fields and publication binding record match persisted inputs.
        info = prefreeze48.load_persisted_bundle(
            restarted_backend, self.job["id"], attestor_key=ATTESTATION_KEY,
        )
        binding = restarted_backend.get_publication_binding(self.job["id"])
        prefreeze48.assert_published_binding(binding, info)
        self.assertEqual(binding["card_sha256"], published["card_sha256"])
        card_row = restarted_backend.get_card(self.job["id"])
        card = json.loads(card_row["card_text"])
        self.assertEqual(card["evidence"]["bundle_sha256"], info["bundle_sha256"])
        self.assertEqual(card["evidence"]["input_keys_sha256"], info["input_keys_sha256"])
        self.assertEqual(card["evidence"]["evidence_set_sha256"], info["evidence_set_sha256"])
        self.assertEqual(card["evidence"]["prediction_input_sha256"], info["prediction_input_sha256"])
        self.assertEqual(card["evidence"]["pre_freeze_verified_count"], 4)
        self.assertEqual(card["evidence"]["attestation_count"], 4)
        self.assertTrue(card["evidence"]["source_authenticated"])
        self.assertFalse(card["production_changes"])
        self.assertEqual(card["wager"], "NO BET")

        # 5. Duplicate publish prevention: second worker run, card replay and
        #    evidence replay create no second card or duplicate evidence rows.
        self.assertEqual(worker_b.run_once()["status"], "IDLE")
        replay = restarted_archive.archive_card(
            job_id=self.job["id"], worker_id="worker-b",
            idempotency_key=card_row["idempotency_key"], card_text=card_row["card_text"],
            card_sha256=card_row["card_sha256"], freeze_at=parse_utc(WEEK16_FREEZE),
            deadline_at=parse_utc(WEEK16_DEADLINE),
        )
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["receipt_id"], published["receipt"]["receipt_id"])
        for row in restarted_backend.get_evidence(self.job["id"]):
            again = restarted_archive.record_evidence(
                job_id=row["job_id"], evidence_key=row["evidence_key"],
                source=row["source"], url=row["url"], kind=row["kind"],
                retrieved_at=row["retrieved_at"], published_at=row["published_at"],
                sha256=row["sha256"], size_bytes=int(row["bytes"]),
                status="VERIFIED", pre_freeze=True, raw_text=row["raw_text"], metadata={},
            )
            self.assertTrue(again["duplicate"])
        with self.assertRaises(ArchiveError) as ctx:
            restarted_archive.record_evidence(
                job_id=self.job["id"], evidence_key="post-freeze:new",
                source="nflverse-data GitHub releases",
                url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                kind="NFLVERSE_FILE", retrieved_at="2026-12-23T15:00:00Z",
                published_at=None, sha256=sha256_text("new"), size_bytes=3,
                status="VERIFIED", pre_freeze=True, raw_text="new", metadata={},
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")
        counts_after = restarted_backend.counts()
        self.assertEqual(counts_after["archive_cards"], 1)
        self.assertEqual(counts_after["archive_receipts"], 1)
        self.assertEqual(counts_after["evidence"], 4)

    def test_lease_recovery_after_freeze_by_second_worker(self):
        # Claim at 15:06 with a 3600 s lease: it stays active past the 16:00
        # freeze and expires at 16:06.
        worker_a = self._worker(self.archive, "worker-lease-a", lease_seconds=3600,
                                acquisition_fn=lambda job: self.built)
        self.assertEqual(worker_a.run_once()["status"], "EVIDENCE_COMMITTED")
        # Before lease expiry, another worker cannot claim the job.
        self.clock.set("2026-12-23T16:00:30Z")
        worker_early = self._worker(self.archive, "worker-early", lease_seconds=300,
                                    acquisition_fn=self._no_live_acquisition)
        self.assertEqual(worker_early.run_once()["status"], "IDLE")
        # After lease expiry, another worker reclaims and publishes from storage.
        self.clock.set("2026-12-23T16:07:00Z")
        worker_b = self._worker(self.archive, "worker-lease-b", lease_seconds=300,
                                acquisition_fn=self._no_live_acquisition)
        result = worker_b.run_once()
        self.assertEqual(result["status"], "RESEARCH_ONLY", result.get("reason"))
        self.assertTrue(result["published_from_persisted_inputs"])
        self.assertEqual(self.backend.get_job(self.job["id"])["claimed_by"], "worker-lease-b")
        self.assertEqual(self.backend.get_job(self.job["id"])["attempts"], 2)

    def test_forged_evidence_in_lifecycle_blocks_before_any_publish(self):
        # Use a separate archive so the only queued job is the forged one.
        forged_backend = LocalArchive48(
            Path(self.tmp.name) / "forged.sqlite3", RECEIPT_KEY,
            clock=self.clock, attestation_key=ATTESTATION_KEY,
        )
        forged_archive = GuardedArchive48(
            forged_backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        job2 = forged_backend.enqueue_job(
            "research48-job-forged", 2026, 16, "research48-w16-forged",
            parse_utc(WEEK16_FREEZE), parse_utc(WEEK16_DEADLINE),
            parse_utc("2026-12-25T01:15:00Z"),
            copy.deepcopy(self.job["spec"]) | {"slot": "research48-w16-forged"},
        )
        forged = copy.deepcopy(self.built)
        forged["official"]["records"][0]["source"] = "https://example.invalid/forged-team-page"
        worker = self._worker(forged_archive, "worker-forged", lease_seconds=300,
                              acquisition_fn=lambda job: forged)
        result = worker.run_once()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual(result["job_id"], job2["id"])
        self.assertIn("SOURCE_HOST_NOT_APPROVED", result["reason"])
        self.assertEqual(forged_backend.get_job(job2["id"])["status"], "BLOCKED")
        self.assertEqual(forged_backend.get_evidence(job2["id"]), [])
        self.assertEqual(forged_backend.counts()["archive_cards"], 0)
        self.assertIsNone(forged_backend.get_prefreeze_bundle(job2["id"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
