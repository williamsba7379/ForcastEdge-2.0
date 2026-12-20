"""ATS 3.5 tests: TSA custody, OTS pending rejection, archive and Week 16."""
import base64
import copy
import csv
import gzip
import hashlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from ats34 import archive, collector, evidence
from ats34.protocol import ET, EVIDENCE_CLASSES, freeze_utc, parse_utc, zulu
from ats35 import (
    custodied_archive,
    ots,
    probe,
    protocol,
    rehearse,
    synthetic_tsa,
    tsa,
    week16,
)

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
LOCK_SHA = {
    "ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
    "ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
    "ats32/features.csv": "f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889",
    "ats32/weather_raw.jsonl.gz": "ffe99cc29978a4791ca38d15378f659d0cc50bfd84b30a5a60e4b192b415dd65",
    "ats32/reference/airports.csv": "c12105094b040c7b1223a33f79bbe7a15947282da50e6d773a0733a56227c30e",
    "ats33/features33.csv": "aaeae9cd35d590330c23ec38f66e25d5a961dd2966c3190eb1125e78dff2bec5",
    "ats33/PREREGISTRATION.md": "816020b7a69b3a1204bcc0752c21a05846eff4604fde648792212fba2eb91ea6",
    "ats33/source_manifest.json": "faff068bf86ef651c2d5746c48876adc2e63596b12cffd9ba94547b3bf90df9f",
    "ats33/report_summary.json": "790ef746ce2fe88b1956909eba1f12310f814f6ef71dd9376e8cdbb5ad438335",
    "ats34/source_manifest.json": "325235fe0dbff080fae15b58e6dd6e39b660a1b41636002c321fa9a15823472b",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def recompute_receipt_hash(rec):
    body = {k: v for k, v in rec.items() if k != "receipt_sha256"}
    rec["receipt_sha256"] = tsa.sha256_bytes(tsa.canonical_json(body))
    return rec


class ATS35Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.base = Path(cls._td.name)
        cls.tsa_a = synthetic_tsa.SyntheticTSA("synth_a", "Synthetic TSA Operator A")
        cls.tsa_b = synthetic_tsa.SyntheticTSA("synth_b", "Synthetic TSA Operator B")
        cls.anchors = {**cls.tsa_a.anchors(), **cls.tsa_b.anchors()}
        cls.rehearsal_dir = cls.base / "rehearsal"
        cls.rehearsal = rehearse.run_rehearsal(cls.rehearsal_dir)
        cls.now = datetime.now(timezone.utc).replace(microsecond=0)
        cls.not_before = cls.now - timedelta(seconds=2)
        cls.cutoff = cls.now + timedelta(minutes=10)
        cls.verify_now = cls.now + timedelta(minutes=1)
        cls.binding = tsa.make_binding_probe("ats35-unit-test", cls.now)
        cls.bdig = tsa.binding_digest(cls.binding)
        cls.receipt_a = synthetic_tsa.fresh_receipt(
            cls.tsa_a, cls.bdig, not_before_utc=cls.not_before,
            cutoff_utc=cls.cutoff, now_utc=cls.now)
        cls.receipt_b = synthetic_tsa.fresh_receipt(
            cls.tsa_b, cls.bdig, not_before_utc=cls.not_before,
            cutoff_utc=cls.cutoff, now_utc=cls.now)

    @classmethod
    def tearDownClass(cls):
        cls.tsa_a.close()
        cls.tsa_b.close()
        cls._td.cleanup()

    # ---- protocol and preserved locked files ----
    def test_protocol_locked_files_and_no_2027(self):
        for rel, expected in LOCK_SHA.items():
            self.assertEqual(sha(SPREADS / rel), expected, rel)
        self.assertEqual(
            sha(SPREADS / "ats31/protocol_2027.md"),
            "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26")
        self.assertEqual(protocol.SECONDARY_MODELS, (
            "movement", "ats33_market_disruption", "ats33_market_agreement_only",
            "ats32_market_trenches"))
        self.assertEqual(protocol.MODES, ("full", "select"))
        with self.assertRaises(ValueError):
            protocol.freeze_utc(2027, 1)
        with (SPREADS / "ats3/inputs.csv").open(newline="") as f:
            inputs = list(csv.DictReader(f))
        with (SPREADS / "ats32/features.csv").open(newline="") as f:
            feats = list(csv.DictReader(f))
        self.assertFalse(any(r["game"].startswith("2027_") for r in inputs + feats))
        anchors = tsa.load_anchors()
        self.assertGreaterEqual(len(anchors), 4)
        self.assertEqual(len({a["operator"] for a in anchors.values()}), len(anchors))
        for aid, a in anchors.items():
            self.assertTrue(Path(a["ca_path"]).exists())
            self.assertEqual(a["authority_id"], aid)
        self.assertIn("freetsa", anchors)
        self.assertIn("digicert", anchors)
        self.assertIn("sectigo", anchors)
        self.assertEqual(protocol.NO_BET, "NO BET")

    def test_pinned_anchor_tamper_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            shutil.copy(ROOT / "anchors.json", td / "anchors.json")
            shutil.copytree(ROOT / "anchors", td / "anchors")
            tsa.load_anchors(td / "anchors.json")
            p = td / "anchors/freetsa_root.pem"
            raw = bytearray(p.read_bytes())
            raw[len(raw) // 2] = ord("A") if raw[len(raw) // 2] != ord("A") else ord("B")
            p.write_bytes(bytes(raw))
            with self.assertRaises(tsa.TSAError):
                tsa.load_anchors(td / "anchors.json")
        anchors = tsa.load_anchors()
        bad = self.receipt_a.copy()
        bad["anchor_root_der_sha256"] = "0" * 64
        recompute_receipt_hash(bad)
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_receipt(bad, self.bdig, self.not_before, self.cutoff, self.anchors,
                               now_utc=self.verify_now)

    # ---- live real receipts and OTS probes ----
    def test_live_real_tsa_receipts_and_ots_pending(self):
        live = json.loads((ROOT / "live_tsa_receipts.json").read_text())
        self.assertEqual(live["status"], "PASS_TWO_PLUS_INDEPENDENT_TSA")
        self.assertTrue(live["not_a_prediction_lock"])
        self.assertTrue(live["no_lock_created"])
        self.assertGreaterEqual(live["receipt_count"], 2)
        anchors = tsa.load_anchors()
        start = parse_utc(live["probe_started_utc"])
        cutoff = parse_utc(live["probe_cutoff_utc"])
        summary = tsa.verify_custody(
            live["receipts"], live["binding_sha256"], start, cutoff, anchors,
            now_utc=cutoff, purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
        self.assertTrue(summary["independent_timestamp_proof"])
        self.assertFalse(summary["independent_human_evidence_review"])
        self.assertEqual(summary["human_evidence_review_status"], "NOT_PERFORMED")
        self.assertGreaterEqual(summary["distinct_operators"], 2)
        self.assertEqual(len({r["operator"] for r in summary["receipts"]}),
                         len(summary["receipts"]))
        for aid in ("freetsa", "digicert", "sectigo", "globalsign"):
            self.assertIn(aid, live["verified_authorities"])
        # Real receipt negative checks without network.
        rec = live["receipts"][0]
        gtime = parse_utc(rec["gen_time_utc"])
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_receipt(rec, live["binding_sha256"], rec["retrieved_at_utc"],
                               gtime, anchors, now_utc=cutoff)
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_receipt(rec, live["binding_sha256"], gtime + timedelta(seconds=1),
                               cutoff, anchors, now_utc=cutoff)
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_receipt(rec, live["binding_sha256"], start, cutoff, anchors,
                               now_utc=gtime - timedelta(hours=1))
        forged = copy.deepcopy(rec)
        raw = bytearray(base64.b64decode(forged["response_b64"]))
        raw[-30] ^= 0x01
        forged["response_b64"] = base64.b64encode(bytes(raw)).decode("ascii")
        forged["response_sha256"] = tsa.sha256_bytes(bytes(raw))
        recompute_receipt_hash(forged)
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_receipt(forged, live["binding_sha256"], start, cutoff, anchors,
                               now_utc=cutoff)
        late = copy.deepcopy(rec)
        late["retrieved_at_utc"] = live["probe_cutoff_utc"]
        recompute_receipt_hash(late)
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_receipt(late, live["binding_sha256"], start, cutoff, anchors,
                               now_utc=cutoff)
        with self.assertRaises(tsa.TSAError):
            tsa.verify_custody(live["receipts"][:1], live["binding_sha256"], start,
                               cutoff, anchors, now_utc=cutoff,
                               purpose="TIMESTAMP_SERVICE_PROBE_NOT_A_LOCK")
        # OTS probe: pending only, never completed certification.
        ots_data = json.loads((ROOT / "live_ots_proofs.json").read_text())
        self.assertEqual(ots_data["status"], "SUBMITTED_PENDING_CALENDAR_RECEIPTS_ONLY")
        self.assertGreaterEqual(ots_data["submitted_count"], 2)
        self.assertEqual(ots_data["completed_independent_timestamp_count"], 0)
        self.assertTrue(ots_data["all_pending_not_completed"])
        for row in ots_data["results"]:
            cls = row["classification"]
            self.assertFalse(cls["completed_independent_timestamp"])
            self.assertEqual(cls["status"], "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED")
            self.assertTrue(cls["has_pending"])
            proof = base64.b64decode(row["proof_b64"])
            again = ots.classify_proof(proof)
            self.assertFalse(again["completed_independent_timestamp"])

    # ---- synthetic TSA crypto and negative cases ----
    def test_synthetic_tsa_crypto_and_negative_receipts(self):
        summary = tsa.verify_custody(
            [self.receipt_a, self.receipt_b], self.bdig, self.not_before,
            self.cutoff, self.anchors, now_utc=self.verify_now)
        self.assertTrue(summary["verified"])
        self.assertEqual(summary["distinct_authorities"], 2)
        self.assertEqual(summary["distinct_operators"], 2)
        self.assertFalse(summary["independent_human_evidence_review"])
        # Missing receipts.
        for bad in ([], None, [self.receipt_a]):
            with self.assertRaises(tsa.TSAError):
                tsa.verify_custody(bad, self.bdig, self.not_before, self.cutoff,
                                   self.anchors, now_utc=self.verify_now)
        # Invalid record hash / metadata tamper.
        bad = copy.deepcopy(self.receipt_a)
        bad["serial"] = "00"
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_receipt(bad, self.bdig, self.not_before, self.cutoff,
                               self.anchors, now_utc=self.verify_now)
        recompute_receipt_hash(bad)
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_receipt(bad, self.bdig, self.not_before, self.cutoff,
                               self.anchors, now_utc=self.verify_now)
        # Unknown authority / operator mismatch / wrong root.
        for field, value in (("authority_id", "unknown"),
                             ("operator", "Other Operator"),
                             ("endpoint", "https://other.invalid/tsr"),
                             ("anchor_id", "synth_b"),
                             ("scheme", "opentimestamps")):
            bad = copy.deepcopy(self.receipt_a)
            bad[field] = value
            recompute_receipt_hash(bad)
            with self.assertRaises(tsa.TSAError):
                tsa.verify_receipt(bad, self.bdig, self.not_before, self.cutoff,
                                   self.anchors, now_utc=self.verify_now)
        # Forged signature bytes.
        forged = copy.deepcopy(self.receipt_a)
        raw = bytearray(base64.b64decode(forged["response_b64"]))
        raw[-30] ^= 0x01
        forged["response_b64"] = base64.b64encode(bytes(raw)).decode("ascii")
        forged["response_sha256"] = tsa.sha256_bytes(bytes(raw))
        recompute_receipt_hash(forged)
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_receipt(forged, self.bdig, self.not_before, self.cutoff,
                               self.anchors, now_utc=self.verify_now)
        # Invalid DER / malformed base64 / digest field mismatch.
        for mutate in ("der", "b64", "digest"):
            bad = copy.deepcopy(self.receipt_a)
            if mutate == "der":
                raw = base64.b64decode(bad["response_b64"])[:20]
                bad["response_b64"] = base64.b64encode(raw).decode("ascii")
                bad["response_sha256"] = tsa.sha256_bytes(raw)
            elif mutate == "b64":
                bad["query_b64"] = "!!!not-base64!!!"
            else:
                bad["response_sha256"] = "0" * 64
            recompute_receipt_hash(bad)
            with self.assertRaises(tsa.TSAError):
                tsa.verify_receipt(bad, self.bdig, self.not_before, self.cutoff,
                                   self.anchors, now_utc=self.verify_now)
        # Replaced receipt: response from TSA B attached to receipt A.
        replaced = copy.deepcopy(self.receipt_a)
        replaced["response_b64"] = self.receipt_b["response_b64"]
        replaced["response_sha256"] = self.receipt_b["response_sha256"]
        recompute_receipt_hash(replaced)
        with self.assertRaises(tsa.TSAError):
            tsa.verify_receipt(replaced, self.bdig, self.not_before, self.cutoff,
                               self.anchors, now_utc=self.verify_now)
        # Wrong binding digest (replaced binding).
        with self.assertRaises(tsa.TSAError):
            tsa.verify_custody([self.receipt_a, self.receipt_b], "1" * 64,
                               self.not_before, self.cutoff, self.anchors,
                               now_utc=self.verify_now)
        # Late receipt at/after cutoff.
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_custody([self.receipt_a, self.receipt_b], self.bdig,
                               self.not_before,
                               parse_utc(self.receipt_a["gen_time_utc"]),
                               self.anchors, now_utc=self.verify_now)
        # Receipt before lock/binding time.
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_custody([self.receipt_a, self.receipt_b], self.bdig,
                               parse_utc(self.receipt_a["gen_time_utc"]) + timedelta(seconds=1),
                               self.cutoff, self.anchors, now_utc=self.verify_now)
        # Delayed retrieval after cutoff.
        delayed = copy.deepcopy(self.receipt_a)
        delayed["retrieved_at_utc"] = zulu(self.cutoff)
        recompute_receipt_hash(delayed)
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_receipt(delayed, self.bdig, self.not_before, self.cutoff,
                               self.anchors, now_utc=self.verify_now)
        # Duplicate authority rejected.
        extra = synthetic_tsa.fresh_receipt(
            self.tsa_a, self.bdig, not_before_utc=self.not_before,
            cutoff_utc=self.cutoff, now_utc=self.now)
        with self.assertRaises(tsa.TSADuplicateError):
            tsa.verify_custody([self.receipt_a, extra], self.bdig, self.not_before,
                               self.cutoff, self.anchors, now_utc=self.verify_now)
        # Two authorities with the same operator are not independent.
        with synthetic_tsa.SyntheticTSA("synth_c", "Synthetic TSA Operator A") as tsa_c:
            anchors_c = {**self.anchors, **tsa_c.anchors()}
            rec_c = synthetic_tsa.fresh_receipt(
                tsa_c, self.bdig, not_before_utc=self.not_before,
                cutoff_utc=self.cutoff, now_utc=self.now)
            with self.assertRaises(tsa.TSADuplicateError):
                tsa.verify_custody([self.receipt_a, rec_c], self.bdig, self.not_before,
                                   self.cutoff, anchors_c, now_utc=self.verify_now)
        # Clock manipulation: TSA genTime in the future relative to supplied now.
        with self.assertRaises(tsa.TSATimeError):
            tsa.verify_custody([self.receipt_a, self.receipt_b], self.bdig,
                               self.not_before, self.cutoff, self.anchors,
                               now_utc=parse_utc(self.receipt_a["gen_time_utc"])
                               - timedelta(hours=1))
        # Network outage fails closed.
        with mock.patch("urllib.request.urlopen",
                        side_effect=urllib.error.URLError("simulated outage")):
            resp = tsa.submit_query("https://freetsa.org/tsr", b"x", timeout=1)
            self.assertFalse(resp["ok"])
            self.assertIn("URLError", resp["error"])
            with self.assertRaises(tsa.TSAError):
                tsa.issue_receipt("freetsa", self.bdig, self.not_before,
                                  self.cutoff, tsa.load_anchors(), timeout=1)

    def test_ots_pending_and_completed_rejection(self):
        sample = bytes.fromhex(
            "f0089230481f0059a4e808f010d2934a7c7ce52671a553c79dc982d01a08f1204d"
            "a6b85b85d4bcc8116d6aaaf04fa7487871e2b9b5db3913fd138aedc7483464"
            "08f1046b27a894f0083d1fdbc125be32460083dfe30d2ef90c8e2e2d68747470"
            "733a2f2f616c6963652e6274632e63616c656e6461722e6f70656e74696d65"
            "7374616d70732e6f7267")
        c = ots.classify_proof(sample)
        self.assertFalse(c["independent_timestamp_certified"])
        self.assertFalse(c["completed_independent_timestamp"])
        self.assertEqual(c["status"], "PENDING_CALENDAR_RECEIPT_NOT_COMPLETED")
        self.assertEqual(c["attestations"][0]["payload"],
                         "https://alice.btc.calendar.opentimestamps.org")
        bitcoin = b"\x00" + ots.BITCOIN_ATTESTATION + b"\x00"
        bc = ots.classify_proof(bitcoin)
        self.assertFalse(bc["independent_timestamp_certified"])
        self.assertEqual(bc["status"], "BITCOIN_ATTESTATION_UNVERIFIED_NOT_ACCEPTED")
        for bad in (b"", b"\x01", b"\x00", b"\xf0\x00", b"\x00" + b"0" * 8):
            with self.assertRaises(ots.OTSProofError):
                ots.classify_proof(bad)
        with self.assertRaises(ots.OTSProofError):
            ots.submit_calendar("https://a.pool.opentimestamps.org/digest", b"short")
        # A pending OTS calendar receipt is rejected where an RFC3161 receipt is required.
        fake = copy.deepcopy(self.receipt_a)
        fake["scheme"] = "opentimestamps"
        recompute_receipt_hash(fake)
        with self.assertRaises(tsa.TSAVerificationError):
            tsa.verify_custody([fake, self.receipt_b], self.bdig, self.not_before,
                               self.cutoff, self.anchors, now_utc=self.verify_now)
        # Offline calendar submission path records pending, not completed.
        def fake_cal(url, digest):
            self.assertEqual(len(digest), 32)
            return dict(status=200, body=sample)
        res = ots.submit_to_calendars(b"\x00" * 32, fetcher=fake_cal)
        self.assertTrue(all(r["submitted"] for r in res))
        self.assertTrue(all(r["classification"]["completed_independent_timestamp"] is False
                            for r in res))

    # ---- custodied archive, manifest and grading ----
    def _rehearsal_anchors(self):
        art = Path(self.rehearsal["artifacts_dir"])
        anchors = {}
        for rec in json.loads((art / "synthetic_tsa_anchors.json").read_text())["anchors"]:
            sid = rec["authority_id"]
            ca = art / (sid + "_ca.pem")
            der = subprocess.check_output(
                ["openssl", "x509", "-in", str(ca), "-outform", "DER"])
            anchors[sid] = dict(
                authority_id=sid, operator=rec["operator"], endpoint=rec["endpoint"],
                ca_path=str(ca), root_der_sha256=hashlib.sha256(der).hexdigest())
        return anchors

    def test_rehearsal_end_to_end_and_grading(self):
        r = self.rehearsal
        self.assertEqual(r["status"], "PASS")
        self.assertTrue(all(r["checks"].values()), r["checks"])
        self.assertEqual(len(r["checks"]), 19)
        self.assertEqual(r["lock"]["lock_sha256"],
                         "11fab3a13d0bc47c3c03483d3e2b937c69016be152dd88c2a30ca5305fcf86d4")
        self.assertEqual(r["timestamp_custody"]["distinct_authorities"], 2)
        self.assertEqual(r["timestamp_custody"]["distinct_operators"], 2)
        self.assertTrue(r["timestamp_custody"]["independent_timestamp_proof"])
        self.assertFalse(r["timestamp_custody"]["independent_human_evidence_review"])
        self.assertEqual(r["grade"]["clv"], "unavailable")
        self.assertFalse(r["grade"]["executable_odds_verified"])
        self.assertEqual(len(r["grade"]["metrics"]), 8)
        self.assertTrue(all(m["status"] == "NO BET" for m in r["grade"]["metrics"]))
        self.assertEqual({m["model"] for m in r["grade"]["metrics"]},
                         set(protocol.SECONDARY_MODELS))
        art = Path(r["artifacts_dir"])
        anchors = self._rehearsal_anchors()
        summary = custodied_archive.verify_custodied_archive(
            art / "archive", anchors, evidence_store=art / "collector_store",
            expected_digests={(2026, 16): r["lock"]["lock_sha256"]})
        self.assertTrue(summary["independent_timestamp_proof"])
        self.assertFalse(summary["independent_human_evidence_review"])
        self.assertEqual(summary["timestamp_bundles"], 1)
        self.assertEqual(summary["verified_locks"][0]["distinct_operators"], 2)
        loaded = custodied_archive.load_custodied_lock(
            art / "archive", 2026, 16, anchors,
            evidence_store=art / "collector_store",
            expected_lock_sha=r["lock"]["lock_sha256"])
        self.assertEqual(loaded["lock"]["status"], "NO BET")
        self.assertTrue(loaded["lock"]["no_2027"])
        self.assertTrue(loaded["lock"]["primary_validation_untouched"])
        self.assertEqual(loaded["bundle_sha256"], r["lock"]["bundle_sha256"])

    def test_archive_tamper_missing_bundle_and_first_lock(self):
        r = self.rehearsal
        art = Path(r["artifacts_dir"])
        anchors = self._rehearsal_anchors()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "archive"
            shutil.copytree(art / "archive", root)
            # Verify copy.
            custodied_archive.verify_custodied_archive(root, anchors)
            # Tamper lock bytes.
            lock = root / "2026/week-16/lock.json"
            orig_lock = lock.read_bytes()
            lock.write_bytes(orig_lock[:-5] + b"XXXXX")
            with self.assertRaises((custodied_archive.CustodyError, ValueError)):
                custodied_archive.verify_custodied_archive(root, anchors)
            lock.write_bytes(orig_lock)
            # Tamper custody sidecar.
            ts = root / "2026/week-16/timestamps.json"
            orig_ts = ts.read_bytes()
            d = json.loads(orig_ts)
            d["receipts"][0]["response_sha256"] = "0" * 64
            ts.write_text(json.dumps(d))
            with self.assertRaises(custodied_archive.CustodyError):
                custodied_archive.verify_custodied_archive(root, anchors)
            ts.write_bytes(orig_ts)
            # Missing receipt bundle.
            ts.unlink()
            with self.assertRaises(custodied_archive.CustodyError):
                custodied_archive.verify_custodied_archive(root, anchors)
            ts.write_bytes(orig_ts)
            # Extra unlisted timestamp bundle.
            extra = root / "2026/week-15"
            extra.mkdir(parents=True)
            (extra / "timestamps.json").write_text("{}")
            with self.assertRaises(custodied_archive.CustodyError):
                custodied_archive.verify_custodied_archive(root, anchors)
            shutil.rmtree(extra)
            # Tamper archive manifest record hash.
            man = root / "archive_manifest.jsonl"
            orig_man = man.read_bytes()
            man.write_bytes(orig_man + b"{}\n")
            with self.assertRaises((custodied_archive.CustodyError, ValueError)):
                custodied_archive.verify_custodied_archive(root, anchors)
            man.write_bytes(orig_man)
            # First-lock protection: writing again is rejected before receipts are used.
            payload = json.loads(orig_lock.decode())
            manifest = json.loads((art / "evidence_manifest.json").read_text())
            schedule = [dict(game_id=g["game_id"], home=g["home"], away=g["away"],
                             kickoff_utc=g["kickoff_utc"]) for g in payload["games"]]
            with self.assertRaises(custodied_archive.DuplicateCustodiedLockError):
                custodied_archive.write_custodied_lock(
                    root, payload, manifest, [], payload["cutoff_utc"], schedule,
                    anchors, evidence_store=art / "collector_store",
                    now_utc=self.verify_now, require_two=True)

    def test_mandatory_manifest_strict_cutoff_and_binding(self):
        art = Path(self.rehearsal["artifacts_dir"])
        payload = json.loads((art / "archive/2026/week-16/lock.json").read_text())
        manifest = json.loads((art / "evidence_manifest.json").read_text())
        custodied_archive._check_manifest(manifest, payload, art / "collector_store")
        # Tampered manifest digest.
        bad = copy.deepcopy(manifest)
        bad["manifest_sha256"] = "0" * 64
        with self.assertRaises(custodied_archive.CustodyError):
            custodied_archive._check_manifest(bad, payload)
        # Evidence with changed content/digest mismatch against lock.
        bad = copy.deepcopy(manifest)
        bad["note"] = "tampered content"
        bad["manifest_sha256"] = evidence.manifest_digest(bad)
        self.assertNotEqual(bad["manifest_sha256"], payload["evidence_manifest_sha256"])
        with self.assertRaises(custodied_archive.CustodyError):
            custodied_archive._check_manifest(bad, payload)
        # Evidence entry at cutoff and at lock time rejected (strict).
        for new_time, key in ((payload["cutoff_utc"], "cutoff"),
                              (payload["locked_at_utc"], "lock")):
            bad = copy.deepcopy(manifest)
            bad["entries"][0]["retrieved_at_utc"] = new_time
            bad["manifest_sha256"] = evidence.manifest_digest(bad)
            bad_payload = dict(payload, evidence_manifest_sha256=bad["manifest_sha256"])
            with self.assertRaises(custodied_archive.CustodyError):
                custodied_archive._check_manifest(bad, bad_payload)
        # as_of at cutoff rejected.
        bad = copy.deepcopy(manifest)
        bad["as_of_utc"] = payload["cutoff_utc"]
        bad["manifest_sha256"] = evidence.manifest_digest(bad)
        bad_payload = dict(payload, evidence_manifest_sha256=bad["manifest_sha256"])
        with self.assertRaises(custodied_archive.CustodyError):
            custodied_archive._check_manifest(bad, bad_payload)
        # Missing required market class rejected.
        bad = copy.deepcopy(manifest)
        bad["entries"] = [dict(e, evidence_classes=[c for c in e["evidence_classes"]
                                                    if c != "market"])
                          for e in bad["entries"] if e["evidence_classes"] != ["market"]]
        bad["manifest_sha256"] = evidence.manifest_digest(bad)
        bad_payload = dict(payload, evidence_manifest_sha256=bad["manifest_sha256"])
        with self.assertRaises(custodied_archive.CustodyError):
            custodied_archive._check_manifest(bad, bad_payload)
        # Lock at cutoff rejected by archive payload validation.
        late = dict(payload, locked_at_utc=payload["cutoff_utc"])
        with self.assertRaises(ValueError):
            archive.validate_payload(late)

    # ---- Week 16 schedule, refresh, window and blockers ----
    def test_week16_committed_schedule_and_readiness(self):
        readiness = json.loads((ROOT / "week16_readiness.json").read_text())
        self.assertTrue(readiness["no_bet"] is True)
        self.assertTrue(readiness["no_real_lock_created"])
        self.assertTrue(readiness["no_2027_rows"])
        self.assertEqual(readiness["status"], "NOT_READY_PRE_WINDOW")
        self.assertFalse(readiness["ready_for_real_lock"])
        self.assertEqual(readiness["window"]["cutoff_utc"], "2026-12-23T16:00:00.000Z")
        self.assertEqual(readiness["window"]["evidence_window_start_utc"],
                         "2026-12-22T04:30:00.000Z")
        self.assertEqual(readiness["window"]["first_kickoff_utc"], "2026-12-25T01:15:00.000Z")
        self.assertEqual(readiness["window"]["last_kickoff_utc"], "2026-12-29T01:15:00.000Z")
        self.assertEqual(readiness["window"]["earliest_score_capture_utc"],
                         "2026-12-29T04:30:00.000Z")
        self.assertEqual(len(readiness["week16_game_ids"]), 16)
        self.assertEqual(len(set(readiness["week16_game_ids"])), 16)
        self.assertTrue(all(g.startswith("2026_16_") for g in readiness["week16_game_ids"]))
        self.assertEqual(readiness["evidence"]["missing_classes"], [])
        self.assertEqual(len(readiness["week16_slate"]), 16)
        self.assertEqual(readiness["week15"]["week15_completed_games"], 3)
        self.assertFalse(readiness["week15"]["week15_complete"])
        self.assertTrue(readiness["week15"]["no_retrospective_lock"])
        self.assertFalse(readiness["week15"]["deadline_extended"])
        sched = json.loads((SPREADS.parent.parent / "data/nfl-schedule.json").read_text())
        w16 = [w for w in sched["weeks"] if int(w["week"]) == 16][0]["games"]
        self.assertEqual(len(w16), 16)
        # Refreshed isolated inputs past Week 14 only from eligible completed rows.
        ref = json.loads((ROOT / "isolated_inputs/refreshed_inputs.json").read_text())
        self.assertTrue(ref["no_2027_rows"])
        self.assertEqual(ref["refreshed_completed_week15_count"], 3)
        self.assertEqual({r["game"] for r in ref["refreshed_completed_week15_rows"]},
                         {"2026_15_SF_LAC", "2026_15_SEA_PHI", "2026_15_CHI_BUF"})
        self.assertEqual(len(ref["week16_market_preview"]), 16)
        self.assertTrue(all(r["pre_window"] and not r["eligible_for_lock"]
                            for r in ref["week16_market_preview"]))
        with (ROOT / "isolated_inputs/inputs_refreshed.csv").open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1027)  # 1024 locked + 3 completed Week 15 rows
        self.assertEqual([r["game"] for r in rows[-3:]],
                         ["2026_15_SF_LAC", "2026_15_SEA_PHI", "2026_15_CHI_BUF"])
        self.assertEqual(rows[-3:][2]["early"], "")
        self.assertEqual(sha(SPREADS / "ats3/inputs.csv"),
                         LOCK_SHA["ats3/inputs.csv"])

    def _make_week16_store(self, root, capture_at, completed=3, omit=None):
        schedule = json.loads((SPREADS.parent.parent / "data/nfl-schedule.json").read_text())
        w15 = [w for w in schedule["weeks"] if int(w["week"]) == 15][0]["games"]
        w16 = [w for w in schedule["weeks"] if int(w["week"]) == 16][0]["games"]
        rev = {v: k for k, v in week16.TEAM_NAMES.items()}
        fields = ["game_id", "season", "game_type", "week", "gameday", "weekday",
                  "gametime", "away_team", "away_score", "home_team", "home_score",
                  "location", "roof", "surface", "espn", "away_rest", "home_rest",
                  "spread_line", "away_spread_odds", "home_spread_odds", "total_line",
                  "away_moneyline", "home_moneyline", "div_game", "away_qb_id",
                  "home_qb_id", "stadium"]
        rows = []
        for wk, games in ((15, w15), (16, w16)):
            for i, g in enumerate(games):
                away, home = week16.TEAM_NAMES[g["away"]], week16.TEAM_NAMES[g["home"]]
                kick = parse_utc(g["date"]).astimezone(ET)
                final = wk == 15 and i < completed
                rows.append(dict(
                    game_id=f"2026_{wk:02d}_{away}_{home}", season="2026",
                    game_type="REG", week=str(wk), gameday=kick.date().isoformat(),
                    weekday=kick.strftime("%A"), gametime=kick.strftime("%H:%M"),
                    away_team=away, away_score=str(20 + (i % 7)) if final else "",
                    home_team=home, home_score=str(24 + (i % 5)) if final else "",
                    location="Home", roof="outdoors", surface="grass", espn=str(g["id"]),
                    away_rest="7", home_rest="7", spread_line="-3.5",
                    away_spread_odds="-110", home_spread_odds="-110", total_line="45.5",
                    away_moneyline="150", home_moneyline="-180", div_game="0",
                    away_qb_id="00-0000001", home_qb_id="00-0000002",
                    stadium="Test Stadium"))
        buf = io.StringIO()
        w = csv.DictWriter(buf, fields, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
        games_csv = buf.getvalue().encode()
        completed_ids = [f"2026_15_{week16.TEAM_NAMES[g['away']]}_"
                         f"{week16.TEAM_NAMES[g['home']]}" for g in w15[:completed]]
        team_rows = ["season,week,team,season_type,game_id,opponent_team,attempts,sacks_suffered,carries,rushing_yards,passing_epa,rushing_epa,rushing_fumbles_lost,receiving_fumbles_lost,passing_interceptions,def_sacks,def_qb_hits,def_tackles_for_loss,def_interceptions,def_fumbles_forced,sack_yards_lost"]
        player_rows = ["player_id,player_name,position,season,week,game_id,team,opponent_team,attempts,completions,passing_yards,passing_epa"]
        for gid in completed_ids:
            parts = gid.split("_")
            away, home = parts[2], parts[3]
            team_rows.append(f"2026,15,{away},REG,{gid},{home},30,2,25,120,1.0,0.2,0,0,1,3,4,5,1,2,-10")
            team_rows.append(f"2026,15,{home},REG,{gid},{away},30,2,25,120,1.0,0.2,0,0,1,3,4,5,1,2,-10")
            player_rows.append(f"00-0000001,Test QB,QB,2026,15,{gid},{away},{home},30,20,220,1.0")
        team_bytes = gzip.compress(("\n".join(team_rows) + "\n").encode())
        player_bytes = gzip.compress(("\n".join(player_rows) + "\n").encode())
        inj_rows = "season,season_type,game_type,team,week,gsis_id,position,full_name,report_status\n2026,REG,REG,ARI,15,00-1,QB,Test,Questionable\n"
        roster_rows = "season,team,position,week,full_name,status\n2026,ARI,QB,15,Test QB,ACT\n"
        depth_rows = "dt,team,player_name,pos_grp,pos_abb,pos_rank,pos_grp_id\n2026-12-20T07:00:00Z,ARI,Test QB,Base Offense,QB,1,1\n"
        bodies = {
            "nfldata_games_raw": games_csv,
            "nfldata_games_commits": json.dumps([{"sha": "0" * 40}]).encode(),
            "open_meteo_forecast": json.dumps({"hourly": {"time": []}}).encode(),
            "nflverse_injuries_2026": gzip.compress(inj_rows.encode()),
            "nflverse_depth_charts_2026": gzip.compress(depth_rows.encode()),
            "nflverse_weekly_rosters_2026": gzip.compress(roster_rows.encode()),
            "nflverse_stats_player_week_2026": player_bytes,
            "nflverse_stats_team_week_2026": team_bytes,
        }
        by_url = {collector.SOURCES[sid]["url"]: body for sid, body in bodies.items()}
        store = collector.CaptureStore(root)
        cutoff = freeze_utc(2026, 16)
        def fetcher(url):
            return dict(status=200, body=by_url[url],
                        headers={"Content-Type": "application/json"}, final_url=url)
        for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
            if sid == omit:
                continue
            t = capture_at + timedelta(seconds=i)
            store.capture(sid, fetcher=fetcher, requested_at=t,
                          retrieved_at=t + timedelta(seconds=1), cutoff=cutoff)
        return store

    def test_week16_pre_window_open_deadline_and_refresh(self):
        cutoff = freeze_utc(2026, 16)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Pre-window partial Week 15: not ready, refresh gets only completed rows.
            pre_at = datetime(2026, 12, 20, 9, 0, tzinfo=timezone.utc)
            store_pre = self._make_week16_store(td / "pre", pre_at, completed=3)
            out = week16.prepare_week16(
                td / "pre", now_utc="2026-12-20T10:00:00Z")
            self.assertEqual(out["status"], "NOT_READY_PRE_WINDOW")
            self.assertFalse(out["ready_for_real_lock"])
            self.assertEqual(out["window_state"], "NOT_OPEN")
            self.assertFalse(out["window"]["evidence_window_start_utc"] is None)
            self.assertEqual(len(out["week16_game_ids"]), 16)
            self.assertEqual(out["evidence"]["missing_classes"], [])
            self.assertTrue(any("before the Week 16 evidence window" in b
                                for b in out["blockers"]))
            ref = week16.refresh_inputs(td / "pre", out_dir=td / "refreshed",
                                        now_utc="2026-12-20T10:00:00Z")
            self.assertEqual(ref["refreshed_completed_week15_count"], 3)
            self.assertEqual(len(ref["week16_market_preview"]), 16)
            self.assertFalse(ref["no_real_lock_created"] is False)
            self.assertTrue(ref["no_2027_rows"])
            # Inside window with all 16 completed and fresh in-window captures.
            inside_at = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
            self._make_week16_store(td / "open", inside_at, completed=16)
            ready = week16.prepare_week16(td / "open", now_utc="2026-12-22T12:00:00Z")
            self.assertEqual(ready["window_state"], "OPEN")
            self.assertTrue(ready["ready_for_real_lock"])
            self.assertEqual(ready["status"], "READY_TO_PREPARE_LOCK")
            self.assertTrue(ready["no_real_lock_created"])
            # In-window relative to clock but captures are stale pre-window.
            self._make_week16_store(td / "stale", pre_at, completed=16)
            stale = week16.prepare_week16(td / "stale", now_utc="2026-12-22T12:00:00Z")
            self.assertFalse(stale["ready_for_real_lock"])
            self.assertTrue(any("pre-window" in b for b in stale["blockers"]))
            # At/after freeze no retrospective lock or deadline extension.
            after = week16.prepare_week16(td / "open", now_utc="2026-12-23T16:00:00Z")
            self.assertEqual(after["window_state"], "PASSED_DEADLINE")
            self.assertFalse(after["ready_for_real_lock"])
            self.assertTrue(any("freeze/cutoff has passed" in b for b in after["blockers"]))
            self.assertFalse(after["week15"]["deadline_extended"])
            # Missing source class (weather omitted) blocks readiness and fails refresh.
            self._make_week16_store(td / "missing", inside_at, completed=16,
                                    omit="open_meteo_forecast")
            missing = week16.prepare_week16(
                td / "missing", now_utc="2026-12-22T12:00:00Z")
            self.assertIn("weather", missing["evidence"]["missing_classes"])
            self.assertFalse(missing["ready_for_real_lock"])
            with self.assertRaises(week16.Week16Error):
                week16.refresh_inputs(td / "missing", out_dir=td / "r2",
                                      now_utc="2026-12-22T12:00:00Z")
            # Wrong game ID or schedule mismatch rejected.
            bad_store = self._make_week16_store(td / "bad", pre_at, completed=3)
            snap = bad_store.snapshots_dir if hasattr(bad_store, "snapshots_dir") else None
            sched = json.loads((SPREADS.parent.parent / "data/nfl-schedule.json").read_text())
            w16 = [w for w in sched["weeks"] if int(w["week"]) == 16][0]["games"]
            w16[0]["id"] = "999999999"
            bad_sched = td / "bad_schedule.json"
            bad_sched.write_text(json.dumps(sched))
            with self.assertRaises(week16.Week16Error):
                week16.verify_week16_schedule(td / "bad", schedule_path=bad_sched)
            # Post-cutoff evidence rejected by collector and by strict manifest.
            with tempfile.TemporaryDirectory() as t2:
                store = collector.CaptureStore(t2)
                base = cutoff + timedelta(seconds=1)
                with self.assertRaises(ValueError):
                    store.capture("open_meteo_forecast",
                                  fetcher=lambda url: dict(status=200, body=b"{}"),
                                  requested_at=base, retrieved_at=base, cutoff=cutoff)

    # ---- evidence manifest outage and grading negative paths ----
    def test_manifest_source_outage_and_evidence_strictness(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            store = collector.CaptureStore(td / "store")
            cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
            base = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
            def good(url):
                return dict(status=200, body=b'{"ok":true}',
                            headers={"Content-Type": "application/json"}, final_url=url)
            def outage(url):
                return dict(status=503, body=b"service unavailable",
                            headers={"Content-Type": "text/plain"}, final_url=url)
            for sid in collector.DEFAULT_CAPTURE_ORDER:
                fn = outage if sid == "open_meteo_forecast" else good
                store.capture(sid, fetcher=fn, requested_at=base,
                              retrieved_at=base + timedelta(seconds=1), cutoff=cutoff)
            manifest = evidence.build_manifest(
                td / "store", zulu(cutoff), as_of_utc=zulu(base + timedelta(minutes=5)))
            self.assertEqual(manifest["missing_classes"], ["weather"])
            self.assertTrue(any(r["source_id"] == "open_meteo_forecast"
                                for r in manifest["rejected"]))
            with self.assertRaises(ValueError):
                evidence.validate_manifest(manifest, cutoff_utc=zulu(cutoff),
                                           require_all_available=True)
            payload = dict(cutoff_utc=zulu(cutoff), locked_at_utc=zulu(base + timedelta(minutes=5)),
                           evidence_manifest_sha256=manifest["manifest_sha256"])
            # Strict cutoff: manifest as_of at cutoff rejected even if 3.4 validator allows it.
            m2 = copy.deepcopy(manifest)
            m2["as_of_utc"] = zulu(cutoff)
            m2["manifest_sha256"] = evidence.manifest_digest(m2)
            p2 = dict(payload, evidence_manifest_sha256=m2["manifest_sha256"])
            with self.assertRaises(custodied_archive.CustodyError):
                custodied_archive._check_manifest(m2, p2)


if __name__ == "__main__":
    unittest.main()
