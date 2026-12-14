"""Offline integration checks for the Wednesday review workflow."""
import datetime as dt
import sys
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from nfl_four_model_review_report import build, render


class WednesdayReviewIntegrationTests(unittest.TestCase):
    def test_dst_wednesday_cutoffs(self):
        eastern = ZoneInfo("America/New_York")
        winter = dt.datetime(2026, 11, 25, 11, tzinfo=eastern)
        summer = dt.datetime(2027, 6, 2, 11, tzinfo=eastern)
        self.assertEqual(winter.astimezone(dt.timezone.utc).hour, 16)
        self.assertEqual(summer.astimezone(dt.timezone.utc).hour, 15)

    def test_preflight_is_nonpublishing(self):
        workflow = (ROOT / ".github/workflows/nfl-four-model-review-preflight.yml").read_text()
        self.assertIn("contents: read", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertNotIn("schedule:", workflow)
        self.assertNotIn("git push", workflow)
        self.assertNotIn("upload-artifact", workflow)
        self.assertNotIn("deploy-pages", workflow)

    def test_scheduled_delivery_keeps_archive_on_critical_path(self):
        workflow = (ROOT / ".github/workflows/model-c-draft.yml").read_text()
        self.assertIn("cron: '0 11 * * 3'\n      timezone: America/New_York", workflow)
        self.assertIn("model_c_engine.py --wednesday-review", workflow)
        self.assertIn("if-no-files-found: error", workflow)
        self.assertLess(workflow.index("Verify archive completion marker"),
                        workflow.index("Stage cutoff-eligible review archive"))
        self.assertLess(workflow.index("Stage cutoff-eligible review archive"),
                        workflow.index("Discover official team QB news links"))

    def test_only_integrated_workflow_schedules_wednesday_delivery(self):
        workflows = ROOT / ".github/workflows"
        scheduled = sorted(path.name for path in workflows.glob("*.yml")
                           if "cron: '0 11 * * 3'" in path.read_text())
        self.assertEqual(scheduled, ["model-c-draft.yml"])
        workflow = (workflows / scheduled[0]).read_text()
        prepare, rest = workflow.split("\n  deliver:", 1)
        deliver, verify = rest.split("\n  verify:", 1)
        self.assertEqual(prepare.count("uses: actions/upload-artifact@"), 2)
        self.assertEqual(deliver.count("uses: actions/upload-artifact@"), 1)
        self.assertNotIn("uses: actions/upload-artifact@", verify)
        self.assertIn("11 * * 3", deliver)
        self.assertIn("15 11 * * 3", verify)
        self.assertIn("30 11 * * 3", verify)
        self.assertLess(workflow.index("Fetch the upcoming complete ESPN slate"),
                        workflow.index("model_c_engine.py --wednesday-review"))
        self.assertIn("scripts/nfl_review_current_schedule.py \\", workflow)
        self.assertIn("--verify-history", workflow)

    def test_manual_review_upload_is_separate_from_scheduled_receipts(self):
        workflow = (ROOT / ".github/workflows/model-c-draft.yml").read_text()
        self.assertIn("\n  workflow_dispatch:", workflow)
        prepare, _ = workflow.split("\n  deliver:", 1)
        self.assertIn("inputs.operation == 'manual-review'", prepare)
        self.assertIn("needs.deliver.outputs.late_review != 'true'", prepare)
        scheduled = prepare.split("Stage cutoff-eligible review archive", 1)[1]
        scheduled, manual = scheduled.split("Upload manual review-only archive", 1)
        self.assertIn("env.FORECASTEDGE_PREPARE == '1'", scheduled)
        self.assertIn("steps.time.outputs.name }}-prepared", scheduled)
        self.assertIn("env.FORECASTEDGE_PREPARE == '0'", manual)
        self.assertIn("late-review-only", manual)
        self.assertIn("${{ github.run_id }}-${{ github.run_attempt }}", manual)
        self.assertIn("artifact-digest", manual)

    def test_report_handoff_requires_verified_receipt(self):
        workflow = (ROOT / ".github/workflows/model-c-draft.yml").read_text()
        _, deliver = workflow.split("\n  deliver:", 1)
        deliver, _ = deliver.split("\n  verify:", 1)
        self.assertIn("if: vars.FORECASTEDGE_PUBLICATION_URL == '' && steps.delivery.outputs.upload == 'true'", deliver)
        self.assertIn("python3 scripts/nfl_backup_publication.py primary", deliver)
        self.assertIn("python3 scripts/nfl_backup_publication.py verify", deliver)
        self.assertLess(deliver.index("Upload the Wednesday review archive"),
                        deliver.index("Verify publication receipt"))
        self.assertLess(deliver.index('verify "$SLOT"'),
                        deliver.index("Download the Wednesday review archive"))

    def test_dashboard_loads_only_explicit_review_file(self):
        dashboard = (ROOT / "four-model-review.js").read_text()
        page = (ROOT / "index.html").read_text()
        self.assertIn("./data/four-model-review-latest.json", dashboard)
        self.assertIn('four-model-review.js', page)
        self.assertIn("REVIEW_ONLY_INCOMPLETE", dashboard)
        self.assertIn("NO BET", dashboard)
        self.assertIn("window.print()", dashboard)

    def test_report_does_not_change_input(self):
        card = {"season": 2026, "week": 12, "frozenAt": "2026-11-25T16:00:00Z",
                "games": [{"id": "synthetic", "date": "2026-11-26T18:00:00Z",
                           "home": "Home", "away": "Away",
                           "picks": {"A": "Home", "B": "Away", "C": "Home", "C-QB": "Home"}}]}
        import copy
        original = copy.deepcopy(card)
        report = build(card)
        self.assertEqual(card, original)
        self.assertIn("NOT OFFICIAL", render(report))
        self.assertEqual(report["sourceFrozenAt"], card["frozenAt"])


if __name__ == "__main__":
    unittest.main()
