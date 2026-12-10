import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nfl_wednesday_delivery as delivery
from model_c_engine import choose_wednesday_review_week


class WednesdayDelivery(unittest.TestCase):
    def setUp(self):
        self.cutoff = delivery.stamp("2026-12-02T16:00:00Z")
        self.times = delivery.slot_times(self.cutoff)
        self.game = {"id": "1", "date": "2026-12-04T01:00:00Z",
                     "home": "Home", "away": "Away"}

    def archive(self, omit=None, evaluated=None, preparation_slot=37, wager_status="NO BET", html="<html>Printable report</html>"):
        schedule = {"season": 2026, "weeks": [{"week": 13, "games": [self.game]}]}
        projections = {**self.game, "models": {
            model: {"winnerPick": "Home"} for model in delivery.MODELS if model != omit}}
        shown = {**self.game, "models": {model: {"winner": "Home", "wagerStatus": wager_status}
                                         for model in delivery.MODELS}}
        files = {"inputs/schedule.json": schedule, "inputs/draft.json": {},
                 "inputs/shadow.json": {}, "inputs/history.json": {}, "report.html": html,
                 "report.json": {"season": 2026, "week": 13, "games": [shown]},
                 "inputs/projections.json": {"season": 2026, "week": 13,
                     "sourceComparisonFrozenAt": "2026-12-02T15:45:00Z",
                     "generatedAt": "2026-12-02T15:46:00Z", "games": [projections]}}
        files = {name: (value.encode() if name == "report.html" else json.dumps(value).encode())
                 for name, value in files.items()}
        files["manifest.json"] = json.dumps({
            "evaluatedAt": (evaluated or self.cutoff).isoformat(),
            "githubRunStartedAt": self.times[preparation_slot].isoformat(),
            "members": {name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
                        for name, data in files.items()}}).encode()
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        return out.getvalue()

    def test_standard_and_daylight_time(self):
        for cutoff, preparation in (("2026-12-02T16:00:00Z", "2026-12-02T15:37:00Z"),
                                    ("2026-09-09T15:00:00Z", "2026-09-09T14:37:00Z")):
            times = delivery.slot_times(delivery.stamp(cutoff))
            self.assertEqual(times[0], delivery.stamp(cutoff))
            self.assertEqual(times[37], delivery.stamp(preparation))
            self.assertEqual(times[17], times[37] - dt.timedelta(minutes=20))

    def test_delayed_preparation_rejected(self):
        for slot in delivery.PREPARATION_SLOTS:
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, "missed the prediction cutoff"):
                delivery.gate(self.cutoff, slot)

    def test_late_prediction_rejected(self):
        with self.assertRaisesRegex(ValueError, "missed the prediction cutoff"):
            delivery.validate_archive(self.archive(evaluated=self.times[7]), self.times, self.times[15])

    def test_delayed_delivery_cannot_start_at_deadline(self):
        for slot in (0, 7):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                delivery.gate(self.times[30], slot)

    def test_late_verifier_rejects_late_artifact(self):
        delivery.gate(self.times[30] + dt.timedelta(minutes=20), 30)
        with self.assertRaisesRegex(ValueError, "missed the delivery deadline"):
            delivery.validate_archive(self.archive(), self.times, self.times[30])

    def test_delivery_at_early_kickoff_rejected(self):
        self.game["date"] = self.times[7].isoformat()
        with self.assertRaisesRegex(ValueError, "earliest kickoff"):
            delivery.validate_archive(self.archive(), self.times, self.times[7])

    def test_missing_fourth_model_rejected(self):
        with self.assertRaisesRegex(ValueError, "four-model coverage"):
            delivery.validate_archive(self.archive(omit="C-QB"), self.times, self.times[7])

    def test_preparation_opt_in_preserves_existing_gate(self):
        schedule = {"weeks": [{"week": 13, "games": [self.game]}]}
        with patch.dict(os.environ, {"FORECASTEDGE_PREPARE": "0"}):
            with self.assertRaisesRegex(ValueError, "cannot precede"):
                choose_wednesday_review_week(schedule, self.times[37])
        with patch.dict(os.environ, {"FORECASTEDGE_PREPARE": "1"}):
            self.assertEqual(choose_wednesday_review_week(schedule, self.times[17])["week"], 13)

    def run_mode(self, mode, slot, receipts, schedule=True):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp, "output")
            archive = Path(tmp, "archive")
            output.touch()
            fixed = self.times[slot]
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output),
                                         "GITHUB_STEP_SUMMARY": str(Path(tmp, "summary"))}), \
                 patch.object(delivery, "upcoming_schedule", return_value=schedule) as lookup, \
                 patch.object(delivery, "find_archive", side_effect=receipts) as find, \
                 patch.object(delivery.dt, "datetime", wraps=dt.datetime) as clock, \
                 patch.object(sys, "argv", ["delivery", mode, str(slot), "--archive", str(archive)]):
                clock.now.return_value = fixed
                delivery.main()
            if lookup.called:
                lookup.assert_called_once_with(self.cutoff)
            return output.read_text(), archive.exists(), find.call_count

    def test_missed_primary_backup_publishes_prepared_archive(self):
        blob = self.archive()
        kickoff = delivery.validate_archive(blob, self.times, self.times[7])
        self.assertEqual(self.run_mode("deliver", 7, [None, (blob, kickoff, {})]),
                         ("upload=true\n", True, 2))

    def test_second_preparation_recovers_missing_first_preparation(self):
        receipt = (self.archive(), delivery.stamp(self.game["date"]), {})
        self.assertEqual(self.run_mode("deliver", 0, [None, None, None, receipt]),
                         ("upload=true\n", True, 4))

    def test_invalid_first_preparation_can_fall_back_to_second(self):
        receipt = (self.archive(), delivery.stamp(self.game["date"]), {})
        self.assertEqual(self.run_mode("deliver", 0, [None, None, ValueError("digest mismatch"), receipt]),
                         ("upload=true\n", True, 4))

    def test_two_preparations_prefer_first_and_publish_only_once(self):
        blob = self.archive(preparation_slot=17)
        first = (blob, delivery.validate_archive(blob, self.times, self.cutoff), {})
        second = (self.archive(), delivery.stamp(self.game["date"]), {})
        with patch.object(delivery, "find_archive", side_effect=[None, first, second]) as lookup:
            receipt = delivery.find_preparation("nfl-review-2026-12-02", self.times, self.times[0])
        self.assertIs(receipt, first)
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual(lookup.call_args.args[0], "nfl-review-2026-12-02-prepared-17")
        published = (*first[:2], {"created_at": self.cutoff.isoformat(), "id": 1})
        self.assertEqual(self.run_mode("deliver", 7, [published]), ("", False, 1))

    def test_backup_does_not_duplicate_existing_delivery(self):
        existing = (self.archive(), delivery.stamp(self.game["date"]),
                    {"created_at": self.cutoff.isoformat(), "id": 1})
        self.assertEqual(self.run_mode("deliver", 7, [existing]), ("", False, 1))

    def test_independent_verifier_downloads_and_checks_receipt_digest(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as artifact:
            artifact.writestr("four-model-review.tar.gz", self.archive())
        zipped = out.getvalue()
        item = {"name": "nfl-review-2026-12-02", "expired": False, "id": 1,
                "created_at": self.times[7].isoformat(),
                "workflow_run": {"id": 10, "head_branch": "repair"},
                "digest": "sha256:" + hashlib.sha256(zipped).hexdigest()}
        workflow = json.dumps({"path": ".github/workflows/model-c-draft.yml", "event": "schedule"})
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REF_NAME": "repair"}):
            for payload in (zipped, zipped + b"changed"):
                pages = json.dumps([{"artifacts": [item]}])
                with patch.object(delivery, "gh", side_effect=[pages, workflow, payload]):
                    if payload == zipped:
                        receipt = delivery.find_archive(item["name"], self.times, self.times[15])
                        self.assertEqual(receipt[2]["id"], 1)
                    else:
                        with self.assertRaisesRegex(ValueError, "digest mismatch"):
                            delivery.find_archive(item["name"], self.times, self.times[15])

    def test_confirmed_empty_slate_does_not_publish_or_fail_verification(self):
        self.assertEqual(self.run_mode("deliver", 7, [None] * 5, schedule=None),
                         ("", False, 5))
        self.assertEqual(self.run_mode("verify", 30, [None], schedule=None),
                         ("", False, 1))

    def test_archive_lookup_ignores_preparation_and_manual_names(self):
        items = [{"name": name, "expired": False, "workflow_run": {"head_branch": "repair"}}
                 for name in ("nfl-review-2026-12-02-prepared-17",
                              "nfl-review-2026-12-02-prepared-37", "nfl-review-12345-1")]
        with patch.dict(os.environ, {"GITHUB_REPOSITORY": "owner/repo", "GITHUB_REF_NAME": "repair"}):
            with patch.object(delivery, "gh", return_value=json.dumps([{"artifacts": items}])):
                self.assertIsNone(delivery.find_archive("nfl-review-2026-12-02",
                                                       self.times, self.times[15]))

    def test_schedule_source_error_cannot_confirm_empty_slate(self):
        with patch.object(delivery, "upcoming_schedule", side_effect=OSError("source unavailable")):
            with self.assertRaisesRegex(OSError, "source unavailable"):
                delivery.confirm_empty_slate(self.cutoff)

    def test_deadline_verifier_fails_when_both_triggers_missed(self):
        with self.assertRaisesRegex(ValueError, "No verified ForecastEdge delivery"):
            self.run_mode("verify", 30, [None])


if __name__ == "__main__":
    unittest.main()
