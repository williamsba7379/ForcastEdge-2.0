#!/usr/bin/env python3
"""Pre-freeze prospective evidence integration tests for Research 4.7."""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
from archive47 import GuardedArchive47, LocalArchive47  # noqa: E402
from helpers47 import MutableClock, sha256_bytes  # noqa: E402
import prefreeze  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402

RECEIPT_KEY = "unit-test-only-receipt-key-0123456789abcdef01234567"
FREEZE = "2026-12-23T16:00:00Z"
DEADLINE = "2026-12-23T16:30:00Z"
KICKOFF = "2026-12-24T16:00:00Z"
DATA = b"prospective evidence bytes before freeze"
DIGEST = sha256_bytes(DATA)


def job_spec(slot: str) -> dict:
    return {
        "research_only": True, "wager": "NO BET", "season": 2026, "week": 16,
        "slot": slot, "freeze_utc": iso_us(parse_utc(FREEZE)),
        "deadline_utc": iso_us(parse_utc(DEADLINE)), "kickoffs": [iso_us(parse_utc(KICKOFF))],
        "evidence": {"mode": "prospective_prefreeze"},
    }


def evidence_item(key="nflverse:games.csv.gz", retrieved="2026-12-23T15:00:00Z", **overrides):
    item = {
        "evidence_key": key,
        "source": "nflverse-data GitHub releases",
        "url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
        "kind": "NFLVERSE_FILE",
        "publisher": "nflverse-data",
        "retrieved_at": retrieved,
        "published_at": "2026-12-23T10:00:00Z",
        "sha256": DIGEST,
        "bytes": len(DATA),
        "content_bytes": DATA,
        "metadata": {"source": "unit-test"},
    }
    item.update(overrides)
    return item


def research_card(slot: str, extra_evidence=None) -> dict:
    card = {
        "analysis": "ForecastEdge Unified NFL Research 4.7 test",
        "research_only": True, "wager": "NO BET", "bet": "NO BET",
        "status": "RESEARCH_ONLY", "slot": slot, "season": 2026, "week": 16,
        "production_changes": False, "hypothetical_qb_applied": False,
        "count": 1, "selected_count": 1, "blocked_count": 0,
        "games": [{
            "game_id": "test-game-1", "selected_status": "RESEARCH_ONLY",
            "selected_winner": "HOME", "wager": "NO BET",
        }],
        "evidence": {"official_verified": True, "input_verified": True},
    }
    if extra_evidence:
        card["evidence"].update(extra_evidence)
    return card


class PreFreezeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = MutableClock("2026-12-23T15:00:00Z")
        self.backend = LocalArchive47(Path(self.tmp.name) / "archive.sqlite3", RECEIPT_KEY, clock=self.clock)
        self.guarded = GuardedArchive47(self.backend, now_fn=self.clock, prospective=True)
        self.auth = SourceAuthenticator()
        self.slot = "research47-w16-a"
        self.job = self.backend.enqueue_job(
            "research47-intake-1", 2026, 16, self.slot,
            parse_utc(FREEZE), parse_utc(DEADLINE), parse_utc(KICKOFF), job_spec(self.slot),
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_before_cutoff_accept_and_commit_pre_freeze_evidence(self):
        self.clock.set("2026-12-23T15:59:00Z")
        result = prefreeze.commit_prospective_evidence(
            self.backend, self.job, [evidence_item()], self.auth, self.clock)
        self.assertEqual(result["status"], "EVIDENCE_COMMITTED")
        self.assertEqual(result["committed"], 1)
        self.assertEqual(result["duplicates"], 0)
        self.assertFalse(result["staging_segregated"])
        rows = self.backend.get_evidence(self.job["id"])
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["status"], "VERIFIED")
        self.assertTrue(row["pre_freeze"])
        self.assertEqual(row["sha256"], DIGEST)
        self.assertEqual(row["bytes"], len(DATA))
        self.assertIsNone(row["raw_text"])
        auth = row["metadata"]["source_auth"]
        self.assertTrue(auth["verified"])
        self.assertTrue(auth["binary_verified"])
        self.assertFalse(auth["raw_present"])
        self.assertEqual(auth["publisher"], "nflverse-data")
        self.assertTrue(row["metadata"]["prospective_intake"])
        # Idempotent re-commit returns duplicate.
        again = prefreeze.commit_prospective_evidence(
            self.backend, self.job, [evidence_item()], self.auth, self.clock)
        self.assertEqual(again["duplicates"], 1)
        # Card gate accepts only pre-freeze verified authenticated evidence.
        self.clock.set("2026-12-23T16:05:00Z")
        gate = prefreeze.gate_card_evidence(rows, self.job, self.clock)
        self.assertTrue(gate["ok"])
        self.assertTrue(gate["source_authenticated"])
        self.assertEqual(gate["count"], 1)
        self.assertEqual(gate["evidence_keys"], ["nflverse:games.csv.gz"])

    def test_after_cutoff_and_late_evidence_reject(self):
        # Intake exactly at freeze fails closed.
        self.clock.set(FREEZE)
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(
                self.backend, self.job, [evidence_item(retrieved=FREEZE)], self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")
        self.assertEqual(self.backend.get_evidence(self.job["id"]), [])
        # Intake after freeze fails closed.
        self.clock.set("2026-12-23T16:05:00Z")
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(
                self.backend, self.job, [evidence_item()], self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")
        # Late item retrieved at/after cutoff fails closed, even when clock is before freeze.
        self.clock.set("2026-12-23T15:00:00Z")
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(
                self.backend, self.job, [evidence_item(retrieved=FREEZE)], self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_LATE")
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(
                self.backend, self.job,
                [evidence_item(published_at="2026-12-23T16:00:00Z", retrieved="2026-12-23T15:30:00Z")],
                self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_LATE")
        # Missing evidence fails closed.
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(self.backend, self.job, [], self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING")
        # Unauthenticated source fails closed and writes no row.
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(
                self.backend, self.job, [evidence_item(url="https://example.invalid/x")],
                self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "SOURCE_HOST_NOT_APPROVED")
        self.assertEqual(self.backend.get_evidence(self.job["id"]), [])

    def test_card_gate_rejects_missing_late_or_unauthenticated_evidence(self):
        # Missing evidence before any intake.
        self.clock.set("2026-12-23T16:05:00Z")
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.gate_card_evidence([], self.job, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING_PRE_FREEZE")
        self.clock.set("2026-12-23T15:30:00Z")
        prefreeze.commit_prospective_evidence(self.backend, self.job, [evidence_item()], self.auth, self.clock)
        rows = self.backend.get_evidence(self.job["id"])
        # Card gate before freeze fails closed.
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.gate_card_evidence(rows, self.job, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_TOO_EARLY")
        self.clock.set("2026-12-23T16:05:00Z")
        # Add a verified row that was retrieved after freeze: gate rejects.
        late_sha = sha256_text("late")
        self.backend.record_evidence(
            job_id=self.job["id"], evidence_key="late:row", source="test",
            url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
            kind="NFLVERSE_FILE", retrieved_at="2026-12-23T16:01:00Z", published_at=None,
            sha256=late_sha, size_bytes=4, status="VERIFIED", pre_freeze=True,
            raw_text="late", metadata={"source_auth": {"verified": True, "binary_verified": False}},
        )
        rows = self.backend.get_evidence(self.job["id"])
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.gate_card_evidence(rows, self.job, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")
        # Unauthenticated metadata also rejects, even when timestamps are pre-freeze.
        unauth_rows = [{
            **rows[0], "evidence_key": "unauth:row", "sha256": late_sha,
            "metadata": {"source_auth": {"verified": False}},
        }]
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.gate_card_evidence(unauth_rows, self.job, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")

    def test_guarded_archive_blocks_publication_evidence_writes_and_gates_card(self):
        # Publication path cannot insert evidence before it was committed by intake.
        with self.assertRaises(ArchiveError) as ctx:
            self.guarded.record_evidence(
                job_id=self.job["id"], evidence_key="nflverse:games.csv.gz",
                source="nflverse-data GitHub releases",
                url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                kind="NFLVERSE_FILE", retrieved_at=self.clock(), published_at=None,
                sha256=DIGEST, size_bytes=len(DATA), status="VERIFIED", pre_freeze=True,
                raw_text=None, metadata={},
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING_PRE_FREEZE")
        # Intake through the raw backend before freeze.
        self.clock.set("2026-12-23T15:30:00Z")
        prefreeze.commit_prospective_evidence(self.backend, self.job, [evidence_item()], self.auth, self.clock)
        # Claim with a lease that covers the publication window.
        claimed = self.backend.claim_job("worker-47", 3600)
        self.assertEqual(claimed["id"], self.job["id"])
        # Publication replay of the committed row returns duplicate, no new row.
        replay = self.guarded.record_evidence(
            job_id=self.job["id"], evidence_key="nflverse:games.csv.gz",
            source="nflverse-data GitHub releases",
            url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
            kind="NFLVERSE_FILE", retrieved_at=self.clock(), published_at=None,
            sha256=DIGEST, size_bytes=len(DATA), status="VERIFIED", pre_freeze=True,
            raw_text=None, metadata={},
        )
        self.assertTrue(replay["duplicate"])
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 1)
        # A conflicting replay is rejected.
        with self.assertRaises(ArchiveError) as ctx:
            self.guarded.record_evidence(
                job_id=self.job["id"], evidence_key="nflverse:games.csv.gz",
                source="nflverse-data GitHub releases",
                url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                kind="NFLVERSE_FILE", retrieved_at=self.clock(), published_at=None,
                sha256="0" * 64, size_bytes=len(DATA), status="VERIFIED", pre_freeze=True,
                raw_text=None, metadata={},
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")
        # Card gate blocks publication after freeze when new evidence is attempted.
        self.clock.set("2026-12-23T16:05:00Z")
        card = research_card(self.slot)
        text = canonical_json(card)
        receipt = self.guarded.archive_card(
            job_id=self.job["id"], worker_id="worker-47", idempotency_key="research47-intake-1",
            card_text=text, card_sha256=sha256_text(text),
            freeze_at=parse_utc(FREEZE), deadline_at=parse_utc(DEADLINE),
        )
        self.assertTrue(receipt["verified"])
        self.assertEqual(self.backend.get_job(self.job["id"])["status"], "ARCHIVED")

    def test_card_gate_blocks_card_without_prefreeze_evidence(self):
        job2 = self.backend.enqueue_job(
            "research47-intake-2", 2026, 16, "research47-w16-b",
            parse_utc(FREEZE), parse_utc(DEADLINE), parse_utc(KICKOFF), job_spec("research47-w16-b"),
        )
        self.clock.set("2026-12-23T16:05:00Z")
        self.backend.claim_job("worker-47", 3600)
        card = research_card("research47-w16-b")
        text = canonical_json(card)
        with self.assertRaises(ArchiveError) as ctx:
            self.guarded.archive_card(
                job_id=job2["id"], worker_id="worker-47", idempotency_key="research47-intake-2",
                card_text=text, card_sha256=sha256_text(text),
                freeze_at=parse_utc(FREEZE), deadline_at=parse_utc(DEADLINE),
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING_PRE_FREEZE")
        # After intake before freeze, a card with a wrong declared count is rejected.
        self.clock.set("2026-12-23T15:30:00Z")
        job3 = self.backend.enqueue_job(
            "research47-intake-3", 2026, 16, "research47-w16-c",
            parse_utc(FREEZE), parse_utc(DEADLINE), parse_utc(KICKOFF), job_spec("research47-w16-c"),
        )
        prefreeze.commit_prospective_evidence(self.backend, job3, [evidence_item(key="nflverse:c.csv.gz")],
                                               self.auth, self.clock)
        self.clock.set("2026-12-23T16:05:00Z")
        rows = self.backend.get_evidence(job3["id"])
        gate = prefreeze.gate_card_evidence(rows, job3, self.clock)
        self.backend.claim_job("worker-47", 3600)
        bad = prefreeze.attach_card_evidence_fields(research_card("research47-w16-c"), gate)
        bad["evidence"]["pre_freeze_verified_count"] = 99
        text_bad = canonical_json(bad)
        with self.assertRaises(ArchiveError) as ctx:
            self.guarded.archive_card(
                job_id=job3["id"], worker_id="worker-47", idempotency_key="research47-intake-3",
                card_text=text_bad, card_sha256=sha256_text(text_bad),
                freeze_at=parse_utc(FREEZE), deadline_at=parse_utc(DEADLINE),
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")

    def test_week15_staging_envelope_is_segregated(self):
        staging_job = self.backend.enqueue_job(
            "research47-stage-1", 2026, 15, "u44stage-delivery-w15-r47",
            parse_utc("2026-12-16T16:00:00Z"), parse_utc("2026-12-16T16:30:00Z"),
            parse_utc("2026-12-17T16:00:00Z"),
            {
                "research_only": True, "wager": "NO BET", "season": 2026, "week": 15,
                "slot": "u44stage-delivery-w15-r47", "staging_only": True,
                "evidence": {"mode": "committed_authentic_staging"},
            },
        )
        self.assertTrue(prefreeze.is_staging_job(staging_job))
        self.assertFalse(prefreeze.is_staging_job(self.job))
        self.assertEqual(iso_us(prefreeze.evidence_cutoff(staging_job)), "2026-12-16T16:00:00.000000Z")
        self.clock.set("2026-12-18T12:00:00Z")
        # Staging intake cutoff is 2026-12-16, so prospective intake fails closed.
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze.commit_prospective_evidence(self.backend, staging_job, [evidence_item()],
                                                   self.auth, self.clock)
        self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")
        # The isolated staging envelope keeps its own 4.6 cutoff and flag.
        self.backend.record_evidence(
            job_id=staging_job["id"], evidence_key="stage:row", source="stage",
            url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
            kind="NFLVERSE_FILE", retrieved_at="2026-12-18T11:00:00Z", published_at=None,
            sha256=sha256_text("stage"), size_bytes=5, status="VERIFIED", pre_freeze=True,
            raw_text="stage", metadata={"source_auth": {"verified": True, "binary_verified": False}},
        )
        gate = prefreeze.gate_card_evidence(self.backend.get_evidence(staging_job["id"]),
                                            staging_job, self.clock)
        self.assertTrue(gate["ok"])
        self.assertTrue(gate["staging_segregated"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
