#!/usr/bin/env python3
"""Research 4.7 integration and 4.5/4.6 compatibility tests (local only)."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE46 = PKG.parent / "unified-nfl-4.6"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_text  # noqa: E402
import evidence as evidence45  # noqa: E402
from local_archive import LocalArchive  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
import prefreeze  # noqa: E402
from archive47 import GuardedArchive47, LocalArchive47, SupabaseArchive47  # noqa: E402
from helpers47 import (  # noqa: E402
    BASE_URL,
    JWT_SECRET,
    MutableClock,
    PUBLISHABLE_KEY,
    CaptureTransport,
    mint_jwt,
    sha256_bytes,
)
from source_auth import SourceAuthenticator  # noqa: E402
import worker as worker45  # noqa: E402
from worker import ResearchWorker as ResearchWorker45, WorkerConfig, validate_job_spec  # noqa: E402
import worker47  # noqa: E402
from worker47 import ResearchWorker47, build_archive47, config47_from_env  # noqa: E402


class PreservationAndCompatibilityTests(unittest.TestCase):
    def test_runtime_pins_still_verify(self):
        pins = verify_runtime_pins()
        self.assertTrue(pins["verified"])
        self.assertEqual(pins["wager"], "NO BET")

    def test_4_5_and_4_6_files_are_unchanged_on_branch(self):
        repo = PKG.parents[1]
        proc = subprocess.run(
            ["git", "-C", str(repo), "diff", "--name-only", "HEAD", "--",
             "research/unified-nfl-4.5", "research/unified-nfl-4.6"],
            capture_output=True, text=True, timeout=30,
        )
        if proc.returncode != 0:
            self.skipTest("git metadata unavailable")
        self.assertEqual(proc.stdout.strip(), "")
        m006 = (BASE46 / "migrations" / "006_fail_closed_guards.sql").read_text(encoding="utf-8")
        for name in ("guard46_job", "guard46_evidence", "guard46_card"):
            self.assertIn(name, m006)
        rollback = (BASE46 / "tests" / "rollback_regression.sql").read_text(encoding="utf-8")
        self.assertIn("if n<>19 then raise exception", rollback)

    def test_4_7_migration_007_is_additive_and_keeps_guard46(self):
        sql = (PKG / "migrations" / "007_research47_source_auth.sql").read_text(encoding="utf-8")
        destructive = re.compile(
            r"(?im)^\s*(drop\s+table|drop\s+schema|drop\s+column|truncate\b|delete\s+from\b|"
            r"alter\s+table\s+\S+\s+drop\s+column|drop\s+trigger\s+guard46|drop\s+function\s+bfo_research26\.guard46)"
        )
        self.assertIsNone(destructive.search(sql))
        self.assertNotIn("drop trigger if exists guard46", sql)
        self.assertIn("guard47_evidence", sql)
        self.assertIn("guard47_card", sql)
        self.assertIn("get_research_evidence", sql)
        self.assertIn("example.invalid", sql) if "example.invalid" in sql else None
        self.assertNotIn("example.invalid", sql)

    def test_4_6_and_4_7_migrations_do_not_grant_broad_roles(self):
        for path in (BASE45 / "migrations" / "004_bfo_research26_restricted_roles.sql",
                     PKG / "migrations" / "007_research47_source_auth.sql"):
            text = path.read_text(encoding="utf-8")
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith("grant ") and ("service_role" in stripped or "anon" in stripped or "authenticated" in stripped):
                    self.fail(f"broad-role grant in {path.name}: {line}")


class WorkerCompatibilityTests(unittest.TestCase):
    def test_env_names_and_build_archive_47(self):
        saved = dict(os.environ)
        try:
            for name in ("RESEARCH45_WORKER_KEY", "RESEARCH45_ENQUEUER_KEY", "SUPABASE_SERVICE_ROLE_KEY",
                         "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_URL", "RESEARCH47_PROSPECTIVE_MODE"):
                os.environ.pop(name, None)
            worker_key = mint_jwt("bfo_research_worker")
            enqueuer_key = mint_jwt("bfo_research_enqueuer")
            os.environ["SUPABASE_URL"] = BASE_URL
            cfg = WorkerConfig(worker_id="compat", receipt_key="r" * 40)
            # Old broad key is never accepted.
            os.environ["RESEARCH45_WORKER_KEY"] = mint_jwt("service_role")
            os.environ["SUPABASE_PUBLISHABLE_KEY"] = PUBLISHABLE_KEY
            with self.assertRaises(ArchiveError):
                build_archive47(cfg)
            os.environ["RESEARCH45_WORKER_KEY"] = worker_key
            for bad in (mint_jwt("anon"), mint_jwt("service_role"), mint_jwt("authenticated"),
                        "sb_secret_abcdef1234567890", worker_key):
                os.environ["SUPABASE_PUBLISHABLE_KEY"] = bad
                with self.assertRaises(ArchiveError):
                    build_archive47(cfg)
            os.environ["SUPABASE_PUBLISHABLE_KEY"] = PUBLISHABLE_KEY
            os.environ["RESEARCH45_ENQUEUER_KEY"] = enqueuer_key
            archive = build_archive47(cfg)
            self.assertIsInstance(archive, GuardedArchive47)
            self.assertIsInstance(archive.backend, SupabaseArchive47)
            self.assertEqual(archive.backend.worker_role, "bfo_research_worker")
            self.assertEqual(archive.backend.enqueuer_role, "bfo_research_enqueuer")
            # Default prospective mode: on for production, off for the segregated staging service.
            self.assertTrue(worker47.prospective_enabled(False, {}))
            self.assertFalse(worker47.prospective_enabled(True, {}))
            self.assertTrue(worker47.prospective_enabled(True, {"RESEARCH47_PROSPECTIVE_MODE": "1"}))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_rehearsal_env_compatibility(self):
        saved = dict(os.environ)
        try:
            for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                         "RESEARCH44_STAGING_MODE", "RESEARCH47_PROSPECTIVE_MODE"):
                os.environ.pop(name, None)
            with tempfile.TemporaryDirectory() as tmp:
                os.environ.update({
                    "RESEARCH42_REHEARSAL_MODE": "1",
                    "RESEARCH42_LOCAL_DB": str(Path(tmp) / "rehearsal.sqlite3"),
                    "RESEARCH42_RECEIPT_KEY": "r" * 40,
                    "RESEARCH42_RECEIPT_KEY_ID": "bfo_research26-v1",
                    "RESEARCH42_WORKER_ID": "rehearsal-worker",
                    "RESEARCH42_WORKER_HMAC": "t" * 40,
                    "RESEARCH42_POLL_SECONDS": "30",
                    "RESEARCH42_LEASE_SECONDS": "300",
                    "RESEARCH42_MAX_JOBS_PER_TICK": "1",
                    "RESEARCH42_LIVE_ACQUISITION": "0",
                })
                cfg, prospective = config47_from_env()
                self.assertTrue(prospective)
                self.assertEqual(cfg.worker_id, "rehearsal-worker")
                self.assertEqual(cfg.tick_hmac_key, "t" * 40)
                archive = build_archive47(cfg, prospective)
                self.assertIsInstance(archive, GuardedArchive47)
                self.assertIsInstance(archive.backend, LocalArchive47)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_render_env_names_match_4_5_render_yaml(self):
        text = (BASE45 / "render.yaml").read_text(encoding="utf-8")
        for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                     "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC", "RESEARCH44_STAGING_MODE",
                     "RESEARCH42_SCHEMA", "RESEARCH42_RECEIPT_KEY_ID"):
            self.assertIn(name, text)
            self.assertIn(name, (PKG / "worker47.py").read_text(encoding="utf-8") + (BASE45 / "worker.py").read_text(encoding="utf-8"))
        # 4.7 keeps the exact 4.5 worker env names by calling config_from_env.
        self.assertIn("worker45.config_from_env()", (PKG / "worker47.py").read_text(encoding="utf-8"))


class StagingWorkerCompatibilityTests(unittest.TestCase):
    def _staging_spec(self, freeze, deadline, kickoff, built):
        games = built["document"]["games"]
        slate = [
            {"game_id": g["game_id"], "home": g.get("home"), "away": g.get("away"), "kickoff": iso_us(kickoff)}
            for g in games
        ]
        return {
            "analysis": "staging-only test", "research_only": True, "wager": "NO BET", "bet": "NO BET",
            "season": 2026, "week": 15, "slot": "staging-test-w15", "staging_only": True,
            "freeze_utc": iso_us(freeze), "deadline_utc": iso_us(deadline),
            "kickoffs": [iso_us(kickoff) for _ in games], "slate": slate,
            "evidence": {"mode": "committed_authentic_staging", "snapshots_sha256": built["snapshots_sha256"]},
            "hypothetical_qb_scenarios": [{"game_id": "2026_15_JAX_HOU", "side": "away", "delta": -2.39}],
        }

    def test_4_5_worker_runs_unchanged_on_4_7_local_archive_adapter(self):
        built = evidence45.committed_staging_evidence()
        clock = MutableClock("2026-12-18T12:00:00Z")
        key = "staging-only-test-key-00000000000000000000000000000000"
        with tempfile.TemporaryDirectory() as tmp:
            archive = LocalArchive47(Path(tmp) / "staging.sqlite3", key, clock=clock)
            freeze = parse_utc(clock()) - dt.timedelta(seconds=5)
            deadline = freeze + dt.timedelta(minutes=30)
            kickoff = freeze + dt.timedelta(hours=2)
            spec = self._staging_spec(freeze, deadline, kickoff, built)
            archive.enqueue_job("staging-test-1", 2026, 15, "staging-test-w15", freeze, deadline, kickoff, spec)
            config = WorkerConfig(worker_id="staging-test-worker", receipt_key=key,
                                  staging_mode=True, revision="test")
            result = ResearchWorker45(archive, config).run_once()
            self.assertEqual(result["status"], "RESEARCH_ONLY", result.get("reason"))
            self.assertTrue(result["staging_only"])
            self.assertEqual(result["count"], 16)
            self.assertTrue(archive.verify_receipt(result["receipt"])["verified"])
            self.assertEqual(archive.get_job(result["job_id"] if "job_id" in result else archive.get_job(result["receipt"]["job_id"])["id"])["status"], "ARCHIVED")

    def test_4_7_worker_keeps_week15_staging_envelope_segregated(self):
        built = evidence45.committed_staging_evidence()
        clock = MutableClock("2026-12-18T12:00:00Z")
        key = "staging-only-test-key-00000000000000000000000000000000"
        with tempfile.TemporaryDirectory() as tmp:
            backend = LocalArchive47(Path(tmp) / "staging.sqlite3", key, clock=clock)
            freeze = parse_utc(clock()) - dt.timedelta(seconds=5)
            deadline = freeze + dt.timedelta(minutes=30)
            kickoff = freeze + dt.timedelta(hours=2)
            spec = self._staging_spec(freeze, deadline, kickoff, built)
            job = backend.enqueue_job("staging-test-2", 2026, 15, "staging-test-w15",
                                      freeze, deadline, kickoff, spec)
            archive = GuardedArchive47(backend, now_fn=clock, prospective=False, enforce_card_gate=False)
            config = WorkerConfig(worker_id="staging-test-worker-47", receipt_key=key,
                                  staging_mode=True, revision="test")
            result = ResearchWorker47(archive, config, clock=clock).run_once()
            self.assertEqual(result["status"], "RESEARCH_ONLY", result.get("reason"))
            self.assertTrue(result["staging_only"])
            self.assertEqual(result["job_id"], job["id"])
            self.assertTrue(backend.verify_receipt(result["receipt"])["verified"])
            self.assertEqual(backend.get_job(job["id"])["status"], "ARCHIVED")

    def test_signed_tick_over_http_processes_staging_job_and_health(self):
        built = evidence45.committed_staging_evidence()
        clock = MutableClock("2026-12-18T12:00:00Z")
        key = "staging-only-test-key-00000000000000000000000000000000"
        tick_key = "unit-test-only-tick-key-0123456789abcdef0123456789abcdef"
        with tempfile.TemporaryDirectory() as tmp:
            backend = LocalArchive47(Path(tmp) / "staging.sqlite3", key, clock=clock)
            freeze = parse_utc(clock()) - dt.timedelta(seconds=5)
            deadline = freeze + dt.timedelta(minutes=30)
            kickoff = freeze + dt.timedelta(hours=2)
            spec = self._staging_spec(freeze, deadline, kickoff, built)
            job = backend.enqueue_job("staging-test-3", 2026, 15, "staging-test-w15",
                                      freeze, deadline, kickoff, spec)
            archive = GuardedArchive47(backend, now_fn=clock, prospective=False, enforce_card_gate=False)
            config = WorkerConfig(worker_id="http-staging-worker", receipt_key=key,
                                  staging_mode=True, revision="test", tick_hmac_key=tick_key)
            worker = ResearchWorker47(archive, config, clock=clock)
            server = worker47.serve_worker(worker, "127.0.0.1", 0, clock=clock)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_address[1]}"
                with urllib.request.urlopen(base + "/health", timeout=10) as resp:
                    health = json.loads(resp.read())
                self.assertEqual(health["status"], "ok")
                self.assertTrue(health["staging_mode"])
                raw = json.dumps({"issued": int(clock().timestamp()), "nonce": "n-1"},
                                 separators=(",", ":")).encode()
                sig = hmac.new(tick_key.encode(), raw, hashlib.sha256).hexdigest()
                req = urllib.request.Request(
                    base + "/tick", data=raw, method="POST",
                    headers={"Content-Type": "application/json", "X-Research42-Signature": sig},
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    reply = json.loads(resp.read())
                self.assertEqual(reply["status"], "RESEARCH_ONLY", reply)
                self.assertEqual(reply["result"]["job_id"], job["id"])
                self.assertEqual(backend.get_job(job["id"])["status"], "ARCHIVED")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_validate_job_spec_still_rejects_unapproved_freeze(self):
        built = evidence45.committed_staging_evidence()
        freeze = parse_utc("2026-12-18T12:00:00Z")
        deadline = freeze + dt.timedelta(minutes=30)
        kickoff = freeze + dt.timedelta(hours=2)
        spec = self._staging_spec(freeze, deadline, kickoff, built)
        job = {"season": 2026, "week": 15, "slot": "staging-test-w15", "spec": spec,
               "freeze_at": iso_us(freeze), "deadline_at": iso_us(deadline), "earliest_kickoff_at": iso_us(kickoff)}
        with self.assertRaises(Exception) as ctx:
            validate_job_spec(job, rehearsal_mode=False, staging_mode=False)
        self.assertIn("WRONG_FREEZE", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
