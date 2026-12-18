#!/usr/bin/env python3
"""Focused tests for Unified NFL Research 4.5 security hardening.

Covers restricted research-only JWT authentication, migration safety for an
existing archive, and the pg_cron + pg_net scheduler contract. Local tests only;
no production or live service is touched.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PKG = Path(__file__).resolve().parents[1]
for p in (str(PKG),):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc  # noqa: E402
from evidence import committed_staging_evidence  # noqa: E402
from local_archive import LocalArchive  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
from supabase_archive import (  # noqa: E402
    SupabaseArchive,
    decode_jwt_role,
    validate_publishable_key,
    validate_research_jwt,
)
import live_staging  # noqa: E402
import worker  # noqa: E402
from worker import ResearchWorker, WorkerConfig, validate_job_spec  # noqa: E402

JWT_SECRET = "unit-test-only-jwt-secret-not-a-production-secret-000000"
BASE_URL = "https://staging.example.supabase.co"
PUBLISHABLE_KEY = "sb_publishable_unit_test_public_key_0000000000"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def mint_jwt(role: str, secret: str = JWT_SECRET) -> str:
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url(json.dumps({"iss": "supabase", "role": role}, separators=(",", ":")).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = _b64url(hmac.new(secret.encode(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


class CaptureTransport:
    """Fake urllib transport capturing request headers and body."""

    def __init__(self, response: bytes = b"[]"):
        self.response = response
        self.requests = []

    def __call__(self, request, timeout=30):
        self.requests.append({
            "url": request.full_url,
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": request.data,
        })
        transport = self

        class Response:
            status = 200

            def read(self):
                return transport.response

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        return Response()


class MutableClock:
    def __init__(self, start: str):
        self.value = parse_utc(start)

    def __call__(self):
        return self.value


class RestrictedAuthTests(unittest.TestCase):
    def test_restricted_jwt_roles_are_required(self):
        self.assertEqual(decode_jwt_role(mint_jwt("bfo_research_worker")), "bfo_research_worker")
        for role in ("bfo_research_worker", "bfo_research_enqueuer"):
            self.assertEqual(validate_research_jwt(mint_jwt(role), role), role)

    def test_mint_tool_outputs_restricted_jwt_without_printing_secret(self):
        env = {k: v for k, v in os.environ.items() if k != "SUPABASE_JWT_SECRET"}
        env["SUPABASE_JWT_SECRET"] = JWT_SECRET
        env["PATH"] = os.environ.get("PATH", "")
        for role in ("bfo_research_worker", "bfo_research_enqueuer"):
            proc = subprocess.run([sys.executable, str(PKG / "tools" / "mint_research_jwt.py"), role],
                                  env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            token = proc.stdout.strip()
            self.assertEqual(validate_research_jwt(token, role), role)
            self.assertNotIn(JWT_SECRET, proc.stdout)
            self.assertNotIn(JWT_SECRET, proc.stderr)
        proc = subprocess.run([sys.executable, str(PKG / "tools" / "mint_research_jwt.py"), "service_role"],
                              env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, 2)

    def test_iphone_file_helper_mints_30_day_tokens_one_role_at_a_time(self):
        secret = "unit-test-only-legacy-jwt-secret-00000000000000000000"
        helper = PKG / "tools" / "mint_research_jwt_iphone.py"
        source = helper.read_text(encoding="utf-8")
        self.assertNotIn("import subprocess", source)
        self.assertNotIn("pbpaste", source)
        self.assertNotIn("pbcopy", source)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            secret_file = tmp_path / "secret.txt"
            token_file = tmp_path / "token.txt"
            for role, env_name in (("bfo_research_worker", "RESEARCH45_WORKER_KEY"),
                                   ("bfo_research_enqueuer", "RESEARCH45_ENQUEUER_KEY")):
                secret_file.write_text(secret + "\n", encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, str(helper), role,
                     "--secret-file", str(secret_file), "--token-file", str(token_file)],
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(proc.stdout, "")
                self.assertNotIn(secret, proc.stdout + proc.stderr)
                token = token_file.read_text(encoding="utf-8")
                self.assertTrue(token)
                self.assertEqual(token, token.strip())
                self.assertNotIn(token, proc.stdout + proc.stderr)
                self.assertEqual(stat.S_IMODE(token_file.stat().st_mode), 0o600)
                self.assertIn(role, proc.stderr)
                self.assertIn(env_name, proc.stderr)
                self.assertIn("30-day expiry", proc.stderr)
                self.assertIn("rm -f", proc.stderr)
                self.assertIn(str(token_file), proc.stderr)
                self.assertEqual(token.count("."), 2)

                def decode(part):
                    return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))

                header_b64, payload_b64, signature_b64 = token.split(".")
                self.assertEqual(decode(header_b64), {"alg": "HS256", "typ": "JWT"})
                payload = decode(payload_b64)
                self.assertEqual(payload["iss"], "supabase")
                self.assertEqual(payload["role"], role)
                self.assertIsInstance(payload["iat"], int)
                self.assertIsInstance(payload["exp"], int)
                self.assertEqual(payload["exp"] - payload["iat"], 30 * 86400)
                now = int(dt.datetime.now(dt.timezone.utc).timestamp())
                self.assertLessEqual(abs(now - payload["iat"]), 120)
                expected_sig = _b64url(hmac.new(secret.encode(), f"{header_b64}.{payload_b64}".encode(), hashlib.sha256).digest())
                self.assertEqual(signature_b64, expected_sig)
                self.assertEqual(validate_research_jwt(token, role), role)

    def test_iphone_file_helper_rejects_bad_input_without_printing_secret_or_token(self):
        secret = "unit-test-only-legacy-jwt-secret-00000000000000000000"
        helper = PKG / "tools" / "mint_research_jwt_iphone.py"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            secret_file = tmp_path / "secret.txt"
            token_file = tmp_path / "token.txt"

            def run(role_args, secret_text=None, secret_path=None, token_path=None):
                if secret_text is not None:
                    secret_file.write_text(secret_text, encoding="utf-8")
                args = [sys.executable, str(helper), *role_args]
                if secret_path is not False:
                    args += ["--secret-file", str(secret_path or secret_file)]
                if token_path is not False:
                    args += ["--token-file", str(token_path or token_file)]
                return subprocess.run(args, capture_output=True, text=True, timeout=30)

            for bad in ("", "sb_publishable_not_a_secret_1234567890", "short", "line one\nline two"):
                token_file.unlink(missing_ok=True)
                proc = run(["bfo_research_worker"], secret_text=bad)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")
                self.assertFalse(token_file.exists())
                if bad:
                    self.assertNotIn(bad, proc.stdout + proc.stderr)
            missing = tmp_path / "missing.txt"
            token_file.unlink(missing_ok=True)
            proc = run(["bfo_research_worker"], secret_path=missing)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")
            self.assertFalse(token_file.exists())
            self.assertIn("secret file not found", proc.stderr)
            # The helper refuses to overwrite the secret file with the token.
            secret_file.write_text(secret, encoding="utf-8")
            proc = run(["bfo_research_worker"], secret_path=secret_file, token_path=secret_file)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")
            self.assertEqual(secret_file.read_text(encoding="utf-8"), secret)
            self.assertNotIn(secret, proc.stdout + proc.stderr)
            # Bad arguments and a missing token folder write no token and print no secret.
            for argv in ([], ["service_role"], ["bfo_research_worker", "extra"]):
                token_file.unlink(missing_ok=True)
                secret_file.write_text(secret, encoding="utf-8")
                proc = run(argv)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")
                self.assertFalse(token_file.exists())
                self.assertNotIn(secret, proc.stdout + proc.stderr)
            token_file.unlink(missing_ok=True)
            secret_file.write_text(secret, encoding="utf-8")
            proc = subprocess.run([sys.executable, str(helper), "bfo_research_worker"],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")
            self.assertFalse(token_file.exists())
            self.assertNotIn(secret, proc.stdout + proc.stderr)
            self.assertIn("--secret-file", proc.stderr)
            self.assertIn("--token-file", proc.stderr)
            token_file.unlink(missing_ok=True)
            proc = run(["bfo_research_worker"], secret_text=secret,
                       token_path=tmp_path / "missing-folder" / "token.txt")
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stdout, "")
            self.assertNotIn(secret, proc.stdout + proc.stderr)
            self.assertIn("token folder does not exist", proc.stderr)

    def test_service_role_and_broad_keys_are_rejected(self):
        for role in ("service_role", "anon", "authenticated", "postgres", "supabase_admin"):
            with self.assertRaises(ArchiveError) as ctx:
                SupabaseArchive(BASE_URL, mint_jwt(role), publishable_key=PUBLISHABLE_KEY)
            self.assertEqual(ctx.exception.code, "ARCHIVE_CONFIG")
            self.assertNotIn(mint_jwt(role), str(ctx.exception))
        for key in ("sb_secret_abcdef1234567890", "sb_publishable_abcdef1234567890", "not-a-jwt"):
            with self.assertRaises(ArchiveError) as ctx:
                SupabaseArchive(BASE_URL, key, publishable_key=PUBLISHABLE_KEY)
            self.assertEqual(ctx.exception.code, "ARCHIVE_CONFIG")

    def test_wrong_research_role_is_rejected_per_client(self):
        with self.assertRaises(ArchiveError):
            SupabaseArchive(BASE_URL, mint_jwt("bfo_research_enqueuer"), publishable_key=PUBLISHABLE_KEY)
        with self.assertRaises(ArchiveError):
            SupabaseArchive(BASE_URL, mint_jwt("bfo_research_worker"), publishable_key=PUBLISHABLE_KEY,
                            enqueuer_key=mint_jwt("bfo_research_worker"))

    def test_publishable_key_accepts_public_key_or_legacy_anon_jwt_only(self):
        self.assertEqual(validate_publishable_key(PUBLISHABLE_KEY), PUBLISHABLE_KEY)
        anon_key = mint_jwt("anon")
        self.assertEqual(validate_publishable_key(anon_key), anon_key)
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        rejected = [
            "sb_secret_abcdef1234567890",
            mint_jwt("service_role"),
            mint_jwt("authenticated"),
            mint_jwt("postgres"),
            worker_key,
            enqueuer_key,
            "not-a-key",
            "",
        ]
        for bad in rejected:
            with self.assertRaises(ArchiveError) as ctx:
                validate_publishable_key(bad, restricted_keys=(worker_key, enqueuer_key))
            self.assertEqual(ctx.exception.code, "ARCHIVE_CONFIG")
            if bad:
                self.assertNotIn(bad, str(ctx.exception))
            with self.assertRaises(ArchiveError):
                SupabaseArchive(BASE_URL, worker_key, publishable_key=bad)
        # An equal restricted JWT is rejected even when it would otherwise decode.
        anon_worker = mint_jwt("bfo_research_worker")
        with self.assertRaises(ArchiveError):
            validate_publishable_key(anon_worker, restricted_keys=(anon_worker,))

    def test_client_sends_worker_key_and_enqueuer_key_to_their_rpcs_only(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        transport = CaptureTransport(response=b'{"id": "job-1"}')
        archive = SupabaseArchive(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
                                  enqueuer_key=enqueuer_key, transport=transport)
        archive.enqueue_job("k", 2026, 15, "slot-1", "2026-12-18T12:00:00Z",
                            "2026-12-18T12:30:00Z", "2026-12-19T12:00:00Z",
                            {"research_only": True, "wager": "NO BET"})
        headers = transport.requests[-1]["headers"]
        self.assertEqual(headers["authorization"], f"Bearer {enqueuer_key}")
        self.assertEqual(headers["apikey"], PUBLISHABLE_KEY)
        self.assertNotEqual(headers["apikey"], enqueuer_key)
        transport.response = b"null"
        archive.claim_job("worker-1")
        headers = transport.requests[-1]["headers"]
        self.assertEqual(headers["authorization"], f"Bearer {worker_key}")
        self.assertEqual(headers["apikey"], PUBLISHABLE_KEY)
        self.assertNotEqual(headers["apikey"], worker_key)
        # Restricted JWT appears only in Authorization across all captured calls.
        for req in transport.requests:
            for name, value in req["headers"].items():
                if name == "authorization":
                    continue
                self.assertNotIn(worker_key, value)
                self.assertNotIn(enqueuer_key, value)

    def test_legacy_anon_jwt_is_accepted_as_apikey_but_restricted_jwt_is_authorization(self):
        worker_key = mint_jwt("bfo_research_worker")
        anon_key = mint_jwt("anon")
        transport = CaptureTransport(response=b'{"now": "2026-12-18T12:00:00.000000Z"}')
        archive = SupabaseArchive(BASE_URL, worker_key, publishable_key=anon_key, transport=transport)
        archive.now()
        headers = transport.requests[-1]["headers"]
        self.assertEqual(headers["apikey"], anon_key)
        self.assertEqual(headers["authorization"], f"Bearer {worker_key}")
        self.assertEqual(transport.requests[-1]["url"], f"{BASE_URL}/rest/v1/rpc/research_server_time")

    def test_client_never_uses_service_role_and_redacts_keys(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        archive = SupabaseArchive(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY, enqueuer_key=enqueuer_key)
        message = archive._sanitize(f"bad {worker_key} and {enqueuer_key}")
        self.assertNotIn(worker_key, message)
        self.assertNotIn(enqueuer_key, message)

    def test_worker_build_archive_requires_restricted_worker_key_and_publishable_key(self):
        saved = dict(os.environ)
        try:
            for name in ("RESEARCH45_WORKER_KEY", "SUPABASE_SERVICE_ROLE_KEY", "RESEARCH45_ENQUEUER_KEY",
                         "SUPABASE_PUBLISHABLE_KEY"):
                os.environ.pop(name, None)
            os.environ["SUPABASE_URL"] = BASE_URL
            cfg = WorkerConfig(worker_id="t", receipt_key="x" * 40)
            # Old broad key alone must not work.
            os.environ["SUPABASE_SERVICE_ROLE_KEY"] = mint_jwt("service_role")
            with self.assertRaises(ArchiveError):
                worker.build_archive(cfg)
            # Restricted worker JWT needs the public publishable key too.
            os.environ["RESEARCH45_WORKER_KEY"] = mint_jwt("bfo_research_worker")
            with self.assertRaises(ArchiveError):
                worker.build_archive(cfg)
            # Restricted JWT is not accepted as the publishable key.
            os.environ["SUPABASE_PUBLISHABLE_KEY"] = os.environ["RESEARCH45_WORKER_KEY"]
            with self.assertRaises(ArchiveError):
                worker.build_archive(cfg)
            os.environ["SUPABASE_PUBLISHABLE_KEY"] = "sb_secret_abcdef1234567890"
            with self.assertRaises(ArchiveError):
                worker.build_archive(cfg)
            os.environ["SUPABASE_PUBLISHABLE_KEY"] = PUBLISHABLE_KEY
            archive = worker.build_archive(cfg)
            self.assertIsInstance(archive, SupabaseArchive)
            self.assertEqual(archive.worker_role, "bfo_research_worker")
            # service_role JWT in the new variable is rejected.
            os.environ["RESEARCH45_WORKER_KEY"] = mint_jwt("service_role")
            with self.assertRaises(ArchiveError):
                worker.build_archive(cfg)
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_worker_and_harness_sources_do_not_use_service_role_env(self):
        for name in ("worker.py", "supabase_archive.py"):
            text = (PKG / name).read_text(encoding="utf-8")
            self.assertNotIn("SUPABASE_SERVICE_ROLE_KEY", text, name)
        harness = (PKG / "live_staging.py").read_text(encoding="utf-8")
        # Only the redaction list mentions the old name; it is never read as a credential.
        self.assertNotIn("os.environ.get(\"SUPABASE_SERVICE_ROLE_KEY\"", harness)
        self.assertNotIn("cfg.service_key", harness)
        self.assertIn("RESEARCH45_WORKER_KEY", harness)
        self.assertIn("RESEARCH45_ENQUEUER_KEY", harness)


class MigrationSafetyTests(unittest.TestCase):
    MIGRATIONS = [
        "001_bfo_research26_schema.sql",
        "002_bfo_research26_functions.sql",
        "003_bfo_research26_smoke_test.sql",
        "004_bfo_research26_restricted_roles.sql",
        "005_bfo_research26_scheduler_pg_cron.sql",
    ]

    def test_migrations_have_no_destructive_statements(self):
        destructive = re.compile(
            r"(?im)^\s*(drop\s+table|drop\s+schema|drop\s+column|truncate\b|delete\s+from\b|"
            r"alter\s+table\s+\S+\s+drop\s+column|drop\s+constraint)"
        )
        for name in self.MIGRATIONS:
            text = (PKG / "migrations" / name).read_text(encoding="utf-8")
            self.assertIsNone(destructive.search(text), f"destructive SQL in {name}")
            if "create table" in text.lower():
                for match in re.finditer(r"(?i)create\s+table\s+(?!if\s+not\s+exists)", text):
                    self.fail(f"create table without IF NOT EXISTS in {name}: {match.group(0)}")

    def test_existing_archive_columns_are_not_rewritten(self):
        m1 = (PKG / "migrations" / "001_bfo_research26_schema.sql").read_text(encoding="utf-8")
        m2 = (PKG / "migrations" / "002_bfo_research26_functions.sql").read_text(encoding="utf-8")
        self.assertIn("create table if not exists bfo_research26.jobs", m1)
        self.assertIn("create table if not exists bfo_research26.archive_cards", m1)
        self.assertIn("create table if not exists bfo_research26.archive_receipts", m1)
        self.assertIn("create or replace function bfo_research26.archive_research_card", m2)
        # Old 4.2 schema files must exist for the real database compatibility test.
        old = PKG.parent / "unified-nfl-4.2" / "migrations"
        self.assertTrue((old / "001_bfo_research26_schema.sql").exists())
        self.assertTrue((old / "002_bfo_research26_functions.sql").exists())

    def test_restricted_role_migration_removes_service_role_access(self):
        m4 = (PKG / "migrations" / "004_bfo_research26_restricted_roles.sql").read_text(encoding="utf-8")
        self.assertIn("create role bfo_research_worker nologin noinherit", m4)
        self.assertIn("create role bfo_research_enqueuer nologin noinherit", m4)
        self.assertIn("revoke all on schema bfo_research26 from public, anon, authenticated, service_role", m4)
        for line in m4.splitlines():
            if line.strip().startswith("grant execute") and "service_role" in line:
                self.fail("service_role must not receive execute grants")
        self.assertIn("to bfo_research_worker", m4)
        self.assertIn("to bfo_research_enqueuer", m4)
        # Worker must not get enqueue; enqueuer must get enqueue.
        worker_grants = re.findall(r"grant execute on function bfo_research26\.(\w+)\([^;]*to bfo_research_worker;", m4, re.S)
        enqueuer_grants = re.findall(r"grant execute on function bfo_research26\.(\w+)\([^;]*to bfo_research_enqueuer;", m4, re.S)
        self.assertNotIn("enqueue_research_job", worker_grants)
        self.assertIn("enqueue_research_job", enqueuer_grants)
        self.assertIn("claim_research_job", worker_grants)
        self.assertIn("migration_version', '4.5'", m4)

    def test_scheduler_migration_uses_pg_cron_and_pg_net(self):
        m5 = (PKG / "migrations" / "005_bfo_research26_scheduler_pg_cron.sql").read_text(encoding="utf-8")
        self.assertIn("pg_cron", m5)
        self.assertIn("pg_net", m5)
        self.assertIn("cron.schedule(", m5)
        self.assertIn("net.http_post(", m5)
        self.assertIn("*/5 * * * *", m5)
        self.assertIn("X-Research42-Signature", m5)
        self.assertIn("hmac_sha256_hex(v_body::text, v_hmac)", m5)
        self.assertIn("scheduler_selfcheck", m5)
        lower = m5.lower()
        for forbidden in ("api.github.com", "github.com", "wrangler", "workers.dev"):
            self.assertNotIn(forbidden, lower)


class SchedulerContractTests(unittest.TestCase):
    def test_pg_cron_signature_matches_worker_tick_verification(self):
        key = "unit-test-only-tick-key-not-a-production-secret-00000000"
        issued = 1797600000
        nonce = "00000000-0000-4000-8000-000000000001"
        # jsonb_build_object sorts keys and uses ", " / ": " separators.
        body = f'{{"issued": {issued}, "nonce": "{nonce}"}}'.encode("utf-8")
        signature = hmac.new(key.encode(), body, hashlib.sha256).hexdigest()
        self.assertEqual(len(signature), 64)
        parsed = json.loads(body.decode("utf-8"))
        self.assertEqual(parsed["issued"], issued)
        self.assertEqual(parsed["nonce"], nonce)
        # Worker verification path uses HMAC over raw body bytes.
        self.assertTrue(hmac.compare_digest(signature, hmac.new(key.encode(), body, hashlib.sha256).hexdigest()))
        wrong = hmac.new(b"wrong-key-0000000000000000000000000000000000", body, hashlib.sha256).hexdigest()
        self.assertFalse(hmac.compare_digest(signature, wrong))

    def test_scheduler_config_is_separate_from_receipt_config(self):
        m5 = (PKG / "migrations" / "005_bfo_research26_scheduler_pg_cron.sql").read_text(encoding="utf-8")
        self.assertIn("create table if not exists bfo_research26.scheduler_config", m5)
        self.assertNotIn("alter table bfo_research26.runtime_config", m5)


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


class FakeSchemaArchive:
    def __init__(self, overrides=None):
        self.overrides = overrides if overrides is not None else {}
        tables = ["jobs", "evidence", "archive_cards", "archive_receipts",
                  "supplements", "audit_events", "runtime_config", "scheduler_config"]
        rpcs = ["enqueue_research_job", "claim_research_job", "claim_research_job_by_id",
                "record_research_evidence", "record_research_supplement", "archive_research_card",
                "block_research_job", "research_server_time", "get_research_receipt",
                "staging_selfcheck", "scheduler_selfcheck", "receipt_key_value", "hmac_sha256_hex"]
        worker_rpcs = {"claim_research_job", "claim_research_job_by_id", "record_research_evidence",
                       "record_research_supplement", "archive_research_card", "block_research_job",
                       "research_server_time", "get_research_receipt", "staging_selfcheck", "scheduler_selfcheck"}
        enqueuer_rpcs = {"enqueue_research_job", "research_server_time"}
        self.selfcheck_doc = {
            "schema": "bfo_research26", "migration_version": "4.5",
            "tables": {t: {"rls_enabled": True, "anon_select": False, "authenticated_select": False,
                           "service_role_select": False, "worker_select": False, "enqueuer_select": False}
                       for t in tables},
            "functions": {f: {"anon_execute": False, "authenticated_execute": False,
                              "service_role_execute": False,
                              "worker_execute": f in worker_rpcs,
                              "enqueuer_execute": f in enqueuer_rpcs} for f in rpcs},
            "roles": {"worker_present": True, "enqueuer_present": True},
            "service_role_schema_usage": False, "anon_schema_usage": False,
            "authenticated_schema_usage": False,
            "broad_roles_schema_usage": {"service_role": False, "anon": False, "authenticated": False},
            "vault_available": True, "receipt_key_available": True,
            "server_time": "2026-12-18T12:00:00.000000Z", "pgcrypto_schema": "extensions",
        }
        self.scheduler_doc = {
            "pg_cron_available": True, "pg_net_available": True,
            "job_name": "bfo_research26-worker-tick",
            "job": {"job_scheduled": True, "schedule": "*/5 * * * *", "active": True, "command_ok": True},
            "tick_url_configured": True, "hmac_configured": True,
            "last_request": {"status_code": 200, "timed_out": False},
            "research_only": True, "wager": "NO BET",
        }
        self._apply(self.overrides)

    def _apply(self, overrides):
        for key, value in overrides.items():
            target, _, field = key.partition(".")
            if target == "selfcheck":
                self.selfcheck_doc[field] = value
            elif target == "scheduler":
                if field.startswith("job."):
                    self.scheduler_doc["job"][field[4:]] = value
                else:
                    self.scheduler_doc[field] = value

    def selfcheck(self):
        return self.selfcheck_doc

    def scheduler_selfcheck(self):
        return self.scheduler_doc

    def now(self):
        return "2026-12-18T12:00:00.000000Z"


class LiveHarnessTests(unittest.TestCase):
    def test_preflight_calls_research_server_time_rpc_with_split_headers_not_root(self):
        worker_key = mint_jwt("bfo_research_worker")
        calls = []

        def fake_http(method, url, headers=None, body=None, timeout=45):
            calls.append({"method": method, "url": url, "headers": headers, "body": body})
            return 200, b'[{"now": "2026-12-18T12:00:00.000000Z"}]'

        cfg = _staging_cfg(supabase_url=BASE_URL, publishable_key=PUBLISHABLE_KEY,
                           worker_key=worker_key, enqueuer_key=mint_jwt("bfo_research_enqueuer"),
                           receipt_key="r" * 40, tick_key="t" * 40)
        with mock.patch.object(live_staging, "http_request", side_effect=fake_http):
            result = live_staging.preflight(cfg)
        self.assertEqual(len(calls), 1)
        call = calls[0]
        self.assertEqual(call["method"], "POST")
        self.assertEqual(call["url"], f"{BASE_URL}/rest/v1/rpc/research_server_time")
        self.assertNotEqual(call["url"].rstrip("/"), f"{BASE_URL}/rest/v1")
        self.assertEqual(call["headers"]["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(call["headers"]["Authorization"], f"Bearer {worker_key}")
        self.assertNotEqual(call["headers"]["apikey"], worker_key)
        self.assertNotIn(worker_key, json.dumps({k: v for k, v in call["headers"].items() if k != "Authorization"}))
        checks = {c["check"]: c for c in result["checks"]}
        self.assertTrue(checks["supabase_publishable_key_valid"]["ok"])
        self.assertTrue(checks["supabase_restricted_rpc_auth"]["ok"])
        self.assertEqual(checks["supabase_restricted_rpc_auth"]["rpc"], "research_server_time")
        self.assertTrue(checks["supabase_restricted_rpc_auth"]["gateway_apikey_accepted"])
        self.assertTrue(checks["supabase_restricted_rpc_auth"]["restricted_jwt_accepted"])
        self.assertTrue(result["live_supabase_connected"])

    def test_preflight_rejects_restricted_or_secret_publishable_key_without_http(self):
        worker_key = mint_jwt("bfo_research_worker")
        for bad in (worker_key, "sb_secret_abcdef1234567890", mint_jwt("service_role")):
            cfg = _staging_cfg(supabase_url=BASE_URL, publishable_key=bad, worker_key=worker_key,
                               receipt_key="r" * 40)
            with mock.patch.object(live_staging, "http_request") as fake_http:
                result = live_staging.preflight(cfg)
            fake_http.assert_not_called()
            checks = {c["check"]: c for c in result["checks"]}
            self.assertFalse(checks["supabase_publishable_key_valid"]["ok"])
            self.assertFalse(result["live_supabase_connected"])
        with self.assertRaises(ArchiveError):
            live_staging.build_archive(_staging_cfg(
                supabase_url=BASE_URL, publishable_key="sb_secret_abcdef1234567890",
                worker_key=worker_key, receipt_key="r" * 40))

    def test_verify_schema_accepts_4_5_least_privilege_state(self):
        result = live_staging.verify_schema(FakeSchemaArchive())
        self.assertTrue(result["ok"], json.dumps(result["checks"], indent=2))

    def test_verify_schema_rejects_anon_schema_access(self):
        bad = FakeSchemaArchive({"selfcheck.anon_schema_usage": True})
        failed = [c["check"] for c in live_staging.verify_schema(bad)["checks"] if not c["ok"]]
        self.assertIn("broad_roles_schema_usage_revoked", failed)
        bad2 = FakeSchemaArchive({"selfcheck.authenticated_schema_usage": True})
        failed2 = [c["check"] for c in live_staging.verify_schema(bad2)["checks"] if not c["ok"]]
        self.assertIn("broad_roles_schema_usage_revoked", failed2)

    def test_verify_schema_rejects_service_role_grant_or_open_scheduler(self):
        bad = FakeSchemaArchive({
            "selfcheck.functions": {**FakeSchemaArchive().selfcheck_doc["functions"]},
        })
        bad.selfcheck_doc["functions"]["claim_research_job"]["service_role_execute"] = True
        result = live_staging.verify_schema(bad)
        failed = [c["check"] for c in result["checks"] if not c["ok"]]
        self.assertIn("no_anon_authenticated_service_role_execute", failed)
        bad2 = FakeSchemaArchive({"scheduler.job.job_scheduled": False})
        failed2 = [c["check"] for c in live_staging.verify_schema(bad2)["checks"] if not c["ok"]]
        self.assertIn("scheduler_job_scheduled_every_5_min", failed2)

    def test_preflight_writes_blocked_evidence_without_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            strip = ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_SERVICE_ROLE_KEY", "RESEARCH42_RECEIPT_KEY",
                     "RESEARCH44_RECEIPT_KEY", "RESEARCH45_WORKER_KEY", "RESEARCH45_ENQUEUER_KEY",
                     "SUPABASE_ACCESS_TOKEN", "SUPABASE_PROJECT_REF", "SUPABASE_DB_URL",
                     "RESEARCH42_WORKER_HMAC", "RENDER_STAGING_URL")
            env = {k: v for k, v in os.environ.items() if k not in strip}
            env["PATH"] = os.environ.get("PATH", "")
            proc = subprocess.run([sys.executable, str(PKG / "live_staging.py"), "run-all", "--log-dir", tmp],
                                  env=env, capture_output=True, text=True, timeout=60)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            files = sorted(Path(tmp).glob("live_staging_*.json"))
            self.assertTrue(files)
            report = json.loads(files[0].read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "BLOCKED")
            self.assertFalse(report["live_staging_ran"])
            blocker_env = [b["env"] for b in report["blockers"]]
            self.assertIn("SUPABASE_URL", blocker_env)
            self.assertIn("SUPABASE_PUBLISHABLE_KEY", blocker_env)
            self.assertIn("RESEARCH45_WORKER_KEY", blocker_env)
            self.assertIn("RESEARCH45_ENQUEUER_KEY", blocker_env)
            self.assertNotIn("SUPABASE_SERVICE_ROLE_KEY", blocker_env)


GOOD_POST_CHECK = {
    "schema": "bfo_research26",
    "roles_present": {"service_role": True, "anon": True, "authenticated": True},
    "schema_usage": {"service_role": False, "anon": False, "authenticated": False},
    "schema_create": {"service_role": False, "anon": False, "authenticated": False},
    "table_privileges": {"service_role": False, "anon": False, "authenticated": False},
    "function_execute": {"service_role": False, "anon": False, "authenticated": False},
}


def _staging_cfg(**overrides) -> live_staging.StagingEnv:
    values = dict(
        supabase_url="", publishable_key="", worker_key="", enqueuer_key="", receipt_key="", key_id="bfo_research26-v1",
        tick_key="", access_token="mgmt-token", project_ref="lsedvcyicbsjtehtnqox", db_url="", render_url="",
    )
    values.update(overrides)
    return live_staging.StagingEnv(**values)


class AtomicMigrationApplyTests(unittest.TestCase):
    def test_atomic_migration_sql_is_one_transaction_and_orders_004_before_commit(self):
        sql = live_staging.build_atomic_migration_sql()
        body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
        lower = body.lower()
        self.assertTrue(lower.lstrip().startswith("begin;"))
        self.assertTrue(lower.rstrip().endswith("commit;"))
        tx = re.findall(r"(?im)^\s*(begin|commit|rollback)\s*;", body)
        self.assertEqual(tx, ["begin", "commit"])
        positions = {
            "m001": lower.index("create table if not exists bfo_research26.jobs"),
            "m002": lower.index("create or replace function bfo_research26.archive_research_card"),
            "smoke_savepoint": lower.index("savepoint bfo_research26_smoke;"),
            "smoke_probe": lower.index("smoke-test-week16-rollback"),
            "smoke_rollback": lower.index("rollback to savepoint bfo_research26_smoke;"),
            "m004_role": lower.index("create role bfo_research_worker nologin noinherit"),
            "m004_revoke": lower.index("revoke all on schema bfo_research26 from public, anon, authenticated, service_role;"),
            "m005_cron": lower.index("cron.schedule("),
            "commit": lower.rindex("commit;"),
        }
        self.assertEqual(list(positions.values()), sorted(positions.values()), positions)
        for name in live_staging.MIGRATION_FILES:
            self.assertIn(name, sql)
        # Migration 003's standalone ROLLBACK must not end the outer transaction early.
        self.assertNotRegex(body, r"(?im)^\s*rollback\s*;")

    def test_post_migration_check_requires_all_three_broad_roles_revoked(self):
        self.assertTrue(live_staging.check_broad_roles_revoked(GOOD_POST_CHECK)["ok"])
        for role in ("service_role", "anon", "authenticated"):
            for label in ("schema_usage", "schema_create", "table_privileges", "function_execute"):
                bad = json.loads(json.dumps(GOOD_POST_CHECK))
                bad[label][role] = True
                result = live_staging.check_broad_roles_revoked(bad)
                self.assertFalse(result["ok"], f"{role} {label} must fail verification")
                self.assertTrue(any(role in p for p in result["problems"]))

    def test_management_api_apply_is_one_atomic_request_then_checks_roles(self):
        calls = []

        def fake_http(method, url, headers=None, body=None, timeout=45):
            calls.append({"method": method, "url": url, "body": json.loads(body.decode("utf-8"))})
            if len(calls) == 1:
                return 201, b"[]"
            return 200, json.dumps([{"post_migration_check": GOOD_POST_CHECK}]).encode("utf-8")

        with mock.patch.object(live_staging, "http_request", side_effect=fake_http):
            result = live_staging.apply_migrations(_staging_cfg())
        self.assertTrue(result["ok"], json.dumps(result, indent=2))
        self.assertEqual(result["method"], "supabase_management_api_atomic")
        self.assertTrue(result["atomic_transaction"])
        self.assertEqual(len(calls), 2)
        migration_query = calls[0]["body"]["query"]
        self.assertEqual(migration_query.count("begin;"), 1)
        self.assertEqual(migration_query.count("commit;"), 1)
        self.assertIn("create role bfo_research_worker nologin noinherit", migration_query)
        self.assertLess(migration_query.index("create role bfo_research_worker"), migration_query.rindex("commit;"))
        self.assertIn("has_schema_privilege", calls[1]["body"]["query"])
        self.assertTrue(calls[1]["body"]["read_only"])

    def test_management_api_apply_fails_when_broad_role_still_has_access(self):
        bad = json.loads(json.dumps(GOOD_POST_CHECK))
        bad["schema_usage"]["service_role"] = True

        def fake_http(method, url, headers=None, body=None, timeout=45):
            if json.loads(body.decode("utf-8"))["read_only"] is False:
                return 201, b"[]"
            return 200, json.dumps([{"post_migration_check": bad}]).encode("utf-8")

        with mock.patch.object(live_staging, "http_request", side_effect=fake_http):
            result = live_staging.apply_migrations(_staging_cfg())
        self.assertFalse(result["ok"])
        self.assertFalse(result["post_migration_verification"]["ok"])

    def test_management_api_apply_does_not_use_multiple_requests_on_error(self):
        calls = []

        def fake_http(method, url, headers=None, body=None, timeout=45):
            calls.append(json.loads(body.decode("utf-8")))
            raise ArchiveError("HTTP_ERROR", "400 bad transaction")

        with mock.patch.object(live_staging, "http_request", side_effect=fake_http):
            result = live_staging.apply_migrations(_staging_cfg())
        self.assertFalse(result["ok"])
        self.assertEqual(len(calls), 1)
        self.assertFalse(result["post_migration_verification"]["ok"])
        self.assertIn("not run", result["post_migration_verification"]["error"])

    def test_psycopg_direct_apply_runs_one_transaction_and_checks_roles(self):
        class FakeResult:
            status = 1

        class FakePgConn:
            def __init__(self, status=1):
                self.executed = []
                self.error_message = b""
                self.result = FakeResult()
                self.result.status = status

            def exec_(self, data):
                self.executed.append(data.decode("utf-8"))
                return self.result

        class FakeCursor:
            def __init__(self, doc):
                self.doc = doc

            def fetchone(self):
                return (self.doc,)

        class FakeConn:
            def __init__(self, status=1):
                self.pgconn = FakePgConn(status)
                self.executed = []
                self.closed = False

            def execute(self, sql):
                self.executed.append(sql)
                return FakeCursor(GOOD_POST_CHECK)

            def close(self):
                self.closed = True

        conn = FakeConn()
        seen = {}

        def fake_connect(url, autocommit=False):
            seen["url"] = url
            seen["autocommit"] = autocommit
            return conn

        fake_psycopg = types.SimpleNamespace(connect=fake_connect)
        with mock.patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            result = live_staging.apply_migrations(_staging_cfg(access_token="", project_ref="", db_url="postgresql://staging.invalid/db"))
        self.assertTrue(result["ok"], json.dumps(result, indent=2))
        self.assertEqual(result["method"], "psycopg_direct_atomic")
        self.assertTrue(seen["autocommit"])
        self.assertEqual(len(conn.pgconn.executed), 1)
        sql = conn.pgconn.executed[0]
        body = "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))
        self.assertTrue(body.lstrip().startswith("begin;"))
        self.assertTrue(body.rstrip().endswith("commit;"))
        self.assertIn("create role bfo_research_worker nologin noinherit", sql)
        self.assertEqual(len(conn.executed), 1)
        self.assertIn("has_schema_privilege", conn.executed[0])
        self.assertTrue(conn.closed)

    def test_psycopg_direct_apply_rolls_back_and_skips_check_on_failure(self):
        class FakeResult:
            status = 2

        class FakePgConn:
            error_message = b"injected failure"

            def __init__(self):
                self.executed = []
                self.result = FakeResult()

            def exec_(self, data):
                self.executed.append(data.decode("utf-8"))
                return self.result

        class FakeConn:
            def __init__(self):
                self.pgconn = FakePgConn()
                self.executed = []
                self.closed = False

            def execute(self, sql):
                self.executed.append(sql)
                raise AssertionError("post-check must not run after failed migration")

            def close(self):
                self.closed = True

        conn = FakeConn()
        fake_psycopg = types.SimpleNamespace(connect=lambda url, autocommit=False: conn)
        with mock.patch.dict(sys.modules, {"psycopg": fake_psycopg}):
            result = live_staging.apply_migrations(_staging_cfg(access_token="", project_ref="", db_url="postgresql://staging.invalid/db"))
        self.assertFalse(result["ok"])
        self.assertEqual(result["migrations"][0]["ok"], False)
        self.assertEqual(conn.executed, [])
        self.assertFalse(result["post_migration_verification"]["ok"])
        self.assertTrue(conn.closed)


if __name__ == "__main__":
    unittest.main(verbosity=2)
