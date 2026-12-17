"""Offline tests for ForecastEdge Unified NFL Research Integration 4.2.

Research only. NO BET. No production or paid service is used. Network tests use
loopback-only HTTP fixture servers; the exact engine, exact Select 2.4 rule,
and unchanged Unified 4.0 scenario guard run through Node.
"""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import hmac
import http.server
import json
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
ROOT = PKG.parents[1]
for rel in (str(PKG), str(ROOT / "scripts"), str(ROOT / "research" / "independent-audit")):
    if rel not in sys.path:
        sys.path.insert(0, rel)

import archive_base as ab  # noqa: E402
import evidence  # noqa: E402
import gate  # noqa: E402
import local_archive  # noqa: E402
import pins  # noqa: E402
import rehearsal  # noqa: E402
import supabase_archive  # noqa: E402
import worker  # noqa: E402

KEY = "unit-test-only-receipt-key-not-a-production-secret-000000"
TICK_KEY = "unit-test-only-tick-hmac-not-a-production-secret-00000000"
FREEZE_W16 = "2026-12-23T16:00:00Z"
DEADLINE_W16 = "2026-12-23T16:30:00Z"
KICKOFF_W16 = "2026-12-27T18:00:00Z"


class MutableClock:
    def __init__(self, start: str):
        self.value = ab.parse_utc(start)

    def __call__(self) -> dt.datetime:
        return self.value

    def set(self, value: str) -> None:
        self.value = ab.parse_utc(value)


def dummy_card(slot: str, game_id: str = "2026_16_TEST_TEST") -> dict:
    return {
        "status": "RESEARCH_ONLY",
        "research_only": True,
        "wager": "NO BET",
        "bet": "NO BET",
        "slot": slot,
        "count": 1,
        "selected_count": 1,
        "blocked_count": 0,
        "games": [{
            "game_id": game_id,
            "selected_status": "RESEARCH_ONLY",
            "selected_winner": "HOME",
            "research_only": True,
            "wager": "NO BET",
        }],
    }


def week16_spec(slot: str, *, hypothetical=None, evidence_mode: str = "committed_authentic_staging") -> dict:
    return {
        "research_only": True,
        "wager": "NO BET",
        "season": 2026,
        "week": 16,
        "slot": slot,
        "freeze_utc": FREEZE_W16,
        "deadline_utc": DEADLINE_W16,
        "kickoffs": [KICKOFF_W16],
        "slate": [{"game_id": "2026_16_TEST_TEST", "kickoff": KICKOFF_W16}],
        "evidence": {"mode": evidence_mode},
        "hypothetical_qb_scenarios": hypothetical or [],
    }


def make_archive(tmp: Path, clock: MutableClock, name: str = "archive.sqlite3"):
    return local_archive.LocalArchive(tmp / name, KEY, clock=clock)


def enqueue_claimed(archive, slot: str, *, freeze: str = FREEZE_W16, deadline: str = DEADLINE_W16,
                    kickoff: str = KICKOFF_W16, spec: dict | None = None):
    spec = spec or week16_spec(slot)
    job = archive.enqueue_job(
        f"idem-{slot}", 2026, 16, slot, freeze, deadline, kickoff, spec,
    )
    claimed = archive.claim_job("worker-unit", 3600)
    return job, claimed


class PreservationTests(unittest.TestCase):
    def test_exact_engine_calibration_and_manifest_pins(self):
        out = pins.verify_runtime_pins()
        self.assertTrue(out["verified"])
        self.assertEqual(out["calibration_pin_sha256"], pins.EXPECTED_CALIBRATION_PIN)
        self.assertEqual(out["engine_manifest_files_verified"], 33)
        self.assertEqual(out["source_commits"]["injury_intelligence_1_1"], "18a013a3eac0b1cf87f32ccdebf817a5504e716c")
        self.assertEqual(out["source_commits"]["unified_research_4_0"], "d2a3e400a928c6cb05db85c8e2668021c55c1d4c")

    def test_exact_select_2_4_and_unified_4_0_files_unchanged(self):
        out = pins.verify_runtime_pins()
        for rel in (
            "research/bfo-select-2.4/select.mjs",
            "research/bfo-select-2.4/SHADOW.md",
            "research/bfo-select-2.4/validation.json",
            "research/bfo-select-2.6/select_bridge.mjs",
            "research/unified-nfl-4.0/scenario.mjs",
            "research/unified-nfl-4.0/verification.json",
            "research/bfo-select-3.0/gate.mjs",
            "research/bfo-select-3.0/gate-results.json",
        ):
            self.assertTrue(out["preserved_files"][rel]["match"], rel)
        self.assertEqual(out["select_2_4_sha256"], "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394")

    def test_protected_production_files_unchanged(self):
        out = pins.verify_no_production_changes()
        self.assertTrue(all(v["match"] for v in out["protected_files"].values()))
        self.assertEqual(len(out["protected_files"]), 6)

    def test_injury_1_1_artifacts_and_committed_evidence_verified(self):
        collected = evidence.collect_committed_evidence()
        self.assertEqual(collected["official_evidence_sha256"], "de3cb5b38c4d2ce6793f635a6920832895dccfe604aa34f8d2576e36fa61979d")
        self.assertEqual(collected["snapshot_sha256"], "0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156")
        triage = collected["injury_triage"]
        self.assertIs(triage["apply_to_engine"], False)
        self.assertEqual(triage["engine_points_applied"], 0.0)
        players = {p["scope"]["player"]: p for p in triage["players"]}
        self.assertEqual(players["Trevor Lawrence"]["status"], "UNCERTAIN")
        self.assertEqual(players["Trevor Lawrence"]["starter_status"], "UNCONFIRMED")
        self.assertEqual(players["Quinn Ewers"]["starter_status"], "CONDITIONAL_ONLY")
        self.assertEqual(players["Trevor Lawrence"]["points"], None)
        self.assertEqual(players["Trevor Lawrence"]["rejected_late_count"], 1)


class EvidenceAcquisitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls._handler())
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    @staticmethod
    def _handler():
        pages = {
            "/pre": (200, '<html><script type="application/ld+json">{"datePublished":"2026-12-16T14:53:26.153Z"}</script><p>QB is in concussion protocol. Backup will start if needed.</p></html>'),
            "/late": (200, '<html><script type="application/ld+json">{"datePublished":"2026-12-16T23:13:38.486Z"}</script><p>Late injury report.</p></html>'),
            "/missing": (200, "<html><p>No publication timestamp here.</p></html>"),
            "/other": (200, '<html><script>"datePublished":"2026-12-16T12:00:00Z"</script></html>'),
        }

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_GET(self):
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "https://evil.example/other")
                    self.end_headers()
                    return
                status, body = pages.get(self.path, (404, "not found"))
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        return Handler

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def test_official_page_pre_freeze_verified_with_hash(self):
        now = lambda: dt.datetime(2026, 12, 16, 16, 5, tzinfo=dt.timezone.utc)
        rec = evidence.acquire_official_page(
            self._url("/pre"), game="g", team="JAX", player="QB", status="concussion_protocol",
            freeze_at="2026-12-16T16:00:00Z", now_fn=now,
            allowed_hosts={"127.0.0.1"}, allow_insecure_loopback=True,
        )
        self.assertEqual(rec["verification"], "VERIFIED")
        self.assertIs(rec["pre_freeze"], True)
        self.assertEqual(rec["published"], "2026-12-16T14:53:26.153000Z")
        self.assertEqual(rec["sha256"], hashlib.sha256(rec["raw_text"].encode("utf-8")).hexdigest())
        self.assertGreater(rec["bytes"], 0)

    def test_official_page_post_freeze_rejected_late(self):
        rec = evidence.acquire_official_page(
            self._url("/late"), game="g", team="HOU", player="QB", status="injury_dnp",
            freeze_at="2026-12-16T16:00:00Z", now_fn=lambda: dt.datetime(2026, 12, 16, 16, 5, tzinfo=dt.timezone.utc),
            allowed_hosts={"127.0.0.1"}, allow_insecure_loopback=True,
        )
        self.assertEqual(rec["verification"], "REJECTED_LATE")
        self.assertEqual(rec["reason"], "PUBLISHED_AT_OR_AFTER_CUTOFF")
        self.assertIs(rec["pre_freeze"], False)

    def test_official_page_missing_timestamp_rejected_unverified(self):
        rec = evidence.acquire_official_page(
            self._url("/missing"), game="g", team="JAX", player="QB", status="questionable",
            freeze_at="2026-12-16T16:00:00Z", now_fn=lambda: dt.datetime(2026, 12, 16, 16, 5, tzinfo=dt.timezone.utc),
            allowed_hosts={"127.0.0.1"}, allow_insecure_loopback=True,
        )
        self.assertEqual(rec["verification"], "REJECTED_UNVERIFIED")
        self.assertEqual(rec["reason"], "TIMESTAMP_MISSING")
        self.assertIs(rec["pre_freeze"], False)

    def test_official_page_rejects_untrusted_host_and_scheme(self):
        with self.assertRaises(ab.ArchiveError) as ctx:
            evidence.acquire_official_page(
                "https://evil.example/page", game="g", team="JAX", player="QB", status="out",
                freeze_at="2026-12-16T16:00:00Z",
            )
        self.assertEqual(ctx.exception.code, "UNTRUSTED_OFFICIAL_HOST")
        with self.assertRaises(ab.ArchiveError) as ctx:
            evidence.acquire_official_page(
                self._url("/pre"), game="g", team="JAX", player="QB", status="out",
                freeze_at="2026-12-16T16:00:00Z", allowed_hosts={"127.0.0.1"},
                allow_insecure_loopback=False,
            )
        self.assertEqual(ctx.exception.code, "UNTRUSTED_OFFICIAL_URL")

    def test_official_page_rejects_cross_host_redirect(self):
        with self.assertRaises(ab.ArchiveError) as ctx:
            evidence.acquire_official_page(
                self._url("/redirect"), game="g", team="JAX", player="QB", status="out",
                freeze_at="2026-12-16T16:00:00Z", allowed_hosts={"127.0.0.1"},
                allow_insecure_loopback=True,
            )
        self.assertEqual(ctx.exception.code, "UNTRUSTED_OFFICIAL_HOST")

    def test_acquire_official_sources_collects_verified_and_rejected(self):
        out = evidence.acquire_official_sources(
            [
                {"key": "pre", "url": self._url("/pre"), "game": "g", "team": "JAX", "player": "QB", "status": "conditional_backup"},
                {"key": "late", "url": self._url("/late"), "game": "g", "team": "HOU", "player": "QB", "status": "injury_dnp"},
                {"key": "bad", "url": self._url("/missing"), "game": "g", "team": "HOU", "player": "QB", "status": "out"},
                {"key": "bogus", "url": "https://evil.example/x", "game": "g", "team": "HOU", "player": "QB", "status": "out"},
                {"key": "unknown", "url": self._url("/pre"), "game": "g", "team": "HOU", "player": "QB", "status": "not-a-status"},
            ],
            "2026-12-16T16:00:00Z",
            now_fn=lambda: dt.datetime(2026, 12, 16, 16, 5, tzinfo=dt.timezone.utc),
            allowed_hosts={"127.0.0.1"}, allow_insecure_loopback=True,
        )
        self.assertEqual(len(out["records"]), 3)
        self.assertEqual(len(out["verified_events"]), 1)
        self.assertEqual(len(out["errors"]), 2)
        statuses = {r["key"]: r["verification"] for r in out["records"]}
        self.assertEqual(statuses, {"pre": "VERIFIED", "late": "REJECTED_LATE", "bad": "REJECTED_UNVERIFIED"})

    def test_manifest_verification_accepts_and_rejects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.csv").write_bytes(b"abc")
            (root / "b.csv").write_bytes(b"defg")
            manifest = {
                "sources": [
                    {"file": "a.csv", "bytes": 3, "sha256": hashlib.sha256(b"abc").hexdigest()},
                    {"file": "b.csv", "bytes": 4, "sha256": hashlib.sha256(b"defg").hexdigest()},
                ]
            }
            path = root / "sources_manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            out = evidence.verify_sources_manifest(path, root)
            self.assertEqual(out["files_verified"], 2)
            (root / "b.csv").write_bytes(b"tampered")
            with self.assertRaises(ab.ArchiveError) as ctx:
                evidence.verify_sources_manifest(path, root)
            self.assertEqual(ctx.exception.code, "MANIFEST_MISMATCH")

    def test_nflverse_cache_manifest_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = b"raw-nflverse-bytes"
            (root / "games.csv.gz").write_bytes(raw)
            manifest = {
                "retrieved_at_utc": "2026-12-16T14:00:00.000000Z",
                "files": [{
                    "name": "games.csv.gz", "url": "https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                    "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                    "published_digest": "sha256:" + hashlib.sha256(raw).hexdigest(), "digest_match": True,
                }],
                "weather_file": None,
            }
            (root / "input_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            out = evidence.verify_nflverse_cache_manifest(root)
            self.assertEqual(out["files_verified"], 1)
            (root / "games.csv.gz").write_bytes(b"corrupt")
            with self.assertRaises(ab.ArchiveError) as ctx:
                evidence.verify_nflverse_cache_manifest(root)
            self.assertEqual(ctx.exception.code, "MANIFEST_MISMATCH")

    def test_committed_snapshot_validation_and_forbidden_key_rejection(self):
        collected = evidence.committed_staging_evidence()
        doc = collected["document"]
        out = evidence.validate_snapshot_document(doc, "2026-12-16T16:00:00Z", expected_week=15)
        self.assertEqual(out["count"], 16)
        self.assertTrue(out["valid"])
        bad = copy.deepcopy(doc)
        bad["games"][0]["spread_line"] = -3.0
        with self.assertRaises(ab.ArchiveError) as ctx:
            evidence.validate_snapshot_document(bad, "2026-12-16T16:00:00Z", expected_week=15)
        self.assertEqual(ctx.exception.code, "FORBIDDEN_OBJECT_KEY")


class LocalArchiveTests(unittest.TestCase):
    def test_deadline_boundaries_and_authoritative_clock(self):
        clock = MutableClock("2026-12-23T15:59:59Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            card = dummy_card("research-week16")
            card_text = ab.canonical_json(card)
            card_sha = ab.sha256_text(card_text)
            # Enqueue and claim before freeze; sealing before freeze is rejected.
            job, claimed = enqueue_claimed(archive, "research-week16")
            self.assertIsNotNone(claimed)
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], card_text, card_sha,
                                     FREEZE_W16, DEADLINE_W16)
            self.assertEqual(ctx.exception.code, "TOO_EARLY")
            # Inside window succeeds.
            clock.set("2026-12-23T16:05:00Z")
            receipt = archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], card_text, card_sha,
                                           FREEZE_W16, DEADLINE_W16)
            self.assertTrue(receipt["verified"])
            self.assertEqual(ab.parse_utc(receipt["sealed_at"]), clock.value)
            # A new job at the exact deadline is rejected and then expired on claim.
            clock.set("2026-12-23T16:29:59Z")
            job2, claimed2 = enqueue_claimed(archive, "research-week16-late", spec=week16_spec("research-week16-late"))
            self.assertEqual(claimed2["id"], job2["id"])
            card2 = dummy_card("research-week16-late")
            card2_text = ab.canonical_json(card2)
            card2_sha = ab.sha256_text(card2_text)
            clock.set(DEADLINE_W16)
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.archive_card(job2["id"], "worker-unit", job2["idempotency_key"], card2_text, card2_sha,
                                     FREEZE_W16, DEADLINE_W16)
            self.assertEqual(ctx.exception.code, "DEADLINE_EXCEEDED")
            self.assertIsNone(archive.claim_job("worker-after"))
            self.assertEqual(archive.get_job(job2["id"])["status"], "EXPIRED")
            # No archived row exists for the rejected job.
            self.assertEqual(archive.counts()["archive_cards"], 1)

    def test_deadline_is_checked_inside_atomic_transaction_not_before_call(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, _ = enqueue_claimed(archive, "research-week16-race")
            card = dummy_card("research-week16-race")
            card_text = ab.canonical_json(card)
            card_sha = ab.sha256_text(card_text)
            # Hold the write lock so the archive call blocks before its clock check.
            blocker = sqlite3.connect(str(Path(tmp) / "archive.sqlite3"), timeout=30.0, isolation_level=None)
            blocker.execute("BEGIN IMMEDIATE")
            result = {}

            def attempt():
                try:
                    result["receipt"] = archive.archive_card(
                        job["id"], "worker-unit", job["idempotency_key"], card_text, card_sha,
                        FREEZE_W16, DEADLINE_W16,
                    )
                except Exception as exc:
                    result["error"] = exc

            thread = threading.Thread(target=attempt)
            thread.start()
            time.sleep(0.25)
            # The caller started before the deadline, but the transaction obtains
            # its lock and reads the database clock only after this point.
            clock.set(DEADLINE_W16)
            blocker.execute("COMMIT")
            blocker.close()
            thread.join(timeout=10)
            self.assertFalse(thread.is_alive())
            self.assertIn("error", result)
            self.assertEqual(getattr(result["error"], "code", None), "DEADLINE_EXCEEDED")
            self.assertEqual(archive.counts()["archive_cards"], 0)

    def test_duplicate_enqueue_and_claim_protection(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            spec = week16_spec("research-week16")
            first = archive.enqueue_job("idem-1", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16, spec)
            again = archive.enqueue_job("idem-1", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16, spec)
            self.assertFalse(first["duplicate"])
            self.assertTrue(again["duplicate"])
            self.assertEqual(first["id"], again["id"])
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.enqueue_job("idem-2", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16, spec)
            self.assertEqual(ctx.exception.code, "DUPLICATE_CONFLICT")
            changed = dict(spec)
            changed["note"] = "changed"
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.enqueue_job("idem-1", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16, changed)
            self.assertEqual(ctx.exception.code, "DUPLICATE_CONFLICT")
            # Two workers race for one job; exactly one wins.
            results = []

            def claim(worker_id):
                results.append(archive.claim_job(worker_id, 300))

            threads = [threading.Thread(target=claim, args=(f"w{i}",)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            winners = [r for r in results if r is not None]
            self.assertEqual(len(winners), 1)

    def test_archive_duplicate_identical_and_conflict(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, _ = enqueue_claimed(archive, "research-week16")
            card = dummy_card("research-week16")
            text = ab.canonical_json(card)
            sha = ab.sha256_text(text)
            first = archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], text, sha,
                                         FREEZE_W16, DEADLINE_W16)
            # Even after the deadline, an identical retry recovers the same sealed receipt.
            clock.set("2026-12-23T17:00:00Z")
            again = archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], text, sha,
                                         FREEZE_W16, DEADLINE_W16)
            self.assertEqual(first["receipt_id"], again["receipt_id"])
            self.assertIs(again["duplicate"], True)
            self.assertEqual(archive.counts()["archive_cards"], 1)
            self.assertEqual(archive.counts()["archive_receipts"], 1)
            changed = copy.deepcopy(card)
            changed["probe"] = "conflict"
            changed_text = ab.canonical_json(changed)
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], changed_text,
                                     ab.sha256_text(changed_text), FREEZE_W16, DEADLINE_W16)
            self.assertEqual(ctx.exception.code, "DUPLICATE_CONFLICT")
            # Unique slot protection across different jobs/keys.
            clock.set("2026-12-23T16:10:00Z")
            with self.assertRaises(ab.ArchiveError):
                archive.enqueue_job("other-key", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16,
                                    week16_spec("research-week16"))

    def test_concurrent_identical_archive_calls_return_one_receipt(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, _ = enqueue_claimed(archive, "research-week16")
            card = dummy_card("research-week16")
            text = ab.canonical_json(card)
            sha = ab.sha256_text(text)
            barrier = threading.Barrier(2)
            out = []
            errors = []

            def run():
                barrier.wait()
                try:
                    out.append(archive.archive_card(job["id"], "worker-unit", job["idempotency_key"],
                                                    text, sha, FREEZE_W16, DEADLINE_W16))
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=run) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
            self.assertEqual(errors, [])
            self.assertEqual(len(out), 2)
            self.assertEqual(out[0]["receipt_id"], out[1]["receipt_id"])
            self.assertEqual(sum(1 for r in out if r.get("duplicate") is False), 1)
            self.assertEqual(sum(1 for r in out if r.get("duplicate") is True), 1)
            self.assertEqual(archive.counts()["archive_cards"], 1)
            self.assertEqual(archive.counts()["archive_receipts"], 1)

    def test_receipt_hmac_authentication_and_tamper_rejection(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, _ = enqueue_claimed(archive, "research-week16")
            card = dummy_card("research-week16")
            text = ab.canonical_json(card)
            receipt = archive.archive_card(job["id"], "worker-unit", job["idempotency_key"], text,
                                           ab.sha256_text(text), FREEZE_W16, DEADLINE_W16)
            self.assertTrue(archive.verify_receipt(receipt)["verified"])
            tampered = copy.deepcopy(receipt)
            tampered["card_sha256"] = "0" * 64
            with self.assertRaises(ab.ArchiveError) as ctx:
                ab.verify_signature(tampered, KEY, "bfo_research26-v1")
            self.assertEqual(ctx.exception.code, "RECEIPT_SIGNATURE_INVALID")
            bad_sig = copy.deepcopy(receipt)
            bad_sig["signature"] = ("0" if receipt["signature"][0] != "0" else "1") + receipt["signature"][1:]
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.verify_receipt(bad_sig)
            self.assertEqual(ctx.exception.code, "RECEIPT_SIGNATURE_INVALID")
            with self.assertRaises(ab.ArchiveError) as ctx:
                ab.verify_signature(receipt, "different-key-" + "x" * 40, "bfo_research26-v1")
            self.assertEqual(ctx.exception.code, "RECEIPT_SIGNATURE_INVALID")
            with self.assertRaises(ab.ArchiveError) as ctx:
                ab.verify_signature(receipt, KEY, "wrong-key-id")
            self.assertEqual(ctx.exception.code, "RECEIPT_KEY_ID_MISMATCH")
            # Re-sign a receipt whose sealed time is outside [freeze, deadline).
            outside_id = str(uuid.uuid4())
            sig = ab.sign_receipt(KEY, outside_id, receipt["slot"], receipt["idempotency_key"],
                                  receipt["card_sha256"], "2026-12-23T16:30:00.000000Z",
                                  receipt["deadline_at"], "bfo_research26-v1")
            outside = dict(receipt)
            outside.update({"receipt_id": outside_id, "sealed_at": "2026-12-23T16:30:00.000000Z", "signature": sig})
            with self.assertRaises(ab.ArchiveError) as ctx:
                ab.verify_signature(outside, KEY, "bfo_research26-v1")
            self.assertEqual(ctx.exception.code, "RECEIPT_OUTSIDE_DEADLINE")
            # The verified flag alone is never trusted.
            untrusted = {"verified": True}
            with self.assertRaises(ab.ArchiveError):
                ab.verify_signature(untrusted, KEY)

    def test_evidence_duplicate_and_append_only(self):
        clock = MutableClock("2026-12-23T16:10:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, _ = enqueue_claimed(archive, "research-week16")
            kwargs = dict(job_id=job["id"], evidence_key="nflverse:games", source="nflverse",
                          url="https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv.gz",
                          kind="NFLVERSE_FILE", retrieved_at="2026-12-23T16:05:00Z", published_at=None,
                          sha256="a" * 64, size_bytes=10, status="VERIFIED", pre_freeze=True, metadata={})
            first = archive.record_evidence(**kwargs)
            again = archive.record_evidence(**kwargs)
            self.assertFalse(first["duplicate"])
            self.assertTrue(again["duplicate"])
            changed = dict(kwargs, sha256="b" * 64)
            with self.assertRaises(ab.ArchiveError) as ctx:
                archive.record_evidence(**changed)
            self.assertEqual(ctx.exception.code, "DUPLICATE_CONFLICT")
            conn = sqlite3.connect(str(Path(tmp) / "archive.sqlite3"))
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE evidence SET status='REJECTED_LATE'")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM evidence")
            conn.close()


class SupabaseClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.requests = []
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls._handler())
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    @classmethod
    def _handler(cls):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def _send(self, status, obj):
                data = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                body = json.loads(raw.decode()) if raw else None
                name = self.path.rsplit("/", 1)[-1]
                cls.requests.append({"path": self.path, "name": name, "body": body, "headers": {k.lower(): v for k, v in self.headers.items()}})
                if name == "enqueue_research_job":
                    self._send(200, {"id": str(uuid.uuid4()), "slot": body.get("p_slot"), "status": "QUEUED", "duplicate": False})
                elif name == "claim_research_job":
                    self._send(200, {"id": str(uuid.uuid4()), "slot": "research-week16", "status": "CLAIMED", "spec": {"research_only": True, "wager": "NO BET"}})
                elif name == "research_server_time":
                    self._send(200, {"now": "2026-12-23T16:05:00.000000Z"})
                elif name == "record_research_evidence":
                    self._send(200, {"id": 1, "duplicate": False, "sha256": body["p_sha256"]})
                elif name == "archive_research_card":
                    self._send(500, {"message": "simulated archive failure with SUPABASE_KEY_TEST"})
                else:
                    self._send(200, {"ok": True})

        return Handler

    def _client(self, **kwargs):
        return supabase_archive.SupabaseArchive(
            f"http://127.0.0.1:{self.port}", "SUPABASE_KEY_TEST", receipt_key=KEY,
            key_id="bfo_research26-v1", **kwargs,
        )

    def test_url_and_schema_validation(self):
        with self.assertRaises(ab.ArchiveError):
            supabase_archive.SupabaseArchive("http://example.com", "SUPABASE_KEY_TEST")
        with self.assertRaises(ab.ArchiveError):
            supabase_archive.SupabaseArchive("https://example.supabase.co", "SUPABASE_KEY_TEST", schema="public")
        # receipt_key is optional for construction until receipt verification.
        client = supabase_archive.SupabaseArchive("https://example.supabase.co", "SUPABASE_KEY_TEST")
        self.assertEqual(client.schema, "bfo_research26")

    def test_rpc_headers_auth_profile_and_payload(self):
        self.requests.clear()
        client = self._client()
        job = client.enqueue_job("idem", 2026, 16, "research-week16", FREEZE_W16, DEADLINE_W16, KICKOFF_W16, week16_spec("research-week16"))
        self.assertEqual(job["slot"], "research-week16")
        claimed = client.claim_job("worker-a", 60)
        self.assertEqual(claimed["slot"], "research-week16")
        self.assertEqual(client.now(), "2026-12-23T16:05:00.000000Z")
        req = self.requests[-3]
        names = [r["name"] for r in self.requests]
        self.assertIn("enqueue_research_job", names)
        self.assertIn("claim_research_job", names)
        self.assertEqual(req["headers"].get("content-profile"), "bfo_research26")
        self.assertEqual(req["headers"].get("accept-profile"), "bfo_research26")
        self.assertEqual(req["headers"].get("apikey"), "SUPABASE_KEY_TEST")
        self.assertEqual(req["headers"].get("authorization"), "Bearer SUPABASE_KEY_TEST")
        self.assertEqual(self.requests[-1]["body"], {})
        self.assertEqual(self.requests[0]["body"]["p_freeze_at"], ab.iso_us(FREEZE_W16))
        self.assertEqual(self.requests[0]["body"]["p_deadline_at"], ab.iso_us(DEADLINE_W16))

    def test_rpc_error_redacts_service_key_and_fails_closed(self):
        self.requests.clear()
        client = self._client()
        with self.assertRaises(ab.ArchiveError) as ctx:
            client.archive_card(str(uuid.uuid4()), "worker-a", "idem", "{}", "0" * 64, FREEZE_W16, DEADLINE_W16)
        self.assertEqual(ctx.exception.code, "SUPABASE_RPC_HTTP")
        self.assertNotIn("SUPABASE_KEY_TEST", str(ctx.exception))

    def test_archive_requires_receipt_key_to_verify(self):
        client = supabase_archive.SupabaseArchive("https://example.supabase.co", "SUPABASE_KEY_TEST")
        with self.assertRaises(ab.ArchiveError) as ctx:
            client.verify_receipt({"verified": True})
        self.assertEqual(ctx.exception.code, "RECEIPT_KEY_INVALID")


class GateAndWorkerTests(unittest.TestCase):
    def _job_for_gate(self, archive, clock, slot="research-week16"):
        job, _ = enqueue_claimed(archive, slot)
        return job, dummy_card(slot)

    def test_gate_blocks_unverified_wrong_freeze_late_and_incomplete(self):
        clock = MutableClock("2026-12-23T16:05:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            archive = make_archive(Path(tmp), clock)
            job, card = self._job_for_gate(archive, clock)
            text = ab.canonical_json(card)
            sha = ab.sha256_text(text)
            base = dict(freeze=FREEZE_W16, kickoffs=[KICKOFF_W16], week=16, official_verified=True,
                        input_verified=True, card=card, card_text=text, card_sha256=sha,
                        clock=clock, archive=archive, job=job, worker_id="worker-unit",
                        idempotency_key=job["idempotency_key"], deadline=DEADLINE_W16)
            self.assertEqual(gate.publish_research(**base)["status"], "RESEARCH_ONLY")
            # Reuse a fresh archive for negative tests.
        for label, mutate, expected in [
            ("wrong_freeze", {"freeze": "2026-12-23T17:00:00Z"}, "wrong freeze"),
            ("missing_official", {"official_verified": False}, "deadline or evidence"),
            ("missing_input", {"input_verified": False}, "deadline or evidence"),
            ("wrong_week", {"week": 17}, "wrong freeze"),
            ("incomplete", {"card": dict(card, selected_count=0)}, "incomplete research card"),
            ("early_kickoff", {"kickoffs": ["2026-12-23T16:25:00Z"], "deadline": "2026-12-23T16:20:00Z"}, "invalid schedule"),
        ]:
            with tempfile.TemporaryDirectory() as tmp:
                clock2 = MutableClock("2026-12-23T16:05:00Z")
                archive2 = make_archive(Path(tmp), clock2)
                if label == "early_kickoff":
                    job2 = archive2.enqueue_job(
                        "idem-early", 2026, 16, "research-week16-early",
                        "2026-12-23T16:00:00Z", "2026-12-23T16:20:00Z", "2026-12-23T16:25:00Z",
                        week16_spec("research-week16-early"),
                    )
                    archive2.claim_job("worker-unit", 3600)
                    payload = dict(base, freeze="2026-12-23T16:00:00Z", deadline="2026-12-23T16:20:00Z",
                                   archive=archive2, clock=clock2, job=job2,
                                   idempotency_key=job2["idempotency_key"])
                else:
                    job2 = archive2.enqueue_job(
                        f"idem-{label}", 2026, 16, "research-week16",
                        FREEZE_W16, DEADLINE_W16, KICKOFF_W16, week16_spec("research-week16"),
                    )
                    archive2.claim_job("worker-unit", 3600)
                    payload = dict(base, archive=archive2, clock=clock2, job=job2,
                                   idempotency_key=job2["idempotency_key"])
                payload.update(mutate)
                if "card" in mutate:
                    payload["card_text"] = ab.canonical_json(payload["card"])
                    payload["card_sha256"] = ab.sha256_text(payload["card_text"])
                out = gate.publish_research(**payload)
                self.assertEqual(out["status"], "BLOCKED", label)
                self.assertEqual(out["reason"], expected, label)
                self.assertEqual(out["bet"], "NO BET")
        # Late clock
        with tempfile.TemporaryDirectory() as tmp:
            clock3 = MutableClock("2026-12-23T16:30:00Z")
            archive3 = make_archive(Path(tmp), clock3)
            job3 = archive3.enqueue_job("idem-late", 2026, 16, "research-week16",
                                        FREEZE_W16, DEADLINE_W16, KICKOFF_W16, week16_spec("research-week16"))
            card3 = dummy_card("research-week16")
            text3 = ab.canonical_json(card3)
            out = gate.publish_research(
                freeze=FREEZE_W16, kickoffs=[KICKOFF_W16], week=16, official_verified=True,
                input_verified=True, card=card3, card_text=text3, card_sha256=ab.sha256_text(text3),
                clock=clock3, archive=archive3, job=job3, worker_id="worker-unit",
                idempotency_key=job3["idempotency_key"], deadline=DEADLINE_W16,
            )
            self.assertEqual(out["status"], "BLOCKED")
            self.assertEqual(out["reason"], "deadline or evidence")

    def test_job_spec_scope_prevents_rehearsal_bypass_in_production(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = MutableClock("2026-12-16T16:10:00Z")
            archive = make_archive(Path(tmp), clock)
            spec = {
                "research_only": True, "wager": "NO BET", "season": 2026, "week": 15,
                "slot": "research-week15", "freeze_utc": "2026-12-16T16:00:00Z",
                "deadline_utc": "2026-12-16T16:30:00Z",
                "kickoffs": ["2026-12-18T01:15:00Z"], "slate": [{"game_id": "g", "kickoff": "2026-12-18T01:15:00Z"}],
                "evidence": {"mode": "committed_authentic_staging"},
            }
            job = archive.enqueue_job("idem-w15", 2026, 15, "research-week15",
                                      "2026-12-16T16:00:00Z", "2026-12-16T16:30:00Z",
                                      "2026-12-18T01:15:00Z", spec)
            with self.assertRaises(ab.ArchiveError) as ctx:
                worker.validate_job_spec(job, rehearsal_mode=False)
            self.assertEqual(ctx.exception.code, "WRONG_FREEZE")
            # Rehearsal mode accepts only the explicit week 15 mapping.
            spec15 = worker.validate_job_spec(job, rehearsal_mode=True)
            self.assertEqual(spec15["week"], 15)

    def test_unattended_staging_rehearsal(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = rehearsal.run_rehearsal(Path(tmp))
            self.assertTrue(log["all_checks_passed"], log["errors"])
            self.assertEqual(log["result"]["status"], "RESEARCH_ONLY")
            self.assertEqual(log["result"]["count"], 16)
            self.assertEqual(log["result"]["selected_count"], 16)
            self.assertEqual(log["result"]["blocked_count"], 0)
            self.assertEqual(log["result"]["wager"], "NO BET")
            self.assertTrue(log["checks"]["authenticated_receipt_verified"])
            self.assertTrue(log["checks"]["deadline_boundary_rejected_atomically"])
            self.assertTrue(log["checks"]["identical_archive_replay_idempotent"])
            self.assertTrue(log["checks"]["conflicting_duplicate_rejected"])
            self.assertTrue(log["checks"]["hypothetical_kept_separate"])
            self.assertTrue(log["checks"]["injury_triage_kept_separate"])
            self.assertTrue(log["checks"]["exact_engine_select_matches_recorded_week15"])
            self.assertFalse(log["live_supabase_connected"])
            self.assertFalse(log["production_changes"])
            self.assertTrue((Path(tmp) / "rehearsal.json").exists())

    def test_worker_card_identical_without_hypothetical_and_hypothetical_separate(self):
        outputs = []
        supplement_counts = []
        for label, hypothetical in (("plain", []), ("hypo", [{"game_id": "2026_15_JAX_HOU", "side": "away", "delta": -2.39}])):
            with tempfile.TemporaryDirectory() as tmp:
                clock = MutableClock("2026-12-16T16:10:00Z")
                archive = make_archive(Path(tmp), clock, name=f"{label}.sqlite3")
                config = worker.WorkerConfig(
                    worker_id=f"worker-{label}", receipt_key=KEY, rehearsal_mode=True,
                    revision="rehearsal-local", tick_hmac_key=TICK_KEY,
                )
                w = worker.ResearchWorker(archive, config)
                built = evidence.committed_staging_evidence()
                doc = built["document"]
                kicks = sorted(g["date"] for g in doc["games"])
                spec = {
                    "research_only": True, "wager": "NO BET", "season": 2026, "week": 15,
                    "slot": "research-week15", "freeze_utc": "2026-12-16T16:00:00Z",
                    "deadline_utc": "2026-12-16T16:30:00Z",
                    "kickoffs": kicks,
                    "slate": [{"game_id": g["game_id"], "home": g["home"], "away": g["away"], "kickoff": g["date"]} for g in doc["games"]],
                    "evidence": {"mode": "committed_authentic_staging", "snapshots_sha256": built["snapshots_sha256"]},
                    "hypothetical_qb_scenarios": hypothetical,
                }
                archive.enqueue_job("idem-week15", 2026, 15, "research-week15",
                                    "2026-12-16T16:00:00Z", "2026-12-16T16:30:00Z", kicks[0], spec)
                result = w.run_once()
                self.assertEqual(result["status"], "RESEARCH_ONLY", result)
                outputs.append(result["card_sha256"])
                supplement_counts.append(archive.counts()["supplements"])
        self.assertEqual(outputs[0], outputs[1])
        self.assertFalse(hypothetical == [])
        self.assertEqual(supplement_counts[1], supplement_counts[0] + 1)

    def test_scenario_guard_separate_and_rejects_invalid_or_existing_qb(self):
        game = {
            "game_id": "synthetic", "research_only": True, "wager": "NO BET",
            "adjustments": {
                "first_order": {"qb_availability": 0.0},
                "second_order": {"qb_x_opp_disruption": 0.0, "receivers_x_qb": 0.0},
            },
        }
        out = worker.run_scenario_guard(game, "home", -1.5)
        self.assertEqual(out["kind"], "HYPOTHETICAL_ONLY")
        self.assertIs(out["confirmed"], False)
        self.assertIs(out["apply_to_engine"], False)
        self.assertEqual(out["wager"], "NO BET")
        for bad_game, side, delta in [
            (game, "middle", -1.5),
            (game, "home", float("nan")),
            (dict(game, adjustments={"first_order": {"qb_availability": 0.25},
                                     "second_order": {"qb_x_opp_disruption": 0.0, "receivers_x_qb": 0.0}}), "home", -1.5),
            (dict(game, adjustments={"first_order": {}, "second_order": {}}), "home", -1.5),
            (dict(game, research_only=False), "home", -1.5),
        ]:
            with self.assertRaises(ab.ArchiveError) as ctx:
                worker.run_scenario_guard(bad_game, side, delta)
            self.assertEqual(ctx.exception.code, "HYPOTHETICAL_SCENARIO_REJECTED")

    def test_worker_http_health_and_authenticated_tick(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = MutableClock("2026-12-16T16:10:00Z")
            archive = make_archive(Path(tmp), clock)
            config = worker.WorkerConfig(
                worker_id="worker-http", receipt_key=KEY, rehearsal_mode=True,
                revision="rehearsal-http", tick_hmac_key=TICK_KEY,
            )
            w = worker.ResearchWorker(archive, config)
            built = evidence.committed_staging_evidence()
            doc = built["document"]
            kicks = sorted(g["date"] for g in doc["games"])
            spec = {
                "research_only": True, "wager": "NO BET", "season": 2026, "week": 15,
                "slot": "research-week15", "freeze_utc": "2026-12-16T16:00:00Z",
                "deadline_utc": "2026-12-16T16:30:00Z", "kickoffs": kicks,
                "slate": [{"game_id": g["game_id"], "home": g["home"], "away": g["away"], "kickoff": g["date"]} for g in doc["games"]],
                "evidence": {"mode": "committed_authentic_staging", "snapshots_sha256": built["snapshots_sha256"]},
            }
            archive.enqueue_job("idem-http", 2026, 15, "research-week15",
                                "2026-12-16T16:00:00Z", "2026-12-16T16:30:00Z", kicks[0], spec)
            server = worker.serve_worker(w, "127.0.0.1", 0, clock=clock)
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
                    health = json.loads(resp.read().decode())
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["wager"], "NO BET")
                self.assertNotIn("SUPABASE", json.dumps(health))
                self.assertNotIn(KEY, json.dumps(health))
                # Unauthenticated /tick is rejected.
                req = urllib.request.Request(f"http://127.0.0.1:{port}/tick", data=b"{}", method="POST",
                                             headers={"Content-Type": "application/json"})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 403)
                # Stale signed request is rejected.
                old_body = json.dumps({"issued": int(ab.parse_utc(clock()).timestamp()) - 1000, "nonce": "old"}).encode()
                old_sig = hmac.new(TICK_KEY.encode(), old_body, hashlib.sha256).hexdigest()
                req = urllib.request.Request(f"http://127.0.0.1:{port}/tick", data=old_body, method="POST",
                                             headers={"Content-Type": "application/json", "X-Research42-Signature": old_sig})
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=5)
                self.assertEqual(ctx.exception.code, 400)
                # Valid signed request processes the queued job.
                body = json.dumps({"issued": int(ab.parse_utc(clock()).timestamp()), "nonce": str(uuid.uuid4())}).encode()
                sig = hmac.new(TICK_KEY.encode(), body, hashlib.sha256).hexdigest()
                req = urllib.request.Request(f"http://127.0.0.1:{port}/tick", data=body, method="POST",
                                             headers={"Content-Type": "application/json", "X-Research42-Signature": sig})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    result = json.loads(resp.read().decode())
                self.assertEqual(result["status"], "RESEARCH_ONLY")
                self.assertEqual(result["bet"], "NO BET")
                self.assertEqual(result["result"]["count"], 16)
                self.assertEqual(result["result"]["selected_count"], 16)
                self.assertNotIn(KEY, json.dumps(result))
                # Second tick has no new job and returns IDLE.
                body2 = json.dumps({"issued": int(ab.parse_utc(clock()).timestamp()), "nonce": str(uuid.uuid4())}).encode()
                sig2 = hmac.new(TICK_KEY.encode(), body2, hashlib.sha256).hexdigest()
                req2 = urllib.request.Request(f"http://127.0.0.1:{port}/tick", data=body2, method="POST",
                                              headers={"Content-Type": "application/json", "X-Research42-Signature": sig2})
                with urllib.request.urlopen(req2, timeout=10) as resp:
                    result2 = json.loads(resp.read().decode())
                self.assertEqual(result2["status"], "IDLE")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)

    def test_expired_job_not_archived_by_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = MutableClock("2026-12-23T16:30:00Z")
            archive = make_archive(Path(tmp), clock)
            spec = week16_spec("research-week16")
            job = archive.enqueue_job("idem-expired", 2026, 16, "research-week16",
                                      FREEZE_W16, DEADLINE_W16, KICKOFF_W16, spec)
            config = worker.WorkerConfig(worker_id="worker-exp", receipt_key=KEY, rehearsal_mode=False,
                                         revision="test", tick_hmac_key=TICK_KEY)
            w = worker.ResearchWorker(archive, config)
            result = w.run_once()
            self.assertEqual(result["status"], "IDLE")
            self.assertEqual(archive.get_job(job["id"])["status"], "EXPIRED")
            self.assertEqual(archive.counts()["archive_cards"], 0)


class MigrationAndDeploymentTests(unittest.TestCase):
    def test_migration_files_restricted_atomic_and_no_embedded_secrets(self):
        m1 = (PKG / "migrations" / "001_bfo_research26_schema.sql").read_text()
        m2 = (PKG / "migrations" / "002_bfo_research26_functions.sql").read_text()
        m3 = (PKG / "migrations" / "003_bfo_research26_smoke_test.sql").read_text()
        for needle in (
            "create schema if not exists bfo_research26",
            "enable row level security",
            "revoke all on schema bfo_research26 from public",
            "revoke all on schema bfo_research26 from anon",
            "revoke all on schema bfo_research26 from authenticated",
            "forbid_mutation",
            "unique (season, week, slot)",
            "unique (job_id, evidence_key)",
            "sealed_at >= freeze_at",
            "sealed_at < deadline_at",
            "check (status <> 'VERIFIED' or pre_freeze)",
        ):
            self.assertIn(needle, m1)
        for needle in (
            "clock_timestamp()",
            "for update",
            "skip locked",
            "DEADLINE_EXCEEDED",
            "TOO_EARLY",
            "DUPLICATE_CONFLICT",
            "extensions.hmac",
            "vault.decrypted_secrets",
            "bfo_research26_receipt_key",
            "bfo_research26.receipt.v1",
            "grant execute on function",
            "to service_role",
            "pg_advisory_xact_lock",
            "CARD_HASH_MISMATCH",
        ):
            self.assertIn(needle, m2)
        self.assertIn("rollback;", m3.lower())
        combined = m1 + m2 + m3
        for pattern in (
            r"ghp_[A-Za-z0-9]{20,}",
            r"github_pat_[A-Za-z0-9_]{20,}",
            r"sk-[A-Za-z0-9]{20,}",
            r"AKIA[0-9A-Z]{16}",
            r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        ):
            self.assertIsNone(re.search(pattern, combined))
        self.assertNotIn("grant execute on function bfo_research26.enqueue_research_job(text, integer, integer, text, timestamptz, timestamptz, timestamptz, jsonb) to anon", m2)
        # No migration writes to production tables.
        for production in ("nfl_stage.", "public.", "auth.users", "data/nfl-"):
            self.assertNotIn(production, combined)

    def test_render_config_is_free_private_and_not_auto_deployed(self):
        render = (PKG / "render.yaml").read_text()
        self.assertIn("type: web", render)
        self.assertIn("runtime: docker", render)
        self.assertIn("plan: free", render)
        self.assertIn("healthCheckPath: /health", render)
        self.assertIn("autoDeploy: false", render)
        self.assertIn("SUPABASE_URL", render)
        self.assertIn("sync: false", render)
        self.assertIn("RESEARCH42_RECEIPT_KEY", render)
        self.assertIn("RESEARCH42_WORKER_HMAC", render)
        self.assertNotIn("plan: starter", render)
        self.assertNotIn("type: worker", render)
        self.assertNotIn("type: cron", render)
        dockerfile = (PKG / "Dockerfile").read_text()
        self.assertIn("FROM python:3.12-slim", dockerfile)
        self.assertIn("nodejs", dockerfile)
        self.assertIn("USER research42", dockerfile)
        self.assertIn("research/unified-nfl-4.2/worker.py", dockerfile)

    def test_dependency_locks_and_manifest_hashes(self):
        req_txt = (PKG / "requirements.txt").read_text().lower()
        req_lock = (PKG / "requirements.lock").read_text().lower()
        self.assertIn("standard library only", req_txt)
        self.assertIn("standard library only", req_lock)
        pkg = json.loads((PKG / "package.json").read_text())
        lock = json.loads((PKG / "package-lock.json").read_text())
        self.assertEqual(pkg.get("dependencies"), {})
        self.assertGreaterEqual(lock.get("lockfileVersion", 0), 3)
        self.assertEqual(lock["packages"][""].get("dependencies", {}), {})
        deps = json.loads((PKG / "dependencies.json").read_text())
        self.assertEqual(deps["source_commits"]["injury_intelligence_1_1"], "18a013a3eac0b1cf87f32ccdebf817a5504e716c")
        self.assertEqual(deps["source_commits"]["unified_research_4_0"], "d2a3e400a928c6cb05db85c8e2668021c55c1d4c")
        self.assertIs(deps["research_only"], True)
        self.assertEqual(deps["wager"], "NO BET")
        self.assertIs(deps["paid_services_used"], False)
        self.assertIs(deps["production_deployed"], False)
        for entry in deps["files"]:
            path = ROOT / entry["path"]
            self.assertTrue(path.exists(), entry["path"])
            self.assertEqual(ab.sha256_file(path), entry["sha256"], entry["path"])
            self.assertEqual(path.stat().st_size, entry["bytes"], entry["path"])


if __name__ == "__main__":
    unittest.main()
