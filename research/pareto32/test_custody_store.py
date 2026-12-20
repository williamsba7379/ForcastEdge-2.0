import base64
import io
import json
import os
import subprocess
import sys
import unittest
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import custody_store as cs

URL = "https://lsedvcyicbsjtehtnqox.supabase.co"
PUBLISHABLE = "sb_publishable_unit_test_key_1234567890"
JWT = "eyJhbGciOiJIUzI1NiJ9." + base64.urlsafe_b64encode(
    json.dumps({"role": "pareto32_custody_runner", "exp": 4102444800}).encode()
).decode().rstrip("=") + ".signature"


def make_jwt(payload):
    return "eyJhbGciOiJIUzI1NiJ9." + base64.urlsafe_b64encode(
        json.dumps(payload).encode()
    ).decode().rstrip("=") + ".sig"


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body if isinstance(body, bytes) else json.dumps(body).encode()

    def read(self, limit=-1):
        return self._body if limit < 0 else self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeOpener:
    def __init__(self, responder):
        self.responder = responder
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append({
            "url": request.full_url,
            "method": request.get_method(),
            "headers": {k.lower(): v for k, v in request.header_items()},
            "body": json.loads(request.data.decode("utf-8")),
            "timeout": timeout,
        })
        result = self.responder(self.requests[-1])
        if isinstance(result, Exception):
            raise result
        status, body = result
        if status >= 400:
            raise urllib.error.HTTPError(
                request.full_url, status, "error", {}, io.BytesIO(
                    body if isinstance(body, bytes) else json.dumps(body).encode()
                )
            )
        return FakeResponse(status, body)


def valid_fields(**overrides):
    fields = {
        "season": 2026, "week": 16, "attempt_id": "a" * 64,
        "binding_sha256": "b" * 64, "canonical_digest": "c" * 64,
        "lock_sha256": "d" * 64, "execution_commit": "e" * 40,
        "source_manifest_sha256": "f" * 64, "snapshot_bundle_sha256": "1" * 64,
        "locked_at": "2026-12-23T15:00:00Z", "cutoff_at": "2026-12-23T16:00:00Z",
        "collector": "collector-test",
    }
    fields.update(overrides)
    return fields


def row_from_fields(fields, *, phase="RESERVE", server_now="2026-12-23T15:05:00Z"):
    row = dict(fields)
    row["season"] = fields["season"]
    row["week"] = fields["week"]
    row["reserved_at"] = server_now
    row["server_now"] = server_now
    row["phase"] = phase
    row["window_start"] = "2026-12-22T16:00:00Z"
    return row


class StoreTests(unittest.TestCase):
    def test_from_env_requires_exact_names_only(self):
        with self.assertRaises(cs.CustodyStoreError) as ctx:
            cs.SupabaseCustodyStore.from_env({})
        self.assertEqual(ctx.exception.code, "CONFIG_MISSING")
        text = str(ctx.exception)
        for name in cs.ENV_NAMES:
            self.assertIn(name, text)
        with self.assertRaises(cs.CustodyStoreError) as ctx:
            cs.SupabaseCustodyStore.from_env({
                "SUPABASE_URL": URL, "SUPABASE_PUBLISHABLE_KEY": PUBLISHABLE,
                "PARETO32_CUSTODY_JWT": JWT, "PARETO32_PROJECT_REF": "productionref",
            })
        self.assertEqual(ctx.exception.code, "CONFIG_INVALID")

    def test_config_validation(self):
        bad_urls = [
            "http://lsedvcyicbsjtehtnqox.supabase.co",
            "https://example.supabase.co",
            "https://lsedvcyicbsjtehtnqox.supabase.co/rest/v1",
            "https://user:pass@lsedvcyicbsjtehtnqox.supabase.co",
            "https://lsedvcyicbsjtehtnqox.supabase.co?x=1",
        ]
        for url in bad_urls:
            with self.assertRaises(cs.CustodyStoreError, msg=url) as ctx:
                cs.SupabaseCustodyStore(url, PUBLISHABLE, JWT)
            self.assertEqual(ctx.exception.code, "CONFIG_INVALID")
        with self.assertRaises(cs.CustodyStoreError):
            cs.SupabaseCustodyStore(URL, "sb_secret_do_not_use", JWT)
        with self.assertRaises(cs.CustodyStoreError):
            cs.SupabaseCustodyStore(URL, make_jwt({"role": "service_role"}), JWT)
        with self.assertRaises(cs.CustodyStoreError):
            cs.SupabaseCustodyStore(URL, PUBLISHABLE, make_jwt({"role": "service_role"}))
        with self.assertRaises(cs.CustodyStoreError):
            cs.SupabaseCustodyStore(URL, PUBLISHABLE, make_jwt({"role": "anon"}))
        with self.assertRaises(cs.CustodyStoreError):
            cs.SupabaseCustodyStore(URL, PUBLISHABLE, make_jwt({"role": cs.RUNNER_ROLE, "exp": 1}))
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT)
        self.assertNotIn(JWT, repr(store))
        self.assertNotIn(PUBLISHABLE, repr(store))
        legacy_anon = make_jwt({"role": "anon"})
        cs.SupabaseCustodyStore(URL, legacy_anon, JWT)

    def test_server_time_sends_exact_headers_and_path(self):
        opener = FakeOpener(lambda req: (200, {"protocol": cs.PROTOCOL, "server_now": "2026-12-23T15:05:00.123+00:00"}))
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=opener)
        self.assertEqual(store.server_time(), "2026-12-23T15:05:00.123000Z")
        req = opener.requests[0]
        self.assertEqual(req["url"], URL + "/rest/v1/rpc/pareto32_server_time")
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["body"], {})
        self.assertEqual(req["headers"]["apikey"], PUBLISHABLE)
        self.assertEqual(req["headers"]["authorization"], "Bearer " + JWT)

    def test_reserve_success_and_echo_validation(self):
        opener = FakeOpener(lambda req: (200, row_from_fields(valid_fields())))
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=opener)
        record = store.reserve(**valid_fields())
        self.assertEqual(record["binding_sha256"], "b" * 64)
        self.assertEqual(record["server_now"], "2026-12-23T15:05:00Z")
        self.assertEqual(record["phase"], "RESERVE")
        req = opener.requests[0]
        self.assertEqual(req["url"], URL + "/rest/v1/rpc/pareto32_reserve_first_lock")
        self.assertEqual(req["body"]["p_binding_sha256"], "b" * 64)
        self.assertEqual(req["body"]["p_locked_at"], "2026-12-23T15:00:00Z")
        self.assertNotIn("p_phase", req["body"])

        mismatch = row_from_fields(valid_fields())
        mismatch["binding_sha256"] = "9" * 64
        store2 = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req: (200, mismatch)))
        with self.assertRaises(cs.CustodyStoreError) as ctx:
            store2.reserve(**valid_fields())
        self.assertEqual(ctx.exception.code, "STORE_RESPONSE_INVALID")

        missing = row_from_fields(valid_fields())
        missing.pop("server_now")
        store3 = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req: (200, missing)))
        with self.assertRaises(cs.CustodyStoreError) as ctx:
            store3.reserve(**valid_fields())
        self.assertEqual(ctx.exception.code, "STORE_RESPONSE_INVALID")

    def test_reserve_rejects_bad_arguments_before_network(self):
        opener = FakeOpener(lambda req: (500, {}))
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=opener)
        for overrides in (
            {"season": 2027}, {"week": 15}, {"binding_sha256": "B" * 64},
            {"execution_commit": "E" * 40}, {"collector": "   "},
        ):
            with self.assertRaises(cs.CustodyStoreError):
                store.reserve(**valid_fields(**overrides))
        self.assertEqual(opener.requests, [])

    def test_require_binding_phase_and_error_mapping(self):
        opener = FakeOpener(lambda req: (200, row_from_fields(valid_fields(), phase="GRADE", server_now="2026-12-23T16:05:00Z")))
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=opener)
        record = store.require_binding(**valid_fields(), phase="GRADE")
        self.assertEqual(record["phase"], "GRADE")
        self.assertEqual(opener.requests[0]["body"]["p_phase"], "GRADE")
        self.assertEqual(opener.requests[0]["url"], URL + "/rest/v1/rpc/pareto32_require_binding")
        with self.assertRaises(cs.CustodyStoreError):
            store.require_binding(**valid_fields(), phase="OTHER")
        self.assertEqual(len(opener.requests), 1)

        cases = [
            (400, {"message": "RESERVATION_EXISTS: duplicate"}, "RESERVATION_EXISTS"),
            (400, {"message": "DEADLINE_CLOSED: late"}, "DEADLINE_CLOSED"),
            (400, {"message": "GRADE_BEFORE_CUTOFF: early"}, "GRADE_BEFORE_CUTOFF"),
            (400, {"message": "BINDING_MISMATCH: changed"}, "BINDING_MISMATCH"),
            (401, {"message": "bad jwt"}, "STORE_AUTH_DENIED"),
            (403, {"message": "denied"}, "STORE_AUTH_DENIED"),
            (404, {"message": "not found"}, "STORE_RPC_MISSING"),
            (503, {"message": "down"}, "STORE_UNAVAILABLE"),
            (400, {"message": "some unknown failure"}, "STORE_REJECTED"),
        ]
        for status, body, expected in cases:
            local = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req, s=status, b=body: (s, b)))
            with self.assertRaises(cs.CustodyStoreError, msg=expected) as ctx:
                local.reserve(**valid_fields())
            self.assertEqual(ctx.exception.code, expected)
            self.assertNotIn(JWT, str(ctx.exception))
            self.assertNotIn(PUBLISHABLE, str(ctx.exception))

        network = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req: urllib.error.URLError("offline")))
        with self.assertRaises(cs.CustodyStoreError) as ctx:
            network.reserve(**valid_fields())
        self.assertEqual(ctx.exception.code, "STORE_UNAVAILABLE")

    def test_get_reservation_null_and_present(self):
        store_null = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req: (200, b"null")))
        self.assertIsNone(store_null.get_reservation(season=2026, week=16))
        present = row_from_fields(valid_fields(), phase="READ")
        store = cs.SupabaseCustodyStore(URL, PUBLISHABLE, JWT, opener=FakeOpener(lambda req: (200, present)))
        record = store.get_reservation(season=2026, week=16)
        self.assertEqual(record["week"], 16)
        with self.assertRaises(cs.CustodyStoreError):
            store.get_reservation(season=2026, week=15)

    def test_cli_store_status_missing_environment_reports_names_only(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "PARETO32_CUSTODY_JWT")}
        proc = subprocess.run(
            [sys.executable, str(HERE / "pareto32_cli.py"), "store-status"],
            capture_output=True, text=True, env=env, timeout=30,
        )
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["code"], "CONFIG_MISSING")
        self.assertEqual(payload["status"], "REJECTED")
        for name in cs.ENV_NAMES:
            self.assertIn(name, payload["reason"])


if __name__ == "__main__":
    unittest.main()
