#!/usr/bin/env python3
"""Recovery 3.7 offline regressions.

Covers notification fail-closed and deduplication, health degradation alerts,
second-copy archive verification with concurrency and corruption, DST and
season-boundary slots, earlier kickoffs and missed deadlines, HTTP 403/422/
500/503 outages, concurrent duplicate delivery, salvage/honest reserve labels,
and standalone test execution.
"""
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[1]
for entry in (ROOT / "scripts", ROOT / "tests", ROOT / "ops/nfl34", ROOT):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import alert_outbox  # noqa: E402
import archive_mirror  # noqa: E402
import backup_delivery  # noqa: E402
import forecastedge_health_alert as health_alert  # noqa: E402
import forecastedge_notify as notify  # noqa: E402
import nfl_archive_backup as archive_backup  # noqa: E402
import nfl_backup_publication as publication  # noqa: E402
from nfl_wednesday_delivery import gate, slot_times, stamp, validate_archive  # noqa: E402
import test_nfl_recovery_34 as t34  # noqa: E402
import test_nfl_wednesday_delivery as fixtures  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 15, 30, tzinfo=dt.timezone.utc)
KEY = b"k" * 32
REVISION = "1e1d211848b4dc8d884f38c07bddd14f6576c158"


class NotifyAndHealthTests(unittest.TestCase):
    def test_missing_webhook_fails_closed_and_event_identity_is_stable(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(notify.main(), 1)
        env = {"WORKFLOW": "wf", "ALERT_STATUS": "prepare_failed",
               "SCHEDULE": "17 10 * * 3", "EVENT": "schedule"}
        first = notify.build_payload(env)
        second = notify.build_payload(env)
        self.assertEqual(first["eventId"], second["eventId"])
        other = notify.build_payload({**env, "ALERT_STATUS": "deliver_failed"})
        self.assertNotEqual(first["eventId"], other["eventId"])
        manual = notify.build_payload({"WORKFLOW": "wf", "ALERT_STATUS": "failed",
                                       "EVENT": "workflow_dispatch",
                                       "RUN_URL": "https://run/1"})
        self.assertEqual(manual["eventId"], "https://run/1")

    def test_send_uses_event_id_and_fails_after_retries(self):
        calls = []
        state = {"status": 204}

        class Receiver(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                calls.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(state["status"])
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        url = f"http://127.0.0.1:{server.server_port}/hook"
        payload = notify.build_payload({"WORKFLOW": "wf", "ALERT_STATUS": "failed",
                                        "SCHEDULE": "30 11 * * 3"})
        with patch.object(notify, "validate_webhook", lambda _: None):
            notify.send(url, payload, attempts=1, sleep=lambda _: None)
            self.assertEqual(calls[0][0].get("Idempotency-Key"), payload["eventId"])
            state["status"] = 503
            with self.assertRaisesRegex(RuntimeError, "after 2 attempts"):
                notify.send(url, payload, attempts=2, sleep=lambda _: None)
        self.assertEqual(len(calls), 3)

    def test_health_alert_only_when_degraded_and_fails_closed(self):
        env = {"FORECASTEDGE_ALERT_WEBHOOK": "https://example.invalid/hook"}
        sent = []
        sender = lambda url, payload: sent.append((url, payload))
        healthy = {"checks": [{"name": "NFL schedule", "status": "healthy"}]}
        degraded = {"checks": [{"name": "NFL Wednesday delivery", "status": "failed"},
                               {"name": "NFL schedule", "status": "healthy"}]}
        self.assertEqual(health_alert.run(healthy, env, sender), 0)
        self.assertEqual(sent, [])
        self.assertEqual(health_alert.run(degraded, {"FORECASTEDGE_ALERT_WEBHOOK": ""}, sender), 1)
        self.assertEqual(health_alert.run(degraded, env, sender), 0)
        self.assertEqual(len(sent), 1)
        self.assertIn("health_degraded NFL Wednesday delivery=failed", sent[0][1]["status"])
        self.assertEqual(sent[0][1]["workflow"], "Monitor ForecastEdge health")

    def test_workflows_cover_health_alert_and_cancelled_delivery(self):
        health = (ROOT / ".github/workflows/forecastedge-health.yml").read_text()
        self.assertIn("scripts/forecastedge_health_alert.py", health)
        self.assertIn("FORECASTEDGE_ALERT_WEBHOOK", health)
        draft = (ROOT / ".github/workflows/model-c-draft.yml").read_text()
        self.assertIn("needs.deliver.result == 'cancelled'", draft)
        self.assertIn("deliver_cancelled", draft)
        self.assertIn("needs.deliver.outputs.late_review", draft)


class ArchiveBackupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "primary-mirror"
        self.destination = self.root / "second-mirror"
        self.first = archive_mirror.store(self.source, b"first sealed card", source="test", now=NOW)
        self.second = archive_mirror.store(self.source, b"second sealed card", source="test", now=NOW)

    def test_copy_verify_restore_and_idempotent_repeat(self):
        result = archive_backup.backup(self.source, self.destination, now=NOW)
        self.assertTrue(result["ok"])
        self.assertEqual((result["copied"], result["blobs"]), (2, 2))
        report = archive_backup.verify_backup(self.destination)
        self.assertTrue(report["ok"], report)
        again = archive_backup.backup(self.source, self.destination, now=NOW)
        self.assertEqual((again["copied"], again["present"]), (0, 2))
        out = self.root / "restored.bin"
        restored = archive_backup.restore(self.destination, self.first["sha256"], out)
        self.assertEqual(out.read_bytes(), b"first sealed card")
        self.assertEqual(restored["sha256"], self.first["sha256"])

    def test_concurrent_backup_keeps_valid_copy(self):
        barrier = threading.Barrier(8)

        def run(_):
            barrier.wait(timeout=5)
            return archive_backup.backup(self.source, self.destination, now=NOW)

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(run, range(8)))
        self.assertTrue(all(item["ok"] for item in results))
        self.assertEqual(sum(item["copied"] for item in results), 2)
        self.assertTrue(archive_backup.verify_backup(self.destination)["ok"])

    def test_corrupt_conflict_and_missing_manifest_are_rejected(self):
        archive_backup.backup(self.source, self.destination, now=NOW)
        (self.destination / "MANIFEST.json").unlink()
        self.assertFalse(archive_backup.verify_backup(self.destination)["ok"])
        archive_backup.backup(self.source, self.destination, now=NOW)
        blob = self.destination / "blobs" / (self.first["sha256"] + ".bin")
        blob.write_bytes(b"corrupted")
        report = archive_backup.verify_backup(self.destination)
        self.assertFalse(report["ok"])
        self.assertTrue(any("corrupt" in error for error in report["errors"]))
        with self.assertRaises(ValueError):
            archive_backup.restore(self.destination, self.first["sha256"], self.root / "out.bin")

        other = self.root / "other-source"
        archive_mirror.store(other, b"different card", source="test", now=NOW)
        existing = self.destination / "blobs" / (archive_mirror.sha256_bytes(b"different card") + ".bin")
        existing.write_bytes(b"conflicting")
        with self.assertRaisesRegex(ValueError, "Destination conflict|failed verification"):
            archive_backup.backup(other, self.destination, now=NOW)

        missing = self.root / "missing-source"
        archive_mirror.store(missing, b"lost ledger", source="test", now=NOW)
        (missing / "ledger.jsonl").unlink()
        with self.assertRaisesRegex(ValueError, "Source mirror failed verification"):
            archive_backup.backup(missing, self.root / "new-dest", now=NOW)

    def test_restore_refuses_different_existing_file(self):
        archive_backup.backup(self.source, self.destination, now=NOW)
        out = self.root / "existing.bin"
        out.write_bytes(b"different bytes")
        with self.assertRaises(ValueError):
            archive_backup.restore(self.destination, self.first["sha256"], out)
        archive_backup.restore(self.destination, self.first["sha256"], out, overwrite=True)
        self.assertEqual(out.read_bytes(), b"first sealed card")


class SlotAndDeadlineTests(unittest.TestCase):
    def test_dst_and_season_transition_slots(self):
        cases = {
            "2026-03-11T14:00:00Z": "2026-03-11T14:17:00+00:00",  # EDT
            "2026-11-04T15:00:00Z": "2026-11-04T15:17:00+00:00",  # EST
            "2026-12-30T15:00:00Z": "2026-12-30T15:17:00+00:00",  # year end
            "2027-01-06T15:00:00Z": "2027-01-06T15:17:00+00:00",  # new year
        }
        for cutoff, expected in cases.items():
            with self.subTest(cutoff=cutoff):
                times = slot_times(stamp(cutoff))
                self.assertEqual(times[17].astimezone(dt.timezone.utc).isoformat(), expected)
                self.assertEqual(times[0] - times[17], dt.timedelta(minutes=43))
                self.assertEqual(times[30] - times[0], dt.timedelta(minutes=30))
                gate(times[17], 17)
                with self.assertRaisesRegex(ValueError, "permitted window"):
                    gate(times[17] - dt.timedelta(seconds=1), 17)
                with self.assertRaisesRegex(ValueError, "prediction cutoff"):
                    gate(times[0], 17)
        with self.assertRaisesRegex(ValueError, "Wednesday"):
            slot_times(stamp("2026-12-17T15:00:00Z"))

    def test_earlier_kickoff_and_missed_deadline(self):
        fixture = fixtures.WednesdayDelivery()
        fixture.setUp()
        times = fixture.times
        with tempfile.TemporaryDirectory() as tmp:
            now = times[0] - dt.timedelta(minutes=1)
            store = publication.Publication(Path(tmp) / "late.db", lambda: now)
            store.seal(fixture.archive(evaluated=now))
            store.clock = lambda: times[30]
            self.assertEqual(store.publish("primary")["status"], "DEADLINE_MISSED")
        early = fixtures.WednesdayDelivery()
        early.setUp()
        kickoff = early.times[0] + dt.timedelta(minutes=5)
        early.game["date"] = kickoff.isoformat()
        with tempfile.TemporaryDirectory() as tmp:
            now = early.times[0] - dt.timedelta(minutes=1)
            store = publication.Publication(Path(tmp) / "early.db", lambda: now)
            store.seal(early.archive(evaluated=now))
            store.clock = lambda: kickoff - dt.timedelta(minutes=1)
            result = store.publish("backup")
            self.assertEqual(result["status"], "PUBLISHED")
            self.assertLess(stamp(result["published_at"]), kickoff)
        rejected = fixtures.WednesdayDelivery()
        rejected.setUp()
        rejected.game["date"] = rejected.times[7].isoformat()
        with self.assertRaisesRegex(ValueError, "earliest kickoff"):
            validate_archive(rejected.archive(), rejected.times, rejected.times[7])


class OutageAndConcurrencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.service = t34.FakeService()
        self.addCleanup(self.service.close)
        self.history = b"fixture history bytes for digest"
        self.config = backup_delivery.load_config()
        self.config["historySha256"] = hashlib.sha256(self.history).hexdigest()
        self.board = t34.make_board()

    def deliver(self, **kwargs):
        params = dict(endpoint=self.service.base + "/week15", hmac_key=KEY,
                      board=self.board, history_bytes=self.history, mode="stage",
                      revision=REVISION, mirror_dir=self.root / "mirror",
                      outbox_dir=self.root / "outbox", webhook=self.service.base + "/hook",
                      now=t34.NOW, config=self.config,
                      nonce="11111111-1111-4111-8111-111111111111",
                      sleep=lambda _: None)
        params.update(kwargs)
        return backup_delivery.deliver(**params)

    def test_http_403_422_500_503_fail_and_keep_alert(self):
        for status in (403, 422, 500, 503):
            with self.subTest(status=status):
                self.service.http_status = status
                self.service.hook_calls.clear()
                self.service.hook_status = 503 if status == 500 else 204
                sub = f"{status}"
                with self.assertRaisesRegex(backup_delivery.DeliveryError, f"HTTP {status}"):
                    self.deliver(mirror_dir=self.root / f"mirror-{sub}",
                                 outbox_dir=self.root / f"outbox-{sub}")
                self.assertEqual(len(self.service.hook_calls), 1)
                pending = alert_outbox.pending(self.root / f"outbox-{sub}")
                self.assertEqual(len(pending), 1 if status == 500 else 0)
        self.assertEqual(len(alert_outbox.pending(self.root / "outbox")), 0)

    def test_missing_board_fails_before_network_and_alerts(self):
        bad = {"observed": t34.NOW.isoformat()}
        with self.assertRaisesRegex(backup_delivery.DeliveryError, "games list"):
            self.deliver(board=bad)
        self.assertEqual(len(self.service.hook_calls), 1)
        self.assertEqual(self.service.requests, [])

    def test_concurrent_delivery_single_receipt_and_blob(self):
        barrier = threading.Barrier(8)

        def run(index):
            barrier.wait(timeout=5)
            return self.deliver(nonce=f"11111111-1111-4111-8111-11111111111{index}")

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(run, range(8)))
        self.assertTrue(all(item["status"] == "STORED" for item in results))
        self.assertEqual(sum(1 for item in results if not item["duplicate"]), 1)
        self.assertEqual(sum(1 for item in results if item["duplicate"]), 7)
        self.assertEqual(len({item["cardSha256"] for item in results}), 1)
        self.assertEqual(archive_mirror.verify(self.root / "mirror")["blobs"], 1)
        receipts = list((self.root / "mirror" / "receipts").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(self.service.hook_calls, [])
        self.assertEqual(results[0]["validation"]["games"], 16)
        self.assertEqual(results[0]["validation"]["projectionChecks"], 64)


class Recovery37StaticTests(unittest.TestCase):
    def test_sql_has_locking_alerting_and_honest_delivery_label(self):
        reserve = (ROOT / "ops/nfl37/01_reserve_alerts.sql").read_text()
        for token in ("pg_try_advisory_xact_lock(370115)", "PRIVATE_RESERVE_ONLY_NOT_USER_DELIVERY",
                      "userDelivered',false", "nfl_alert_webhook", "nfl37-flush",
                      "service_role", "idempotency" if False else "Idempotency-Key",
                      "nfl37-watch", "nfl37-reserve"):
            self.assertIn(token, reserve)
        self.assertNotIn("onrender.com", reserve)
        test = (ROOT / "ops/nfl37/test_reserve_alerts.sql").read_text()
        self.assertTrue(test.strip().startswith("--"))
        self.assertIn("begin;", test)
        self.assertTrue(test.strip().endswith("rollback;"))
        hardening = (ROOT / "ops/nfl37/02_archive_hardening.sql").read_text()
        for token in ("revoke all on schema nfl34 from service_role",
                      "revoke all on schema nfl36 from service_role",
                      "encode(sha256(payload),'hex')", "nfl37-verify", "nfl37.alert"):
            self.assertIn(token, hardening)

    def test_grading_workflow_runs_new_tests(self):
        workflow = (ROOT / ".github/workflows/nfl-four-model-grading-tests.yml").read_text()
        self.assertIn("ops/nfl37/**", workflow)
        self.assertIn("tests/test_nfl_recovery_37.py", workflow)
        self.assertIn("python3 -m unittest discover -s tests -v", workflow)

    def test_standalone_recovery_35_exits_zero(self):
        result = subprocess.run([sys.executable, str(ROOT / "tests/test_nfl_recovery_35.py")],
                                cwd=ROOT, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr[-1000:])


if __name__ == "__main__":
    unittest.main()
