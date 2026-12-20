"""Regression, fail-closed, custody and end-to-end tests for ATS 3.4."""
import hashlib
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats2.quotes import candidate
from ats34 import archive, collector, custody, evidence, grade, models, protocol, rehearse, remaining

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
EVIDENCE_CLASSES = protocol.EVIDENCE_CLASSES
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
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_csv(path):
    import csv
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def fake_fetcher(body_by_url=None):
    def fetch(url):
        body = (body_by_url or {}).get(url, b'{"synthetic":true}')
        if isinstance(body, str):
            body = body.encode()
        return dict(status=200, body=body,
                    headers={"Content-Type": "application/json", "ETag": '"x"'},
                    final_url=url)
    return fetch


class ATS34Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.rehearsal_dir = Path(cls._td.name) / "rehearsal"
        cls.rehearsal = rehearse.run_rehearsal(cls.rehearsal_dir)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_protocol_and_locked_benchmarks_unchanged(self):
        for rel, expected in LOCK_SHA.items():
            self.assertEqual(sha(SPREADS / rel), expected, rel)
        protocol_text = (ROOT / "PROTOCOL.md").read_text()
        self.assertIn("Primary validation remains locked and separate", protocol_text)
        self.assertIn("ats31/protocol_2027.md", protocol_text)
        self.assertIn("NO BET", protocol_text)
        inputs = load_csv(SPREADS / "ats3/inputs.csv")
        features = load_csv(SPREADS / "ats32/features.csv")
        self.assertFalse(any(r["game"].startswith("2027_") for r in inputs + features))
        with self.assertRaises(ValueError):
            protocol.freeze_utc(2027, 1)
        self.assertEqual(set(models.SECONDARY_MODELS), set(archive.SECONDARY_MODELS))
        self.assertEqual(models.SPECS["ats33_market_disruption"], ("movement", "disruption"))
        self.assertEqual(models.SPECS["ats33_market_agreement_only"], ("movement", "agreement"))
        self.assertEqual(models.SPECS["ats32_market_trenches"], ("movement", "trenches"))
        # Fixed candidate rule is inherited unchanged from ATS 2/3.
        self.assertEqual(models.choose_side(0.70, "select", (3.0, -110.0, -110.0)),
                         candidate(0.70, -110.0, -110.0))

    def test_collector_extended_sources_hash_chain_and_cutoff(self):
        with tempfile.TemporaryDirectory() as td:
            store = collector.CaptureStore(td)
            cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
            base = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
            classes = set()
            for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
                rec = store.capture(sid, fetcher=fake_fetcher(), requested_at=base + timedelta(seconds=i),
                                    retrieved_at=base + timedelta(seconds=i, microseconds=500000),
                                    cutoff=cutoff)
                classes.update(rec["evidence_classes"])
                self.assertTrue(rec["collector_owned_timestamp"])
                self.assertFalse(rec["independent_timestamp"])
                self.assertEqual(rec["seq"], i + 1)
            self.assertEqual(classes, set(EVIDENCE_CLASSES))
            chain = collector.verify_chain(td)
            self.assertEqual(chain["records"], len(collector.DEFAULT_CAPTURE_ORDER))
            self.assertTrue(chain["collector_owned_timestamps"])
            self.assertFalse(chain["independent_timestamp"])
            # Same body is stored once and never overwritten.
            before = set(p.name for p in (Path(td) / "snapshots").iterdir())
            store.capture("open_meteo_forecast", fetcher=fake_fetcher(), requested_at=base,
                          retrieved_at=base + timedelta(seconds=1), cutoff=cutoff)
            after = set(p.name for p in (Path(td) / "snapshots").iterdir())
            self.assertEqual(before, after)
            # Request after cutoff and response after cutoff both fail closed.
            n = len(collector.load_manifest(td))
            with self.assertRaises(ValueError):
                store.capture("open_meteo_forecast", fetcher=fake_fetcher(),
                              requested_at=cutoff + timedelta(seconds=1),
                              retrieved_at=cutoff + timedelta(seconds=2), cutoff=cutoff)
            with self.assertRaises(ValueError):
                store.capture("open_meteo_forecast", fetcher=fake_fetcher(),
                              requested_at=base, retrieved_at=cutoff + timedelta(seconds=1),
                              cutoff=cutoff)
            self.assertEqual(len(collector.load_manifest(td)), n)
            # Non-2xx source outage is recorded but is not accepted evidence.
            outage = store.capture(
                "nflverse_injuries_2026",
                fetcher=lambda url: {"status": 503, "body": b"outage", "headers": {}, "final_url": url},
                requested_at=base, retrieved_at=base + timedelta(seconds=2), cutoff=cutoff)
            with self.assertRaises(ValueError):
                collector.verify_capture(td, outage)
            # Tampering a record or snapshot fails chain verification.
            manifest = Path(td) / "captures.jsonl"
            original = manifest.read_text()
            bad = json.loads(original.splitlines()[0])
            bad["bytes"] = 999
            manifest.write_text(json.dumps(bad, sort_keys=True, separators=(",", ":")) + "\n"
                                + "\n".join(original.splitlines()[1:]) + "\n")
            with self.assertRaises(ValueError):
                collector.verify_chain(td)
            manifest.write_text(original)
            rec = collector.load_manifest(td)[0]
            snap = Path(td) / rec["snapshot_path"]
            good = snap.read_bytes()
            snap.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                collector.verify_chain(td)
            snap.write_bytes(good)
            collector.verify_chain(td)

    def test_evidence_manifest_provenance_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            store = collector.CaptureStore(Path(td) / "store")
            cutoff = datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)
            lock = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc)
            base = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
            for i, sid in enumerate(collector.DEFAULT_CAPTURE_ORDER):
                store.capture(sid, fetcher=fake_fetcher(), requested_at=base + timedelta(seconds=i),
                              retrieved_at=base + timedelta(seconds=i + 1), cutoff=cutoff)
            m = evidence.build_manifest(Path(td) / "store", protocol.zulu(cutoff), as_of_utc=protocol.zulu(lock))
            self.assertTrue(evidence.validate_manifest(m, cutoff_utc=protocol.zulu(cutoff),
                                                       lock_time_utc=protocol.zulu(lock),
                                                       required=("market",),
                                                       expected_classes=EVIDENCE_CLASSES,
                                                       require_all_available=True))
            self.assertTrue(evidence.verify_manifest_against_store(Path(td) / "store", m,
                                                                   cutoff_utc=protocol.zulu(cutoff)))
            self.assertEqual(m["missing_classes"], [])
            self.assertFalse(m["independent_custody"])
            self.assertTrue(m["collector_owned_timestamps"])
            # Digest and entry tampering fail.
            bad = json.loads(json.dumps(m))
            bad["entries"][0]["bytes"] = 1
            with self.assertRaises(evidence.EvidenceError):
                evidence.validate_manifest(bad)
            tampered = json.loads(json.dumps(m))
            tampered["entries"][0]["retrieved_at_utc"] = protocol.zulu(cutoff + timedelta(seconds=1))
            with self.assertRaises(evidence.EvidenceError):
                evidence.validate_manifest(tampered, cutoff_utc=protocol.zulu(cutoff),
                                           lock_time_utc=protocol.zulu(lock))
            # Post-cutoff evidence cannot enter a manifest or a lock.
            with self.assertRaises(evidence.EvidenceError):
                evidence.validate_evidence_record(
                    dict(m["entries"][0], retrieved_at_utc=protocol.zulu(cutoff + timedelta(seconds=1))),
                    cutoff_utc=protocol.zulu(cutoff))
            post = store.capture("synthetic_post_cutoff", url="https://example.test/post",
                                 fetcher=fake_fetcher(), requested_at=cutoff + timedelta(seconds=1),
                                 retrieved_at=cutoff + timedelta(seconds=2))
            with self.assertRaises(evidence.EvidenceError):
                evidence.build_manifest(Path(td) / "store", protocol.zulu(cutoff),
                                        as_of_utc=protocol.zulu(cutoff + timedelta(seconds=3)))
            self.assertEqual(post["retrieved_at_utc"], protocol.zulu(cutoff + timedelta(seconds=2)))
            # A source outage must leave the required class missing.
            with tempfile.TemporaryDirectory() as td2:
                store2 = collector.CaptureStore(Path(td2) / "store")
                store2.capture("open_meteo_forecast", fetcher=fake_fetcher(),
                               requested_at=base, retrieved_at=base + timedelta(seconds=1),
                               cutoff=cutoff)
                store2.capture("nflverse_injuries_2026",
                               fetcher=lambda url: {"status": 503, "body": b"down",
                                                    "headers": {}, "final_url": url},
                               requested_at=base, retrieved_at=base + timedelta(seconds=2),
                               cutoff=cutoff)
                m2 = evidence.build_manifest(Path(td2) / "store", protocol.zulu(cutoff),
                                             as_of_utc=protocol.zulu(lock))
                self.assertIn("market", m2["missing_classes"])
                self.assertEqual(len(m2["rejected"]), 1)
                with self.assertRaises(evidence.EvidenceError):
                    evidence.validate_manifest(m2, cutoff_utc=protocol.zulu(cutoff),
                                               lock_time_utc=protocol.zulu(lock),
                                               required=("market",),
                                               expected_classes=EVIDENCE_CLASSES,
                                               require_all_available=True)
            # A modified snapshot after manifest creation fails provenance verification.
            m3 = evidence.build_manifest(Path(td) / "store", protocol.zulu(cutoff),
                                         as_of_utc=protocol.zulu(lock))
            entry = m3["entries"][0]
            snap = Path(td) / "store" / entry["snapshot_path"]
            good = snap.read_bytes()
            snap.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                evidence.verify_manifest_against_store(Path(td) / "store", m3,
                                                       cutoff_utc=protocol.zulu(cutoff))
            snap.write_bytes(good)

    def test_independent_custody_anchor_checks(self):
        digest = "ab" * 32
        lock_s = "2026-12-23T15:00:00Z"
        cutoff_s = "2026-12-23T16:00:00Z"
        receipt = dict(scheme="github_commit_comment",
                       repository="reviewer-synthetic/ats34-receipts",
                       commit="b" * 40, reviewer="independent-reviewer",
                       recorded_at_utc="2026-12-23T15:05:00Z",
                       digest=digest, season=2026, week=16)
        body = custody.receipt_comment_body(receipt)
        base_commit = dict(sha=receipt["commit"],
                           author=dict(login=receipt["reviewer"]),
                           committer=dict(login=receipt["reviewer"]),
                           commit=dict(author=dict(name=receipt["reviewer"])))
        base_comment = dict(id=1, body=body, user=dict(login=receipt["reviewer"]),
                            commit_id=receipt["commit"],
                            created_at=receipt["recorded_at_utc"],
                            updated_at=receipt["recorded_at_utc"])

        def make_fetcher(commit=None, comments=None, commit_status=200, comments_status=200):
            def fetch(url):
                if url.endswith("/comments?per_page=100"):
                    return dict(status=comments_status, json=comments)
                return dict(status=commit_status, json=commit)
            return fetch
        ok = custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                          fetcher=make_fetcher(base_commit, [base_comment]))
        self.assertTrue(ok["verified"])
        self.assertTrue(ok["independent"])
        self.assertFalse(ok["collector_owned"])
        # Collector-owned repo/account is rejected as independent proof.
        for repo, reviewer in (("williamsba7379/ForcastEdge-2.0", "independent-reviewer"),
                               ("reviewer-synthetic/ats34-receipts", "williamsba7379")):
            bad = dict(receipt, repository=repo, reviewer=reviewer)
            with self.assertRaises(custody.CustodyError):
                custody.verify_github_anchor(bad, digest, lock_s, cutoff_s,
                                             fetcher=make_fetcher(base_commit, [base_comment]))
        # Digest, body, reviewer, edited, late, early, missing, duplicate, commit author and unavailable checks.
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(dict(receipt, digest="cd" * 32), digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, [base_comment]))
        for changes in (
            dict(body="wrong"),
            dict(user=dict(login="someone-else")),
            dict(updated_at="2026-12-23T15:06:00Z"),
            dict(created_at=cutoff_s, updated_at=cutoff_s),
            dict(created_at="2026-12-23T14:00:00Z", updated_at="2026-12-23T14:00:00Z"),
            dict(commit_id="c" * 40),
        ):
            c = dict(base_comment, **changes)
            with self.assertRaises(custody.CustodyError):
                custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                             fetcher=make_fetcher(base_commit, [c]))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, []))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, [base_comment, base_comment]))
        bad_author = dict(base_commit, author=dict(login="someone-else"))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(bad_author, [base_comment]))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, [base_comment], commit_status=404))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, lock_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, [base_comment], comments_status=503))
        with self.assertRaises(custody.CustodyError):
            custody.verify_github_anchor(receipt, digest, cutoff_s, cutoff_s,
                                         fetcher=make_fetcher(base_commit, [base_comment]))

    def test_archive_immutable_duplicate_deadline_and_tamper(self):
        payload, digest = archive.load_lock(self.rehearsal_dir / "archive", 2026, 16)
        self.assertEqual(len(payload["games"]), 16)
        self.assertEqual(len(payload["predictions"]), 16 * 4 * 2)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "archive"
            w = archive.write_lock(root, payload)
            self.assertEqual(w["lock_sha256"], archive.sha256_file(root / "2026/week-16/lock.json"))
            self.assertTrue(archive.verify_archive(root, expected_digests={(2026, 16): w["lock_sha256"]})["records"] == 1)
            with self.assertRaises(archive.DuplicateLockError):
                archive.write_lock(root, payload)
            # Strict deadline: lock at cutoff or after is rejected.
            with self.assertRaises(archive.DeadlineError):
                archive.validate_payload(dict(payload, locked_at_utc=payload["cutoff_utc"]))
            with self.assertRaises(archive.DeadlineError):
                archive.validate_payload(dict(payload, locked_at_utc="2026-12-23T16:00:01Z"))
            # No 2027 archiving.
            with self.assertRaises(archive.ArchiveError):
                archive.validate_payload(dict(payload, season=2027))
            # Wrong game ID, duplicate game, duplicate prediction and outcome field are rejected.
            bad = json.loads(json.dumps(payload))
            bad["games"][0]["game_id"] = "2026_15_" + bad["games"][0]["game_id"].split("_", 2)[2]
            with self.assertRaises(archive.ArchiveError):
                archive.validate_payload(bad)
            bad = json.loads(json.dumps(payload))
            bad["games"][1] = json.loads(json.dumps(bad["games"][0]))
            with self.assertRaises(archive.ArchiveError):
                archive.validate_payload(bad)
            bad = json.loads(json.dumps(payload))
            bad["predictions"].append(bad["predictions"][0])
            with self.assertRaises(archive.ArchiveError):
                archive.validate_payload(bad)
            bad = json.loads(json.dumps(payload))
            bad["home_score"] = 21
            with self.assertRaises(archive.ArchiveError):
                archive.validate_payload(bad)
            # Modified lock fails archive verification and external digest check.
            lock_path = root / "2026/week-16/lock.json"
            good = lock_path.read_bytes()
            lock_path.write_bytes(good + b" ")
            with self.assertRaises(archive.IntegrityError):
                archive.verify_archive(root)
            with self.assertRaises(archive.IntegrityError):
                archive.load_lock(root, 2026, 16, expected_digest=w["lock_sha256"])
            lock_path.write_bytes(good)
            archive.verify_archive(root)
            with self.assertRaises(archive.IntegrityError):
                archive.verify_archive(root, expected_digests={(2026, 16): "0" * 64})
            # Modified manifest fails verification.
            manifest = root / "archive_manifest.jsonl"
            orig_manifest = manifest.read_text()
            rec = json.loads(orig_manifest.splitlines()[0])
            rec["locked_at_utc"] = payload["cutoff_utc"]
            manifest.write_text(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
            with self.assertRaises(archive.IntegrityError):
                archive.verify_archive(root)
            manifest.write_text(orig_manifest)
            # Unlisted extra lock file fails verification.
            extra = root / "2026/week-17/lock.json"
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_bytes(good)
            with self.assertRaises(archive.IntegrityError):
                archive.verify_archive(root)
            extra.unlink()
            archive.verify_archive(root)

    def test_rehearsal_end_to_end_checks_and_models(self):
        r = self.rehearsal
        self.assertEqual(r["status"], "PASS")
        self.assertTrue(all(r["checks"].values()), r["checks"])
        self.assertIn("SYNTHETIC REHEARSAL ONLY", r["warning"])
        self.assertEqual(r["evidence"]["captured_classes"], sorted(EVIDENCE_CLASSES))
        self.assertEqual(r["evidence"]["missing_classes"], [])
        self.assertEqual(r["evidence"]["records"], len(collector.DEFAULT_CAPTURE_ORDER))
        self.assertTrue(r["evidence"]["collector_owned_timestamps"])
        self.assertFalse(r["evidence"]["independent_custody"])
        self.assertTrue(r["anchor"]["verified"])
        self.assertTrue(r["anchor"]["independent"])
        self.assertEqual(r["anchor"]["scheme"], "github_commit_comment")
        self.assertEqual(len(r["grade"]["metrics"]), 8)
        self.assertEqual({m["status"] for m in r["grade"]["metrics"]}, {"NO BET"})
        self.assertEqual({m["model"] for m in r["grade"]["metrics"]}, set(models.SECONDARY_MODELS))
        self.assertEqual(len(r["grade"]["comparative"]), 6)
        self.assertTrue(r["grade"]["executable_odds_verified"] is False)
        self.assertEqual(r["grade"]["clv"], "unavailable")
        # Read-only verification of persisted synthetic artifacts.
        self.assertTrue(archive.verify_archive(self.rehearsal_dir / "archive",
                                               expected_digests={(2026, 16): r["lock"]["lock_sha256"]}))
        score_records = [x for x in collector.load_manifest(self.rehearsal_dir / "collector_store")
                         if x["source_id"] == "synthetic_final_scores"]
        self.assertEqual(len(score_records), 1)
        self.assertTrue(grade.verify_grade(self.rehearsal_dir / "archive", 2026, 16,
                                           self.rehearsal_dir / "collector_store", score_records[0]))
        self.assertTrue(evidence.verify_manifest_against_store(
            self.rehearsal_dir / "collector_store",
            json.loads((self.rehearsal_dir / "evidence_manifest.json").read_text()),
            cutoff_utc=r["synthetic_clock"]["cutoff_utc"]))

    def test_automatic_grading_missing_data_wrong_ids_and_duplicate(self):
        payload, lock_sha = archive.load_lock(self.rehearsal_dir / "archive", 2026, 16)
        top = json.loads((self.rehearsal_dir / "synthetic_scores_snapshot.json").read_text())["scores"]
        scores = {g: (v["home"], v["away"]) for g, v in top.items()}
        saved_grade = json.loads((self.rehearsal_dir / "archive/2026/week-16/grade.json").read_text())
        meta = saved_grade["scores_meta"]
        graded_s = saved_grade["graded_at_utc"]
        self.assertEqual(grade.build_grade(payload, lock_sha, scores, meta, graded_s), saved_grade)
        # Unit / push / pass grading sanity.
        self.assertEqual(grade.grade_pick("PASS", None, None, 7)["result"], "pass")
        home = grade.grade_pick("HOME", 0.60, (3.0, -110, -110), 4)
        self.assertEqual((home["result"], round(home["units"], 6)), ("win", round(100 / 110, 6)))
        push = grade.grade_pick("HOME", 0.60, (3.0, -110, -110), 3)
        self.assertEqual((push["result"], push["units"]), ("push", 0.0))
        loss = grade.grade_pick("AWAY", 0.30, (3.0, -110, -110), 4)
        self.assertEqual((loss["result"], loss["units"]), ("loss", -1.0))
        # Missing score and wrong game IDs fail closed.
        miss = dict(scores)
        miss.pop(sorted(miss)[0])
        with self.assertRaises(grade.ScoreError):
            grade.build_grade(payload, lock_sha, miss, meta, graded_s)
        wrong = {("9999_99_" + g.split("_", 2)[2]): v for g, v in scores.items()}
        with self.assertRaises(grade.ScoreError):
            grade.build_grade(payload, lock_sha, wrong, meta, graded_s)
        # Score capture before completion buffer and grading before capture are rejected.
        early_meta = dict(meta, retrieved_at_utc="2026-12-24T12:00:00Z")
        with self.assertRaises(grade.ScoreError):
            grade.build_grade(payload, lock_sha, scores, early_meta, graded_s)
        with self.assertRaises(grade.ScoreError):
            grade.build_grade(payload, lock_sha, scores, meta, "2000-01-01T00:00:00Z")
        # Duplicate grade is rejected.
        score_records = [x for x in collector.load_manifest(self.rehearsal_dir / "collector_store")
                         if x["source_id"] == "synthetic_final_scores"]
        with self.assertRaises(grade.DuplicateGradeError):
            grade.grade_archive(self.rehearsal_dir / "archive", 2026, 16,
                                self.rehearsal_dir / "collector_store", score_records[0],
                                graded_at_utc=graded_s, expected_lock_sha256=lock_sha)
        # Modified archive lock and modified score snapshot both fail.
        with tempfile.TemporaryDirectory() as td:
            copy_archive = Path(td) / "archive"
            shutil.copytree(self.rehearsal_dir / "archive", copy_archive)
            lp = copy_archive / "2026/week-16/lock.json"
            lp.write_bytes(lp.read_bytes() + b" ")
            with self.assertRaises(archive.IntegrityError):
                grade.grade_archive(copy_archive, 2026, 16,
                                    self.rehearsal_dir / "collector_store", score_records[0],
                                    graded_at_utc=graded_s, expected_lock_sha256=lock_sha)
            copy_store = Path(td) / "store"
            shutil.copytree(self.rehearsal_dir / "collector_store", copy_store)
            snap = copy_store / score_records[0]["snapshot_path"]
            snap.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                grade.read_scores_capture(copy_store, score_records[0], 2026, 16)

    def test_comparative_reporting_fixed_secondary_set(self):
        g = json.loads((self.rehearsal_dir / "archive/2026/week-16/grade.json").read_text())
        self.assertEqual(g["status"], "NO BET")
        self.assertTrue(g["primary_validation_untouched"])
        self.assertTrue(g["no_2027"])
        self.assertFalse(g["executable_odds_verified"])
        self.assertEqual(g["clv"], "unavailable")
        self.assertEqual({r["model"] for r in g["results"]}, set(models.SECONDARY_MODELS))
        self.assertEqual({r["status"] for r in g["results"]}, {"NO BET"})
        self.assertEqual({m["model"] for m in g["metrics"]}, set(models.SECONDARY_MODELS))
        self.assertEqual({m["mode"] for m in g["metrics"]}, {"full", "select"})
        comp = g["comparative"]
        self.assertEqual(len(comp), 6)
        self.assertEqual({c["model"] for c in comp}, set(models.SECONDARY_CHALLENGERS))
        self.assertEqual({c["mode"] for c in comp}, {"full", "select"})
        for c in comp:
            self.assertEqual(c["baseline"], "movement")
            self.assertEqual(c["research_label"], "secondary_research_only")
            self.assertFalse(c["can_promote"])
            self.assertEqual(c["status"], "NO BET")
            self.assertEqual(c["matched_games"], 16)
        self.assertNotIn("path", {c["model"] for c in comp})
        self.assertFalse(any("clv" in r and r["clv"] not in ("NA", "unavailable")
                             for r in g["metrics"]))

    def test_remaining_2026_feasibility_and_no_real_lock(self):
        r = remaining.assess("2026-12-20T04:10:00Z")
        self.assertEqual(r["status"], "NOT_FEASIBLE_NOW")
        self.assertFalse(r["feasible"])
        self.assertTrue(r["no_lock_created"])
        self.assertTrue(r["no_2027_rows"])
        self.assertEqual(r["schedule_weeks"], [15, 16])
        self.assertEqual(r["schedule_missing_weeks"], [17, 18])
        self.assertEqual(r["historical_inputs_max_week"], 14)
        self.assertEqual(r["historical_features_max_week"], 14)
        weeks = {w["week"]: w for w in r["weeks"]}
        self.assertEqual(weeks[15]["status"], "freeze_passed")
        self.assertEqual(weeks[16]["status"], "freeze_pending")
        self.assertTrue(any("Week 15 freeze" in b for b in r["blockers"]))
        self.assertTrue(any("Week 16" in b for b in r["blockers"]))
        self.assertFalse((ROOT / "archive").exists())


if __name__ == "__main__":
    unittest.main()
