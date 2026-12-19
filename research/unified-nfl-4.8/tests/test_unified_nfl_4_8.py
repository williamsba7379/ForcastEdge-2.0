#!/usr/bin/env python3
"""Research 4.8 compatibility, split-role HTTP/RPC matrix, candidate and Render tests."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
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

from archive_base import ArchiveError  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48, SupabaseArchive48  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, BASE_URL, CaptureTransport, PUBLISHABLE_KEY, mint_jwt,
)
import attestation as att48  # noqa: E402
import http_policy48  # noqa: E402
import signer48  # noqa: E402
import worker48  # noqa: E402


class PreservationAndPolicyTests(unittest.TestCase):
    def test_4_5_4_6_4_7_files_and_migrations_unchanged(self):
        repo = PKG.parents[1]
        proc = subprocess.run(
            ["git", "-C", str(repo), "diff", "--name-only",
             "fa6d6b696db7cc113fd88aa83d412c6a4013cd1d", "--",
             "research/unified-nfl-4.2", "research/unified-nfl-4.4",
             "research/unified-nfl-4.5", "research/unified-nfl-4.6",
             "research/unified-nfl-4.7"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")

    def test_original_008_baseline_and_structural_candidate_exist(self):
        sql = (PKG / "migrations" / "008_research48_bindings_pgnet.sql").read_text(encoding="utf-8")
        destructive = re.compile(
            r"(?im)^\s*(drop\s+table|drop\s+schema|drop\s+column|truncate\b|delete\s+from\b|"
            r"alter\s+table\s+\S+\s+drop\s+column|drop\s+trigger\s+guard46|drop\s+trigger\s+guard47)"
        )
        self.assertIsNone(destructive.search(sql))
        for token in ("guard48_evidence", "guard48_card", "guard48_bundle",
                      "guard48_binding_after_card", "scheduler48_pgnet_post",
                      "record_research_input", "seal_research_bundle",
                      "get_research_bundle", "get_research_binding"):
            self.assertIn(token, sql)
        self.assertIn("revoke all on schema net from public, anon, authenticated, service_role", sql)
        self.assertIn("revoke all on all functions in schema net", sql)

    def test_structural_candidate_removes_section_8_scheduler_and_net_changes(self):
        candidate = (PKG / "readiness" / "008_structural_candidate.sql").read_text(encoding="utf-8")
        for forbidden in ("scheduler48_pgnet_post", "cron.schedule", "cron.unschedule",
                          "revoke all on schema net", "revoke all on all functions in schema net",
                          "alter function bfo_research26.scheduler48_pgnet_post"):
            self.assertNotIn(forbidden, candidate)
        for token in ("guard48_evidence", "guard48_card", "guard48_bundle",
                      "guard48_binding_after_card", "record_research_input",
                      "seal_research_bundle", "get_research_bundle", "get_research_binding",
                      "bfo_research_intake", "bfo_research_publisher",
                      "bfo_research48.document.v1", "bfo_research48.attestation.v2"):
            self.assertIn(token, candidate)
        # Review-only candidate must not be wired into live migration directory.
        self.assertNotIn("bfo_research_intake",
                         (PKG / "migrations" / "008_research48_bindings_pgnet.sql").read_text(encoding="utf-8"))

    def test_http_rpc_matrix_48_split_intake_and_publication_roles(self):
        expected_publisher = {
            "archive_research_card", "block_research_job", "claim_research_job",
            "claim_research_job_by_id", "get_research_binding", "get_research_bundle",
            "get_research_evidence", "get_research_receipt", "record_research_supplement",
            "research_server_time", "scheduler_selfcheck", "staging_selfcheck",
        }
        expected_intake = {
            "block_research_job", "claim_research_job", "claim_research_job_by_id",
            "get_research_binding", "get_research_bundle", "get_research_evidence",
            "record_research_evidence", "record_research_input", "research_server_time",
            "scheduler_selfcheck", "seal_research_bundle", "staging_selfcheck",
        }
        self.assertEqual(set(http_policy48.PUBLISHER_RPCS), expected_publisher)
        self.assertEqual(set(http_policy48.WORKER_RPCS), expected_publisher)
        self.assertEqual(set(http_policy48.INTAKE_RPCS), expected_intake)
        self.assertEqual(set(http_policy48.ENQUEUER_RPCS),
                         {"enqueue_research_job", "research_server_time"})
        for rpc in ("record_research_input", "record_research_evidence", "seal_research_bundle"):
            http_policy48.check_rpc_allowed("bfo_research_intake", rpc)
            for role in ("bfo_research_publisher", "bfo_research_worker", "bfo_research_enqueuer"):
                with self.assertRaises(ArchiveError) as ctx:
                    http_policy48.check_rpc_allowed(role, rpc)
                self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")
        http_policy48.check_rpc_allowed("bfo_research_publisher", "archive_research_card")
        http_policy48.check_rpc_allowed("bfo_research_worker", "archive_research_card")
        with self.assertRaises(ArchiveError) as ctx:
            http_policy48.check_rpc_allowed("bfo_research_intake", "archive_research_card")
        self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")
        with self.assertRaises(ArchiveError) as ctx:
            http_policy48.check_rpc_allowed("service_role", "get_research_bundle")
        self.assertEqual(ctx.exception.code, "HTTP_ROLE_FORBIDDEN")

    def test_supabase_archive48_split_roles_no_enqueuer_and_strict_headers(self):
        intake_key = mint_jwt("bfo_research_intake")
        publisher_key = mint_jwt("bfo_research_publisher")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        response = b'{"id":1,"duplicate":false,"sha256":"' + b"a" * 64 + b'"}'
        transport = CaptureTransport(response)
        with self.assertRaises(ArchiveError) as ctx:
            SupabaseArchive48(
                BASE_URL, publisher_key, publishable_key=PUBLISHABLE_KEY,
                enqueuer_key=enqueuer_key, schema="bfo_research26",
                receipt_key="r" * 40, key_id="bfo_research26-v1", transport=transport,
            )
        self.assertEqual(ctx.exception.code, "PUBLICATION_SECRET_FORBIDDEN")
        intake_client = SupabaseArchive48(
            BASE_URL, intake_key, publishable_key=PUBLISHABLE_KEY,
            role=http_policy48.INTAKE_ROLE, schema="bfo_research26",
            receipt_key="r" * 40, key_id="bfo_research26-v1", transport=transport,
        )
        result = intake_client.record_prefreeze_input(
            job_id="00000000-0000-4000-8000-000000000001", input_key="nflverse:x",
            source="nflverse-data GitHub releases",
            url="https://github.com/nflverse/nflverse-data/releases/download/x",
            kind="NFLVERSE_FILE", sha256="a" * 64, size_bytes=1,
            raw_text="x", content_bytes=None, source_id="nflverse-data-release",
            publisher="nflverse-data", prediction_input_sha256="b" * 64,
            attestation={"version": "bfo_research48.attestation.v2"}, metadata={},
        )
        self.assertFalse(result["duplicate"])
        req = transport.requests[0]
        self.assertTrue(req["url"].endswith("/rpc/record_research_input"))
        self.assertEqual(req["headers"]["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(req["headers"]["authorization"], f"Bearer {intake_key}")
        body = json.loads(req["body"])
        self.assertEqual(body["p_input_key"], "nflverse:x")

        pub_transport = CaptureTransport(b'{"card_id":"c","duplicate":false}')
        publisher_client = SupabaseArchive48(
            BASE_URL, publisher_key, publishable_key=PUBLISHABLE_KEY,
            role=http_policy48.PUBLISHER_ROLE, schema="bfo_research26",
            receipt_key="r" * 40, key_id="bfo_research26-v1", transport=pub_transport,
        )
        self.assertIsNone(publisher_client._enqueuer_key)
        with self.assertRaises(ArchiveError) as ctx:
            publisher_client.record_prefreeze_input(
                job_id="00000000-0000-4000-8000-000000000001", input_key="nflverse:x",
                source="s", url="https://github.com/nflverse/nflverse-data/releases/download/x",
                kind="NFLVERSE_FILE", sha256="a" * 64, size_bytes=1, raw_text="x",
                content_bytes=None, source_id="nflverse-data-release", publisher="nflverse-data",
                prediction_input_sha256="b" * 64, attestation={}, metadata={},
            )
        self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")
        self.assertEqual(pub_transport.requests, [])

        # Legacy restricted worker JWT is publication-only in the candidate.
        legacy_client = SupabaseArchive48(
            BASE_URL, mint_jwt("bfo_research_worker"), publishable_key=PUBLISHABLE_KEY,
            role=http_policy48.PUBLISHER_ROLE, schema="bfo_research26",
            receipt_key="r" * 40, key_id="bfo_research26-v1", transport=pub_transport,
        )
        self.assertEqual(legacy_client.role, "bfo_research_worker")

    def test_missing_direct_config_names_include_worker_jwt_receipt_and_hmac(self):
        missing = worker48.missing_config_names({
            "SUPABASE_URL": "https://example.invalid",
            "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_example",
        })
        self.assertEqual(set(missing), {
            "RESEARCH45_WORKER_KEY", "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC",
        })

    def test_rehearsal_env_build_publication_archive_and_signer_env_forbidden(self):
        saved = dict(os.environ)
        try:
            for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                         "RESEARCH45_PUBLISHER_KEY", "RESEARCH44_STAGING_MODE",
                         "RESEARCH48_PROSPECTIVE_MODE", "RESEARCH47_PROSPECTIVE_MODE",
                         "RESEARCH48_ATTESTATION_KEY", "RESEARCH48_SIGNER_KEY",
                         "RESEARCH48_SIGNER_KEY_FILE", "RESEARCH45_ENQUEUER_KEY",
                         "RESEARCH45_INTAKE_KEY"):
                os.environ.pop(name, None)
            os.environ.update({
                "RESEARCH42_REHEARSAL_MODE": "1",
                "RESEARCH42_LOCAL_DB": str(Path(tempfile.gettempdir()) / "rehearsal48.sqlite3"),
                "RESEARCH42_RECEIPT_KEY": "r" * 40,
                "RESEARCH42_RECEIPT_KEY_ID": "bfo_research26-v1",
                "RESEARCH42_WORKER_ID": "rehearsal-48",
                "RESEARCH42_WORKER_HMAC": "t" * 40,
            })
            config, prospective = worker48.config48_from_env()
            self.assertTrue(prospective)
            archive = worker48.build_archive48(config, prospective)
            self.assertIsInstance(archive, GuardedArchive48)
            self.assertIsInstance(archive.backend, LocalArchive48)
            self.assertTrue(archive.publication_only)
            self.assertIsNone(archive.attestation_key)
            self.assertTrue(worker48.prospective_enabled(False, {}))
            self.assertFalse(worker48.prospective_enabled(True, {}))
            self.assertTrue(worker48.prospective_enabled(True, {"RESEARCH48_PROSPECTIVE_MODE": "1"}))

            # Publication worker must reject signer/intake/enqueuer configuration.
            for name in ("RESEARCH48_ATTESTATION_KEY", "RESEARCH48_SIGNER_KEY",
                         "RESEARCH48_ATTESTATION_KEY_FILE", "RESEARCH48_SIGNER_KEY_FILE",
                         "RESEARCH45_ENQUEUER_KEY", "RESEARCH45_INTAKE_KEY",
                         "RESEARCH48_SIGNER_WAKE_HMAC"):
                with self.subTest(name=name):
                    env = dict(os.environ)
                    env[name] = "x" * 40
                    with self.assertRaises(ArchiveError) as ctx:
                        worker48.build_archive48(config, prospective, env=env)
                    self.assertEqual(ctx.exception.code, "PUBLICATION_SECRET_FORBIDDEN")
            with self.assertRaises(ArchiveError) as ctx:
                worker48.build_archive48(config, prospective, env=dict(os.environ),
                                         attestation_key=ATTESTATION_KEY)
            self.assertEqual(ctx.exception.code, "PUBLICATION_SECRET_FORBIDDEN")
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_render_config_and_diagnosis_reflect_config_archive_error(self):
        render_doc = (PKG / "RENDER_DIAGNOSIS.md").read_text(encoding="utf-8")
        self.assertIn("CONFIG: ARCHIVE_CONFIG", render_doc)
        self.assertIn("RESEARCH45_WORKER_KEY", render_doc)
        self.assertIn("RESEARCH42_RECEIPT_KEY", render_doc)
        self.assertIn("RESEARCH42_WORKER_HMAC", render_doc)
        self.assertNotIn("save a Render API key", render_doc)
        self.assertNotIn("RENDER_API_KEY", render_doc)
        self.assertIn("NO-GO", render_doc)
        render_yaml = (PKG / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("branch: research/unified-nfl-4.8-readiness", render_yaml)
        self.assertIn("healthCheckPath: /health", render_yaml)
        self.assertIn("worker48.py", (PKG / "Dockerfile").read_text(encoding="utf-8"))
        for env_name in ("SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                         "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC"):
            self.assertIn(env_name, render_yaml)
        for forbidden in ("RESEARCH48_ATTESTATION_KEY", "RESEARCH48_SIGNER_KEY",
                          "RESEARCH48_SIGNER_KEY_FILE", "RESEARCH45_ENQUEUER_KEY",
                          "RESEARCH45_INTAKE_KEY"):
            self.assertNotIn(forbidden, render_yaml)
        # Publication worker does not request live acquisition on Render.
        self.assertIn("publication-only", render_doc.lower())

    def test_signer_cli_help_and_sanitized_config_failures(self):
        script = PKG / "signer48.py"
        self.assertTrue(os.access(script, os.X_OK), "signer48.py must be executable")
        help_proc = subprocess.run(
            [sys.executable, str(script), "--help"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("--once", help_proc.stdout)

        env = {
            "RESEARCH42_REHEARSAL_MODE": "1",
            "RESEARCH48_SIGNER_KEY": ATTESTATION_KEY,
        }
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            rc = signer48.main(["--once"])
        self.assertEqual(rc, 1)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "BLOCKED")
        self.assertEqual(payload["reason"], "CONFIG: ARCHIVE_CONFIG")
        self.assertEqual(payload["bet"], "NO BET")
        self.assertIn("RESEARCH42_LOCAL_DB", payload["missing_config_names"])
        self.assertIn("RESEARCH42_RECEIPT_KEY", payload["missing_config_names"])
        self.assertNotIn(ATTESTATION_KEY, out.getvalue())

        # Publication credentials are forbidden in the independent signer.
        bad_env = dict(env)
        bad_env["RESEARCH42_LOCAL_DB"] = str(Path(tempfile.gettempdir()) / "x.sqlite3")
        bad_env["RESEARCH42_RECEIPT_KEY"] = "r" * 40
        bad_env["RESEARCH45_WORKER_KEY"] = "publisher-secret-value-must-not-print"
        out2 = io.StringIO()
        with mock.patch.dict(os.environ, bad_env, clear=True), contextlib.redirect_stdout(out2):
            rc2 = signer48.main(["--once"])
        self.assertEqual(rc2, 1)
        payload2 = json.loads(out2.getvalue())
        self.assertEqual(payload2["reason"], "CONFIG: SIGNER_SECRET_FORBIDDEN")
        self.assertIn("RESEARCH45_WORKER_KEY", payload2["forbidden_config_names"])
        self.assertNotIn("publisher-secret-value-must-not-print", out2.getvalue())
        self.assertNotIn(ATTESTATION_KEY, out2.getvalue())

    def test_free_schedule_workflow_separates_credentials_and_claims(self):
        repo = PKG.parents[1]
        workflow_path = repo / ".github" / "workflows" / "research48-free-schedule.yml"
        text = workflow_path.read_text(encoding="utf-8")
        self.assertIn("schedule:", text)
        self.assertIn('cron: "0 13,15 * * 3"', text)
        self.assertIn('cron: "5,15,25 16 * * 3"', text)
        self.assertIn("runs-on: ubuntu-latest", text)
        self.assertIn("contents: read", text)
        self.assertIn("signer48.py --once", text)
        self.assertIn("worker48.py --once", text)
        signer_block, publication_block = text.split("\n  publication:\n", 1)
        self.assertIn("RESEARCH45_INTAKE_KEY", signer_block)
        self.assertIn("RESEARCH48_SIGNER_KEY_FILE", signer_block)
        self.assertIn("RESEARCH48_SIGNER_KEY", signer_block)
        self.assertNotIn("RESEARCH45_WORKER_KEY", signer_block)
        self.assertNotIn("RESEARCH42_WORKER_HMAC", signer_block)
        self.assertIn("RESEARCH45_WORKER_KEY", publication_block)
        self.assertNotIn("RESEARCH48_SIGNER_KEY", publication_block)
        self.assertNotIn("RESEARCH45_INTAKE_KEY", publication_block)
        self.assertNotIn("RESEARCH48_ATTESTATION_KEY", publication_block)
        self.assertNotIn("RESEARCH48_SIGNER_KEY_FILE", publication_block)
        lowered = text.lower()
        for forbidden in ("render", "paid", "deploy", "cron.schedule", "scheduler48"):
            if forbidden == "paid":
                continue  # comment states no paid service
            self.assertNotIn(forbidden, lowered)

    def test_independent_scheduler_blocker_is_explicit_and_not_claimed_ready(self):
        blocker = (PKG / "SCHEDULER_BLOCKER.md").read_text(encoding="utf-8")
        for token in ("NO-GO", "GitHub Actions", "pg_cron", "Cloudflare",
                      "publication-only", "signer", "Vault",
                      "RESEARCH48_SIGNER_WAKE_HMAC", "paid service"):
            self.assertIn(token, blocker)
        self.assertIn("No suitable existing free scheduler is available", blocker)
        self.assertIn("pg_cron", blocker)
        render_yaml = (PKG / "render.yaml").read_text(encoding="utf-8")
        self.assertEqual(render_yaml.count("- type: web"), 1)
        self.assertIn("publication-only", (PKG / "RENDER_DIAGNOSIS.md").read_text(encoding="utf-8").lower())
        plan = (PKG / "SCHEDULER_PLAN.md").read_text(encoding="utf-8")
        for token in ("NO-GO", "Strictly using only currently deployed resources",
                      "no valid plan", "2026-12-23 13:00-15:45 UTC",
                      "At most three scheduled wakes", "separate free signer web service",
                      "approval gate", "No production changes", "paid services",
                      "Never upgrade to a paid plan", "RESEARCH48_SIGNER_WAKE_HMAC",
                      "900-second claim lease", "scheduler_wake_signer",
                      "Cloudflare wake Worker", "existing Supabase pg_cron",
                      "750 instance hours", "cold start", "deadline",
                      "idle spin-down", "93 minutes", "signer_http48.py",
                      "render-signer.yaml", "009_research48_signer_wake_candidate.sql"):
            self.assertIn(token, plan)
        self.assertIn("SCHEDULER_PLAN.md", blocker)
        candidate9 = (PKG / "readiness" / "009_research48_signer_wake_candidate.sql").read_text(encoding="utf-8")
        for token in ("scheduler_wake_signer", "bfo_research48-signer-wake",
                      "bfo_research48_signer_wake_hmac", "0 13,14,15 23 12 *",
                      "OUTSIDE_APPROVED_WINDOW", "X-Research48-Signature",
                      "clock_timestamp()", "research_only", "NO BET"):
            self.assertIn(token, candidate9)
        self.assertNotIn("scheduler48_pgnet_post", candidate9)
        self.assertNotIn("revoke all on schema net", candidate9.lower())
        self.assertTrue(os.access(PKG / "signer_http48.py", os.X_OK))
        signer_yaml = (PKG / "render-signer.yaml").read_text(encoding="utf-8")
        self.assertEqual(signer_yaml.count("- type: web"), 1)
        self.assertIn("forecastedge-research-48-staging-signer", signer_yaml)
        self.assertIn("plan: free", signer_yaml)
        self.assertIn("autoDeploy: false", signer_yaml)
        self.assertIn("Dockerfile.signer", signer_yaml)

    def test_pgnet_remedy_and_key_custody_docs_exist(self):
        diag = (PKG / "tools" / "pgnet_permissions_diagnose.sql").read_text(encoding="utf-8")
        for token in ("pg_namespace", "pg_proc", "pg_class", "pg_get_userbyid",
                      "proowner", "relowner", "has_schema_privilege",
                      "has_function_privilege", "net"):
            self.assertIn(token, diag)
        posture = (PKG / "tools" / "pgnet_posture_check.sql").read_text(encoding="utf-8")
        self.assertIn("scheduler_wake_worker", posture)
        self.assertNotIn("scheduler48_pgnet_post", posture)
        self.assertNotIn("re-apply migration 008", posture.lower())
        self.assertIn("bfo_research26-worker-tick", posture)
        remedy = (PKG / "PG_NET_REMEDIES.md").read_text(encoding="utf-8")
        self.assertIn("Leaves `net`, `pg_net`, its platform grants", remedy)
        custody = (PKG / "KEY_CUSTODY.md").read_text(encoding="utf-8")
        for token in ("RESEARCH48_SIGNER_KEY_FILE", "RESEARCH48_SIGNER_KEY",
                      "bfo_research_intake", "bfo_research_publisher"):
            self.assertIn(token, custody)


if __name__ == "__main__":
    unittest.main(verbosity=2)
