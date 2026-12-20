"""Real OpenSSL dual RFC 3161 + source-manifest cryptographic tests for Pareto 3.2.

These tests use real generated X.509 roots/TSA certificates and OpenSSL
`ts -reply` / `ts -verify`, plus real source snapshot manifests. Because the
local system clock is 2026-12-20 (before the real Week 16 lock window), the
fixture uses a rehearsal-mode binding (locked=now-30m, cutoff=now+30m) and
allow_rehearsal=True only at the Pareto 3.1 timestamp layer. The integrated
Pareto 3.2 gate itself rejects rehearsal bindings unconditionally (covered in
test_integration.py).
"""
import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "pareto31", ROOT / "pareto3" / "readiness", ROOT / "pareto3", Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import timestamp_custody as tc  # noqa: E402
from test_timestamp_custody import LocalAuthority, make_ts_response, write_binding_fixture  # noqa: E402
import integration  # noqa: E402

UTC = timezone.utc


def build_source_fixture(directory: Path, now: datetime):
    snap_dir = directory / "source_snapshots"
    snap_dir.mkdir(parents=True)
    snapshot = snap_dir / "doc.txt"
    snapshot.write_text("Pareto 3.2 synthetic source snapshot\n", encoding="utf-8")
    digest = tc.sha256_file(snapshot)
    captured = tc.iso_z(now - timedelta(minutes=1))
    manifest = directory / "source_snapshot_manifest.csv"
    manifest.write_text(
        "source_id,team,game,evidence_type,source_url,source_published_utc,captured_utc,"
        "snapshot_file,sha256,reviewer_id,reviewed_official,notes\n"
        f"p32-source,,,raw,https://example.com/p32-source,,{captured},doc.txt,{digest},"
        "tester,false,synthetic Pareto 3.2 crypto test row\n",
        encoding="utf-8",
    )
    bundle = hashlib.sha256(f"doc.txt:{digest}".encode("utf-8")).hexdigest()
    fx = write_binding_fixture(
        directory, locked=now - timedelta(minutes=30), cutoff=now + timedelta(minutes=30),
        rehearsal=True, source_manifest_sha256=tc.sha256_file(manifest),
        snapshot_bundle_sha256=bundle,
    )
    fx["manifest"] = manifest
    fx["snap_dir"] = snap_dir
    fx["snapshot"] = snapshot
    return fx


class Pareto32CryptoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="p32-crypto-")
        cls.root = Path(cls._tmp.name)
        cls.now = datetime.now(UTC).replace(microsecond=0)
        cls.alpha = LocalAuthority(cls.root / "pki", "alpha")
        cls.beta = LocalAuthority(cls.root / "pki", "beta")
        cls.fixture_root = cls.root / "fixture"
        cls.fixture_root.mkdir()
        cls.fx = build_source_fixture(cls.fixture_root, cls.now)
        cls.receipts = []
        for name, authority in (("alpha", cls.alpha), ("beta", cls.beta)):
            req, resp = make_ts_response(authority, cls.fx["binding_path"], cls.root / "ts", name)
            cls.receipts.append({"authority": name, "request": req, "response": resp})
        cls.trust = {"alpha": cls.alpha.trust_override(), "beta": cls.beta.trust_override()}

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def bundle(self, **kwargs):
        params = dict(
            rfc3161=self.receipts, require_rfc3161=2, require_ots=False,
            allow_rehearsal=True, trust_overrides=self.trust, now=self.now,
            handoff=self.fx["handoff"], lock_path=self.fx["lock_path"],
            model_b_path=self.fx["model_b_path"], manifest_path=self.fx["manifest"],
            snapshot_dir=self.fx["snap_dir"],
        )
        params.update(kwargs)
        return tc.verify_timestamp_bundle(self.fx["binding_path"], **params)

    def test_dual_real_rfc3161_and_source_manifest_verify(self):
        result = self.bundle()
        self.assertEqual(result["status"], "TIMESTAMP_CUSTODY_VERIFIED")
        self.assertEqual([r["authority"] for r in result["rfc3161"]], ["alpha", "beta"])
        self.assertNotEqual(result["rfc3161"][0]["response_sha256"], result["rfc3161"][1]["response_sha256"])
        self.assertEqual(result["rfc3161"][0]["gen_time"], result["rfc3161"][1]["gen_time"])
        self.assertTrue(result["materials"]["handoff_match"])
        self.assertTrue(result["materials"]["lock_match"])
        self.assertTrue(result["materials"]["model_b_match"])
        self.assertTrue(result["materials"]["source_manifest_match"])
        self.assertTrue(result["materials"]["snapshot_bundle_match"])
        self.assertEqual(result["materials"]["source_snapshot_count"], 1)
        expected_imprint = tc.sha256_file(self.fx["binding_path"])
        self.assertEqual(result["binding_sha256"], expected_imprint)
        for item in self.receipts:
            meta = tc.verify_rfc3161_receipt(
                item["authority"], item["response"], self.fx["binding_path"], item["request"],
                now=self.now, trust_override=self.trust[item["authority"]],
            )
            self.assertEqual(meta["message_imprint"], expected_imprint)
            self.assertEqual(meta["status"], "RFC3161_VERIFIED")
        # Original requests exist as real DER TSQ files.
        for item in self.receipts:
            self.assertTrue(Path(item["request"]).is_file())
            self.assertTrue(Path(item["response"]).is_file())
            self.assertGreater(Path(item["request"]).stat().st_size, 50)

    def test_official_policy_rejects_rehearsal_binding_with_real_receipts(self):
        with self.assertRaises(tc.CustodyError) as ctx:
            self.bundle(allow_rehearsal=False)
        self.assertEqual(ctx.exception.code, "REHEARSAL_BINDING")

    def test_policy_requires_two_when_only_one_receipt_is_supplied(self):
        with self.assertRaises(tc.CustodyError) as ctx:
            self.bundle(rfc3161=[self.receipts[0]], require_rfc3161=2)
        self.assertEqual(ctx.exception.code, "RECEIPT_MISSING")

    def test_duplicate_authority_and_request_mismatch_rejected(self):
        duplicate = [self.receipts[0], dict(self.receipts[0], response=self.receipts[1]["response"])]
        with self.assertRaises(tc.CustodyError) as ctx:
            self.bundle(rfc3161=duplicate)
        self.assertEqual(ctx.exception.code, "RECEIPT_DUPLICATE_AUTHORITY")
        wrong_request = [
            self.receipts[0],
            dict(self.receipts[1], request=self.receipts[0]["request"]),
        ]
        with self.assertRaises(tc.CustodyError) as ctx:
            self.bundle(rfc3161=wrong_request)
        self.assertEqual(ctx.exception.code, "REQUEST_MISMATCH")

    def test_untrusted_certificate_and_altered_binding_rejected(self):
        # A beta token presented as alpha must fail against alpha's pinned root.
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt(
                "alpha", self.receipts[1]["response"], self.fx["binding_path"],
                self.receipts[0]["request"], now=self.now, trust_override=self.alpha.trust_override(),
            )
        self.assertIn(ctx.exception.code, {"TSA_CERT_INVALID", "TSA_SIGNATURE_INVALID", "TSA_IMPRINT_MISMATCH"})
        binding = tc.load_binding(self.fx["binding_path"])
        altered = dict(binding, collector="altered-collector")
        altered_path = self.root / "altered_binding.json"
        altered_path.write_bytes(tc.binding_bytes(altered))
        for item in self.receipts:
            with self.assertRaises(tc.CustodyError) as ctx:
                tc.verify_rfc3161_receipt(
                    item["authority"], item["response"], altered_path, item["request"],
                    now=self.now, trust_override=self.trust[item["authority"]],
                )
            self.assertEqual(ctx.exception.code, "TSA_IMPRINT_MISMATCH")

    def test_tampered_source_snapshot_and_manifest_rejected(self):
        work = self.root / "tamper"
        fx = build_source_fixture(work, self.now)
        receipts = []
        for name, authority in (("alpha", self.alpha), ("beta", self.beta)):
            req, resp = make_ts_response(authority, fx["binding_path"], work / "ts", name)
            receipts.append({"authority": name, "request": req, "response": resp})
        common = dict(
            rfc3161=receipts, require_rfc3161=2, require_ots=False, allow_rehearsal=True,
            trust_overrides=self.trust, now=self.now, handoff=fx["handoff"],
            lock_path=fx["lock_path"], model_b_path=fx["model_b_path"],
            manifest_path=fx["manifest"], snapshot_dir=fx["snap_dir"],
        )
        tc.verify_timestamp_bundle(fx["binding_path"], **common)
        fx["snapshot"].write_text("tampered source snapshot\n", encoding="utf-8")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(fx["binding_path"], **common)
        self.assertEqual(ctx.exception.code, "SOURCE_BUNDLE_MISMATCH")
        fx["snapshot"].write_text("Pareto 3.2 synthetic source snapshot\n", encoding="utf-8")
        manifest = fx["manifest"]
        manifest.write_text(manifest.read_text(encoding="utf-8") + "extra,row\n", encoding="utf-8")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(fx["binding_path"], **common)
        self.assertEqual(ctx.exception.code, "SOURCE_BUNDLE_MISMATCH")

    def test_integrated_receipt_validator_rejects_missing_request(self):
        items = [{"authority": "alpha"}, {"authority": "beta"}]
        with self.assertRaises(tc.CustodyError) as ctx:
            integration._validate_receipts(items)
        self.assertEqual(ctx.exception.code, "RECEIPT_INVALID")
        with self.assertRaises(tc.CustodyError) as ctx:
            integration._validate_receipts([
                {"authority": "alpha", "response": "a", "request": "b"},
                {"authority": "alpha", "response": "c", "request": "d"},
            ])
        self.assertEqual(ctx.exception.code, "RECEIPT_DUPLICATE_AUTHORITY")
        ok = integration._validate_receipts([
            {"authority": "alpha", "response": "a", "request": "b"},
            {"authority": "beta", "response": "c", "request": "d"},
        ])
        self.assertEqual(len(ok), 2)


if __name__ == "__main__":
    unittest.main()
