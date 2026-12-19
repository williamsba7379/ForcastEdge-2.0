#!/usr/bin/env python3
"""Research 4.8 compatibility, HTTP/RPC matrix, pg_net policy and Render config tests."""
from __future__ import annotations

import json
import os
import re
import subprocess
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

from archive_base import ArchiveError  # noqa: E402
from archive48 import GuardedArchive48, LocalArchive48, SupabaseArchive48  # noqa: E402
from helpers48 import (  # noqa: E402
    ATTESTATION_KEY, BASE_URL, CaptureTransport, PUBLISHABLE_KEY, mint_jwt,
)
import http_policy48  # noqa: E402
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

    def test_migration_008_is_additive_and_has_pgnet_isolation(self):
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
        self.assertIn("alter function bfo_research26.scheduler48_pgnet_post() owner to", sql)
        self.assertIn("BFO_RESEARCH48_PGNET_OWNER_REQUIRED", sql)
        self.assertIn("bfo_research26.scheduler48_pgnet_post()", sql)

    def test_http_rpc_matrix_48_exact_and_new_rpcs_worker_only(self):
        expected_worker = {
            "archive_research_card", "block_research_job", "claim_research_job",
            "claim_research_job_by_id", "get_research_binding", "get_research_bundle",
            "get_research_evidence", "get_research_receipt", "record_research_evidence",
            "record_research_input", "record_research_supplement", "research_server_time",
            "scheduler_selfcheck", "seal_research_bundle", "staging_selfcheck",
        }
        self.assertEqual(set(http_policy48.WORKER_RPCS), expected_worker)
        self.assertEqual(set(http_policy48.ENQUEUER_RPCS),
                         {"enqueue_research_job", "research_server_time"})
        for rpc in ("record_research_input", "seal_research_bundle",
                    "get_research_bundle", "get_research_binding"):
            http_policy48.check_rpc_allowed("bfo_research_worker", rpc)
            with self.assertRaises(ArchiveError) as ctx:
                http_policy48.check_rpc_allowed("bfo_research_enqueuer", rpc)
            self.assertEqual(ctx.exception.code, "HTTP_RPC_FORBIDDEN")
            with self.assertRaises(ArchiveError) as ctx2:
                http_policy48.check_rpc_allowed("service_role", rpc)
            self.assertEqual(ctx2.exception.code, "HTTP_ROLE_FORBIDDEN")

    def test_supabase_archive48_uses_new_rpc_and_strict_headers(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        transport = CaptureTransport(b'{"id":1,"duplicate":false,"sha256":"' + b"a" * 64 + b'"}')
        client = SupabaseArchive48(
            BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
            enqueuer_key=enqueuer_key, schema="bfo_research26",
            receipt_key="r" * 40, key_id="bfo_research26-v1", transport=transport,
        )
        result = client.record_prefreeze_input(
            job_id="00000000-0000-4000-8000-000000000001", input_key="nflverse:x",
            source="nflverse-data GitHub releases",
            url="https://github.com/nflverse/nflverse-data/releases/download/x",
            kind="NFLVERSE_FILE", sha256="a" * 64, size_bytes=1,
            raw_text="x", content_bytes=None, source_id="nflverse-data-release",
            publisher="nflverse-data", prediction_input_sha256="b" * 64,
            attestation={"version": "bfo_research48.attestation.v1"},
            metadata={},
        )
        self.assertFalse(result["duplicate"])
        req = transport.requests[0]
        self.assertTrue(req["url"].endswith("/rpc/record_research_input"))
        self.assertEqual(req["headers"]["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(req["headers"]["authorization"], f"Bearer {worker_key}")
        body = json.loads(req["body"])
        self.assertEqual(body["p_input_key"], "nflverse:x")

    def test_rehearsal_env_build_archive48(self):
        saved = dict(os.environ)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                for name in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                             "RESEARCH44_STAGING_MODE", "RESEARCH48_PROSPECTIVE_MODE",
                             "RESEARCH47_PROSPECTIVE_MODE", "RESEARCH48_ATTESTATION_KEY"):
                    os.environ.pop(name, None)
                os.environ.update({
                    "RESEARCH42_REHEARSAL_MODE": "1",
                    "RESEARCH42_LOCAL_DB": str(Path(tmp) / "rehearsal.sqlite3"),
                    "RESEARCH42_RECEIPT_KEY": "r" * 40,
                    "RESEARCH42_RECEIPT_KEY_ID": "bfo_research26-v1",
                    "RESEARCH42_WORKER_ID": "rehearsal-48",
                    "RESEARCH42_WORKER_HMAC": "t" * 40,
                    "RESEARCH48_ATTESTATION_KEY": ATTESTATION_KEY,
                })
                config, prospective = worker48.config48_from_env()
                self.assertTrue(prospective)
                archive = worker48.build_archive48(config, prospective)
                self.assertIsInstance(archive, GuardedArchive48)
                self.assertIsInstance(archive.backend, LocalArchive48)
                self.assertTrue(worker48.prospective_enabled(False, {}))
                self.assertFalse(worker48.prospective_enabled(True, {}))
                self.assertTrue(worker48.prospective_enabled(True, {"RESEARCH48_PROSPECTIVE_MODE": "1"}))
        finally:
            os.environ.clear()
            os.environ.update(saved)

    def test_pgnet_diagnostic_and_render_files_exist(self):
        diag = (PKG / "tools" / "pgnet_permissions_diagnose.sql").read_text(encoding="utf-8")
        for token in ("pg_namespace", "pg_proc", "pg_class", "pg_get_userbyid",
                      "proowner", "relowner", "has_schema_privilege",
                      "has_function_privilege", "net"):
            self.assertIn(token, diag)
        admin = (PKG / "tools" / "pgnet_lockdown_admin.sql").read_text(encoding="utf-8")
        self.assertIn("revoke all on schema net", admin)
        self.assertIn("revoke all on all functions in schema net", admin)
        self.assertIn("alter function bfo_research26.scheduler48_pgnet_post() owner to", admin)
        render_doc = (PKG / "RENDER_DIAGNOSIS.md").read_text(encoding="utf-8")
        self.assertIn("srv-dcikenqvcj2c7385cbe0", render_doc)
        self.assertIn("RENDER_API_KEY", render_doc)
        self.assertIn("NO-GO", render_doc)
        render_yaml = (PKG / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("branch: research/unified-nfl-4.8", render_yaml)
        self.assertIn("healthCheckPath: /health", render_yaml)
        self.assertIn("worker48.py", (PKG / "Dockerfile").read_text(encoding="utf-8"))
        for env_name in ("SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_WORKER_KEY",
                         "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC",
                         "RESEARCH48_ATTESTATION_KEY"):
            self.assertIn(env_name, render_yaml)


if __name__ == "__main__":
    unittest.main(verbosity=2)
