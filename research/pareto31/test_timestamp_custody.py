#!/usr/bin/env python3
"""Focused tests for Pareto 3.1 RFC 3161 and OpenTimestamps custody.

Research only. NO BET. All fixtures are synthetic and local.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

import timestamp_custody as tc

UTC = timezone.utc


def _run(cmd, *, cwd=None, timeout=30):
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    env["LANG"] = "C"
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)


def _openssl(cmd, *, cwd=None):
    proc = _run(["openssl", *cmd], cwd=cwd)
    if proc.returncode != 0:
        raise AssertionError(f"openssl failed: {_run.__name__} {cmd}\n{proc.stdout}\n{proc.stderr}")
    return proc


class LocalAuthority:
    """Local OpenSSL RFC 3161 TSA used only for deterministic unit tests."""

    def __init__(self, base: Path, name: str, *, eku: str = "timeStamping", eku_critical: bool = True):
        self.name = name
        self.dir = base / name
        self.dir.mkdir(parents=True, exist_ok=True)
        self.root_key = self.dir / "root.key"
        self.root_cert = self.dir / "root.pem"
        self.tsa_key = self.dir / "tsa.key"
        self.tsa_cert = self.dir / "tsa.pem"
        self.config = self.dir / "tsa.cnf"
        self.serial = self.dir / "tsaserial"
        _openssl([
            "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(self.root_key), "-out", str(self.root_cert), "-days", "30",
            "-subj", f"/CN=P31 Test Root {name}",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign",
        ], cwd=self.dir)
        ext_lines = [
            "basicConstraints=critical,CA:FALSE",
            "keyUsage=critical,digitalSignature",
        ]
        if eku is not None:
            ext_lines.append(
                "extendedKeyUsage=" + ("critical," if eku_critical else "") + eku
            )
        ext_lines += ["subjectKeyIdentifier=hash", "authorityKeyIdentifier=keyid,issuer"]
        ext = self.dir / "tsa.ext"
        ext.write_text("\n".join(ext_lines) + "\n", encoding="utf-8")
        csr = self.dir / "tsa.csr"
        _openssl([
            "req", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(self.tsa_key), "-out", str(csr),
            "-subj", f"/CN=P31 Test TSA {name}",
        ], cwd=self.dir)
        _openssl([
            "x509", "-req", "-in", str(csr), "-CA", str(self.root_cert),
            "-CAkey", str(self.root_key), "-CAcreateserial", "-out", str(self.tsa_cert),
            "-days", "30", "-extfile", str(ext),
        ], cwd=self.dir)
        self.config.write_text(
            "[ tsa ]\n"
            "default_tsa = tsa_config1\n"
            "[ tsa_config1 ]\n"
            f"dir = {self.dir}\n"
            "serial = $dir/tsaserial\n"
            "crypto_device = builtin\n"
            "signer_cert = $dir/tsa.pem\n"
            "certs = $dir/root.pem\n"
            "signer_key = $dir/tsa.key\n"
            "signer_digest = sha256\n"
            "default_policy = 1.2.3.4.1\n"
            "other_policies = 1.2.3.4.5.6\n"
            "digests = sha256, sha384, sha512\n"
            "accuracy = secs:1, millisecs:500, microsecs:100\n"
            "clock_precision_digits = 0\n"
            "ordering = yes\n"
            "tsa_name = yes\n"
            "ess_cert_id_chain = yes\n"
            "ess_cert_id_alg = sha256\n",
            encoding="utf-8",
        )

    def trust_override(self):
        return {
            "root": str(self.root_cert),
            "root_sha256": tc.sha256_file(self.root_cert),
            "chain": None,
            "chain_sha256": None,
            "url": "https://local.invalid/tsr",
        }

    def respond(self, request_path: Path, response_path: Path) -> Path:
        self.serial.write_text("01\n", encoding="ascii")
        _openssl([
            "ts", "-reply", "-config", str(self.config),
            "-queryfile", str(request_path), "-out", str(response_path),
        ], cwd=self.dir)
        if not response_path.is_file():
            raise AssertionError("local TSA did not write a response")
        return response_path


def write_binding_fixture(
    directory: Path,
    *,
    locked: datetime,
    cutoff: datetime,
    rehearsal: bool = True,
    week: int = 16,
    tag: str = "A",
    source_manifest_sha256: str = "b" * 64,
    snapshot_bundle_sha256: str = "c" * 64,
):
    directory.mkdir(parents=True, exist_ok=True)
    lock = {
        "week": week,
        "locked": tc.iso_z(locked),
        "cut": tc.iso_z(cutoff),
        "fixture": f"SYNTHETIC_P31_TEST_{tag}_NOT_A_REAL_LOCK",
        "games": [],
    }
    lock_path = directory / "pilot-16.json"
    lock_path.write_text(json.dumps(lock, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    model_b = directory / "model_b_synthetic.json"
    model_b.write_text(json.dumps({"synthetic": "NOT_A_REAL_MODEL_B", "tag": tag}, sort_keys=True) + "\n", encoding="utf-8")
    handoff = {
        "version": "1",
        "status": "AWAITING_INDEPENDENT_RECEIPT",
        "week": week,
        "locked": tc.iso_z(locked),
        "cutoff": tc.iso_z(cutoff),
        "lock_file": lock_path.name,
        "lock_sha256": tc.sha256_file(lock_path),
        "canonical_digest": tc.canonical_lock_digest(lock),
        "execution_commit": "a" * 40,
        "source_manifest_file": "source_snapshot_manifest.csv",
        "source_manifest_sha256": source_manifest_sha256,
        "snapshot_dir": "source_snapshots",
        "snapshot_bundle_sha256": snapshot_bundle_sha256,
        "collector": "collector-test",
        "reviewer": "reviewer-test",
    }
    handoff_path = directory / "handoff.json"
    handoff_path.write_text(json.dumps(handoff, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    binding = tc.make_binding(
        handoff,
        lock_path=lock_path,
        model_b_path=model_b,
        model_b_commit="d" * 40,
        rehearsal=rehearsal,
    )
    binding_path = directory / "binding.json"
    tc.write_once(binding_path, tc.binding_bytes(binding))
    return {
        "binding": binding, "binding_path": binding_path, "handoff": handoff,
        "handoff_path": handoff_path, "lock_path": lock_path, "model_b_path": model_b,
    }


def make_ts_response(authority: LocalAuthority, binding_path: Path, directory: Path, tag: str = "r"):
    directory.mkdir(parents=True, exist_ok=True)
    request = directory / f"req_{tag}.tsq"
    response = directory / f"resp_{tag}.tsr"
    tc.create_rfc3161_request(binding_path, request)
    authority.respond(request, response)
    return request, response


def build_block_header(merkle_root: bytes, block_time: datetime, *, bad_pow: bool = False):
    version = (0x20000000).to_bytes(4, "little")
    prev = bytes.fromhex("1122" * 16)
    ts = int(block_time.timestamp()).to_bytes(4, "little")
    bits = 0x1D00FFFF if bad_pow else 0x207FFFFF
    prefix = version + prev + merkle_root + ts + bits.to_bytes(4, "little")
    for nonce in range(2_000_000):
        header = prefix + nonce.to_bytes(4, "little")
        parsed = tc.parse_bitcoin_header(header)
        if bad_pow:
            if not parsed["pow_ok"]:
                return header, parsed
        elif parsed["pow_ok"]:
            return header, parsed
    raise AssertionError("could not construct a test header with requested PoW property")


def make_confirmed_ots(
    binding_path: Path,
    out_path: Path,
    *,
    height: int,
    block_time: datetime,
    bad_pow: bool = False,
    wrong_merkle: bool = False,
    provider_block_hash: str | None = None,
):
    digest = hashlib.sha256(binding_path.read_bytes()).digest()
    root = tc.OtsTimestamp(digest)
    suffix = b"P31-TEST-PATH"
    appended = digest + suffix
    merkle = hashlib.sha256(appended).digest()
    op = tc.OtsOp(b"\xf0", suffix)
    level1 = tc.OtsTimestamp(appended)
    level2 = tc.OtsTimestamp(merkle)
    level1.ops[tc.OtsOp(b"\x08")] = level2
    root.ops[op] = level1
    level2.attestations.append(
        tc.OtsAttestation(tc.ATT_BITCOIN_TAG, tc._varuint(height), "bitcoin", height=height)
    )
    tc.write_ots_proof(out_path, tc.OtsProof(digest, root))
    header_merkle = hashlib.sha256(b"DIFFERENT-MERKLE-ROOT").digest() if wrong_merkle else merkle
    header, parsed = build_block_header(header_merkle, block_time, bad_pow=bad_pow)
    header_hex = header.hex()
    block_hash = parsed["block_hash"]
    assert isinstance(block_hash, str)
    reported_hash = provider_block_hash if provider_block_hash is not None else block_hash

    def provider(requested_height: int):
        assert requested_height == height
        return {
            "height": height,
            "header_hex": header_hex,
            "block_hash": reported_hash,
            "sources": {"mem_pool": {"block_hash": reported_hash}, "blockstream": {"block_hash": reported_hash}},
        }

    return merkle, provider, parsed


def make_pending_ots(binding_path: Path, out_path: Path, uri: str = "https://alice.btc.calendar.opentimestamps.org"):
    digest = hashlib.sha256(binding_path.read_bytes()).digest()
    root = tc.OtsTimestamp(digest)
    suffix = b"PENDING"
    op = tc.OtsOp(b"\xf0", suffix)
    child = tc.OtsTimestamp(digest + suffix)
    payload = tc._varbytes(uri.encode("utf-8"))
    child.attestations.append(tc.OtsAttestation(tc.ATT_PENDING_TAG, payload, "pending", uri=uri))
    root.ops[op] = child
    tc.write_ots_proof(out_path, tc.OtsProof(digest, root))


class TimestampCustodyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p31-test-"))
        self.now = datetime.now(UTC).replace(microsecond=0)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- binding ---------------------------------------------------------
    def test_binding_roundtrip_and_tamper(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1))
        binding = tc.load_binding(fx["binding_path"])
        self.assertEqual(tc.binding_bytes(binding), fx["binding_path"].read_bytes())
        self.assertEqual(fx["binding"]["model_b_sha256"], tc.sha256_file(fx["model_b_path"]))
        raw = bytearray(fx["binding_path"].read_bytes())
        raw[10] = ord("X") if raw[10] != ord("X") else ord("Y")
        tampered = self.tmp / "tampered_binding.json"
        tampered.write_bytes(bytes(raw))
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.load_binding(tampered)
        self.assertIn(ctx.exception.code, {"BINDING_INVALID", "BINDING_TAMPERED"})

    def test_binding_materials_reject_changes(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1))
        binding = fx["binding"]
        tc.verify_binding_materials(binding, handoff=fx["handoff"], lock_path=fx["lock_path"], model_b_path=fx["model_b_path"])
        bad_handoff = dict(fx["handoff"], source_manifest_sha256="e" * 64)
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_binding_materials(binding, handoff=bad_handoff)
        self.assertEqual(ctx.exception.code, "BINDING_MISMATCH")
        fx["model_b_path"].write_text("changed synthetic model b\n", encoding="utf-8")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_binding_materials(binding, model_b_path=fx["model_b_path"])
        self.assertEqual(ctx.exception.code, "BINDING_MISMATCH")

    def test_source_manifest_and_snapshot_bundle_binding(self):
        directory = self.tmp / "source_bind"
        snap_dir = directory / "source_snapshots"
        snap_dir.mkdir(parents=True)
        snapshot = snap_dir / "doc.txt"
        snapshot.write_text("synthetic source snapshot\n", encoding="utf-8")
        digest = tc.sha256_file(snapshot)
        captured = tc.iso_z(self.now - timedelta(minutes=1))
        manifest = directory / "source_snapshot_manifest.csv"
        manifest.write_text(
            "source_id,team,game,evidence_type,source_url,source_published_utc,captured_utc,snapshot_file,sha256,reviewer_id,reviewed_official,notes\n"
            f"s1,,,raw,https://example.com/source,,{captured},doc.txt,{digest},tester,false,synthetic test row\n",
            encoding="utf-8",
        )
        bundle = hashlib.sha256(f"doc.txt:{digest}".encode("utf-8")).hexdigest()
        fx = write_binding_fixture(
            directory, locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1),
            source_manifest_sha256=tc.sha256_file(manifest), snapshot_bundle_sha256=bundle,
        )
        checked = tc.verify_binding_materials(
            fx["binding"], manifest_path=manifest, snapshot_dir=snap_dir, now=self.now,
        )
        self.assertTrue(checked["source_manifest_match"])
        self.assertTrue(checked["snapshot_bundle_match"])
        self.assertEqual(checked["source_snapshot_count"], 1)
        snapshot.write_text("tampered source snapshot\n", encoding="utf-8")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_binding_materials(
                fx["binding"], manifest_path=manifest, snapshot_dir=snap_dir, now=self.now,
            )
        self.assertEqual(ctx.exception.code, "SOURCE_BUNDLE_MISMATCH")

    def test_real_binding_enforces_december_23_window(self):
        locked = datetime(2026, 12, 23, 15, 0, tzinfo=UTC)
        cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=UTC)
        fx = write_binding_fixture(self.tmp / "real", locked=locked, cutoff=cutoff, rehearsal=False)
        self.assertEqual(fx["binding"]["cutoff"], "2026-12-23T16:00:00Z")
        self.assertFalse(fx["binding"]["rehearsal"])
        # A non-December-23 cutoff is refused for a non-rehearsal binding.
        with self.assertRaises(tc.CustodyError) as ctx:
            write_binding_fixture(
                self.tmp / "bad_real",
                locked=datetime(2026, 12, 23, 15, 0, tzinfo=UTC),
                cutoff=datetime(2026, 12, 24, 16, 0, tzinfo=UTC),
                rehearsal=False,
            )
        self.assertEqual(ctx.exception.code, "BINDING_INVALID")
        # A lock at or after cutoff is refused.
        with self.assertRaises(tc.CustodyError) as ctx:
            write_binding_fixture(
                self.tmp / "locked_at_cutoff",
                locked=cutoff, cutoff=cutoff, rehearsal=False,
            )
        self.assertEqual(ctx.exception.code, "BINDING_INVALID")

    # --- RFC 3161 --------------------------------------------------------
    def test_rfc3161_local_positive_and_request_binding(self):
        tsa = LocalAuthority(self.tmp / "pki", "good")
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        req, resp = make_ts_response(tsa, fx["binding_path"], self.tmp / "r")
        meta = tc.verify_rfc3161_receipt(
            "local", resp, fx["binding_path"], req,
            now=self.now, trust_override=tsa.trust_override(),
        )
        self.assertEqual(meta["status"], "RFC3161_VERIFIED")
        self.assertEqual(meta["hash_algorithm"], "sha256")
        self.assertEqual(meta["message_imprint"], tc.sha256_file(fx["binding_path"]))
        self.assertEqual(meta["nonce"], tc.parse_ts_query_text(_openssl(["ts", "-query", "-in", str(req), "-text"]).stdout)["nonce"])
        self.assertGreaterEqual(meta["gen_time"], fx["binding"]["locked"])
        self.assertLess(meta["gen_time"], fx["binding"]["cutoff"])

    def test_rfc3161_alteration_rejected(self):
        tsa = LocalAuthority(self.tmp / "pki", "good")
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        req, resp = make_ts_response(tsa, fx["binding_path"], self.tmp / "r")
        binding = tc.load_binding(fx["binding_path"])
        altered = dict(binding, collector="different-collector")
        altered_path = self.tmp / "altered_binding.json"
        altered_path.write_bytes(tc.binding_bytes(altered))
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp, altered_path, req, now=self.now, trust_override=tsa.trust_override())
        self.assertEqual(ctx.exception.code, "TSA_IMPRINT_MISMATCH")

        forged = self.tmp / "forged.tsr"
        data = bytearray(resp.read_bytes())
        data[-1] ^= 0x01
        forged.write_bytes(bytes(data))
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", forged, fx["binding_path"], req, now=self.now, trust_override=tsa.trust_override())
        self.assertIn(ctx.exception.code, {"TSA_SIGNATURE_INVALID", "TSA_TOKEN_INVALID", "TSA_RESPONSE_INVALID"})

    def test_rfc3161_untrusted_certificate_and_pin_rejected(self):
        good = LocalAuthority(self.tmp / "pki", "good")
        rogue = LocalAuthority(self.tmp / "pki", "rogue")
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        req, resp = make_ts_response(rogue, fx["binding_path"], self.tmp / "r")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp, fx["binding_path"], req, now=self.now, trust_override=good.trust_override())
        self.assertEqual(ctx.exception.code, "TSA_CERT_INVALID")
        wrong_pin = dict(good.trust_override(), root_sha256="0" * 64)
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp, fx["binding_path"], req, now=self.now, trust_override=wrong_pin)
        self.assertEqual(ctx.exception.code, "TSA_TRUST_STORE_INVALID")

    def test_rfc3161_certificate_extension_policy(self):
        # OpenSSL's TSA responder refuses to sign with a bad EKU, so exercise the
        # verifier's explicit X.509 extension checks with real generated certs.
        good = LocalAuthority(self.tmp / "pki", "goodext", eku="timeStamping")
        good_text = _openssl(["x509", "-in", str(good.tsa_cert), "-noout", "-text"]).stdout
        tc._check_tsa_signer_certificate_text(good_text)
        for name, kwargs in (
            ("noncritical", {"eku": "timeStamping", "eku_critical": False}),
            ("wrongeku", {"eku": "serverAuth", "eku_critical": True}),
        ):
            tsa = LocalAuthority(self.tmp / "pki", name, **kwargs)
            text = _openssl(["x509", "-in", str(tsa.tsa_cert), "-noout", "-text"]).stdout
            with self.assertRaises(tc.CustodyError) as ctx:
                tc._check_tsa_signer_certificate_text(text)
            self.assertEqual(ctx.exception.code, "TSA_CERT_INVALID")

    def test_rfc3161_wrong_request_nonce_rejected(self):
        tsa = LocalAuthority(self.tmp / "pki", "good")
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        req1, resp1 = make_ts_response(tsa, fx["binding_path"], self.tmp / "r", tag="one")
        req2 = self.tmp / "r" / "req_two_different.tsq"
        tc.create_rfc3161_request(fx["binding_path"], req2)
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp1, fx["binding_path"], req2, now=self.now, trust_override=tsa.trust_override())
        self.assertEqual(ctx.exception.code, "REQUEST_MISMATCH")

    def test_rfc3161_late_before_lock_and_future_rejected(self):
        tsa = LocalAuthority(self.tmp / "pki", "good")
        # Late: token issued now, cutoff 30 minutes ago.
        late_fx = write_binding_fixture(
            self.tmp / "late", locked=self.now - timedelta(hours=2),
            cutoff=self.now - timedelta(minutes=30), tag="LATE",
        )
        req, resp = make_ts_response(tsa, late_fx["binding_path"], self.tmp / "late_r")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp, late_fx["binding_path"], req, now=self.now, trust_override=tsa.trust_override())
        self.assertEqual(ctx.exception.code, "LATE_RECEIPT")
        # Before lock: token issued now, lock 30 minutes in the future.
        early_fx = write_binding_fixture(
            self.tmp / "early", locked=self.now + timedelta(minutes=30),
            cutoff=self.now + timedelta(hours=2), tag="EARLY",
        )
        req2, resp2 = make_ts_response(tsa, early_fx["binding_path"], self.tmp / "early_r")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt("local", resp2, early_fx["binding_path"], req2, now=self.now, trust_override=tsa.trust_override())
        self.assertEqual(ctx.exception.code, "RECEIPT_BEFORE_LOCK")
        # Future relative to verifier clock (more than 300 seconds ahead).
        valid_fx = write_binding_fixture(
            self.tmp / "future", locked=self.now - timedelta(minutes=30),
            cutoff=self.now + timedelta(minutes=30), tag="FUTURE",
        )
        req3, resp3 = make_ts_response(tsa, valid_fx["binding_path"], self.tmp / "future_r")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_rfc3161_receipt(
                "local", resp3, valid_fx["binding_path"], req3,
                now=self.now - timedelta(minutes=10), trust_override=tsa.trust_override(),
            )
        self.assertEqual(ctx.exception.code, "RECEIPT_IN_FUTURE")

    # --- OpenTimestamps --------------------------------------------------
    def test_ots_pending_rejected_and_unconfirmed_policy(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        proof = self.tmp / "pending.ots"
        make_pending_ots(fx["binding_path"], proof)
        loaded = tc.load_ots_proof(proof)
        self.assertEqual(tc.serialize_ots_proof(loaded), proof.read_bytes())
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof, fx["binding_path"], now=self.now)
        self.assertEqual(ctx.exception.code, "OTS_UNCONFIRMED")
        pending = tc.verify_ots_receipt(proof, fx["binding_path"], now=self.now, require_confirmed=False)
        self.assertEqual(pending["status"], "OTS_PENDING")
        self.assertFalse(pending["confirmed"])

    def test_ots_confirmed_positive_and_digest_mismatch(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1))
        proof = self.tmp / "confirmed.ots"
        _, provider, parsed = make_confirmed_ots(
            fx["binding_path"], proof, height=900000, block_time=self.now - timedelta(minutes=5)
        )
        result = tc.verify_ots_receipt(proof, fx["binding_path"], now=self.now, header_provider=provider)
        self.assertEqual(result["status"], "OTS_VERIFIED")
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["attestations"][0]["height"], 900000)
        self.assertTrue(result["attestations"][0]["pow_ok"])
        other = write_binding_fixture(self.tmp / "other", locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1), tag="OTHER")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof, other["binding_path"], now=self.now, header_provider=provider)
        self.assertEqual(ctx.exception.code, "OTS_DIGEST_MISMATCH")

    def test_ots_merkle_pow_header_and_timing_rejections(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(hours=1), cutoff=self.now + timedelta(hours=1))
        # Merkle mismatch with internally consistent header and PoW
        proof = self.tmp / "wrong_merkle.ots"
        _, provider, _ = make_confirmed_ots(
            fx["binding_path"], proof, height=900001,
            block_time=self.now - timedelta(minutes=5), wrong_merkle=True,
        )
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof, fx["binding_path"], now=self.now, header_provider=provider)
        self.assertEqual(ctx.exception.code, "OTS_MERKLE_MISMATCH")
        # Bad proof of work
        proof_badpow = self.tmp / "badpow.ots"
        _, provider_badpow, _ = make_confirmed_ots(
            fx["binding_path"], proof_badpow, height=900002,
            block_time=self.now - timedelta(minutes=5), bad_pow=True,
        )
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof_badpow, fx["binding_path"], now=self.now, header_provider=provider_badpow)
        self.assertEqual(ctx.exception.code, "OTS_POW_INVALID")
        # Header/block-hash mismatch
        proof_hash = self.tmp / "badhash.ots"
        _, provider_hash, _ = make_confirmed_ots(
            fx["binding_path"], proof_hash, height=900003,
            block_time=self.now - timedelta(minutes=5), provider_block_hash="0" * 64,
        )
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof_hash, fx["binding_path"], now=self.now, header_provider=provider_hash)
        self.assertEqual(ctx.exception.code, "OTS_HEADER_INVALID")
        # Late Bitcoin block time (cutoff in the past)
        late_fx = write_binding_fixture(self.tmp / "late", locked=self.now - timedelta(hours=2), cutoff=self.now - timedelta(minutes=30), tag="LATEOTS")
        proof_late = self.tmp / "late.ots"
        _, provider_late, _ = make_confirmed_ots(
            late_fx["binding_path"], proof_late, height=900004,
            block_time=self.now - timedelta(minutes=10),
        )
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof_late, late_fx["binding_path"], now=self.now, header_provider=provider_late)
        self.assertEqual(ctx.exception.code, "OTS_LATE")
        # Bitcoin block time before lock
        early_fx = write_binding_fixture(self.tmp / "early", locked=self.now - timedelta(minutes=5), cutoff=self.now + timedelta(hours=1), tag="EARLYOTS")
        proof_early = self.tmp / "early.ots"
        _, provider_early, _ = make_confirmed_ots(
            early_fx["binding_path"], proof_early, height=900005,
            block_time=self.now - timedelta(minutes=10),
        )
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_ots_receipt(proof_early, early_fx["binding_path"], now=self.now, header_provider=provider_early)
        self.assertEqual(ctx.exception.code, "OTS_BEFORE_LOCK")

    def test_ots_invalid_encoding_and_calendar_whitelist(self):
        fx = write_binding_fixture(self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30))
        bad = self.tmp / "bad.ots"
        bad.write_bytes(b"not an ots proof")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.load_ots_proof(bad)
        self.assertEqual(ctx.exception.code, "OTS_INVALID")
        for url in (
            "https://a.pool.opentimestamps.org",
            "https://alice.btc.calendar.opentimestamps.org",
            "https://finney.calendar.eternitywall.com",
            "https://ots.btc.catallaxy.com",
        ):
            self.assertEqual(tc.validate_calendar_url(url), url.rstrip("/"))
        for url in (
            "http://a.pool.opentimestamps.org",
            "https://evil.example/digest",
            "https://a.pool.opentimestamps.org.evil.example",
            "https://a.pool.opentimestamps.org@evil.example",
        ):
            with self.assertRaises(tc.CustodyError) as ctx:
                tc.validate_calendar_url(url)
            self.assertEqual(ctx.exception.code, "OTS_CALENDAR_INVALID")

    # --- bundle policy ---------------------------------------------------
    def test_bundle_policy_and_duplicate_authority(self):
        tsa = LocalAuthority(self.tmp / "pki", "good")
        fx = write_binding_fixture(
            self.tmp / "b", locked=self.now - timedelta(minutes=30), cutoff=self.now + timedelta(minutes=30)
        )
        req, resp = make_ts_response(tsa, fx["binding_path"], self.tmp / "r")
        overrides = {"local": tsa.trust_override()}
        result = tc.verify_timestamp_bundle(
            fx["binding_path"],
            rfc3161=[{"authority": "local", "response": resp, "request": req}],
            require_rfc3161=1,
            allow_rehearsal=True,
            now=self.now,
            handoff=fx["handoff"],
            lock_path=fx["lock_path"],
            model_b_path=fx["model_b_path"],
            trust_overrides=overrides,
        )
        self.assertEqual(result["status"], "TIMESTAMP_CUSTODY_VERIFIED")
        self.assertEqual(result["rfc3161"][0]["authority"], "local")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(
                fx["binding_path"],
                rfc3161=[
                    {"authority": "local", "response": resp, "request": req},
                    {"authority": "local", "response": resp, "request": req},
                ],
                require_rfc3161=1, allow_rehearsal=True, now=self.now, trust_overrides=overrides,
            )
        self.assertEqual(ctx.exception.code, "RECEIPT_DUPLICATE_AUTHORITY")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(
                fx["binding_path"], rfc3161=[], require_rfc3161=1, allow_rehearsal=True, now=self.now, trust_overrides=overrides,
            )
        self.assertEqual(ctx.exception.code, "RECEIPT_MISSING")
        pending_proof = self.tmp / "pending.ots"
        make_pending_ots(fx["binding_path"], pending_proof)
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(
                fx["binding_path"],
                rfc3161=[{"authority": "local", "response": resp, "request": req}],
                ots_path=pending_proof, allow_rehearsal=True, now=self.now, trust_overrides=overrides,
            )
        self.assertEqual(ctx.exception.code, "OTS_UNCONFIRMED")
        # OTS-only confirmed policy
        confirmed = self.tmp / "confirmed.ots"
        _, provider, _ = make_confirmed_ots(
            fx["binding_path"], confirmed, height=910000, block_time=self.now - timedelta(minutes=2)
        )
        only_ots = tc.verify_timestamp_bundle(
            fx["binding_path"], rfc3161=[], ots_path=confirmed,
            require_rfc3161=0, require_ots=True, allow_rehearsal=True, now=self.now,
            header_provider=provider,
        )
        self.assertEqual(only_ots["status"], "TIMESTAMP_CUSTODY_VERIFIED")
        self.assertEqual(only_ots["ots"]["status"], "OTS_VERIFIED")
        with self.assertRaises(tc.CustodyError) as ctx:
            tc.verify_timestamp_bundle(
                fx["binding_path"],
                rfc3161=[{"authority": "local", "response": resp, "request": req}],
                require_rfc3161=1, now=self.now, trust_overrides=overrides,
            )
        self.assertEqual(ctx.exception.code, "REHEARSAL_BINDING")


if __name__ == "__main__":
    unittest.main(verbosity=2)
