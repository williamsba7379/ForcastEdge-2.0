#!/usr/bin/env python3
"""Research 4.8 archive replay tests: idempotent replay at/after freeze, new evidence rejected."""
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


class ArchiveReplayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.backend = LocalArchive48(
            Path(self.tmp.name) / "archive.sqlite3", RECEIPT_KEY,
            clock=self.clock, attestation_key=ATTESTATION_KEY,
        )
        self.archive = GuardedArchive48(
            self.backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        self.built = week16_fixture()
        self.job = enqueue_week16_job(self.backend, self.built)
        self.auth = SourceAuthenticator()
        self.attestor = SourceAttestor(ATTESTATION_KEY)

    def tearDown(self):
        self.tmp.cleanup()

    def _intake(self):
        return prefreeze48.commit_prospective_bundle(
            self.backend, self.job, self.built, self.auth, self.attestor, self.clock,
        )

    def _row_kwargs(self, row):
        return {
            "job_id": row["job_id"], "evidence_key": row["evidence_key"],
            "source": row["source"], "url": row["url"], "kind": row["kind"],
            "retrieved_at": row["retrieved_at"], "published_at": row["published_at"],
            "sha256": row["sha256"], "size_bytes": int(row["bytes"]),
            "status": "VERIFIED", "pre_freeze": True,
            "raw_text": row["raw_text"], "metadata": {},
        }

    def _card(self, slot="research48-w16-a"):
        info = prefreeze48.load_persisted_bundle(self.backend, self.job["id"])
        evidence = prefreeze48.binding_fields(info)
        evidence.update({
            "source_authenticated": True, "pre_freeze_verified": True,
            "pre_freeze_verified_count": int(info["input_count"]),
            "evidence_keys_sha256": sha256_text(canonical_json(sorted(info["input_by_key"]))),
        })
        slate_ids = list(info["slate_game_ids"])
        return {
            "research_only": True, "wager": "NO BET", "bet": "NO BET",
            "status": "RESEARCH_ONLY", "slot": slot, "season": 2026, "week": 16,
            "production_changes": False, "hypothetical_qb_applied": False,
            "count": len(slate_ids), "selected_count": len(slate_ids), "blocked_count": 0,
            "games": [{"game_id": gid, "selected_status": "RESEARCH_ONLY",
                       "selected_winner": "HOME", "wager": "NO BET"} for gid in slate_ids],
            "evidence": evidence,
        }

    def test_idempotent_intake_before_freeze_creates_no_duplicates(self):
        first = self._intake()
        self.assertEqual(first["committed"], 4)
        self.assertEqual(first["duplicates"], 0)
        self.assertEqual(first["input_count"], 4)
        second = self._intake()
        self.assertEqual(second["duplicates"], 4)
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)
        self.assertEqual(len(self.backend.get_prefreeze_inputs(self.job["id"])), 4)
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)

    def test_replay_allowed_at_and_after_freeze(self):
        self._intake()
        rows = self.backend.get_evidence(self.job["id"])
        for moment in (WEEK16_FREEZE, "2026-12-23T16:05:00Z"):
            self.clock.set(moment)
            for row in rows:
                replay = self.archive.record_evidence(**self._row_kwargs(row))
                self.assertTrue(replay["duplicate"])
                self.assertEqual(replay["sha256"], row["sha256"])
            self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)
            self.assertEqual(self.backend.get_job(self.job["id"])["status"], "QUEUED")

    def test_new_evidence_rejected_at_and_after_freeze(self):
        self._intake()
        rows = self.backend.get_evidence(self.job["id"])
        sample = rows[0]
        for moment in (WEEK16_FREEZE, "2026-12-23T16:05:00Z"):
            self.clock.set(moment)
            with self.assertRaises(ArchiveError) as ctx:
                self.archive.record_evidence(
                    job_id=self.job["id"], evidence_key="late:new-evidence",
                    source=sample["source"], url=sample["url"], kind=sample["kind"],
                    retrieved_at="2026-12-23T15:00:00Z", published_at=None,
                    sha256=sha256_text("late"), size_bytes=4, status="VERIFIED",
                    pre_freeze=True, raw_text="late", metadata={},
                )
            self.assertEqual(ctx.exception.code, "EVIDENCE_POST_FREEZE")
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)

    def test_conflicting_replay_rejected_after_freeze(self):
        self._intake()
        row = self.backend.get_evidence(self.job["id"])[0]
        self.clock.set("2026-12-23T16:05:00Z")
        bad = self._row_kwargs(row)
        bad["sha256"] = "0" * 64
        with self.assertRaises(ArchiveError) as ctx:
            self.archive.record_evidence(**bad)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")
        self.assertEqual(len(self.backend.get_evidence(self.job["id"])), 4)

    def test_replay_before_freeze_allowed_but_new_missing_rejected(self):
        self._intake()
        row = self.backend.get_evidence(self.job["id"])[0]
        self.assertTrue(self.archive.record_evidence(**self._row_kwargs(row))["duplicate"])
        with self.assertRaises(ArchiveError) as ctx:
            self.archive.record_evidence(
                job_id=self.job["id"], evidence_key="new:before-freeze",
                source=row["source"], url=row["url"], kind=row["kind"],
                retrieved_at="2026-12-23T15:00:00Z", published_at=None,
                sha256=sha256_text("before"), size_bytes=6, status="VERIFIED",
                pre_freeze=True, raw_text="before", metadata={},
            )
        self.assertEqual(ctx.exception.code, "EVIDENCE_MISSING_PRE_FREEZE")

    def test_publication_after_freeze_from_stored_prefreeze_inputs(self):
        self._intake()
        self.backend.claim_job("worker-replay", 3600)
        self.clock.set("2026-12-23T16:05:00Z")
        card = self._card()
        text = canonical_json(card)
        receipt = self.archive.archive_card(
            job_id=self.job["id"], worker_id="worker-replay",
            idempotency_key=self.job["idempotency_key"], card_text=text,
            card_sha256=sha256_text(text), freeze_at=parse_utc(WEEK16_FREEZE),
            deadline_at=parse_utc(WEEK16_DEADLINE),
        )
        self.assertTrue(receipt["verified"])
        self.assertFalse(receipt["duplicate"])
        self.assertEqual(self.backend.get_job(self.job["id"])["status"], "ARCHIVED")
        info = prefreeze48.load_persisted_bundle(self.backend, self.job["id"])
        binding = self.backend.get_publication_binding(self.job["id"])
        prefreeze48.assert_published_binding(binding, info)
        self.assertEqual(binding["input_count"], 4)

    def test_same_count_substituted_card_game_ids_rejected(self):
        self._intake()
        self.backend.claim_job("worker-replay", 3600)
        self.clock.set("2026-12-23T16:05:00Z")
        card = self._card()
        substituted = copy.deepcopy(card)
        original = substituted["games"][0]["game_id"]
        substituted["games"][0]["game_id"] = "2026_16_SUBSTITUTED_GAME"
        self.assertNotEqual(original, substituted["games"][0]["game_id"])
        self.assertEqual(len(substituted["games"]), len(card["games"]))
        text = canonical_json(substituted)
        with self.assertRaises(ArchiveError) as ctx:
            self.archive.archive_card(
                job_id=self.job["id"], worker_id="worker-replay",
                idempotency_key=self.job["idempotency_key"], card_text=text,
                card_sha256=sha256_text(text), freeze_at=parse_utc(WEEK16_FREEZE),
                deadline_at=parse_utc(WEEK16_DEADLINE),
            )
        self.assertEqual(ctx.exception.code, "CARD_SLATE_MISMATCH")
        self.assertIsNone(self.backend.get_card(self.job["id"]))
        self.assertIsNone(self.backend.get_publication_binding(self.job["id"]))
        self.assertEqual(self.backend.get_job(self.job["id"])["status"], "CLAIMED")


if __name__ == "__main__":
    unittest.main(verbosity=2)
