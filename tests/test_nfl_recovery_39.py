"""Independent Recovery 3.9 regression tests (offline, loopback only).

Covers the seven ChatGPT 3.8 findings, the two additional defects found during
this review, staged delivery confirmation, deadline enforcement, dry-run zero
external writes, and preservation of the original pre-cutoff frozen archive.
"""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import model_c_engine as engine
import model_c_qb_shadow as shadow
import nfl_current_week_review_handoff as handoff
import nfl_backup_publication as pub
import nfl_delivery_watch as watch
import nfl_emergency_delivery as emergency
import forecastedge_notify as notify
from nfl_wednesday_delivery import stamp

DAY = "2026-12-16"
PRE = stamp("2026-12-16T15:50:00Z")       # 10:50 ET
LATE = stamp("2026-12-16T16:05:00Z")      # 11:05 ET
EDGE = stamp("2026-12-16T16:29:00Z")      # 11:29 ET
PAST = stamp("2026-12-16T16:31:00Z")      # 11:31 ET
SYSTEMD = "/tmp/sysd/root/usr/bin/systemd-analyze"
SYSTEMD_LD = (":".join([
    "/tmp/sysd/root/usr/lib/x86_64-linux-gnu/systemd",
    "/tmp/sysd/root/usr/lib/x86_64-linux-gnu",
    "/tmp/sysd/root/lib/x86_64-linux-gnu",
]))
ENV_KEYS = ("FORECASTEDGE_EMERGENCY_AUTO", "FORECASTEDGE_STATE_DIR", "FORECASTEDGE_EMERGENCY_OUT",
            "FORECASTEDGE_PUBLICATION_URL", "FORECASTEDGE_PUBLICATION_TOKEN",
            "FORECASTEDGE_DELIVERY_BASE_URL", "FORECASTEDGE_DELIVERY_SECRET",
            "FORECASTEDGE_ALERT_WEBHOOK", "FORECASTEDGE_DELIVERY_WEBHOOK",
            "FORECASTEDGE_ALLOW_AFTER_DEADLINE")


class MutableClock:
    def __init__(self, value):
        self.value = value

    def __call__(self):
        return self.value


def build_archive(folder, now, mode):
    week = json.loads((ROOT / "tests/fixtures/recovery-week15.json").read_text())
    hist = json.loads((ROOT / "data/nfl-historical-results.json").read_text())
    hist["games"] = [g for g in hist["games"] if g.get("season") == 2026 and g["week"] < 15]
    scores = {str(g["id"]): {"home": g["homeScore"], "away": g["awayScore"]} for g in hist["games"]}
    schedule = {"season": 2026, "weeks": [week], "updatedAt": now.isoformat(),
                "completedScores": scores, "byes": []}
    (folder / "nfl-schedule.json").write_text(json.dumps(schedule))
    (folder / "nfl-historical-results.json").write_text(json.dumps(hist))

    class Clock(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    with patch.object(engine, "DATA", folder), patch.object(dt, "datetime", Clock), \
         patch.dict(os.environ, {"FORECASTEDGE_PREPARE": "1"}):
        engine.main(wednesday_review=True)
        draft = json.loads((folder / "model-c-automated-draft.json").read_text())
        qb = shadow.build(draft, [], {}, now)
        card = handoff.freeze(draft, qb, hist, now)
        projections = handoff.build_from_draft(card, hist, draft)
    target = folder / f"{mode}.tar.gz"
    started = (now - dt.timedelta(minutes=3)).isoformat()
    argv = ["handoff", "--as-of", now.isoformat(), "--external-started-at", started,
            "--external-revision", "simulation", "--delivery-mode", mode,
            "--archive", str(target)]
    for name, value in dict(schedule=schedule, history=hist, shadow=qb, draft=draft,
                            projections=projections).items():
        path = folder / name
        path.write_text(json.dumps(value))
        argv.extend(["--" + name, str(path)])
    with patch.object(sys, "argv", argv), patch.dict(os.environ, {"FORECASTEDGE_PREPARE": "1"}):
        handoff.main()
    return target.read_bytes()


class Recovery39Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        (base / "late").mkdir()
        (base / "normal").mkdir()
        cls.late_blob = build_archive(base / "late", LATE, "emergency")
        cls.normal_blob = build_archive(base / "normal", PRE, "normal")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for key in ENV_KEYS:
            os.environ.pop(key, None)

    def server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def hook(self, status=204):
        calls = []

        class Hook(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                calls.append(json.loads(self.rfile.read(length)))
                self.send_response(status)
                self.end_headers()

            def log_message(self, *args):
                pass

        return calls, self.server(Hook)

    # Finding 1: workflow is dormant until on default branch; host fallback is primary.
    def test_finding1_workflow_static_dispatch_guard_and_host_primary_docs(self):
        import yaml
        path = ROOT / ".github/workflows/nfl-emergency-delivery.yml"
        raw = path.read_text()
        workflow = yaml.safe_load(raw)
        on = workflow.get("on") or workflow.get(True)
        self.assertEqual(list(on), ["workflow_dispatch"])
        self.assertEqual(workflow["permissions"], {"contents": "read", "actions": "read"})
        self.assertNotIn("schedule", on)
        self.assertNotIn("contents: write", raw)
        self.assertNotIn("git push", raw)
        self.assertIn("emergency-public", raw)
        self.assertNotIn("path: emergency-out", raw)
        self.assertNotIn("deliveryLinks", raw)
        self.assertIn("nfl_emergency_delivery.py sanitize", raw)
        self.assertIn("persist-credentials: false", raw)
        self.assertIn("forecastedge_notify.py", raw)
        docs = (ROOT / "docs/EMERGENCY-WEEK15.md").read_text()
        self.assertIn("host fallback", docs.lower())
        self.assertIn("default branch", docs.lower())

    # Finding 2: invalid systemd expression rejected by real parser; ChatGPT line starts late.
    @unittest.skipUnless(os.path.exists(SYSTEMD), "extracted systemd binary unavailable")
    def test_finding2_real_systemd_parser_and_late_chatgpt_timer(self):
        env = dict(os.environ, LD_LIBRARY_PATH=SYSTEMD_LD)

        def run(expr):
            return subprocess.run([SYSTEMD, "calendar", expr], capture_output=True,
                                  text=True, env=env, timeout=20)

        old = run("Wed *-*-* 10:20..11:25/5:00 America/New_York")
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("Invalid argument", old.stderr + old.stdout)
        chatgpt = run("Wed *-*-* 11:07,12,17,22,27:00 America/New_York")
        self.assertEqual(chatgpt.returncode, 0)
        self.assertIn("2026-12-16 16:07:00 UTC", chatgpt.stdout)
        timer = (ROOT / "ops/nfl-backup/forecastedge-nfl-fallback.timer").read_text()
        lines = [line.split("=", 1)[1] for line in timer.splitlines()
                 if line.startswith("OnCalendar=")]
        self.assertEqual(lines, [
            "Wed *-*-* 10:20,25,30,35,40,45,50,55:00 America/New_York",
            "Wed *-*-* 11:00,05,10,15,20,25:00 America/New_York"])
        for line in lines:
            result = run(line)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2026-12-16 15:20:00 UTC", run(lines[0]).stdout)
        self.assertIn("2026-12-16 16:00:00 UTC", run(lines[1]).stdout)
        self.assertIn("Persistent=true", timer)

    # Finding 3: dry run validates and writes local reception files only.
    def test_finding3_dry_run_zero_external_writes(self):
        calls, hook_url = self.hook()
        requests = []
        store = pub.Publication(self.root / "db", lambda: LATE, self.root / "mirror")
        base = self.server(pub.handler(store, "simulation"))
        real_open = pub.request

        def counted(*args, **kwargs):
            requests.append(args)
            return real_open(*args, **kwargs)

        out = self.root / "dry-out"
        state = self.root / "dry-state"
        with patch.object(pub, "request", side_effect=counted):
            receipt = emergency.deliver_archive(
                self.late_blob, DAY, now=LATE, out=out, publication_url=base,
                publication_token="simulation", delivery_base_url=base,
                delivery_secret="simulation", webhook=hook_url, dry_run=True, state_root=state)
        self.assertEqual(receipt["status"], "DRY_RUN_VALIDATED")
        self.assertFalse(receipt["success"])
        self.assertTrue(receipt["dryRun"])
        self.assertEqual(receipt["publication"]["status"], "SKIPPED_DRY_RUN")
        self.assertEqual(receipt["deliveryStage"], "NOT_DELIVERED")
        self.assertEqual(requests, [])
        self.assertEqual(calls, [])
        self.assertEqual(store.read_emergency(DAY), {"status": "NO_ARCHIVE", "day": DAY})
        self.assertFalse(list(state.rglob("*.json")))
        self.assertTrue((out / "delivery-receipt.json").exists())

    # Finding 4: publication, channel acceptance, report opened, user confirmed are distinct.
    def test_finding4_publication_is_not_delivery_and_all_four_stages(self):
        calls, hook_url = self.hook()
        clock = MutableClock(LATE)
        store = pub.Publication(self.root / "db", clock, self.root / "mirror")
        base = self.server(pub.handler(store, "simulation"))
        out = self.root / "out"
        with patch.object(notify, "validate_webhook", lambda url: None):
            receipt = emergency.deliver_archive(
                self.late_blob, DAY, now=LATE, out=out, publication_url=base,
                publication_token="simulation", delivery_base_url=base,
                delivery_secret="simulation", webhook=hook_url, state_root=self.root / "state")
        self.assertEqual(receipt["status"], "DELIVERED_TO_CHANNEL")
        self.assertTrue(receipt["success"])
        self.assertFalse(receipt["userConfirmed"])
        self.assertFalse(receipt["deliveryComplete"])
        self.assertEqual(receipt["deliveryStage"], "CHANNEL_ACCEPTED")
        self.assertEqual(receipt["stages"]["archivePublished"]["done"], True)
        self.assertEqual(receipt["stages"]["channelAccepted"]["done"], True)
        self.assertEqual(receipt["stages"]["reportOpened"]["done"], False)
        self.assertEqual(receipt["stages"]["userConfirmed"]["done"], False)
        self.assertEqual(len(calls), 1)
        server_receipt = store.delivery_receipt(DAY)
        self.assertEqual(server_receipt["kind"], "emergency")
        self.assertEqual(server_receipt["userConfirmed"], False)
        self.assertEqual(server_receipt["deliveryStage"], "CHANNEL_ACCEPTED")
        self.assertTrue(server_receipt["stages"]["channelAccepted"]["done"])
        self.assertFalse(server_receipt["stages"]["reportOpened"]["done"])

        os.environ.update(FORECASTEDGE_EMERGENCY_AUTO="1", FORECASTEDGE_STATE_DIR=str(self.root / "state"),
                          FORECASTEDGE_PUBLICATION_URL=base, FORECASTEDGE_PUBLICATION_TOKEN="simulation")
        ran = []

        def runner(command, env=None):
            ran.append(command)
            return type("R", (), {"returncode": 0})()

        result = emergency.auto_deliver(DAY, now=LATE, runner=runner)
        self.assertEqual(result["status"], "AWAITING_USER_CONFIRMATION")
        self.assertFalse(result["userConfirmed"])
        self.assertEqual(ran, [])
        store.record_delivery_view(DAY, "emergency", LATE, confirmed=False)
        self.assertEqual(store.delivery_receipt(DAY)["deliveryStage"], "REPORT_OPENED")
        store.record_delivery_view(DAY, "emergency", LATE, confirmed=True)
        final = store.delivery_receipt(DAY)
        self.assertEqual(final["deliveryStage"], "USER_CONFIRMED")
        self.assertTrue(final["userConfirmed"])
        self.assertTrue(final["deliveryComplete"])
        self.assertTrue(final["stages"]["userConfirmed"]["done"])
        done = emergency.auto_deliver(DAY, now=LATE, runner=runner)
        self.assertEqual(done["status"], "ALREADY_DELIVERED")
        self.assertTrue(done["userConfirmed"])
        self.assertEqual(ran, [])

    # Finding 4: rejected webhook is safe to retry; accepted webhook is never duplicated.
    def test_failed_webhook_retry_and_deduplication(self):
        calls = []

        def sender(url, payload):
            calls.append(payload)
            if len(calls) == 1:
                raise notify.WebhookError("HTTP 503", outcome="REJECTED")

        out = self.root / "out"
        state = self.root / "state"
        with self.assertRaisesRegex(emergency.EmergencyError, "webhook failed"):
            emergency.deliver_archive(self.late_blob, DAY, now=LATE, out=out, webhook="https://example.test/hook",
                                      sender=sender, state_root=state)
        failed = json.loads((out / "delivery-failed.json").read_text())
        self.assertEqual(failed["status"], "CHANNEL_SEND_FAILED")
        self.assertEqual(len(calls), 1)
        receipt = emergency.deliver_archive(self.late_blob, DAY, now=LATE, out=out,
                                            webhook="https://example.test/hook", sender=sender, state_root=state)
        self.assertEqual(receipt["status"], "DELIVERED_TO_CHANNEL")
        self.assertEqual(len(calls), 2)
        again = emergency.deliver_archive(self.late_blob, DAY, now=LATE, out=out,
                                          webhook="https://example.test/hook", sender=sender, state_root=state)
        self.assertEqual(again["status"], "ALREADY_DELIVERED_TO_CHANNEL")
        self.assertEqual(len(calls), 2)
        self.assertEqual(len({payload["eventId"] for payload in calls}), 1)

    # Finding 4: ambiguous timeout blocks automatic resends instead of risking a duplicate.
    def test_unknown_webhook_outcome_blocks_resend(self):
        calls = []

        def sender(url, payload):
            calls.append(payload)
            raise notify.WebhookError("read timed out", outcome="UNKNOWN")

        out = self.root / "out"
        state = self.root / "state"
        with self.assertRaisesRegex(emergency.EmergencyError, "outcome unknown"):
            emergency.deliver_archive(self.late_blob, DAY, now=LATE, out=out, webhook="https://example.test/hook",
                                      sender=sender, state_root=state)
        failed = json.loads((out / "delivery-failed.json").read_text())
        self.assertEqual(failed["status"], "CHANNEL_OUTCOME_UNKNOWN")
        with self.assertRaisesRegex(emergency.EmergencyError, "CHANNEL_OUTCOME_UNKNOWN"):
            emergency.deliver_archive(self.late_blob, DAY, now=LATE, out=out,
                                      webhook="https://example.test/hook", sender=sender, state_root=state)
        self.assertEqual(len(calls), 1)
        record = json.loads(next((state).glob("*.emergency.json")).read_text())
        self.assertEqual(record["status"], "UNKNOWN")

    # Finding 6: late completion is never reported as on-time success; explicit late review is labelled.
    def test_deadline_enforced_before_send_during_send_after_send_and_on_retry(self):
        # Begin after 11:30: rejected before publication or webhook calls.
        calls, hook_url = self.hook()
        store = pub.Publication(self.root / "db", lambda: PAST, self.root / "mirror")
        base = self.server(pub.handler(store, "simulation"))
        out = self.root / "late-start"
        with self.assertRaisesRegex(emergency.EmergencyError, "DEADLINE_MISSED"):
            emergency.deliver_archive(
                self.late_blob, DAY, now=PAST, out=out, publication_url=base,
                publication_token="simulation", delivery_base_url=base,
                delivery_secret="simulation", webhook=hook_url, state_root=self.root / "state1")
        self.assertEqual(calls, [])
        self.assertEqual(store.read_emergency(DAY)["status"], "NO_ARCHIVE")
        self.assertEqual(json.loads((out / "delivery-failed.json").read_text())["status"], "DEADLINE_MISSED")

        # Starts at 11:29: send returns after 11:30 -> non-success and no on-time claim.
        clock = MutableClock(EDGE)
        slow_count = []
        def slow_sender(url, payload):
            slow_count.append(1)
            clock.value = PAST
        out2 = self.root / "slow"
        state2 = self.root / "state2"
        with self.assertRaisesRegex(emergency.EmergencyError, "DELIVERED_AFTER_DEADLINE_NOT_VERIFIED"):
            emergency.deliver_archive(self.late_blob, DAY, now=clock(), out=out2, webhook="https://example.test/h",
                                      sender=slow_sender, clock=clock, state_root=state2)
        late_receipt = json.loads((out2 / "delivery-receipt.json").read_text())
        self.assertEqual(late_receipt["status"], "DELIVERED_AFTER_DEADLINE_NOT_VERIFIED")
        self.assertFalse(late_receipt["success"])
        self.assertTrue(late_receipt["afterDeadline"])
        self.assertFalse(late_receipt["onTime"])
        self.assertTrue(late_receipt["late"])
        self.assertTrue(late_receipt["stages"]["channelAccepted"]["done"])
        self.assertFalse(late_receipt["userConfirmed"])
        # A repeated operation also must not claim success or resend for that late send.
        with self.assertRaisesRegex(emergency.EmergencyError, "DELIVERED_AFTER_DEADLINE_NOT_VERIFIED"):
            emergency.deliver_archive(self.late_blob, DAY, now=EDGE, out=out2, webhook="https://example.test/h",
                                      sender=slow_sender, state_root=state2)
        self.assertEqual(len(slow_count), 1)

        # Explicit late review is allowed but remains explicitly non-success/late.
        store2 = pub.Publication(self.root / "db2", lambda: PAST, self.root / "mirror2")
        base2 = self.server(pub.handler(store2, "simulation"))
        out3 = self.root / "late-review"
        sent = []
        with patch.object(notify, "validate_webhook", lambda url: None):
            late_review = emergency.deliver_archive(
                self.late_blob, DAY, now=PAST, out=out3, publication_url=base2,
                publication_token="simulation", delivery_base_url=base2,
                delivery_secret="simulation", webhook=hook_url,
                sender=lambda url, payload: sent.append(payload),
                allow_after_deadline=True, state_root=self.root / "state3")
        self.assertEqual(late_review["status"], "LATE_REVIEW_ONLY_AFTER_DEADLINE_SENT")
        self.assertFalse(late_review["success"])
        self.assertTrue(late_review["afterDeadline"])
        self.assertEqual(len(sent), 1)
        self.assertIn("AFTER_11AM_NOT_ON_TIME", sent[0]["status"] + ":" + late_review["deliveryTiming"])
        server_receipt = store2.delivery_receipt(DAY)
        self.assertTrue(server_receipt["stages"]["channelAccepted"]["done"])

    # Finding 6 server-side: publication service refuses a post-deadline channel claim.
    def test_publication_service_channel_deadline_and_allow_flag(self):
        clock = MutableClock(LATE)
        store = pub.Publication(self.root / "db", clock, self.root / "mirror")
        store.store_emergency(self.late_blob)
        self.assertEqual(store.publish_emergency()["status"], "PUBLISHED")
        clock.value = PAST
        claim = store.begin_channel(DAY, "emergency", "evt-late", "webhook", PAST)
        self.assertEqual(claim["status"], "DEADLINE_MISSED")
        self.assertIsNone(store.connect().execute(
            "SELECT event_id FROM delivery_channels WHERE day=? AND kind='emergency'", (DAY,)).fetchone())
        allowed = store.begin_channel(DAY, "emergency", "evt-late", "webhook", PAST, allow_after_deadline=True)
        self.assertEqual(allowed["status"], "CLAIMED")

    # Finding 7: fallback after 11:00 must publish and send the original frozen archive, not regenerate.
    def test_finding7_frozen_pre_cutoff_archive_priority_no_regeneration(self):
        calls, hook_url = self.hook()
        clock = MutableClock(PRE)
        store = pub.Publication(self.root / "db", clock, self.root / "mirror")
        with patch.dict(os.environ, {"FORECASTEDGE_PREPARE": "1"}):
            self.assertEqual(store.seal(self.normal_blob)["status"], "SEALED")
        normal_summary = store.read(DAY)
        self.assertEqual(normal_summary["status"], "SEALED")
        clock.value = LATE
        base = self.server(pub.handler(store, "simulation"))
        out = self.root / "frozen-out"
        state = self.root / "state"
        os.environ.update(
            FORECASTEDGE_EMERGENCY_AUTO="1", FORECASTEDGE_STATE_DIR=str(state),
            FORECASTEDGE_EMERGENCY_OUT=str(out), FORECASTEDGE_PUBLICATION_URL=base,
            FORECASTEDGE_PUBLICATION_TOKEN="simulation", FORECASTEDGE_DELIVERY_BASE_URL=base,
            FORECASTEDGE_DELIVERY_SECRET="simulation", FORECASTEDGE_ALERT_WEBHOOK=hook_url)
        ran = []

        def runner(command, env=None):
            ran.append(command)
            return type("R", (), {"returncode": 0})()

        with patch.object(notify, "validate_webhook", lambda url: None):
            result = emergency.auto_deliver(DAY, now=clock(), runner=runner)
        self.assertEqual(result["status"], "RAN")
        self.assertEqual(result["method"], "frozen_normal")
        self.assertEqual(result["returncode"], 0)
        self.assertFalse(result["userConfirmed"])
        self.assertEqual(ran, [])
        self.assertEqual(store.read(DAY, True), self.normal_blob, "original frozen archive must be preserved byte-for-byte")
        self.assertEqual(store.read_emergency(DAY)["status"], "NO_ARCHIVE", "no emergency regeneration allowed")
        receipt = json.loads((out / "delivery-receipt.json").read_text())
        self.assertTrue(receipt["frozenArchive"])
        self.assertFalse(receipt["emergency"])
        self.assertTrue(receipt["onTime"])
        self.assertEqual(receipt["deliveryTiming"], "PRE_CUTOFF_PREPARATION")
        self.assertEqual(receipt["archiveSHA256"], normal_summary["sha256"])
        self.assertEqual(receipt["status"], "DELIVERED_TO_CHANNEL")
        self.assertEqual(len(calls), 1)
        self.assertIn("ORIGINAL PRE-CUTOFF FROZEN ARCHIVE PRESERVED", calls[0]["text"])
        self.assertEqual(calls[0]["delivery"]["sha256"], normal_summary["sha256"])
        self.assertEqual(len(calls[0]["delivery"]["eventId"]), len(f"fe-delivery-{DAY}-normal"))
        server_receipt = store.delivery_receipt(DAY)
        self.assertEqual(server_receipt["kind"], "normal")
        self.assertTrue(server_receipt["stages"]["archivePublished"]["done"])
        self.assertTrue(server_receipt["stages"]["channelAccepted"]["done"])
        self.assertFalse(server_receipt["userConfirmed"])
        # A second auto invocation sees channel accepted and does not resend.
        again = emergency.auto_deliver(DAY, now=clock(), runner=runner)
        self.assertEqual(again["status"], "AWAITING_USER_CONFIRMATION")
        self.assertEqual(len(calls), 1)
        self.assertEqual(ran, [])

    # Finding 5: receipts, logs and workflow outputs never reveal signed links or private picks.
    def test_finding5_sanitization_and_log_privacy(self):
        receipt = {
            "status": "DELIVERED_TO_CHANNEL", "day": DAY, "gameCount": 16, "predictionCount": 64,
            "archivePath": "/private/emergency-out/archive.tar.gz",
            "publication": {"links": {"reportUrl": "https://example.test/deliver/x?token=SECRET"}},
            "deliveryLinks": {"reportUrl": "https://example.test/deliver/x?token=SECRET"},
            "error": "failed https://hooks.example.test/secret?key=SECRET",
            "text": "private predictions", "predictions": ["A picks"], "download": "/deliver/x?token=SECRET"}
        safe = emergency.sanitize_receipt(receipt)
        dumped = json.dumps(safe)
        self.assertNotIn("SECRET", dumped)
        self.assertNotIn("links", dumped)
        self.assertNotIn("predictions", dumped)
        self.assertNotIn("private/emergency-out", dumped)
        self.assertEqual(safe["status"], "DELIVERED_TO_CHANNEL")
        self.assertNotIn("SECRET", notify.redact("https://hooks.example.test/path?key=SECRET"))
        self.assertEqual(notify.redact("https://hooks.example.test/path?key=SECRET"), "[redacted-url]")

        # Watch prints sanitized VERIFIED event but keeps signed links in the private 0600 file only.
        out = self.root / "watch-out"
        blob = self.late_blob
        os.environ["FORECASTEDGE_PUBLICATION_URL"] = "https://example.test"
        os.environ["FORECASTEDGE_PUBLICATION_TOKEN"] = "simulation"
        result = {"status": "VERIFIED", "source": "emergency", "kind": "emergency",
                  "sha256": hashlib.sha256(blob).hexdigest(), "userConfirmed": False,
                  "published_at": LATE.isoformat(), "download": "/emergency/archive/" + DAY,
                  "timing": "AFTER_11AM_NOT_ON_TIME", "kickoff": "2026-12-18T01:15:00+00:00",
                  "deliveryStage": "PUBLISHED", "channelStatus": "NOT_SENT"}
        printed = []

        def fake_request(path, data=None, **kwargs):
            if path.startswith("/delivery-receipt/"):
                return result
            if path.startswith("/emergency/archive/"):
                return blob
            if path.startswith("/receipt/"):
                return {"day": DAY, "status": "NO_ARCHIVE"}
            raise AssertionError(path)

        with patch.object(watch, "request", side_effect=fake_request), \
             patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            watch.watch(LATE, out)
        event_file = next(out.glob("*.json"))
        self.assertEqual(event_file.stat().st_mode & 0o077, 0)
        self.assertIn(event_file.stat().st_mode & 0o777, (0o400, 0o600))
        saved = json.loads(event_file.read_text())
        self.assertIn("sig=", saved["deliveryLinks"]["reportUrl"])
        self.assertNotIn("sig=", "\n".join(printed))
        self.assertNotIn("deliveryLinks", "\n".join(printed))

    def test_cli_sanitize_command(self):
        src = self.root / "delivery-receipt.json"
        dst = self.root / "public/public.json"
        src.write_text(json.dumps({"status": "DELIVERED_TO_CHANNEL", "day": DAY,
                                   "publication": {"links": {"reportUrl": "https://example.test/x?token=SECRET"}},
                                   "text": "private"}))
        with patch.object(sys, "argv", ["nfl_emergency_delivery.py", "sanitize",
                                        "--input", str(src), "--output", str(dst)]):
            self.assertEqual(emergency.main(), 0)
        safe = json.loads(dst.read_text())
        self.assertEqual(safe["status"], "DELIVERED_TO_CHANNEL")
        self.assertNotIn("SECRET", dst.read_text())
        self.assertNotIn("private", dst.read_text())

    def test_host_fallback_metadata_and_mode_labels(self):
        meta = emergency.validate_emergency_archive(self.late_blob, DAY, LATE)
        self.assertTrue(meta["late"])
        self.assertFalse(meta["onTime"])
        self.assertEqual(meta["deliveryTiming"], "AFTER_11AM_NOT_ON_TIME")
        frozen = emergency.validate_frozen_archive(self.normal_blob, DAY, LATE)
        self.assertTrue(frozen["frozenArchive"])
        self.assertFalse(frozen["emergency"])
        self.assertTrue(frozen["onTime"])
        self.assertFalse(frozen["late"])
        self.assertEqual(frozen["deliveryTiming"], "PRE_CUTOFF_PREPARATION")
        self.assertIn("ORIGINAL PRE-CUTOFF FROZEN ARCHIVE PRESERVED",
                      emergency.predictions_text(emergency._load_report(self.normal_blob)[0], frozen))
        # An emergency archive can never be passed off as the frozen original.
        with self.assertRaises(emergency.EmergencyError):
            emergency.validate_frozen_archive(self.late_blob, DAY, LATE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
