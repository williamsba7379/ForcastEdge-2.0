"""Ten separately named acceptance cases; no live workflow dispatch."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import unittest
from unittest.mock import Mock, patch
import zipfile

import test_nfl_wednesday_delivery as fixtures
from test_nfl_wednesday_delivery import delivery
import nfl_independent_recovery as relay

ROOT = Path(__file__).resolve().parents[1]


class DeliveryReliability2(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.WednesdayDelivery()
        self.fixture.setUp()
        self.times = self.fixture.times
        self.workflow = (ROOT / ".github/workflows/model-c-draft.yml").read_text()

    def staged(self):
        return self.fixture.archive(), delivery.stamp(self.fixture.game["date"]), {}

    def test_01_missed_primary_trigger(self):
        self.assertEqual(self.fixture.run_mode("deliver", 7, [None, self.staged()]),
                         ("upload=true\n", True, 2))

    def test_02_both_publish_triggers_missed(self):
        self.assertEqual(self.fixture.run_mode("deliver", 7, [None, self.staged()]),
                         ("upload=true\n", True, 2))
        self.assertIn("inputs.operation == 'recovery-deliver'", self.workflow)
        with patch.object(relay, "find_archive", return_value=None), \
             patch.object(relay, "confirm_empty_slate", return_value=False):
            with self.assertRaisesRegex(ValueError, "DEADLINE_MISSED"):
                relay.verify_receipt("owner/repo", "repair", self.times[30])
        with self.assertRaisesRegex(ValueError, "No verified ForecastEdge delivery"):
            self.fixture.run_mode("verify", 30, [None])

    def test_03_delayed_preparation(self):
        self.assertEqual(delivery.gate(self.times[10], 10)[10], self.times[10])
        for slot in delivery.PREPARATION_SLOTS:
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, "cutoff"):
                delivery.gate(self.times[0], slot)
        with self.assertRaisesRegex(ValueError, "prediction cutoff"):
            delivery.validate_archive(self.fixture.archive(evaluated=self.times[7]),
                                      self.times, self.times[15])

    def test_04_missing_corrupt_and_timeout_archive(self):
        responses = [None, subprocess.TimeoutExpired("gh", 45), ValueError("digest mismatch"),
                     subprocess.CalledProcessError(1, "gh"), self.staged()]
        self.assertEqual(self.fixture.run_mode("deliver", 7, responses), ("upload=true\n", True, 5))
        for receipts in ([None] * 5, [None, ValueError("digest mismatch"), None, None, None]):
            self.assertEqual(self.fixture.run_mode("deliver", 7, receipts),
                             ("late_review=true\n", False, 5))
        self.assertIn("late-review-only", self.workflow)
        handoff = (ROOT / "scripts/nfl_current_week_review_handoff.py").read_text()
        self.assertIn("LATE REVIEW ONLY", handoff)

    def test_05_duplicate_publication_prevention(self):
        existing = (*self.staged()[:2], {"created_at": self.times[0].isoformat(), "id": 4})
        self.assertEqual(self.fixture.run_mode("deliver", 7, [existing]), ("", False, 1))
        self.assertIn("group: nfl-wednesday-deliver-${{ github.ref }}", self.workflow)
        duplicate = {"name": "nfl-review", "expired": False, "workflow_run": {"head_branch": "repair"}}
        with patch.dict(delivery.os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REF_NAME": "repair"}), \
             patch.object(delivery, "gh", return_value=json.dumps([{"artifacts": [duplicate, duplicate]}])):
            with self.assertRaisesRegex(ValueError, "Duplicate artifact"):
                delivery.find_archive("nfl-review", self.times, self.times[15])

    def test_06_daylight_saving_time(self):
        for cutoff, opening in (("2026-12-02T16:00:00Z", "2026-12-02T15:00:00Z"),
                                ("2026-09-09T15:00:00Z", "2026-09-09T14:00:00Z")):
            times = delivery.slot_times(delivery.stamp(cutoff))
            self.assertEqual(times[10], delivery.stamp(opening))
            self.assertEqual(times[0], delivery.stamp(cutoff))

    def test_07_early_kickoff_and_deadline(self):
        self.fixture.game["date"] = self.times[7].isoformat()
        with self.assertRaisesRegex(ValueError, "earliest kickoff"):
            delivery.validate_archive(self.fixture.archive(), self.times, self.times[7])
        with self.assertRaises(ValueError):
            delivery.gate(self.times[30], 7)

    def test_08_independent_recovery_dispatch_and_receipt_origin(self):
        runner = Mock()
        for op in ("prepare", "deliver", "verify"):
            self.assertEqual(relay.dispatch("owner/repo", "repair", op,
                                            self.times[relay.SLOTS[op]], runner), "2026-12-02")
            request = runner.call_args.args[0]
            self.assertIn("inputs[eastern_date]=2026-12-02", request)
            self.assertIn("inputs[operation]=recovery-" + op, request)
            self.assertIn("ref=repair", request)
        with patch.dict(delivery.os.environ, {"FORECASTEDGE_INDEPENDENT_DATE": "2026-11-25"}):
            with self.assertRaisesRegex(ValueError, "date"):
                delivery.gate(self.times[7], 7)
        self._receipt(actor="other", error="unexpected workflow")
        self._receipt(actor="recovery-app[bot]", error="unexpected workflow", attempt=2)

    def _receipt(self, actor, error=None, altered=False, attempt=1):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as archive:
            archive.writestr("four-model-review.tar.gz", self.fixture.archive())
        payload = out.getvalue()
        item = {"name": "nfl-review-2026-12-02", "expired": False, "id": 77,
                "created_at": self.times[7].isoformat(),
                "workflow_run": {"id": 100, "head_branch": "repair"},
                "digest": "sha256:" + hashlib.sha256(payload).hexdigest()}
        pages = json.dumps([{"artifacts": [item]}])
        run = json.dumps({"path": ".github/workflows/model-c-draft.yml",
                          "event": "workflow_dispatch", "actor": {"login": actor},
                          "run_attempt": attempt})
        with patch.dict(delivery.os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REF_NAME": "repair",
                                              "FORECASTEDGE_RECOVERY_ACTOR": "recovery-app[bot]"}), \
             patch.object(delivery, "gh", side_effect=[pages, run, payload + (b"altered" if altered else b"")]):
            if error:
                with self.assertRaisesRegex(ValueError, error):
                    delivery.find_archive(item["name"], self.times, self.times[15])
            else:
                return delivery.find_archive(item["name"], self.times, self.times[15])

    def test_09_complete_report_verified_receipt(self):
        receipt = self._receipt(actor="recovery-app[bot]")
        self.assertEqual(receipt[2]["id"], 77)
        self._receipt(actor="recovery-app[bot]", altered=True, error="digest mismatch")
        with self.assertRaisesRegex(ValueError, "four-model coverage"):
            delivery.validate_archive(self.fixture.archive(omit="C-QB"), self.times, self.times[7])

        with self.assertRaisesRegex(ValueError, "Missing printable review"):
            delivery.validate_archive(self.fixture.archive(html=""), self.times, self.times[7])
        with patch.object(relay, "find_archive", return_value=receipt) as lookup:
            relay.verify_receipt("owner/repo", "repair", self.times[30])
        lookup.assert_called_once_with("nfl-review-2026-12-02", self.times, self.times[30],
                                       repo="owner/repo", ref="repair")

    def test_10_frozen_picks_and_no_bet_protection(self):
        staged = self.staged()
        original = hashlib.sha256(staged[0]).hexdigest()
        self.assertEqual(self.fixture.run_mode("deliver", 7, [None, staged]), ("upload=true\n", True, 2))
        self.assertEqual(hashlib.sha256(staged[0]).hexdigest(), original)
        with tarfile.open(fileobj=io.BytesIO(staged[0]), mode="r:gz") as archive:
            report = json.load(archive.extractfile("report.json"))
        self.assertTrue(all(row["winner"] == "Home" and row["wagerStatus"] == "NO BET"
                            for row in report["games"][0]["models"].values()))
        with self.assertRaisesRegex(ValueError, "NO BET"):
            delivery.validate_archive(self.fixture.archive(wager_status="BET"), self.times, self.times[7])
        self.assertNotIn("contents: write", self.workflow)
        self.assertNotIn("git push", self.workflow)


if __name__ == "__main__":
    unittest.main()
