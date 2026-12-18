#!/usr/bin/env python3
"""Focused tests for Unified NFL Research 4.4 infrastructure repairs."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
for p in (str(PKG),):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import canonical_json, iso_us, parse_utc  # noqa: E402
from evidence import committed_staging_evidence  # noqa: E402
from local_archive import LocalArchive  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
from worker import ResearchWorker, WorkerConfig, validate_job_spec  # noqa: E402


class MutableClock:
    def __init__(self, start: str):
        self.value = parse_utc(start)

    def __call__(self):
        return self.value


class MigrationRepairTests(unittest.TestCase):
    def test_migration_files_include_compatibility_repairs(self):
        m1 = (PKG / "migrations" / "001_bfo_research26_schema.sql").read_text(encoding="utf-8")
        m2 = (PKG / "migrations" / "002_bfo_research26_functions.sql").read_text(encoding="utf-8")
        m3 = (PKG / "migrations" / "003_bfo_research26_smoke_test.sql").read_text(encoding="utf-8")
        self.assertIn("hmac_sha256_hex", m1)
        self.assertIn("proargtypes[0] = 'bytea'::regtype", m1)
        self.assertIn("create table if not exists bfo_research26.runtime_config", m1)
        self.assertIn("bfo_research26.receipt_key_value()", m2)
        self.assertIn("bfo_research26.hmac_sha256_hex(v_msg, v_key)", m2)
        self.assertNotIn("extensions.hmac(", m2)
        self.assertIn("claim_research_job_by_id", m2)
        self.assertIn("staging_selfcheck", m2)
        self.assertIn("'duplicate', true", m2)
        self.assertIn("v_job.claimed_by is distinct from p_worker_id", m2)
        self.assertIn("claim_research_job_by_id", m3)
        self.assertIn("receipt_key_value()", m3)


class PreservationTests(unittest.TestCase):
    def test_runtime_pins_still_verify(self):
        pins = verify_runtime_pins()
        self.assertTrue(pins["verified"])
        self.assertEqual(pins["wager"], "NO BET")


class StagingWorkerTests(unittest.TestCase):
    def _spec(self, freeze, deadline, kickoff, built):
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

    def test_staging_worker_end_to_end_with_local_archive(self):
        built = committed_staging_evidence()
        clock = MutableClock("2026-12-18T12:00:00Z")
        key = "staging-only-test-key-00000000000000000000000000000000"
        with tempfile.TemporaryDirectory() as tmp:
            archive = LocalArchive(Path(tmp) / "staging.sqlite3", key, clock=clock)
            freeze = parse_utc(clock()) - dt.timedelta(seconds=5)
            deadline = freeze + dt.timedelta(minutes=30)
            kickoff = freeze + dt.timedelta(hours=2)
            spec = self._spec(freeze, deadline, kickoff, built)
            job = archive.enqueue_job("staging-test-1", 2026, 15, "staging-test-w15", freeze, deadline, kickoff, spec)
            config = WorkerConfig(worker_id="staging-test-worker", receipt_key=key,
                                  staging_mode=True, revision="test")
            result = ResearchWorker(archive, config).run_once()
            self.assertEqual(result["status"], "RESEARCH_ONLY", result.get("reason"))
            self.assertTrue(result["research_only"])
            self.assertEqual(result["wager"], "NO BET")
            self.assertTrue(result["staging_only"])
            self.assertEqual(result["count"], 16)
            self.assertEqual(result["selected_count"], 16)
            self.assertEqual(result["blocked_count"], 0)
            self.assertTrue(archive.verify_receipt(result["receipt"])["verified"])
            jax = next(g for g in result["selected_winners"] if g["game_id"] == "2026_15_JAX_HOU")
            self.assertEqual(jax["selected_winner"], "JAX")
            self.assertTrue(result["injury_triage_separate"])
            self.assertEqual(result["hypothetical_qb_scenarios_separate"], 1)
            self.assertEqual(archive.get_job(job["id"])["status"], "ARCHIVED")
            card_row = archive.export_receipt(job["id"])
            self.assertEqual(card_row["receipt_id"], result["receipt"]["receipt_id"])

    def test_production_mode_still_rejects_unapproved_freeze(self):
        built = committed_staging_evidence()
        freeze = parse_utc("2026-12-18T12:00:00Z")
        deadline = freeze + dt.timedelta(minutes=30)
        kickoff = freeze + dt.timedelta(hours=2)
        spec = self._spec(freeze, deadline, kickoff, built)
        job = {"season": 2026, "week": 15, "slot": "staging-test-w15", "spec": spec,
               "freeze_at": iso_us(freeze), "deadline_at": iso_us(deadline), "earliest_kickoff_at": iso_us(kickoff)}
        with self.assertRaises(Exception) as ctx:
            validate_job_spec(job, rehearsal_mode=False, staging_mode=False)
        self.assertIn("WRONG_FREEZE", str(ctx.exception))


class LiveHarnessBlockedTests(unittest.TestCase):
    def test_preflight_writes_blocked_evidence_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items()
                   if k not in ("SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY", "RESEARCH42_RECEIPT_KEY",
                                "RESEARCH44_RECEIPT_KEY", "SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF",
                                "SUPABASE_DB_URL", "RESEARCH42_WORKER_HMAC", "RENDER_STAGING_URL")}
            env["PATH"] = os.environ.get("PATH", "")
            proc = subprocess.run([sys.executable, str(PKG / "live_staging.py"), "run-all", "--log-dir", tmp],
                                  env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            files = sorted(Path(tmp).glob("live_staging_*.json"))
            self.assertTrue(files)
            report = json.loads(files[0].read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "BLOCKED")
            self.assertFalse(report["live_staging_ran"])
            self.assertIn("SUPABASE_URL", [b["env"] for b in report["blockers"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
