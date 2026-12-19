#!/usr/bin/env python3
"""Research 4.8 prospective Week 16 lifecycle with separate signer and publisher."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(BASE47), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48  # noqa: E402
from attestation import SigningKeyCustody  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, MutableClock, RECEIPT_KEY, WEEK16_DEADLINE, WEEK16_FREEZE,
    fixture_expected_slate, fixture_snapshot_builder, fixture_transport,
    week16_fixture, week16_job_spec,
)
import prefreeze48  # noqa: E402
import signer48  # noqa: E402
import worker48  # noqa: E402
from worker import WorkerConfig  # noqa: E402

VERIFIED_HTML = (
    "<html><head><title>Week 16 practice update</title>"
    "<meta property=\"article:published_time\" content=\"2026-12-23T13:00:00Z\">"
    "</head><body>Jacksonville Jaguars said Test Player is questionable for Sunday's "
    "Week 16 game against the Texans in the 2026 season.</body></html>"
)


class Week16LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_path = self.root / "lifecycle.sqlite3"
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.fixture = week16_fixture()

    def tearDown(self):
        self.tmp.cleanup()

    def _intake(self, db_path=None, key="research48-job-1", slot="research48-w16-a",
                official_sources=None):
        db_path = Path(db_path or self.db_path)
        backend = LocalArchive48(
            db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=ATTESTATION_KEY, role="bfo_research_intake",
        )
        archive = GuardedArchive48(
            backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        spec = week16_job_spec(self.fixture, slot=slot)
        spec["evidence"]["official_sources"] = copy.deepcopy(official_sources or [])
        kickoff = parse_utc(min(iso_us(parse_utc(g["date"]))
                                for g in self.fixture["document"]["games"]))
        job = backend.enqueue_job(
            key, 2026, 16, slot, parse_utc(WEEK16_FREEZE),
            parse_utc(WEEK16_DEADLINE), kickoff, spec,
        )
        transport, _seen = fixture_transport(VERIFIED_HTML)
        signer = signer48.IndependentSigner48(
            SigningKeyCustody(ATTESTATION_KEY),
            signer48.StrictHttpsFetcher(transport=transport, clock=self.clock),
            clock=self.clock,
            snapshot_builder=fixture_snapshot_builder(self.fixture, self.clock),
            expected_slate_fn=fixture_expected_slate(self.fixture),
            work_root=self.root / "signer", cache_root=self.root / "signer-cache", env={},
        )
        return backend, archive, job, signer

    def _publisher(self, db_path=None, worker_id="worker-b"):
        db_path = Path(db_path or self.db_path)
        backend = LocalArchive48(
            db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=None, role="bfo_research_publisher",
        )
        archive = GuardedArchive48(
            backend, now_fn=self.clock, prospective=True, publication_only=True,
        )
        worker = worker48.ResearchWorker48(
            archive,
            WorkerConfig(
                worker_id=worker_id, receipt_key=RECEIPT_KEY,
                live_acquisition=False, work_dir=self.root / "publisher",
                cache_dir=self.root / "publisher-cache", lease_seconds=300,
            ),
            clock=self.clock,
        )
        return backend, archive, worker

    def test_complete_week16_lifecycle_restart_lease_and_duplicate_prevention(self):
        # 1. Before cutoff: independent signer/intake claims, fetches, signs and persists.
        backend, intake_archive, job, signer = self._intake()
        intake = signer.process_job(intake_archive, job)
        self.assertEqual(intake["status"], "EVIDENCE_COMMITTED", intake.get("reason"))
        self.assertEqual(intake["committed"], 18)  # 17 nflverse files + weather
        self.assertEqual(backend.get_job(job["id"])["status"], "QUEUED")
        self.assertEqual(len(backend.get_prefreeze_inputs(job["id"])), 18)
        self.assertEqual(len(backend.get_evidence(job["id"])), 18)
        bundle = backend.get_prefreeze_bundle(job["id"])
        self.assertIsNotNone(bundle)
        self.assertEqual(bundle["input_count"], 18)

        # 2. At the cutoff boundary: new intake/signing is rejected.
        self.clock.set(WEEK16_FREEZE)
        with self.assertRaises(ArchiveError) as ctx:
            signer.process_job(intake_archive, job)
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")

        # 3. After freeze: fresh publication-only archive/worker (restart) loads
        #    only persisted inputs and publishes. No signer key is present.
        self.clock.set("2026-12-23T16:05:00Z")
        restarted_backend, restarted_archive, worker_b = self._publisher()
        published = worker_b.run_once()
        self.assertEqual(published["status"], "RESEARCH_ONLY", published.get("reason"))
        self.assertEqual(published["job_id"], job["id"])
        self.assertTrue(published["published_from_persisted_inputs"])
        self.assertFalse(published["acquisition_after_freeze"])
        self.assertFalse(published["signing_key_present"])
        self.assertEqual(published["bundle_sha256"], bundle["bundle_sha256"])
        self.assertEqual(published["document_sha256"], bundle["document_sha256"])
        self.assertEqual(published["slate_sha256"], bundle["slate_sha256"])
        self.assertEqual(published["count"], 16)
        self.assertEqual(published["selected_count"], 16)
        self.assertEqual(published["blocked_count"], 0)
        self.assertEqual(published["wager"], "NO BET")
        self.assertFalse(published["production_changes"])
        job_after = restarted_backend.get_job(job["id"])
        self.assertEqual(job_after["status"], "ARCHIVED")
        self.assertEqual(job_after["claimed_by"], "worker-b")
        counts = restarted_backend.counts()
        self.assertEqual(counts["archive_cards"], 1)
        self.assertEqual(counts["archive_receipts"], 1)
        self.assertEqual(counts["evidence"], 18)
        self.assertTrue(restarted_backend.verify_receipt(published["receipt"])["verified"])

        # 4. Card fields and publication binding record match persisted inputs.
        info = prefreeze48.load_persisted_bundle(
            restarted_backend, job["id"], attestor_key=ATTESTATION_KEY,
        )
        binding = restarted_backend.get_publication_binding(job["id"])
        prefreeze48.assert_published_binding(binding, info)
        self.assertEqual(binding["card_sha256"], published["card_sha256"])
        self.assertEqual(binding["document_sha256"], info["document_sha256"])
        self.assertEqual(binding["slate_sha256"], info["slate_sha256"])
        card_row = restarted_backend.get_card(job["id"])
        card = json.loads(card_row["card_text"])
        self.assertEqual(card["evidence"]["bundle_sha256"], info["bundle_sha256"])
        self.assertEqual(card["evidence"]["input_keys_sha256"], info["input_keys_sha256"])
        self.assertEqual(card["evidence"]["evidence_set_sha256"], info["evidence_set_sha256"])
        self.assertEqual(card["evidence"]["prediction_input_sha256"], info["prediction_input_sha256"])
        self.assertEqual(card["evidence"]["document_sha256"], info["document_sha256"])
        self.assertEqual(card["evidence"]["slate_sha256"], info["slate_sha256"])
        self.assertEqual(card["evidence"]["pre_freeze_verified_count"], 18)
        self.assertEqual(card["evidence"]["attestation_count"], 18)
        self.assertTrue(card["evidence"]["source_authenticated"])
        self.assertFalse(card["production_changes"])
        self.assertEqual(card["wager"], "NO BET")

        # 5. Duplicate publish prevention: second run, card replay and read-only
        #    evidence replay create no second card or duplicate evidence rows.
        self.assertEqual(worker_b.run_once()["status"], "IDLE")
        replay = restarted_archive.archive_card(
            job_id=job["id"], worker_id="worker-b",
            idempotency_key=card_row["idempotency_key"], card_text=card_row["card_text"],
            card_sha256=card_row["card_sha256"], freeze_at=parse_utc(WEEK16_FREEZE),
            deadline_at=parse_utc(WEEK16_DEADLINE),
        )
        self.assertTrue(replay["duplicate"])
        self.assertEqual(replay["receipt_id"], published["receipt"]["receipt_id"])
        row = restarted_backend.get_evidence(job["id"])[0]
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
                job_id=job["id"], evidence_key="post-freeze:new",
                source="nflverse-data GitHub releases",
                url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                kind="NFLVERSE_FILE", retrieved_at="2026-12-23T15:00:00Z",
                published_at=None, sha256=sha256_text("new"), size_bytes=3,
                status="VERIFIED", pre_freeze=True, raw_text="new", metadata={},
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING_PRE_FREEZE")
        counts_after = restarted_backend.counts()
        self.assertEqual(counts_after["archive_cards"], 1)
        self.assertEqual(counts_after["archive_receipts"], 1)
        self.assertEqual(counts_after["evidence"], 18)

    def test_lease_recovery_after_freeze_by_second_worker(self):
        backend, intake_archive, job, signer = self._intake(
            key="research48-job-lease", slot="research48-w16-lease",
        )
        self.assertEqual(signer.process_job(intake_archive, job)["status"], "EVIDENCE_COMMITTED")
        self.clock.set("2026-12-23T16:05:00Z")
        pub_backend, _pub_archive, _worker_early = self._publisher(worker_id="worker-early")
        # A crashed worker holds a short lease that expires at 16:06.
        claimed = pub_backend.claim_job("worker-lease-a", 60)
        self.assertEqual(claimed["id"], job["id"])
        self.clock.set("2026-12-23T16:05:30Z")
        early = _worker_early.run_once()
        self.assertEqual(early["status"], "IDLE")
        # After lease expiry, another worker reclaims and publishes from storage.
        self.clock.set("2026-12-23T16:07:00Z")
        _backend_b, _archive_b, worker_b = self._publisher(worker_id="worker-lease-b")
        result = worker_b.run_once()
        self.assertEqual(result["status"], "RESEARCH_ONLY", result.get("reason"))
        self.assertTrue(result["published_from_persisted_inputs"])
        self.assertEqual(pub_backend.get_job(job["id"])["claimed_by"], "worker-lease-b")
        self.assertEqual(pub_backend.get_job(job["id"])["attempts"], 2)

    def test_forged_source_rejected_by_signer_before_any_write(self):
        forged_db = self.root / "forged.sqlite3"
        source = [{
            "key": "forged-official",
            "url": "https://example.invalid/forged-team-page",
            "game": "2026_16_JAX_HOU", "team": "JAX", "player": "Forged Player",
            "status": "questionable",
        }]
        backend, archive, job, signer = self._intake(
            db_path=forged_db, key="research48-job-forged",
            slot="research48-w16-forged", official_sources=source,
        )
        with self.assertRaises(ArchiveError) as ctx:
            signer.process_job(archive, job)
        self.assertEqual(ctx.exception.code, "SOURCE_HOST_NOT_APPROVED")
        self.assertEqual(backend.get_evidence(job["id"]), [])
        self.assertEqual(backend.get_prefreeze_inputs(job["id"]), [])
        self.assertEqual(backend.counts()["archive_cards"], 0)
        self.assertIsNone(backend.get_prefreeze_bundle(job["id"]))

    def test_deadline_and_before_freeze_publication_are_blocked_with_no_bet(self):
        backend, intake_archive, job, signer = self._intake(
            key="research48-job-deadline", slot="research48-w16-deadline",
        )
        self.assertEqual(signer.process_job(intake_archive, job)["status"], "EVIDENCE_COMMITTED")
        # Before freeze the publication worker returns IDLE and writes no card.
        self.clock.set("2026-12-23T15:30:00Z")
        _pub_backend, _pub_archive, worker_early = self._publisher(worker_id="worker-early-pub")
        too_early = worker_early.run_once()
        self.assertEqual(too_early["status"], "IDLE")
        self.assertEqual(too_early["bet"], "NO BET")
        self.assertEqual(backend.get_job(job["id"])["status"], "QUEUED")
        self.assertEqual(backend.counts()["archive_cards"], 0)
        # After the publication deadline the job is blocked and no card is written.
        self.clock.set("2026-12-23T16:31:00Z")
        pub_backend, _pub_archive, worker_late = self._publisher(worker_id="worker-late-pub")
        late = worker_late.run_once()
        self.assertIn(late["status"], ("BLOCKED", "IDLE"))
        self.assertEqual(late["bet"], "NO BET")
        self.assertEqual(late["wager"], "NO BET")
        job_late = pub_backend.get_job(job["id"])
        self.assertEqual(job_late["status"], "EXPIRED")
        self.assertEqual(job_late["last_error"], "DEADLINE_EXCEEDED")
        self.assertEqual(pub_backend.counts()["archive_cards"], 0)
        self.assertIsNone(pub_backend.get_publication_binding(job["id"]))

    def _fresh_signer(self, name: str = "fresh"):
        transport, _seen = fixture_transport(VERIFIED_HTML)
        return signer48.IndependentSigner48(
            SigningKeyCustody(ATTESTATION_KEY),
            signer48.StrictHttpsFetcher(transport=transport, clock=self.clock),
            clock=self.clock,
            snapshot_builder=fixture_snapshot_builder(self.fixture, self.clock),
            expected_slate_fn=fixture_expected_slate(self.fixture),
            work_root=self.root / f"signer-{name}",
            cache_root=self.root / f"signer-cache-{name}", env={},
        )

    def _fresh_intake(self):
        backend = LocalArchive48(
            self.db_path, RECEIPT_KEY, clock=self.clock,
            attestation_key=ATTESTATION_KEY, role="bfo_research_intake",
        )
        archive = GuardedArchive48(
            backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        return backend, archive

    def test_signer_entrypoint_restart_recovery_and_separate_claims(self):
        backend, intake_archive, job, signer = self._intake(
            key="research48-entry", slot="research48-w16-entry",
        )
        first = signer.run_once(intake_archive, lease_seconds=60, signer_id="signer-entry-a")
        self.assertEqual(first["status"], "EVIDENCE_COMMITTED", first.get("reason"))
        self.assertEqual(first["phase"], "intake")
        self.assertEqual(first["signer_id"], "signer-entry-a")
        self.assertFalse(first.get("already_persisted", False))
        self.assertEqual(backend.get_job(job["id"])["claimed_by"], "signer-entry-a")
        self.assertEqual(len(backend.get_prefreeze_inputs(job["id"])), 18)

        # Active signer lease blocks a second signer process.
        self.clock.set("2026-12-23T15:06:30Z")
        fresh_backend, fresh_archive = self._fresh_intake()
        fresh_signer = self._fresh_signer("restart")
        locked = fresh_signer.run_once(fresh_archive, lease_seconds=60, signer_id="signer-entry-b")
        self.assertEqual(locked["status"], "IDLE")

        # After lease expiry, a restarted signer claims the same job and reuses
        # the persisted bundle without acquiring again or duplicating inputs.
        self.clock.set("2026-12-23T15:08:00Z")
        with mock.patch.object(signer48.fetch2, "fetch",
                               side_effect=AssertionError("restart must not refetch duplicate intake")), \
             mock.patch.object(signer48.StrictHttpsFetcher, "get",
                               side_effect=AssertionError("restart must reuse persisted bundle")):
            recovered = fresh_signer.run_once(
                fresh_archive, lease_seconds=60, signer_id="signer-entry-b",
            )
        self.assertEqual(recovered["status"], "EVIDENCE_COMMITTED", recovered.get("reason"))
        self.assertTrue(recovered["already_persisted"])
        self.assertEqual(recovered["job_id"], job["id"])
        self.assertEqual(recovered["signer_id"], "signer-entry-b")
        self.assertEqual(fresh_backend.get_job(job["id"])["claimed_by"], "signer-entry-b")
        self.assertEqual(len(fresh_backend.get_prefreeze_inputs(job["id"])), 18)
        self.assertEqual(len(fresh_backend.get_evidence(job["id"])), 18)

        # After freeze and lease expiry, a separate publication worker claims
        # the job and publishes from persisted inputs only.
        self.clock.set("2026-12-23T16:05:00Z")
        pub_backend, _pub_archive, worker = self._publisher(worker_id="worker-entry-pub")
        published = worker.run_once()
        self.assertEqual(published["status"], "RESEARCH_ONLY", published.get("reason"))
        self.assertTrue(published["published_from_persisted_inputs"])
        self.assertEqual(pub_backend.get_job(job["id"])["claimed_by"], "worker-entry-pub")
        self.assertEqual(pub_backend.get_job(job["id"])["status"], "ARCHIVED")

    def test_signer_entrypoint_stops_at_freeze_boundary(self):
        backend, intake_archive, job, signer = self._intake(
            key="research48-entry-freeze", slot="research48-w16-entry-freeze",
        )
        self.clock.set(WEEK16_FREEZE)
        result = signer.run_once(intake_archive, lease_seconds=60, signer_id="signer-entry-freeze")
        self.assertEqual(result["status"], "IDLE")
        self.assertEqual(result["phase"], "intake")
        self.assertEqual(backend.get_job(job["id"])["status"], "QUEUED")
        self.assertEqual(result["bet"], "NO BET")
        self.assertEqual(backend.get_prefreeze_inputs(job["id"]), [])
        self.assertEqual(backend.get_evidence(job["id"]), [])
        self.assertIsNone(backend.get_prefreeze_bundle(job["id"]))

    def test_signer_requires_intake_role_and_rejects_persisted_document_change(self):
        backend, intake_archive, job, signer = self._intake(
            key="research48-job-changed", slot="research48-w16-changed",
        )
        pub_archive = GuardedArchive48(
            LocalArchive48(self.db_path, RECEIPT_KEY, clock=self.clock,
                           attestation_key=ATTESTATION_KEY, role="bfo_research_publisher"),
            now_fn=self.clock, prospective=True, attestation_key=ATTESTATION_KEY,
        )
        with self.assertRaises(ArchiveError) as ctx:
            signer.process_job(pub_archive, job)
        self.assertEqual(ctx.exception.code, "HTTP_ROLE_FORBIDDEN")
        # A changed prediction document cannot keep the old sealed document hash.
        changed = copy.deepcopy(self.fixture)
        changed["document"]["games"][0]["home_score"] = 99
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.canonical_document_fields(job, changed)
        self.assertEqual(ctx.exception.code, "EVIDENCE_DOCUMENT_HASH_MISMATCH")
        self.assertEqual(backend.get_prefreeze_inputs(job["id"]), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
