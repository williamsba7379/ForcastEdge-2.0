#!/usr/bin/env python3
"""HTTP, gateway and RPC permission matrix tests for Research 4.7 (local only)."""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
BASE45 = PKG.parent / "unified-nfl-4.5"
TESTS = Path(__file__).resolve().parent
for p in (str(PKG), str(BASE45), str(TESTS)):
    if p not in sys.path:
        sys.path.insert(0, p)

from archive_base import ArchiveError  # noqa: E402
import http_policy  # noqa: E402
import prefreeze  # noqa: E402
from archive47 import GuardedArchive47, LocalArchive47, SupabaseArchive47  # noqa: E402
from helpers47 import (  # noqa: E402
    BASE_URL,
    JWT_SECRET,
    MutableClock,
    OTHER_PUBLISHABLE_KEY,
    PUBLISHABLE_KEY,
    CaptureTransport,
    mint_jwt,
)
from pins import verify_runtime_pins  # noqa: E402
import worker47  # noqa: E402
from worker47 import ResearchWorker47, WorkerConfig  # noqa: E402

TICK_KEY = "unit-test-only-tick-key-0123456789abcdef0123456789abcdef"


def _http(method: str, url: str, headers=None, body=None):
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers)


class PublishableKeyHeaderTests(unittest.TestCase):
    def test_only_public_publishable_key_is_accepted_in_apikey(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        self.assertEqual(http_policy.validate_publishable_key(PUBLISHABLE_KEY), PUBLISHABLE_KEY)
        rejected = [
            "",
            "not-a-key",
            "sb_secret_abcdef1234567890",
            mint_jwt("anon"),
            mint_jwt("authenticated"),
            mint_jwt("service_role"),
            worker_key,
            enqueuer_key,
            "sb_publishable_",
            PUBLIC_KEY_WITH_SPACE := " " + PUBLISHABLE_KEY,
        ]
        for bad in rejected:
            with self.assertRaises(ArchiveError) as ctx:
                http_policy.validate_publishable_key(
                    bad, restricted_keys=(worker_key, enqueuer_key, PUBLISHABLE_KEY))
            self.assertEqual(ctx.exception.code, "ARCHIVE_CONFIG")
            if bad and len(bad) > len("sb_publishable_"):
                self.assertNotIn(bad, str(ctx.exception))

    def test_archive47_rejects_bad_publishable_key_and_wrong_role_keys(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        for bad in (mint_jwt("anon"), mint_jwt("service_role"), mint_jwt("authenticated"),
                    enqueuer_key, "sb_secret_abcdef1234567890"):
            with self.assertRaises(ArchiveError):
                SupabaseArchive47(BASE_URL, worker_key, publishable_key=bad)
        for role in ("service_role", "anon", "authenticated", "postgres"):
            with self.assertRaises(ArchiveError):
                SupabaseArchive47(BASE_URL, mint_jwt(role), publishable_key=PUBLISHABLE_KEY)
        with self.assertRaises(ArchiveError):
            SupabaseArchive47(BASE_URL, enqueuer_key, publishable_key=PUBLISHABLE_KEY)
        with self.assertRaises(ArchiveError):
            SupabaseArchive47(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
                              enqueuer_key=worker_key)

    def test_restricted_jwt_only_in_authorization_and_enqueuer_only_enqueues(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        transport = CaptureTransport(response=b'{"id": "job-1"}')
        archive = SupabaseArchive47(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
                                    enqueuer_key=enqueuer_key, transport=transport)
        archive.enqueue_job("k", 2026, 16, "slot-1", "2026-12-23T16:00:00Z",
                            "2026-12-23T16:30:00Z", "2026-12-24T16:00:00Z",
                            {"research_only": True, "wager": "NO BET"})
        headers = transport.requests[-1]["headers"]
        self.assertEqual(headers["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(headers["authorization"], f"Bearer {enqueuer_key}")
        self.assertNotIn(enqueuer_key, headers["apikey"])
        transport.response = b"null"
        archive.claim_job("worker-1")
        headers = transport.requests[-1]["headers"]
        self.assertEqual(headers["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(headers["authorization"], f"Bearer {worker_key}")
        for req in transport.requests:
            for name, value in req["headers"].items():
                if name == "authorization":
                    continue
                self.assertNotIn(worker_key, value)
                self.assertNotIn(enqueuer_key, value)
        # Wrong role at the client boundary fails before any HTTP request.
        before = len(transport.requests)
        with self.assertRaises(ArchiveError) as ctx:
            archive._rpc("claim_research_job", {}, key=enqueuer_key)
        self.assertEqual(ctx.exception.code, "HTTP_ROLE_FORBIDDEN")
        self.assertEqual(len(transport.requests), before)
        # Worker key cannot be used as the enqueuer credential.
        no_enq = SupabaseArchive47(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
                                   transport=transport)
        with self.assertRaises(ArchiveError) as ctx:
            no_enq.enqueue_job("k2", 2026, 16, "slot-2", "2026-12-23T16:00:00Z",
                               "2026-12-23T16:30:00Z", "2026-12-24T16:00:00Z",
                               {"research_only": True, "wager": "NO BET"})
        self.assertEqual(ctx.exception.code, "HTTP_ROLE_FORBIDDEN")

    def test_header_builder_rejects_wrong_role_and_restricted_apikey(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        headers = http_policy.build_archive_headers(PUBLISHABLE_KEY, worker_key,
                                                    "bfo_research_worker")
        self.assertEqual(headers["apikey"], PUBLISHABLE_KEY)
        self.assertEqual(headers["Authorization"], f"Bearer {worker_key}")
        for token, role in ((worker_key, "bfo_research_enqueuer"),
                            (enqueuer_key, "bfo_research_worker"),
                            (mint_jwt("service_role"), "bfo_research_worker")):
            with self.assertRaises(ArchiveError):
                http_policy.build_archive_headers(PUBLISHABLE_KEY, token, role)
        with self.assertRaises(ArchiveError):
            http_policy.build_archive_headers(worker_key, worker_key, "bfo_research_worker")


class GatewayRpcPermissionMatrixTests(unittest.TestCase):
    def setUp(self):
        self.worker_key = mint_jwt("bfo_research_worker")
        self.enqueuer_key = mint_jwt("bfo_research_enqueuer")
        self.gateway = http_policy.GatewayPolicy(PUBLISHABLE_KEY, self.worker_key, self.enqueuer_key)
        self.good_headers = {"apikey": PUBLISHABLE_KEY}
        self.matrix = {}

    def test_full_role_rpc_matrix(self):
        all_roles = ("bfo_research_worker", "bfo_research_enqueuer", "anon",
                     "authenticated", "service_role")
        for role in all_roles:
            self.matrix[role] = {}
            token = {"bfo_research_worker": self.worker_key,
                     "bfo_research_enqueuer": self.enqueuer_key}.get(role, mint_jwt(role))
            for rpc in sorted(http_policy.ALL_RPCS | {"not_a_real_rpc"}):
                headers = {"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {token}"}
                try:
                    out = self.gateway.authorize("POST", f"/rest/v1/rpc/{rpc}", headers)
                    self.matrix[role][rpc] = out["role"]
                except http_policy.HTTPBoundaryError as exc:
                    self.matrix[role][rpc] = exc.status
                    self.assertIn(exc.status, (401, 403, 404))
        worker_allowed = {r for r, v in self.matrix["bfo_research_worker"].items() if v == "bfo_research_worker"}
        enqueuer_allowed = {r for r, v in self.matrix["bfo_research_enqueuer"].items() if v == "bfo_research_enqueuer"}
        self.assertEqual(worker_allowed, set(http_policy.WORKER_RPCS))
        self.assertEqual(enqueuer_allowed, set(http_policy.ENQUEUER_RPCS))
        self.assertNotIn("enqueue_research_job", worker_allowed)
        self.assertNotIn("get_research_evidence", enqueuer_allowed)
        for role in ("anon", "authenticated", "service_role"):
            self.assertTrue(all(isinstance(v, int) for v in self.matrix[role].values()), role)
        # Wrong role is rejected at the HTTP layer with 403.
        self.assertEqual(self.matrix["bfo_research_worker"]["enqueue_research_job"], 403)
        self.assertEqual(self.matrix["bfo_research_enqueuer"]["claim_research_job"], 403)
        self.assertEqual(self.matrix["bfo_research_worker"]["not_a_real_rpc"], 404)
        print("RPC_MATRIX", json.dumps(self.matrix, sort_keys=True))

    def test_gateway_rejects_bad_headers_methods_and_paths(self):
        headers = {"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {self.worker_key}"}
        for bad in (mint_jwt("anon"), mint_jwt("service_role"), mint_jwt("authenticated"),
                    self.worker_key, self.enqueuer_key, "sb_secret_abcdef1234567890"):
            with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
                self.gateway.authorize("POST", "/rest/v1/rpc/research_server_time",
                                       {"apikey": bad, "Authorization": f"Bearer {self.worker_key}"})
            self.assertEqual(ctx.exception.status, 401)
        with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
            self.gateway.authorize("GET", "/rest/v1/rpc/research_server_time", headers)
        self.assertEqual(ctx.exception.status, 405)
        for method, path, expected in (
            ("GET", "/rest/v1/jobs", 405), ("POST", "/rest/v1/jobs", 404),
            ("POST", "/rest/v1/rpc/", 404), ("POST", "/rest/v1/rpc/a/b", 404),
            ("POST", "/rest/v1/rpc/unknown", 404),
        ):
            with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
                self.gateway.authorize(method, path, headers)
            self.assertEqual(ctx.exception.status, expected, f"{method} {path}")
        with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
            self.gateway.authorize("POST", "/rest/v1/rpc/claim_research_job",
                                   {"apikey": PUBLISHABLE_KEY})
        self.assertEqual(ctx.exception.status, 401)
        with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
            self.gateway.authorize("POST", "/rest/v1/rpc/claim_research_job",
                                   {**headers, "Transfer-Encoding": "chunked"})
        self.assertEqual(ctx.exception.status, 400)

    def test_migration_sql_grants_match_the_permission_matrix(self):
        sql4 = (PKG.parent / "unified-nfl-4.5" / "migrations" / "004_bfo_research26_restricted_roles.sql").read_text(encoding="utf-8")
        sql5 = (PKG.parent / "unified-nfl-4.5" / "migrations" / "005_bfo_research26_scheduler_pg_cron.sql").read_text(encoding="utf-8")
        sql7 = (PKG / "migrations" / "007_research47_source_auth.sql").read_text(encoding="utf-8")
        combined = sql4 + "\n" + sql5 + "\n" + sql7
        worker_only = re.findall(r"grant execute on function bfo_research26\.(\w+)\([^;]*to bfo_research_worker;", combined, re.S)
        enqueuer_only = re.findall(r"grant execute on function bfo_research26\.(\w+)\([^;]*to bfo_research_enqueuer;", combined, re.S)
        self.assertEqual(set(worker_only) | set(enqueuer_only), set(http_policy.ALL_RPCS))
        self.assertEqual(set(worker_only), set(http_policy.WORKER_RPCS))
        self.assertEqual(set(enqueuer_only), set(http_policy.ENQUEUER_RPCS))
        for line in sql7.splitlines():
            if line.strip().startswith("grant execute"):
                self.assertNotIn("service_role", line)
                self.assertNotIn("anon", line)
                self.assertNotIn("authenticated", line)
                self.assertNotIn("public", line)
        self.assertIn("get_research_evidence(uuid) to bfo_research_worker", sql7)


class RenderRouteTests(unittest.TestCase):
    def test_route_policy_matrix_has_no_extra_public_route_or_verb(self):
        verbs = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
        paths = ("/health", "/tick", "/", "/health/", "/tick?x=1", "/metrics", "/debug")
        observed = {}
        for path in paths:
            observed[path] = {}
            for verb in verbs:
                status, action, allow = http_policy.route_policy(verb, path)
                observed[path][verb] = status or action
                if path == "/health" and verb == "GET":
                    self.assertEqual(action, "health")
                elif path == "/tick" and verb == "POST":
                    self.assertEqual(action, "tick")
                elif path in ("/health", "/tick"):
                    self.assertEqual(status, 405)
                    self.assertEqual(allow, "GET" if path == "/health" else "POST")
                else:
                    self.assertEqual(status, 404)
        print("ROUTE_MATRIX", json.dumps(observed, sort_keys=True))


class RenderHttpServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.clock = MutableClock("2026-12-18T12:00:00Z")
        key = "unit-test-only-receipt-key-0123456789abcdef01234567"
        cls.archive_backend = LocalArchive47(Path(cls.tmp.name) / "archive.sqlite3", key, clock=cls.clock)
        config = WorkerConfig(
            worker_id="http-test-worker", receipt_key=key, staging_mode=True,
            revision="test-revision", tick_hmac_key=TICK_KEY, max_jobs_per_tick=1,
            poll_seconds=30,
        )
        cls.worker = ResearchWorker47(
            GuardedArchive47(cls.archive_backend, now_fn=cls.clock, prospective=False, enforce_card_gate=False),
            config, clock=cls.clock,
        )
        pins = verify_runtime_pins()
        cls.server = worker47.serve_worker(cls.worker, "127.0.0.1", 0, clock=cls.clock)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def signed_tick(self, issued: int, body: dict | None = None):
        raw = json.dumps(body if body is not None else {"issued": issued, "nonce": "n-1"},
                         separators=(",", ":")).encode()
        sig = hmac.new(TICK_KEY.encode(), raw, hashlib.sha256).hexdigest()
        return raw, {"Content-Type": "application/json", "X-Research42-Signature": sig}

    def test_health_leaks_no_secrets_and_no_extra_methods(self):
        status, body, headers = _http("GET", self.url("/health"))
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["research_only"])
        self.assertEqual(payload["wager"], "NO BET")
        self.assertTrue(payload["tick_configured"])
        secrets = [TICK_KEY, self.worker.config.receipt_key, JWT_SECRET]
        http_policy.assert_health_safe(payload, secrets)
        text = body.decode().lower()
        for key in ("authorization", "apikey", "bearer", "receipt_key", "worker_key", "hmac\":"):
            self.assertNotIn(key, text)
        # No extra public route or verb.
        for method, path, expected in (
            ("GET", "/", 404), ("GET", "/metrics", 404), ("GET", "/tick", 405),
            ("POST", "/health", 405), ("PUT", "/tick", 405), ("DELETE", "/health", 405),
            ("PATCH", "/tick", 405), ("OPTIONS", "/health", 405), ("HEAD", "/health", 405),
            ("GET", "/tick?x=1", 404), ("POST", "/", 404),
        ):
            status, _, hdrs = _http(method, self.url(path))
            self.assertEqual(status, expected, f"{method} {path}")
            if expected == 405:
                self.assertIn("Allow", hdrs)

    def test_tick_requires_valid_hmac_body_and_freshness(self):
        good_raw, good_headers = self.signed_tick(int(self.clock().timestamp()))
        status, body, _ = _http("POST", self.url("/tick"), headers=good_headers, body=good_raw)
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["status"], "IDLE")
        # Unsigned.
        status, _, _ = _http("POST", self.url("/tick"), headers={"Content-Type": "application/json"},
                             body=good_raw)
        self.assertEqual(status, 403)
        # Wrong signature.
        bad_headers = {**good_headers, "X-Research42-Signature": "0" * 64}
        status, _, _ = _http("POST", self.url("/tick"), headers=bad_headers, body=good_raw)
        self.assertEqual(status, 403)
        # Stale signed request.
        old = int(self.clock().timestamp()) - 151
        raw, headers = self.signed_tick(old)
        status, _, _ = _http("POST", self.url("/tick"), headers=headers, body=raw)
        self.assertEqual(status, 400)
        # Invalid body / wrong length.
        status, _, _ = _http("POST", self.url("/tick"), headers=good_headers, body=b"")
        self.assertEqual(status, 413)
        raw2, headers2 = self.signed_tick(int(self.clock().timestamp()))
        headers2 = {k.lower(): v for k, v in headers2.items()}
        headers2["content-length"] = str(len(raw2) + 10)
        with self.assertRaises(http_policy.HTTPBoundaryError) as ctx:
            http_policy.verify_tick_request(headers2, raw2, tick_key=TICK_KEY, clock=self.clock())
        self.assertEqual(ctx.exception.status, 413)
        big = b"x" * 4097
        status, _, _ = _http("POST", self.url("/tick"), headers={"Content-Type": "application/json"}, body=big)
        self.assertEqual(status, 413)
        # Wrong method/path on tick.
        status, _, _ = _http("GET", self.url("/tick"))
        self.assertEqual(status, 405)
        status, _, _ = _http("POST", self.url("/tick/extra"), headers=good_headers, body=good_raw)
        self.assertEqual(status, 404)

    def test_health_safe_guard_rejects_secret_values(self):
        payload = http_policy.health_payload(
            version="x", revision="r", worker_id="w", rehearsal_mode=False,
            staging_mode=True, live_acquisition=False, pins={}, tick_configured=True,
        )
        with self.assertRaises(ArchiveError):
            http_policy.assert_health_safe({**payload, "leak": TICK_KEY}, [TICK_KEY])
        with self.assertRaises(ArchiveError):
            http_policy.assert_health_safe({**payload, "authorization": "x"}, [TICK_KEY])

    def test_health_with_remote_archive_never_returns_keys(self):
        worker_key = mint_jwt("bfo_research_worker")
        enqueuer_key = mint_jwt("bfo_research_enqueuer")
        backend = SupabaseArchive47(BASE_URL, worker_key, publishable_key=PUBLISHABLE_KEY,
                                    enqueuer_key=enqueuer_key, receipt_key="r" * 40,
                                    transport=CaptureTransport())
        config = WorkerConfig(worker_id="remote-health", receipt_key="r" * 40, tick_hmac_key=TICK_KEY,
                              revision="remote-test")
        worker = ResearchWorker47(GuardedArchive47(backend), config,
                                  clock=MutableClock("2026-12-18T12:00:00Z"))
        payload = worker47._worker_health(worker, verify_runtime_pins())
        http_policy.assert_health_safe(payload, [TICK_KEY, "r" * 40, worker_key, enqueuer_key, PUBLISHABLE_KEY])


if __name__ == "__main__":
    unittest.main(verbosity=2)
