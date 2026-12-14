"""Offline acceptance cases using the actual durable publication store and HTTP handler."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import datetime as dt
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import test_nfl_wednesday_delivery as fixtures

import nfl_backup_publication as backup
from nfl_wednesday_delivery import slot_times, stamp


class IndependentBackup(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.WednesdayDelivery()
        self.fixture.setUp()
        self.times = self.fixture.times
        self.now = self.times[0] - dt.timedelta(minutes=1)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.database = Path(tmp.name) / "weekly.db"
        self.store = backup.Publication(self.database, lambda: self.now)
        self.day = self.times[0].date().isoformat()

    def seal(self, **kwargs):
        blob = self.fixture.archive(evaluated=kwargs.pop("evaluated", self.now), **kwargs)
        self.assertEqual(self.store.seal(blob)["status"], "SEALED")
        return blob

    def test_01_missed_primary_trigger(self):
        self.seal()
        self.now = self.times[7]
        self.assertEqual(self.store.publish("backup")["status"], "PUBLISHED")
        self.assertEqual(self.store.read(self.day)["source"], "backup")

    def test_02_both_actions_triggers_missed(self):
        self.seal()
        self.now = self.times[7] + dt.timedelta(minutes=9)
        restarted = backup.Publication(self.database, lambda: self.now)
        self.assertEqual(restarted.publish("backup")["status"], "PUBLISHED")
        self.assertEqual(restarted.read(self.day)["status"], "VERIFIED")

    def test_03_delayed_preparation_and_immutable_first_seal(self):
        blob = self.seal()
        self.assertEqual(self.store.seal(self.fixture.archive(
            evaluated=self.now, html="<html>Replacement</html>"))["status"], "ALREADY_SEALED")
        self.now = self.times[7]
        self.assertEqual(self.store.publish("backup")["status"], "PUBLISHED")
        self.assertEqual(self.store.read(self.day, download=True), blob)
        with tempfile.TemporaryDirectory() as tmp:
            empty = backup.Publication(Path(tmp) / "empty.db", lambda: self.now)
            with self.assertRaisesRegex(ValueError, "not sealed before"):
                empty.seal(blob)
            with self.assertRaisesRegex(ValueError, "prediction cutoff"):
                empty.seal(self.fixture.archive(evaluated=self.now))

    def test_04_missing_invalid_and_corrupted_archives(self):
        with self.assertRaisesRegex(ValueError, "NO BET"):
            self.store.seal(self.fixture.archive(evaluated=self.now, wager_status="BET"))
        with self.assertRaisesRegex(ValueError, "four-model"):
            self.store.seal(self.fixture.archive(evaluated=self.now, omit="C-QB"))
        self.assertEqual(self.store.publish("backup")["status"], "NO_ARCHIVE")
        self.seal()
        with closing(self.store.connect()) as db, db:
            db.execute("UPDATE archives SET blob = ? WHERE day = ?", (b"corrupt", self.day))
        self.now = self.times[7]
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            self.store.publish("backup")

    def test_05_concurrent_duplicate_prevention(self):
        self.seal()
        self.now = self.times[7]
        barrier = threading.Barrier(8)

        def publish(source):
            separate = backup.Publication(self.database, lambda: self.now)
            barrier.wait(timeout=5)
            return separate.publish(source)["status"]

        with ThreadPoolExecutor(max_workers=8) as executor:
            statuses = list(executor.map(publish, ["primary", "backup"] * 4))
        self.assertEqual(statuses.count("PUBLISHED"), 1)
        self.assertEqual(statuses.count("ALREADY_PUBLISHED"), 7)
        self.assertEqual(self.store.read(self.day)["status"], "VERIFIED")

    def test_06_eastern_daylight_saving(self):
        for raw in ("2026-12-02T16:00:00Z", "2026-09-09T15:00:00Z"):
            cutoff = stamp(raw)
            self.assertEqual(slot_times(cutoff)[7], cutoff + dt.timedelta(minutes=7))
            self.assertEqual(slot_times(cutoff)[30], cutoff + dt.timedelta(minutes=30))
        with self.assertRaisesRegex(ValueError, "Wednesday"):
            slot_times(stamp("2026-09-10T15:07:00Z"))

    def test_07_earlier_kickoff_moves_backup_forward(self):
        kickoff = self.times[0] + dt.timedelta(minutes=5)
        self.fixture.game["date"] = kickoff.isoformat()
        self.seal()
        self.now = kickoff - dt.timedelta(minutes=1)
        self.assertEqual(self.store.publish("backup")["status"], "PUBLISHED")
        self.assertLess(stamp(self.store.read(self.day)["published_at"]), kickoff)

    def test_08_http_publication_verified_without_github(self):
        server = backup.ThreadingHTTPServer(("127.0.0.1", 0), backup.handler(self.store, "test-token", "read-token"))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"

        def call(path, body=None, token="test-token"):
            headers = {"Authorization": "Bearer " + token} if token else {}
            with urlopen(Request(url + path, data=body, headers=headers), timeout=5) as result:
                return result.read()

        with self.assertRaises(HTTPError) as rejected:
            call("/seal", b"archive", token="read-token")
        self.assertEqual(rejected.exception.code, 401)
        rejected.exception.close()
        blob = self.fixture.archive(evaluated=self.now)
        self.assertEqual(json.loads(call("/seal", blob))["status"], "SEALED")
        with self.assertRaises(HTTPError) as unpublished:
            call(f"/archive/{self.day}")
        self.assertEqual(unpublished.exception.code, 404)
        unpublished.exception.close()
        self.now = self.times[7]
        self.assertEqual(json.loads(call("/backup", b""))["status"], "PUBLISHED")
        receipt = json.loads(call(f"/receipt/{self.day}"))
        self.assertEqual(receipt["sha256"], backup.digest(blob))
        self.assertEqual(call(receipt["download"], token="read-token"), blob)

    def test_09_hard_deadline_and_pre_cutoff_kickoff(self):
        for early in (True, False):
            with self.subTest(early=early), tempfile.TemporaryDirectory() as tmp:
                store = backup.Publication(Path(tmp) / "deadline.db", lambda: self.now)
                self.now = self.times[0] - dt.timedelta(minutes=3)
                deadline = self.times[0] - dt.timedelta(minutes=1) if early else self.times[30]
                self.fixture.game["date"] = deadline.isoformat() if early else "2026-12-04T01:00:00Z"
                store.seal(self.fixture.archive(evaluated=self.now))
                self.now = deadline
                self.assertEqual(store.publish("backup")["status"], "DEADLINE_MISSED")
                self.assertEqual(store.read(self.day)["status"], "SEALED")
                if early:
                    self.now = deadline - dt.timedelta(seconds=10)
                    self.assertEqual(store.publish("backup")["status"], "PUBLISHED")

    def test_10_primary_receipt_skips_backup_and_preserves_bytes(self):
        blob = self.seal()
        self.now = self.times[0]
        self.assertEqual(self.store.publish("backup")["status"], "WAITING")
        self.assertEqual(self.store.publish("primary")["status"], "PUBLISHED")
        self.now = self.times[7]
        self.assertEqual(self.store.publish("backup")["status"], "ALREADY_PUBLISHED")
        self.assertEqual(self.store.read(self.day)["source"], "primary")
        self.assertEqual(self.store.read(self.day, download=True), blob)
