#!/usr/bin/env python3
"""Research 4.8 forged-evidence rejection matrix (local only)."""
from __future__ import annotations

import copy
import sqlite3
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
from attestation import SourceAttestor, verify_attestation, verify_content_digest  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, MutableClock, RECEIPT_KEY, WEEK16_DEADLINE, WEEK16_FREEZE,
    enqueue_week16_job, week16_fixture,
)
import prefreeze48  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402


class ForgedEvidenceMatrixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.clock = MutableClock("2026-12-23T15:06:00Z")
        self.backend = LocalArchive48(
            Path(self.tmp.name) / "matrix.sqlite3", RECEIPT_KEY,
            clock=self.clock, attestation_key=ATTESTATION_KEY,
        )
        self.archive = GuardedArchive48(
            self.backend, now_fn=self.clock, prospective=True,
            attestation_key=ATTESTATION_KEY,
        )
        self.built = week16_fixture()
        self.job = enqueue_week16_job(self.backend, self.built)
        prefreeze48.commit_prospective_bundle(
            self.backend, self.job, self.built, SourceAuthenticator(),
            SourceAttestor(ATTESTATION_KEY), self.clock,
        )
        self.clock.set("2026-12-23T16:05:00Z")
        self.info = prefreeze48.load_persisted_bundle(
            self.backend, self.job["id"], attestor_key=ATTESTATION_KEY,
        )
        self.rows = self.backend.get_evidence(self.job["id"])

    def tearDown(self):
        self.tmp.cleanup()

    def _stage_input(self, row):
        return {
            "job_id": row["job_id"], "input_key": row["input_key"],
            "source": row["source"], "url": row["url"], "kind": row["kind"],
            "sha256": row["sha256"], "size_bytes": int(row["bytes"]),
            "raw_text": row["raw_text"], "content_bytes": row["content_bytes"],
            "source_id": row["source_id"], "publisher": row["publisher"],
            "prediction_input_sha256": row["prediction_input_sha256"],
            "attestation": copy.deepcopy(row["attestation"]),
            "metadata": row["metadata"],
        }

    def test_forged_source_auth_flag_rejected(self):
        rows = copy.deepcopy(self.rows)
        rows[0]["metadata"]["source_auth"]["verified"] = False
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")
        stored = self.backend.get_prefreeze_inputs(self.job["id"])[0]
        kwargs = self._stage_input(stored)
        kwargs["metadata"] = copy.deepcopy(kwargs["metadata"])
        kwargs["metadata"]["source_auth"]["verified"] = True
        kwargs["attestation"]["signature"] = "0" * 64
        self.clock.set("2026-12-23T15:30:00Z")
        with self.assertRaises(ArchiveError) as ctx2:
            self.backend.record_prefreeze_input(**kwargs)
        self.assertEqual(ctx2.exception.code, "ATTESTATION_SIGNATURE_INVALID")

    def test_forged_binary_verified_flag_rejected(self):
        binary_row = next(r for r in self.rows if r["evidence_key"] == "nflverse:week16_binary.dat")
        rows = copy.deepcopy(self.rows)
        for row in rows:
            if row["evidence_key"] == binary_row["evidence_key"]:
                row["metadata"]["binary_verified"] = True
                row["metadata"]["source_auth"]["binary_verified"] = False
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")
        with self.assertRaises(ArchiveError) as ctx2:
            verify_content_digest(
                raw_text=None, content_bytes=b"x" * int(binary_row["bytes"]),
                sha256=binary_row["sha256"], size_bytes=binary_row["bytes"],
            )
        self.assertEqual(ctx2.exception.code, "SOURCE_DIGEST_MISMATCH")

    def test_forged_binary_flag_on_raw_evidence_rejected(self):
        rows = copy.deepcopy(self.rows)
        raw_row = next(r for r in rows if r["evidence_key"] == "nflverse:week16_schedule.json")
        raw_row["metadata"]["source_auth"]["binary_verified"] = True
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_GATE_FAILED")

    def test_tampered_digest_rejected(self):
        rows = copy.deepcopy(self.rows)
        rows[0]["sha256"] = "f" * 64
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_BINDING_MISMATCH")
        with self.assertRaises(ArchiveError) as ctx2:
            verify_content_digest(
                raw_text="tampered", content_bytes=None,
                sha256="0" * 64, size_bytes=8,
            )
        self.assertEqual(ctx2.exception.code, "SOURCE_DIGEST_MISMATCH")
        with self.assertRaises(sqlite3.DatabaseError) as ctx3:
            conn = self.backend._connect()
            try:
                conn.execute("UPDATE research48_prefreeze_inputs SET sha256 = ? WHERE job_id = ?",
                             ("a" * 64, self.job["id"]))
            finally:
                conn.close()
        self.assertIn("APPEND_ONLY", str(ctx3.exception))

    def test_swapped_evidence_rejected(self):
        rows = copy.deepcopy(self.rows)
        rows[0], rows[1] = rows[1], rows[0]
        # Keep each row's own key but swap the stored digest: binding fails.
        rows[0]["sha256"] = rows[1]["sha256"]
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_BINDING_MISMATCH")

    def test_missing_evidence_item_rejected(self):
        rows = self.rows[:-1]
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.verify_evidence_rows(rows, self.info)
        self.assertEqual(ctx.exception.code, "EVIDENCE_COVERAGE_MISMATCH")

    def test_tampered_attestation_and_wrong_key_rejected(self):
        stored = self.backend.get_prefreeze_inputs(self.job["id"])[0]
        att = copy.deepcopy(stored["attestation"])
        with self.assertRaises(ArchiveError) as ctx:
            verify_attestation(
                att, "wrong-key-0123456789abcdef0123456789abcdef",
                job_id=self.job["id"], evidence_key=stored["input_key"],
                kind=stored["kind"], url=stored["url"], sha256=stored["sha256"],
                size_bytes=int(stored["bytes"]), source_id=stored["source_id"],
                publisher=stored["publisher"],
                prediction_input_sha256_value=stored["prediction_input_sha256"],
            )
        self.assertEqual(ctx.exception.code, "ATTESTATION_SIGNATURE_INVALID")
        att["prediction_input_sha256"] = "0" * 64
        with self.assertRaises(ArchiveError) as ctx2:
            verify_attestation(
                att, ATTESTATION_KEY,
                job_id=self.job["id"], evidence_key=stored["input_key"],
                kind=stored["kind"], url=stored["url"], sha256=stored["sha256"],
                size_bytes=int(stored["bytes"]), source_id=stored["source_id"],
                publisher=stored["publisher"],
                prediction_input_sha256_value="1" * 64,
            )
        self.assertEqual(ctx2.exception.code, "ATTESTATION_MISMATCH")

    def test_card_missing_or_mismatched_binding_rejected(self):
        evidence = prefreeze48.binding_fields(self.info)
        evidence.update({"source_authenticated": True, "pre_freeze_verified": True,
                         "pre_freeze_verified_count": 4})
        slate_ids = list(self.info["slate_game_ids"])
        base_card = {
            "research_only": True, "wager": "NO BET", "status": "RESEARCH_ONLY",
            "count": len(slate_ids), "selected_count": len(slate_ids), "blocked_count": 0,
            "games": [{"game_id": gid, "selected_status": "RESEARCH_ONLY"} for gid in slate_ids],
            "evidence": evidence,
        }
        prefreeze48.binding_card_gate(self.rows, self.info, self.job, base_card, self.clock)
        missing = copy.deepcopy(base_card)
        missing["evidence"].pop("bundle_sha256")
        with self.assertRaises(ArchiveError) as ctx:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, missing, self.clock)
        self.assertEqual(ctx.exception.code, "CARD_BINDING_MISMATCH")
        mismatch = copy.deepcopy(base_card)
        mismatch["evidence"]["prediction_input_sha256"] = "0" * 64
        with self.assertRaises(ArchiveError) as ctx2:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, mismatch, self.clock)
        self.assertEqual(ctx2.exception.code, "CARD_BINDING_MISMATCH")
        count_bad = copy.deepcopy(base_card)
        count_bad["evidence"]["attestation_count"] = 99
        with self.assertRaises(ArchiveError) as ctx3:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, count_bad, self.clock)
        self.assertEqual(ctx3.exception.code, "CARD_BINDING_MISMATCH")
        # Same number of card games, but one signed game ID is substituted.
        substituted = copy.deepcopy(base_card)
        substituted["games"][0]["game_id"] = "2026_16_SUBSTITUTED_GAME"
        with self.assertRaises(ArchiveError) as ctx4:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, substituted, self.clock)
        self.assertEqual(ctx4.exception.code, "CARD_SLATE_MISMATCH")
        # Missing ID or duplicate ID with adjusted count also fails closed.
        missing_game = copy.deepcopy(base_card)
        missing_game["games"] = missing_game["games"][:-1]
        missing_game["count"] = len(missing_game["games"])
        missing_game["selected_count"] = missing_game["count"]
        with self.assertRaises(ArchiveError) as ctx5:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, missing_game, self.clock)
        self.assertEqual(ctx5.exception.code, "CARD_SLATE_MISMATCH")
        duplicate_game = copy.deepcopy(base_card)
        duplicate_game["games"][0]["game_id"] = duplicate_game["games"][1]["game_id"]
        with self.assertRaises(ArchiveError) as ctx6:
            prefreeze48.binding_card_gate(self.rows, self.info, self.job, duplicate_game, self.clock)
        self.assertEqual(ctx6.exception.code, "CARD_SLATE_MISMATCH")

    def test_tampered_bundle_rejected(self):
        original = self.backend.get_prefreeze_bundle
        stored = self.backend.get_prefreeze_bundle(self.job["id"])
        tampered = dict(stored)
        tampered["bundle_text"] = stored["bundle_text"].replace("2026_16_", "2026_15_", 1)
        self.backend.get_prefreeze_bundle = lambda job_id: tampered
        try:
            with self.assertRaises(ArchiveError) as ctx:
                prefreeze48.load_persisted_bundle(
                    self.backend, self.job["id"], attestor_key=ATTESTATION_KEY,
                )
            self.assertEqual(ctx.exception.code, "EVIDENCE_BUNDLE_TAMPERED")
        finally:
            self.backend.get_prefreeze_bundle = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
