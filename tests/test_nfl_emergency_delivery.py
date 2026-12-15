"""Regression tests for safe emergency delivery, user receipts and fallback."""
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))
import model_c_engine as engine
import model_c_qb_shadow as shadow
import nfl_current_week_review_handoff as handoff
import nfl_backup_publication as pub
import nfl_delivery_watch as watch
import nfl_emergency_delivery as emergency
import forecastedge_notify as notify
from nfl_wednesday_delivery import stamp
import test_nfl_wednesday_delivery as fixture_module

DAY = "2026-12-16"
LATE = stamp("2026-12-16T16:05:00Z")


class LateClock(dt.datetime):
    @classmethod
    def now(cls, tz=None):
        return LATE.astimezone(tz)


def late_archive(folder, kickoff=None, now=LATE):
    week = json.loads((ROOT / "tests/fixtures/recovery-week15.json").read_text())
    if kickoff:
        for game in week["games"]:
            game["date"] = kickoff
    hist = json.loads((ROOT / "data/nfl-historical-results.json").read_text())
    hist["games"] = [g for g in hist["games"] if g["season"] == 2026 and g["week"] < 15]
    scores = {str(g["id"]): {"home": g["homeScore"], "away": g["awayScore"]} for g in hist["games"]}
    schedule = {"season": 2026, "weeks": [week], "updatedAt": now.isoformat(),
                "completedScores": scores, "byes": []}
    (folder / "nfl-schedule.json").write_text(json.dumps(schedule))
    (folder / "nfl-historical-results.json").write_text(json.dumps(hist))
    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)
    with patch.object(engine, "DATA", folder), patch.object(dt, "datetime", Clock):
        engine.main(wednesday_review=True)
        draft = json.loads((folder / "model-c-automated-draft.json").read_text())
        qb = shadow.build(draft, [], {}, now)
        card = handoff.freeze(draft, qb, hist, now)
        projections = handoff.build_from_draft(card, hist, draft)
    target = folder / "emergency.tar.gz"
    started = (now - dt.timedelta(minutes=3)).isoformat()
    argv = ["handoff", "--as-of", now.isoformat(), "--external-started-at", started,
            "--external-revision", "simulation", "--delivery-mode", "emergency",
            "--archive", str(target)]
    for name, value in dict(schedule=schedule, history=hist, shadow=qb, draft=draft,
                            projections=projections).items():
        path = folder / name
        path.write_text(json.dumps(value))
        argv.extend(["--" + name, str(path)])
    with patch.object(sys, "argv", argv):
        handoff.main()
    return target.read_bytes()


def rewrite(blob, change):
    """Return a re-hashed archive after change(files) mutates member bytes."""
    files = {}
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        manifest = json.loads(archive.extractfile("manifest.json").read())
        for name in archive.getnames():
            if name != "manifest.json":
                files[name] = archive.extractfile(name).read()
    change(files)
    manifest["members"] = {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                           for name, data in files.items()}
    files["manifest.json"] = json.dumps(manifest, sort_keys=True, indent=2).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


class EmergencyDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(patch.dict(os.environ, {}, clear=False).stop)
        os.environ.pop("FORECASTEDGE_DELIVERY_SECRET", None)
        self.blob = late_archive(self.root)
        self.meta = emergency.validate_emergency_archive(self.blob, DAY, LATE)

    def test_late_archive_validates_16_games_64_rows_and_honest_label(self):
        self.assertEqual(self.meta["gameCount"], 16)
        self.assertEqual(self.meta["predictionCount"], 64)
        self.assertEqual(self.meta["predictionTies"], 0)
        self.assertEqual(self.meta["winnerContradictions"], 0)
        self.assertTrue(self.meta["noBet"])
        self.assertTrue(self.meta["late"])
        self.assertFalse(self.meta["onTime"])
        self.assertEqual(self.meta["deliveryTiming"], "AFTER_11AM_NOT_ON_TIME")
        self.assertIn("LATE REVIEW ONLY", self.meta["notice"])
        report, _ = emergency._load_report(self.blob)
        text = emergency.predictions_text(report, self.meta, "https://example.test/report")
        prediction_lines = [line for line in text.splitlines() if line.startswith("  A:") or line.startswith("  B:")
                            or line.startswith("  C:") or line.startswith("  C-QB:")]
        self.assertEqual(len(prediction_lines), 64)
        self.assertIn("64 predictions. NO BET", text)
        self.assertIn("NOT AN ON-TIME FROZEN CARD", text)

    def test_normal_archive_rejected_and_wrong_date_or_pre_ten_rejected(self):
        fixture = fixture_module.WednesdayDelivery()
        fixture.setUp()
        with self.assertRaisesRegex(emergency.EmergencyError, "EMERGENCY_DELIVERY"):
            emergency.validate_emergency_archive(fixture.archive(), "2026-12-02",
                                                 stamp("2026-12-02T16:05:00Z"))
        with self.assertRaisesRegex(emergency.EmergencyError, "Wednesday"):
            emergency.validate_emergency_archive(self.blob, "2026-12-17", LATE)
        with self.assertRaisesRegex(emergency.EmergencyError, "10:00"):
            emergency.validate_emergency_archive(self.blob, DAY, stamp("2026-12-16T14:30:00Z"))

    def test_tie_missing_model_non_no_bet_and_contradiction_rejected(self):
        def tie(files):
            report = json.loads(files["report.json"])
            row = report["games"][0]["models"]["A"]
            row["projectedHome"] = row["projectedAway"] = 20.0
            files["report.json"] = json.dumps(report).encode()
        with self.assertRaisesRegex(emergency.EmergencyError, "tie"):
            emergency.validate_emergency_archive(rewrite(self.blob, tie), DAY, LATE)

        def missing(files):
            report = json.loads(files["report.json"])
            del report["games"][0]["models"]["C-QB"]
            files["report.json"] = json.dumps(report).encode()
        with self.assertRaisesRegex(emergency.EmergencyError, "four-model"):
            emergency.validate_emergency_archive(rewrite(self.blob, missing), DAY, LATE)

        def wager(files):
            report = json.loads(files["report.json"])
            report["games"][0]["models"]["A"]["wagerStatus"] = "BET"
            files["report.json"] = json.dumps(report).encode()
        with self.assertRaisesRegex(emergency.EmergencyError, "NO BET"):
            emergency.validate_emergency_archive(rewrite(self.blob, wager), DAY, LATE)

        def wrong(files):
            report = json.loads(files["report.json"])
            row = report["games"][0]["models"]["A"]
            game = report["games"][0]
            row["winner"] = game["home"] if row["winner"] != game["home"] else game["away"]
            files["report.json"] = json.dumps(report).encode()
        with self.assertRaisesRegex(emergency.EmergencyError, "Winner mismatch"):
            emergency.validate_emergency_archive(rewrite(self.blob, wrong), DAY, LATE)

    def test_archive_rejected_at_earliest_kickoff(self):
        folder = self.root / "early"
        folder.mkdir()
        kickoff = "2026-12-16T16:30:00Z"
        early = late_archive(folder, kickoff=kickoff)
        self.assertEqual(emergency.validate_emergency_archive(early, DAY, LATE)["gameCount"], 16)
        with self.assertRaisesRegex(emergency.EmergencyError, "earliest kickoff"):
            emergency.validate_emergency_archive(early, DAY, stamp("2026-12-16T16:31:00Z"))

    def test_signed_publication_link_view_and_user_confirmation_receipt(self):
        store = pub.Publication(self.root / "db", lambda: LATE, self.root / "mirror")
        sealed = store.store_emergency(self.blob)
        self.assertEqual(sealed["status"], "EMERGENCY_SEALED")
        self.assertEqual(store.store_emergency(self.blob)["status"], "ALREADY_STORED")
        with self.assertRaisesRegex(ValueError, "not verified"):
            store.get_delivery(DAY, "emergency")
        self.assertEqual(store.publish_emergency()["status"], "PUBLISHED")
        self.assertEqual(store.publish_emergency()["status"], "ALREADY_PUBLISHED")
        server = pub.ThreadingHTTPServer(("127.0.0.1", 0), pub.handler(store, "sim-token"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        links = pub.delivery_links(DAY, "emergency", base, "sim-token", LATE)
        with urlopen(links["reportUrl"], timeout=5) as response:
            html = response.read()
        self.assertIn(b"NO BET", html)
        self.assertIn(b"Confirm receipt", html)
        receipt = store.delivery_receipt(DAY)
        self.assertEqual(receipt["kind"], "emergency")
        self.assertEqual(receipt["status"], "VERIFIED")
        self.assertIsNotNone(receipt["firstViewedAt"])
        self.assertFalse(receipt["userConfirmed"])
        with urlopen(Request(links["confirmUrl"], data=b""), timeout=5) as response:
            confirmed = json.load(response)
        self.assertTrue(confirmed["userConfirmed"])
        again = json.load(urlopen(Request(links["confirmUrl"], data=b""), timeout=5))
        self.assertEqual(again["confirmedAt"], confirmed["confirmedAt"])
        self.assertTrue(store.delivery_receipt(DAY)["userConfirmed"])
        with urlopen(links["archiveUrl"], timeout=5) as response:
            self.assertEqual(response.read(), self.blob)
        bad = links["reportUrl"].replace("sig=", "sig=0")
        with self.assertRaises(HTTPError) as denied:
            urlopen(bad, timeout=5)
        self.assertEqual(denied.exception.code, 403)
        denied.exception.close()
        self.assertFalse(pub.verify_delivery_signature("sim-token", DAY, "emergency", 1, "x", LATE))

    def test_delivery_webhook_sends_all_64_and_writes_channel_receipt(self):
        store = pub.Publication(self.root / "db2", lambda: LATE, self.root / "mirror2")
        store.store_emergency(self.blob)
        store.publish_emergency()
        server = pub.ThreadingHTTPServer(("127.0.0.1", 0), pub.handler(store, "sim-token"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        received = []
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class Hook(BaseHTTPRequestHandler):
            def do_POST(self):
                received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(204)
                self.end_headers()
        hook = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
        threading.Thread(target=hook.serve_forever, daemon=True).start()
        self.addCleanup(hook.server_close)
        self.addCleanup(hook.shutdown)
        hook_url = f"http://127.0.0.1:{hook.server_port}/hook"
        out = self.root / "out"
        with patch.object(notify, "validate_webhook", lambda _: None):
            receipt = emergency.deliver_archive(
                self.blob, DAY, now=LATE, out=out, publication_url=base,
                publication_token="sim-token", delivery_base_url=base,
                webhook=hook_url)
        self.assertEqual(receipt["status"], "DELIVERED_TO_CHANNEL")
        self.assertEqual(receipt["channel"], "webhook")
        self.assertEqual(receipt["predictionCount"], 64)
        self.assertEqual(receipt["gameCount"], 16)
        self.assertTrue(receipt["noBet"])
        self.assertFalse(receipt["userConfirmed"])
        self.assertEqual(receipt["userReceiptStatus"], "SENT_TO_CHANNEL_AWAITING_CONFIRMATION")
        self.assertIn("reportUrl", receipt["publication"]["links"])
        self.assertEqual(receipt["archiveSHA256"], hashlib.sha256(self.blob).hexdigest())
        self.assertTrue((out / "delivery-receipt.json").is_file())
        self.assertTrue((out / "report.html").is_file())
        self.assertTrue((out / "predictions.txt").is_file())
        self.assertEqual(len(received), 1)
        payload = received[0]
        self.assertEqual(payload["event"], "forecastedge.daily_delivery")
        self.assertEqual(payload["delivery"]["predictionCount"], 64)
        self.assertEqual(payload["delivery"]["noBet"], True)
        self.assertIn("NOT AN ON-TIME FROZEN CARD", payload["text"])
        self.assertEqual(payload["text"].count("\n  A:") + payload["text"].count("\n  B:") +
                         payload["text"].count("\n  C:") + payload["text"].count("\n  C-QB:"), 64)

    def test_missing_webhook_fails_closed_and_writes_failed_receipt(self):
        out = self.root / "no-hook"
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(emergency.EmergencyError, "webhook"):
                emergency.deliver_archive(self.blob, DAY, now=LATE, out=out)
        failed = json.loads((out / "delivery-failed.json").read_text())
        self.assertEqual(failed["status"], "CHANNEL_NOT_CONFIGURED")
        self.assertFalse((out / "delivery-receipt.json").exists())

    def test_watch_recognizes_emergency_delivery_and_adds_signed_links(self):
        store = pub.Publication(self.root / "db3", lambda: LATE, self.root / "mirror3")
        store.store_emergency(self.blob)
        store.publish_emergency()
        server = pub.ThreadingHTTPServer(("127.0.0.1", 0), pub.handler(store, "sim-token"))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        outbox = self.root / "outbox"
        with patch.dict(os.environ, {"FORECASTEDGE_PUBLICATION_URL": base,
                                     "FORECASTEDGE_PUBLICATION_TOKEN": "sim-token",
                                     "FORECASTEDGE_DELIVERY_BASE_URL": base}):
            watch.watch(LATE, outbox)
        events = list(outbox.glob("*.json"))
        self.assertEqual(len(events), 1)
        event = json.loads(events[0].read_text())
        self.assertEqual(event["status"], "VERIFIED")
        self.assertEqual(event["kind"], "emergency")
        self.assertIn("/deliver/" + DAY, event["deliveryLinks"]["reportUrl"])
        self.assertFalse(event["userConfirmed"])

    def test_auto_fallback_skips_delivered_and_runs_when_missing(self):
        now = stamp("2026-12-16T15:30:00Z")
        calls = []
        class Runner:
            def __call__(self, command, env=None):
                calls.append((command, env))
                class Result:
                    returncode = 0
                return Result()
        with patch.dict(os.environ, {"FORECASTEDGE_EMERGENCY_AUTO": "1",
                                     "FORECASTEDGE_STATE_DIR": str(self.root)}, clear=False), \
             patch.object(emergency, "_delivery_state", return_value={"status": "NOT_DELIVERED"}):
            result = emergency.auto_deliver(DAY, now=now, runner=Runner())
        self.assertEqual(result["status"], "RAN")
        self.assertEqual(result["returncode"], 0)
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0][0][1].endswith("ops/nfl-backup/emergency_delivery.sh"))
        self.assertEqual(calls[0][1]["FORECASTEDGE_EMERGENCY_DAY"], DAY)
        confirmed_state = {"status": "VERIFIED", "userConfirmed": True,
                           "channelStatus": "ACCEPTED", "deliveryStage": "USER_CONFIRMED",
                           "stages": {"archivePublished": {"done": True},
                                      "channelAccepted": {"done": True},
                                      "reportOpened": {"done": True},
                                      "userConfirmed": {"done": True}}}
        with patch.dict(os.environ, {"FORECASTEDGE_EMERGENCY_AUTO": "1",
                                     "FORECASTEDGE_STATE_DIR": str(self.root)}, clear=False), \
             patch.object(emergency, "_delivery_state", return_value=confirmed_state):
            done = emergency.auto_deliver(DAY, now=now, runner=Runner())
        self.assertEqual(done["status"], "ALREADY_DELIVERED")
        self.assertTrue(done["userConfirmed"])
        self.assertEqual(len(calls), 1)
        with patch.dict(os.environ, {"FORECASTEDGE_EMERGENCY_AUTO": "1"}, clear=False):
            self.assertEqual(emergency.auto_deliver(DAY, now=stamp("2026-12-17T15:30:00Z"))["status"],
                             "NOT_WEDNESDAY")
            self.assertEqual(emergency.auto_deliver(DAY, now=stamp("2026-12-16T16:40:00Z"))["status"],
                             "OUTSIDE_AUTO_WINDOW")
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(emergency.EmergencyError, "AUTO"):
                emergency.auto_deliver(DAY, now=now)

    def test_workflow_units_and_weekly_schedule_static_contract(self):
        import yaml
        workflow_path = ROOT / ".github/workflows/nfl-emergency-delivery.yml"
        workflow = yaml.safe_load(workflow_path.read_text())
        on = workflow.get("on") or workflow.get(True)
        self.assertIn("workflow_dispatch", on)
        self.assertNotIn("schedule", on)
        self.assertIn("EMERGENCY-DELIVER-ALL-64", workflow_path.read_text())
        self.assertIn("contents: read", workflow_path.read_text())
        self.assertIn("emergency_delivery.sh", workflow_path.read_text())
        self.assertIn("upload-artifact", workflow_path.read_text())
        self.assertNotIn("contents: write", workflow_path.read_text())
        self.assertNotIn("git push", workflow_path.read_text())
        script = (ROOT / "ops/nfl-backup/emergency_delivery.sh").read_text()
        self.assertIn("--delivery-mode emergency", script)
        self.assertIn("nfl_emergency_delivery.py deliver", script)
        timer = (ROOT / "ops/nfl-backup/forecastedge-nfl-fallback.timer").read_text()
        self.assertIn("OnCalendar=Wed *-*-* 10:20,25,30,35,40,45,50,55:00 America/New_York", timer)
        self.assertIn("OnCalendar=Wed *-*-* 11:00,05,10,15,20,25:00 America/New_York", timer)
        active_calendar = "\n".join(line for line in timer.splitlines() if line.startswith("OnCalendar="))
        self.assertNotIn("10:20..11:25/5:00", active_calendar)
        self.assertIn("Persistent=true", timer)
        service = (ROOT / "ops/nfl-backup/forecastedge-nfl-fallback.service").read_text()
        self.assertIn("FORECASTEDGE_EMERGENCY_AUTO=1", service)
        self.assertIn("nfl_emergency_delivery.py auto", service)
        self.assertIn("path: emergency-public", workflow_path.read_text())
        self.assertNotIn("path: emergency-out", workflow_path.read_text())
        self.assertIn("nfl_emergency_delivery.py sanitize", workflow_path.read_text())
        # Existing weekly slots must remain present and unchanged in the main workflow.
        main_workflow = (ROOT / ".github/workflows/model-c-draft.yml").read_text()
        for cron in ("0 10 * * 3", "17 10 * * 3", "37 10 * * 3", "0 11 * * 3",
                     "7 11 * * 3", "15 11 * * 3", "30 11 * * 3"):
            self.assertIn("cron: '" + cron + "'", main_workflow)
        self.assertEqual(main_workflow.count("timezone: America/New_York"), 7)
        # Emergency modules never depend on Supabase for delivery.
        for name in ("scripts/nfl_emergency_delivery.py", "scripts/nfl_backup_publication.py"):
            text = (ROOT / name).read_text().lower()
            self.assertNotIn("supabase", text)
            self.assertNotIn("psycopg", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
