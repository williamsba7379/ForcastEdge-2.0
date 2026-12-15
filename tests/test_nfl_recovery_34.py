#!/usr/bin/env python3
"""Recovery 3.4 offline regressions.

Covers:
- grading workflow fail-safe fixes (Week 7 comparison and totals discovery);
- SQL hardening for corruption alerts and Render configuration;
- off-site archive mirror duplicate, conflict, corruption and restore;
- durable alert outbox ack and retry behaviour;
- independent backup delivery validation and failure alerts.
"""
import copy
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "ops/nfl34"))

import archive_mirror  # noqa: E402
import alert_outbox  # noqa: E402
import backup_delivery  # noqa: E402
import compare_models_week7  # noqa: E402
import nfl_four_model_totals_grade as totals_grade  # noqa: E402

NOW = dt.datetime(2026, 12, 16, 15, 30, tzinfo=dt.timezone.utc)
MODELS = ("A", "B", "C", "C-QB")
KEY = b"k" * 32
REVISION = "1e1d211848b4dc8d884f38c07bddd14f6576c158"


def make_board(now=NOW):
    games = []
    for index in range(15):
        games.append({"id": str(900 + index), "week": 14, "date": "2026-12-13T18:00:00Z",
                      "state": "post", "final": True,
                      "teams": {"home": [f"Final Home {index}", 24], "away": [f"Final Away {index}", 17]}})
    for index in range(16):
        games.append({"id": str(800 + index), "week": 15, "date": "2026-12-17T01:15:00Z",
                      "state": "pre", "final": False,
                      "teams": {"home": [f"Home {index}", None], "away": [f"Away {index}", None]}})
    return {"observed": now.isoformat(), "games": games}


def make_card(board, history_sha, mode="stage", status="STAGING_ONLY", bad=False):
    games = []
    for game in board["games"]:
        if game["week"] != 15:
            continue
        models = {}
        for index, model in enumerate(MODELS):
            home = game["teams"]["home"][0]
            winner = home
            projected_home, projected_away = 24.2, 20.1
            if bad and model == "B":
                projected_home, projected_away = 22.4, 22.4
            models[model] = {"winner": winner, "wagerStatus": "NO BET",
                             "projectedHome": projected_home, "projectedAway": projected_away,
                             "confidence": "NOT AVAILABLE"}
        games.append({"id": game["id"], "date": game["date"], "home": game["teams"]["home"][0],
                      "away": game["teams"]["away"][0], "models": models})
    return {"status": status, "season": 2026, "week": 15, "finals": 208, "pending": [],
            "historyDigest": history_sha, "sourceBoard": board,
            "wagerPolicy": "NO_BET_NO_CALIBRATED_EDGE", "qualifiedWagers": [], "games": games}


class FakeService:
    def __init__(self):
        self.requests = []
        self.http_status = 200
        self.revision = REVISION
        self.bad_card = False
        self.expected_key = KEY
        self.hook_calls = []
        self.hook_status = 204
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length)
                if self.path == "/hook":
                    outer.hook_calls.append(json.loads(raw))
                    self.send_response(outer.hook_status)
                    self.end_headers()
                    return
                if self.path != "/week15":
                    self.send_response(404)
                    self.end_headers()
                    return
                outer.requests.append(raw)
                expected = backup_delivery.sign(outer.expected_key, raw)
                if self.headers.get("X-Stage-Signature") != expected:
                    self.send_response(403)
                    self.end_headers()
                    return
                if outer.http_status != 200:
                    self.send_response(outer.http_status)
                    self.end_headers()
                    return
                request = json.loads(raw)
                history = backup_delivery.base64.b64decode(request["history"])
                history_sha = hashlib.sha256(history).hexdigest()
                status = "STAGING_PREVIEW" if request["mode"] == "preview" else "STAGING_ONLY"
                card = make_card(request["board"], history_sha, request["mode"], status, outer.bad_card)
                body = json.dumps({"card": card, "nonce": request["nonce"],
                                   "revision": outer.revision}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class WorkflowAndScriptTests(unittest.TestCase):
    def test_sql_migrations_remove_placeholder_and_add_alerts(self):
        dispatch = (ROOT / "ops/nfl34/migrations/001_dispatch_alert_hardening.sql").read_text()
        self.assertIn("ARCHIVE_CORRUPT", dispatch)
        self.assertIn("DISPATCH_FAILED", dispatch)
        self.assertIn("exception when others", dispatch)
        self.assertIn("continue;", dispatch)
        self.assertNotIn("raise exception 'digest'", dispatch)
        render = (ROOT / "ops/nfl34/migrations/002_render_config_and_alert_hardening.sql").read_text()
        self.assertNotIn("replace-with-verified-host.invalid", render)
        self.assertNotIn("1e1d211848b4dc8d884f38c07bddd14f6576c158", render)
        self.assertIn("nfl33_endpoint", render)
        self.assertIn("nfl33_revision", render)
        self.assertIn("nfl33_hmac", render)
        self.assertIn("WORKER_ERROR", render)
        self.assertIn("CARD_REJECTED_", render)
        self.assertIn("endpoint !~ '^https://'", render)
        self.assertIn("exception when others", render)

    def test_grading_workflows_are_fixed_and_scheduled(self):
        compare = (ROOT / ".github/workflows/compare-nfl-models.yml").read_text()
        self.assertIn("schedule:", compare)
        self.assertIn("workflow_dispatch:", compare)
        self.assertIn("scripts/compare_models_week7.py", compare)
        self.assertIn("scripts/forecastedge_notify.py", compare)
        h2h = (ROOT / ".github/workflows/nfl-four-model-head-to-head.yml").read_text()
        self.assertIn("--grade-only", h2h)
        self.assertIn("scripts/nfl_four_model_totals_grade.py", h2h)
        self.assertIn("scripts/forecastedge_notify.py", h2h)
        history = (ROOT / ".github/workflows/forecastedge-history.yml").read_text()
        self.assertIn("schedule:", history)
        self.assertIn("scripts/nfl_history_refresh.py", history)
        self.assertNotIn("raw week assertion", compare)

    def test_compare_week7_ignores_current_scoreboard_week(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            (data / "prospective-head-to-head").mkdir()
            for name in ("prospective-head-to-head/2026-10-22.json", "model-c-week7-2026.json",
                         "nfl-scoreboard.json", "nfl-historical-results.json",
                         "model-comparison-week7-2026.json"):
                shutil.copy(ROOT / "data" / name, data / name)
            board = json.loads((data / "nfl-scoreboard.json").read_text())
            board["week"]["number"] = 15
            (data / "nfl-scoreboard.json").write_text(json.dumps(board))
            output = compare_models_week7.grade_week7(data)
            self.assertEqual(output["summary"]["A"]["wins"], 7)
            self.assertEqual(output["summary"]["C"]["wins"], 9)
            self.assertEqual(output["summary"]["A"]["pending"], 0)
            self.assertEqual(output["week"], 7)
            # Remove one final from history. Existing verified winner must stay.
            history = json.loads((data / "nfl-historical-results.json").read_text())
            removed = history["games"][-1]
            history["games"] = [g for g in history["games"]
                                if not (g.get("season") == 2026 and g.get("week") == 7 and g["id"] == removed["id"])]
            (data / "nfl-historical-results.json").write_text(json.dumps(history))
            again = compare_models_week7.grade_week7(data)
            self.assertEqual(again["summary"], output["summary"])
            # A conflicting final must fail, never silently overwrite.
            history = json.loads((data / "nfl-historical-results.json").read_text())
            target = next(g for g in history["games"] if g.get("season") == 2026 and g.get("week") == 7)
            target["winner"] = "Wrong Team"
            target["homeScore"], target["awayScore"] = 0, 1
            (data / "nfl-historical-results.json").write_text(json.dumps(history))
            with self.assertRaises(ValueError):
                compare_models_week7.grade_week7(data)

    def test_totals_grade_discovery_mode_is_separate_and_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            frozen = data / "four-model-head-to-head"
            frozen.mkdir()
            source = ROOT / "data/four-model-head-to-head/2026-week-8-totals-market-comparison.json"
            if not source.exists():
                self.skipTest("No frozen totals comparison fixture")
            target_source = frozen / source.name
            shutil.copy(source, target_source)
            before = target_source.read_bytes()
            shutil.copy(ROOT / "data/nfl-historical-results.json", data / "nfl-historical-results.json")
            results = totals_grade.grade_directory(data, data / "four-model-grades" / "totals")
            self.assertEqual(len(results), 1)
            output = Path(results[0]["path"])
            self.assertTrue(output.exists())
            self.assertEqual(target_source.read_bytes(), before, "Frozen source changed")
            again = totals_grade.grade_directory(data, data / "four-model-grades" / "totals")
            self.assertFalse(again[0]["changed"])
            empty = data / "empty"
            (empty / "four-model-head-to-head").mkdir(parents=True)
            self.assertEqual(totals_grade.grade_directory(empty), [])


class ArchiveMirrorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "mirror"

    def test_store_duplicate_verify_restore(self):
        data = b'{"card":"sealed"}'
        first = archive_mirror.store(self.root, data, source="test", now=NOW)
        self.assertFalse(first["duplicate"])
        second = archive_mirror.store(self.root, data, source="test", now=NOW)
        self.assertTrue(second["duplicate"])
        report = archive_mirror.verify(self.root)
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["blobs"], 1)
        self.assertEqual(report["ledgerEntries"], 1)
        restored = archive_mirror.restore(self.root, first["sha256"], Path(self.root) / "restored.json")
        self.assertEqual((Path(self.root) / "restored.json").read_bytes(), data)
        self.assertFalse(restored["duplicate"])
        duplicate = archive_mirror.restore(self.root, first["sha256"], Path(self.root) / "restored.json")
        self.assertTrue(duplicate["duplicate"])

    def test_corruption_and_extra_blob_are_detected(self):
        first = archive_mirror.store(self.root, b"good", source="test", now=NOW)
        blob = Path(first["path"])
        blob.write_bytes(b"tampered")
        report = archive_mirror.verify(self.root)
        self.assertFalse(report["ok"])
        self.assertTrue(any("corrupt blob" in item for item in report["errors"]))
        with self.assertRaises(archive_mirror.MirrorCorruption):
            archive_mirror.store(self.root, b"good", source="test", now=NOW)
        with self.assertRaises(archive_mirror.MirrorCorruption):
            archive_mirror.restore(self.root, first["sha256"], Path(self.root) / "out")
        # A new mirror with an orphan blob must fail verification.
        other = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other, True)
        (other / "blobs").mkdir()
        orphan = other / "blobs" / (hashlib.sha256(b"orphan").hexdigest() + ".bin")
        orphan.write_bytes(b"orphan")
        self.assertFalse(archive_mirror.verify(other)["ok"])

    def test_restore_refuses_conflicting_destination(self):
        first = archive_mirror.store(self.root, b"one", source="test", now=NOW)
        target = Path(self.root) / "dest"
        target.write_bytes(b"two")
        with self.assertRaises(archive_mirror.MirrorConflict):
            archive_mirror.restore(self.root, first["sha256"], target)


class AlertOutboxTests(unittest.TestCase):
    def test_enqueue_flush_retry_ack_keeps_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "outbox"
            calls = []

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_POST(self):
                    length = int(self.headers.get("Content-Length", "0"))
                    calls.append((self.path, dict(self.headers), json.loads(self.rfile.read(length))))
                    self.send_response(503 if len(calls) <= 2 else 204)
                    self.end_headers()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.server_close)
            self.addCleanup(server.shutdown)
            url = f"http://127.0.0.1:{server.server_port}/hook"
            event = alert_outbox.enqueue(root, "TEST", "first failure", {"run": 1}, now=NOW)
            first = alert_outbox.flush(root, url, attempts=2, sleep=lambda _: None)
            self.assertEqual(len(first["failed"]), 1)
            self.assertEqual(first["pending"], 1)
            self.assertTrue(Path(event["path"]).exists())
            self.assertFalse(Path(event["path"] + ".acked.json").exists())
            second = alert_outbox.flush(root, url, attempts=2, sleep=lambda _: None)
            self.assertEqual(len(second["sent"]), 1)
            self.assertEqual(second["pending"], 0)
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0][2]["id"], calls[-1][2]["id"])
            self.assertEqual(calls[0][2]["message"], "first failure")
            self.assertEqual(calls[1][1].get("Idempotency-Key"), event["id"])
            self.assertTrue(Path(event["path"]).exists(), "Event file was deleted")
            self.assertTrue(Path(event["path"] + ".acked.json").exists())
            third = alert_outbox.flush(root, url, attempts=1, sleep=lambda _: None)
            self.assertEqual(third["sent"], [])
            self.assertEqual(len(calls), 3)
            with self.assertRaises(ValueError):
                alert_outbox.validate_webhook("http://example.com/hook")


class BackupDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mirror = self.root / "mirror"
        self.outbox = self.root / "outbox"
        self.service = FakeService()
        self.addCleanup(self.service.close)
        self.history = b"fixture history bytes for digest"
        self.config = backup_delivery.load_config()
        self.config["historySha256"] = hashlib.sha256(self.history).hexdigest()
        self.board = make_board()
        self.endpoint = self.service.base + "/week15"

    def deliver(self, **kwargs):
        params = dict(endpoint=self.endpoint, hmac_key=KEY, board=self.board,
                      history_bytes=self.history, mode="stage", revision=REVISION,
                      mirror_dir=self.mirror, outbox_dir=self.outbox,
                      webhook=self.service.base + "/hook", now=NOW, config=self.config,
                      nonce="11111111-1111-4111-8111-111111111111", sleep=lambda _: None)
        params.update(kwargs)
        return backup_delivery.deliver(**params)

    def test_success_stores_offsite_card_and_receipt(self):
        result = self.deliver()
        self.assertEqual(result["status"], "STORED")
        self.assertEqual(result["validation"]["games"], 16)
        self.assertEqual(result["validation"]["projectionChecks"], 64)
        report = archive_mirror.verify(self.mirror)
        self.assertTrue(report["ok"], report)
        self.assertTrue(Path(result["receipt"]).exists())
        self.assertEqual(self.service.hook_calls, [])
        again = self.deliver()
        self.assertTrue(again["duplicate"])
        self.assertEqual(archive_mirror.verify(self.mirror)["blobs"], 1)

    def test_new_nonce_and_generation_time_reuse_first_receipt(self):
        real = make_card
        times = iter([NOW, NOW+dt.timedelta(seconds=1)])
        def create(*a,**kw):
            return dict(real(*a,**kw),generated=next(times).isoformat())
        with patch(__name__ + ".make_card", create):
            first = self.deliver()
            retry = self.deliver(nonce="second")
        self.assertTrue(retry["duplicate"])
        self.assertEqual(first["receipt"],retry["receipt"])
        self.assertEqual(first["cardSha256"],retry["cardSha256"])
        self.assertEqual(archive_mirror.verify(self.mirror)["blobs"],1)

    def test_missing_signature_key_enqueues_alert(self):
        with self.assertRaises(backup_delivery.DeliveryError):
            self.deliver(hmac_key=b"short")
        self.assertEqual(len(self.service.hook_calls),1)

    def test_bad_projection_is_rejected_and_alerts(self):
        self.service.bad_card = True
        with self.assertRaises(backup_delivery.DeliveryError) as caught:
            self.deliver()
        self.assertIn("Projected tie", str(caught.exception))
        self.assertEqual(len(self.service.hook_calls), 1)
        self.assertEqual(self.service.hook_calls[0]["type"], "BACKUP_DELIVERY_FAILED")
        self.assertEqual(alert_outbox.pending(self.outbox), [])

    def test_revision_mismatch_and_bad_signature_alert(self):
        self.service.revision = "0" * 40
        with self.assertRaises(backup_delivery.DeliveryError):
            self.deliver()
        self.assertEqual(len(self.service.hook_calls), 1)
        self.service.revision = REVISION
        self.service.hook_status = 503
        with self.assertRaises(backup_delivery.DeliveryError):
            self.deliver(hmac_key=b"x" * 32)
        self.assertEqual(len(alert_outbox.pending(self.outbox)), 1, "Failed webhook alert must stay pending")
        self.assertEqual(len(self.service.hook_calls), 2)

    def test_stale_board_fails_before_network_and_alerts(self):
        old = NOW - dt.timedelta(minutes=20)
        board = make_board(old)
        with self.assertRaises(backup_delivery.DeliveryError) as caught:
            self.deliver(board=board)
        self.assertIn("stale", str(caught.exception))
        self.assertEqual(self.service.requests, [])
        self.assertEqual(len(alert_outbox.pending(self.outbox)), 0)
        self.assertEqual(len(self.service.hook_calls), 1)

    def test_wrong_endpoint_and_short_key_fail_closed(self):
        with self.assertRaises(backup_delivery.DeliveryError):
            self.deliver(endpoint=self.service.base + "/wrong")
        with self.assertRaises(backup_delivery.DeliveryError):
            self.deliver(hmac_key=b"short")


if __name__ == "__main__":
    unittest.main(verbosity=2)
