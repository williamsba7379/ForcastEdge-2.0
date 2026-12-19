#!/usr/bin/env python3
"""Research 4.8 signer HTTP wake service tests (local only, no live calls)."""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import http.client
import io
import json
import os
import stat
import sys
import tempfile
import threading
import time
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
from helpers48 import MutableClock  # noqa: E402
import signer_http48  # noqa: E402

WAKE_KEY = "unit-test-only-signer-wake-hmac-0123456789abcdef012345"
WRONG_KEY = "wrong-key-0123456789abcdef0123456789abcdef"
SIGNER_KEY = "unit-test-only-signer-key-0123456789abcdef012345"


def make_request(app, *, issued=None, nonce="11111111-1111-4111-8111-111111111111",
                 action="signer_wake", key=None, extra=None, raw_override=None):
    now = int(app.clock().timestamp()) if issued is None else int(issued)
    payload = {"action": action, "issued": now, "nonce": nonce}
    if extra:
        payload.update(extra)
    raw = (raw_override if raw_override is not None else json.dumps(
        payload, separators=(",", ":"), sort_keys=True,
    ).encode("utf-8"))
    signature = hmac.new(
        (key or app.hmac_key).encode("utf-8"), raw, hashlib.sha256,
    ).hexdigest()
    return raw, {"x-research48-signature": signature}


class BlockingRunner:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.calls = 0

    def __call__(self):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        self.started.set()
        self.release.wait(timeout=10)
        with self.lock:
            self.active -= 1
        return {"status": "EVIDENCE_COMMITTED", "committed": 1, "wager": "NO BET"}


class SignerHttpServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.clock = MutableClock("2026-12-23T13:30:00Z")
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def _app(self, **kwargs):
        def default_runner():
            self.calls.append("run")
            return {"status": "EVIDENCE_COMMITTED", "committed": 1,
                    "duplicates": 0, "wager": "NO BET"}
        params = dict(
            hmac_key=WAKE_KEY,
            runner=kwargs.pop("runner", default_runner),
            clock=kwargs.pop("clock", self.clock),
            state_dir=kwargs.pop("state_dir", self.root / "state"),
            async_run=kwargs.pop("async_run", False),
        )
        params.update(kwargs)
        return signer_http48.SignerWakeApp(**params)

    def test_health_sanitized_config_and_render_usage_includes_idle_spin_down(self):
        app = self._app()
        health = app.health()
        self.assertEqual(health["status"], "READY")
        self.assertTrue(health["research_only"])
        self.assertEqual(health["wager"], "NO BET")
        self.assertEqual(health["bet"], "NO BET")
        self.assertTrue(health["wake_hmac_configured"])
        self.assertTrue(health["signer_only"])
        self.assertFalse(health["publication_only"])
        self.assertNotIn(WAKE_KEY, json.dumps(health))
        self.assertNotIn(SIGNER_KEY, json.dumps(health))
        self.assertEqual(self.calls, [])
        bound = signer_http48.render_usage_bound()
        self.assertEqual(bound["idle_spin_down_minutes"], 15.0)
        self.assertEqual(bound["per_wake_minutes"], 31.0)
        self.assertEqual(bound["total_minutes"], 93.0)
        self.assertAlmostEqual(bound["total_hours"], 1.55)
        self.assertEqual(health["render_usage_bound"]["total_minutes"], 93.0)

        blocked = self._app(hmac_key="")
        self.assertEqual(blocked.health()["status"], "BLOCKED")
        raw, headers = make_request(blocked)
        status, payload = blocked.accept(raw, headers)
        self.assertEqual(status, 503)
        self.assertEqual(payload["status"], "BLOCKED")

        with self.assertRaises(ArchiveError) as ctx:
            signer_http48.build_signer_http_from_env({"RESEARCH48_SIGNER_WAKE_HMAC": WAKE_KEY})
        self.assertEqual(ctx.exception.code, "ARCHIVE_CONFIG")
        with self.assertRaises(ArchiveError) as ctx:
            signer_http48.build_signer_http_from_env({})
        self.assertEqual(ctx.exception.code, "SIGNER_WAKE_HMAC_REQUIRED")
        with self.assertRaises(ArchiveError) as ctx:
            signer_http48.build_signer_http_from_env({
                "RESEARCH48_SIGNER_WAKE_HMAC": WAKE_KEY,
                "RESEARCH45_WORKER_KEY": "publication-secret-must-not-hold",
            })
        self.assertEqual(ctx.exception.code, "SIGNER_SECRET_FORBIDDEN")
        missing = signer_http48.missing_signer_http_config_names({})
        self.assertIn("RESEARCH48_SIGNER_WAKE_HMAC", missing)
        self.assertIn("RESEARCH45_INTAKE_KEY", missing)
        self.assertIn("SUPABASE_URL", missing)

    def test_render_signer_blueprint_is_isolated_free_and_not_publication(self):
        render_signer = (PKG / "render-signer.yaml").read_text(encoding="utf-8")
        docker_signer = (PKG / "Dockerfile.signer").read_text(encoding="utf-8")
        publication = (PKG / "render.yaml").read_text(encoding="utf-8")
        self.assertEqual(render_signer.count("- type: web"), 1)
        for token in ("forecastedge-research-48-staging-signer", "plan: free",
                      "autoDeploy: false", "Dockerfile.signer", "healthCheckPath: /health",
                      "branch: research/unified-nfl-4.8-readiness",
                      "RESEARCH48_SIGNER_WAKE_HMAC", "RESEARCH45_INTAKE_KEY",
                      "RESEARCH48_SIGNER_KEY", "RESEARCH48_WAKE_STATE_DIR"):
            self.assertIn(token, render_signer)
        for forbidden in ("RESEARCH45_WORKER_KEY", "RESEARCH45_PUBLISHER_KEY",
                          "RESEARCH42_RECEIPT_KEY", "RESEARCH42_WORKER_HMAC",
                          "RESEARCH45_ENQUEUER_KEY", "RESEARCH48_ATTESTATION_KEY"):
            self.assertNotIn(forbidden, render_signer)
        self.assertIn("signer_http48.py", docker_signer)
        self.assertNotIn("worker48.py", docker_signer)
        self.assertIn("USER research48signer", docker_signer)
        self.assertEqual(publication.count("- type: web"), 1)
        self.assertIn("worker48.py", (PKG / "Dockerfile").read_text(encoding="utf-8"))
        self.assertNotIn("RESEARCH48_SIGNER_WAKE_HMAC", publication)

    def test_signed_wake_authentication_freshness_and_fixed_action_only(self):
        app = self._app()
        # Bad signature does not consume the nonce.
        raw, headers = make_request(app, key=WRONG_KEY)
        status, payload = app.accept(raw, headers)
        self.assertEqual(status, 403)
        self.assertEqual(self.calls, [])
        # Correct signature with the same nonce now succeeds once.
        raw, headers = make_request(app)
        status, payload = app.accept(raw, headers)
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "EVIDENCE_COMMITTED")
        self.assertEqual(len(self.calls), 1)
        # Extra unknown field, wrong action and stale issued time are rejected.
        raw, headers = make_request(app, nonce="22222222-2222-4222-8222-222222222222",
                                    extra={"document": {"games": []}})
        self.assertEqual(app.accept(raw, headers)[0], 400)
        raw, headers = make_request(app, nonce="33333333-3333-4333-8333-333333333333",
                                    action="publication_tick")
        self.assertEqual(app.accept(raw, headers)[0], 400)
        raw, headers = make_request(app, nonce="44444444-4444-4444-8444-444444444444",
                                    issued=int(self.clock().timestamp()) - 151)
        self.assertEqual(app.accept(raw, headers)[0], 400)
        raw, headers = make_request(app, nonce="55555555-5555-4555-8555-555555555555")
        tampered = raw.replace(b"signer_wake", b"other_action")
        status, _ = app.accept(tampered, headers)
        self.assertEqual(status, 403)
        self.assertEqual(len(self.calls), 1)

    def test_persistent_replay_prevention_across_cold_start_restart(self):
        first = self._app()
        raw, headers = make_request(first, nonce="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
        self.assertEqual(first.accept(raw, headers)[0], 200)
        replay_status, replay = first.accept(raw, headers)
        self.assertEqual(replay_status, 409)
        self.assertEqual(replay["reason"], "WAKE_REPLAY")
        self.assertEqual(len(self.calls), 1)
        # New instance/process cold start uses the same persistent state dir.
        second = self._app()
        self.assertEqual(second.health()["status"], "READY")
        self.assertEqual(self.calls, ["run"])
        replay_status, replay = second.accept(raw, headers)
        self.assertEqual(replay_status, 409)
        self.assertEqual(replay["reason"], "WAKE_REPLAY")
        self.assertEqual(len(self.calls), 1)
        fresh_raw, fresh_headers = make_request(
            second, nonce="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        )
        self.assertEqual(second.accept(fresh_raw, fresh_headers)[0], 200)
        self.assertEqual(len(self.calls), 2)
        nonce_dir = self.root / "state" / "nonces"
        saved = nonce_dir / "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
        self.assertTrue(saved.is_file())
        self.assertEqual(stat.S_IMODE(saved.stat().st_mode) & 0o077, 0)
        self.assertNotIn(WAKE_KEY, saved.read_text(encoding="utf-8"))

    def test_concurrency_single_flight_in_process_and_across_cold_start_instances(self):
        runner = BlockingRunner()
        app = self._app(runner=runner, async_run=True)
        raw1, headers1 = make_request(app, nonce="cccccccc-cccc-4ccc-8ccc-cccccccccccc")
        status, payload = app.accept(raw1, headers1)
        self.assertEqual(status, 202)
        self.assertEqual(payload["status"], "ACCEPTED")
        self.assertTrue(runner.started.wait(timeout=5))
        self.assertTrue(app.is_active())
        raw2, headers2 = make_request(app, nonce="dddddddd-dddd-4ddd-8ddd-dddddddddddd")
        status2, payload2 = app.accept(raw2, headers2)
        self.assertEqual(status2, 409)
        self.assertEqual(payload2["reason"], "RUN_IN_PROGRESS")
        # A new cold-start instance shares the flock and also returns no-op.
        second = self._app(runner=lambda: {"status": "EVIDENCE_COMMITTED"},
                           async_run=False)
        raw3, headers3 = make_request(second, nonce="eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee")
        status3, payload3 = second.accept(raw3, headers3)
        self.assertEqual(status3, 409)
        self.assertEqual(payload3["reason"], "RUN_IN_PROGRESS")
        runner.release.set()
        deadline = time.monotonic() + 5
        while app.completed_runs < 1 and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(app.completed_runs, 1)
        self.assertEqual(runner.max_active, 1)
        self.assertFalse(app.is_active())
        raw4, headers4 = make_request(second, nonce="ffffffff-ffff-4fff-8fff-ffffffffffff")
        status4, payload4 = second.accept(raw4, headers4)
        self.assertEqual(status4, 200)
        self.assertEqual(payload4["status"], "EVIDENCE_COMMITTED")
        self.assertEqual(runner.calls, 1)
        self.assertEqual(runner.max_active, 1)

    def test_approved_window_cold_start_and_hard_deadlines(self):
        app = self._app()
        # Before approved window: authenticated but no work.
        self.clock.set("2026-12-23T12:59:59Z")
        raw, headers = make_request(app, nonce="10000000-0000-4000-8000-000000000001")
        status, payload = app.accept(raw, headers)
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "IDLE")
        self.assertEqual(payload["reason"], "BEFORE_APPROVED_WINDOW")
        self.assertEqual(self.calls, [])
        # At/after freeze and hard deadline: no work.
        for stamp, nonce in (("2026-12-23T16:00:00Z", "10000000-0000-4000-8000-000000000002"),
                             ("2026-12-23T16:30:00Z", "10000000-0000-4000-8000-000000000003")):
            self.clock.set(stamp)
            raw, headers = make_request(app, nonce=nonce)
            status, payload = app.accept(raw, headers)
            self.assertEqual(status, 200)
            self.assertEqual(payload["status"], "IDLE")
            self.assertEqual(payload["reason"], "AFTER_FREEZE_OR_HARD_DEADLINE")
        self.assertEqual(self.calls, [])
        # Cold start health does not execute a run; wake inside window does.
        cold = self._app(async_run=True)
        self.assertEqual(cold.health()["status"], "READY")
        self.assertTrue(cold.health()["cold_start_ready"])
        self.assertEqual(self.calls, [])
        # Runner crossing the hard deadline is flagged by the service; DB and
        # signer claim/write deadlines remain the hard write guard.
        self.clock.set("2026-12-23T15:59:00Z")
        def crossing_runner():
            self.calls.append("crossing")
            self.clock.set("2026-12-23T16:30:00Z")
            return {"status": "EVIDENCE_COMMITTED", "committed": 1}
        sync = self._app(runner=crossing_runner, async_run=False)
        raw, headers = make_request(sync, nonce="10000000-0000-4000-8000-000000000004")
        status, payload = sync.accept(raw, headers)
        self.assertEqual(status, 200)
        self.assertTrue(payload["result"]["hard_deadline_reached"])
        self.assertEqual(payload["wager"], "NO BET")

    def test_http_routes_hmac_and_sanitized_responses(self):
        app = self._app()
        server = signer_http48.serve_signer_http(app, "127.0.0.1", 0)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        thread.start()
        try:
            def request(method, path, body=None, headers=None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.request(method, path, body=body, headers=headers or {})
                    response = conn.getresponse()
                    data = response.read()
                    return response.status, dict(response.getheaders()), data
                finally:
                    conn.close()

            status, _, data = request("GET", "/health")
            self.assertEqual(status, 200)
            health = json.loads(data)
            self.assertEqual(health["status"], "READY")
            self.assertNotIn(WAKE_KEY, data.decode("utf-8"))
            self.assertEqual(request("GET", "/wake")[0], 405)
            self.assertEqual(request("POST", "/health", b"{}")[0], 405)
            self.assertEqual(request("GET", "/unknown")[0], 404)
            raw, headers = make_request(app, nonce="20000000-0000-4000-8000-000000000001")
            status, _, data = request("POST", "/wake", raw,
                                      {**headers, "Content-Type": "application/json"})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(data)["status"], "EVIDENCE_COMMITTED")
            self.assertNotIn(WAKE_KEY, data.decode("utf-8"))
            self.assertNotIn(SIGNER_KEY, data.decode("utf-8"))
            # Replay over HTTP returns conflict and no second run.
            status, _, data = request("POST", "/wake", raw, headers)
            self.assertEqual(status, 409)
            self.assertEqual(json.loads(data)["reason"], "WAKE_REPLAY")
            self.assertEqual(len(self.calls), 1)
            bad_raw, bad_headers = make_request(
                app, nonce="20000000-0000-4000-8000-000000000002", key=WRONG_KEY,
            )
            self.assertEqual(request("POST", "/wake", bad_raw, bad_headers)[0], 403)
            self.assertEqual(len(self.calls), 1)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_cli_config_failure_is_sanitized(self):
        env = {"RESEARCH48_SIGNER_WAKE_HMAC": WAKE_KEY,
               "RESEARCH45_WORKER_KEY": "publication-secret-value-must-not-print"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            rc = signer_http48.main(["--host", "127.0.0.1", "--port", "0"])
        self.assertEqual(rc, 1)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "BLOCKED")
        self.assertEqual(payload["reason"], "CONFIG: SIGNER_SECRET_FORBIDDEN")
        self.assertIn("RESEARCH45_WORKER_KEY", payload["forbidden_config_names"])
        self.assertNotIn(WAKE_KEY, out.getvalue())
        self.assertNotIn("publication-secret-value-must-not-print", out.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
