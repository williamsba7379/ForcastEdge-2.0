"""Regression tests for Buffy repair overlays on ChatGPT recovery-3.

All tests are offline. They use temporary folders and simulated time. No live
GitHub API, no production data change, no live ESPN call.
"""
import copy
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.request import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import forecastedge_notify as notify
import nfl_archive_grades as archive_grades
import nfl_freeze_archive as freeze_archive
import nfl_history_refresh as history_refresh
import nfl_market_totals_feed as market_feed
import nfl_model_evidence as evidence
import nfl_publish_dashboard as dashboard
import nfl_team_strength as team_strength
import nfl_wednesday_delivery as delivery
from nfl_four_model_head_to_head import freeze, grade
import model_c_qb_shadow as shadow
import test_nfl_wednesday_delivery as delivery_fixture

NOW = dt.datetime(2026, 12, 16, 15, 40, tzinfo=dt.timezone.utc)


def yaml_workflows():
    import yaml
    base = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    return {p.name: yaml.safe_load(p.read_text()) for p in sorted(base.glob("*.yml"))}


def run_blocks(workflow):
    for job in (workflow.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            if isinstance(step, dict) and "run" in step:
                yield step["run"]


class WorkflowRepairTests(unittest.TestCase):
    def setUp(self):
        self.workflows = yaml_workflows()
        self.texts = {p.name: p.read_text() for p in sorted((ROOT / ".github/workflows").glob("*.yml"))}

    def test_actions_are_pinned_by_full_commit_sha(self):
        uses = []
        for name, text in self.texts.items():
            for match in re.finditer(r"uses:\s+([^\s]+)", text):
                uses.append((name, match.group(1)))
        self.assertGreater(len(uses), 20)
        for name, ref in uses:
            self.assertRegex(ref, r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$", f"{name}: {ref}")

    def test_no_workflow_input_interpolated_into_run_block(self):
        for name, workflow in self.workflows.items():
            for script in run_blocks(workflow):
                self.assertNotIn("${{ inputs.", script, name)
                self.assertNotIn("${{ steps.", script, name)

    def test_failing_schedules_disabled_and_grading_is_graded_only(self):
        for name in ("nfl-four-model-review-preflight.yml", "nfl-updates.yml"):
            self.assertNotIn("schedule:", self.texts[name], name)
            self.assertIn("workflow_dispatch:", self.texts[name], name)
        compare = self.texts["compare-nfl-models.yml"]
        self.assertIn("schedule:", compare)
        self.assertIn("workflow_dispatch:", compare)
        self.assertIn("scripts/forecastedge_notify.py", compare)
        h2h = self.texts["nfl-four-model-head-to-head.yml"]
        self.assertIn("--grade-only", h2h)
        self.assertIn("scripts/nfl_four_model_totals_grade.py", h2h)
        self.assertIn("nfl-four-model-head-to-head", self.texts["nfl-four-model-head-to-head.yml"])

    def test_delivery_has_no_continue_on_error_and_has_failure_alert(self):
        workflow = self.texts["model-c-draft.yml"]
        self.assertNotIn("continue-on-error", workflow)
        self.assertIn("FORECASTEDGE_DEGRADATIONS", workflow)
        self.assertIn("notify:", workflow)
        self.assertIn("FORECASTEDGE_ALERT_WEBHOOK", workflow)
        self.assertIn("scripts/forecastedge_notify.py", workflow)

    def test_no_redundant_persist_credentials_true(self):
        for name, text in self.texts.items():
            self.assertNotIn("persist-credentials: true", text, name)

    def test_history_workflow_refreshes_and_rebuilds(self):
        workflow = self.texts["forecastedge-history.yml"]
        self.assertIn("schedule:", workflow)
        self.assertIn("workflow_dispatch:", workflow)
        self.assertIn("scripts/nfl_history_refresh.py", workflow)
        self.assertIn("scripts/nfl_team_strength.py --check", workflow)
        self.assertIn("--output-dir data/four-model-archive", self.texts["nfl-freeze-archive.yml"])
        self.assertIn("scripts/nfl_publish_dashboard.py", self.texts["nfl-freeze-archive.yml"])

    def test_prospective_phase_validated(self):
        text = self.texts["forecastedge-prospective.yml"]
        self.assertIn('PHASE: ${{ steps.phase.outputs.phase }}', text)
        self.assertIn("freeze|grade)", text)

    def test_primary_timer_retries_every_15_seconds_until_backup_window(self):
        timer = (ROOT / "ops/nfl-backup/forecastedge-nfl-primary.timer").read_text()
        self.assertIn("11:00..06:00/15", timer)
        import shutil
        if shutil.which("systemd-analyze"):
            expr = next(line.split("=",1)[1] for line in timer.splitlines() if line.startswith("OnCalendar="))
            output = subprocess.check_output(["systemd-analyze", "calendar", expr,
                "--base-time=2026-12-16 15:59:59 UTC", "--iterations=28"],text=True,
                env=dict(os.environ, TZ="UTC", LC_ALL="C"))
            for minute in range(7):
                for second in range(0,60,15):
                    self.assertIn(f"2026-12-16 16:{minute:02d}:{second:02d}", output)


class HistoryAndModelTests(unittest.TestCase):
    def make_board(self, year, week, completed):
        teams = [dict(team=dict(displayName=side), homeAway=side, score=score)
                 for side, score in [("home", "21"), ("away", "10")]]
        event = dict(id=str(1000 + week), date="2026-12-10T01:00:00Z",
                     status=dict(type=dict(completed=completed)),
                     competitions=[dict(competitors=teams)])
        return dict(season=dict(year=year, type=2),
                    week=dict(number=week, teamsOnBye=[dict(displayName=str(i)) for i in range(30)]),
                    events=[event])

    def test_history_refresh_merge_conflict_and_stale_diff(self):
        def fetch(year, week):
            return self.make_board(year, week, completed=(week == 1))

        base = {"season": 2026, "games": []}
        result = history_refresh.refreshed(base, fetch=fetch, now=NOW)
        self.assertEqual(len(result["games"]), 1)
        self.assertEqual(base["games"], [])
        self.assertEqual(result["updatedAt"], NOW.isoformat())
        self.assertEqual(history_refresh.refreshed(result, fetch=fetch, now=NOW), result)
        missing, mismatched = history_refresh.stale_diff(base, result)
        self.assertEqual(len(missing), 1)
        self.assertEqual(mismatched, [])
        result["games"][0]["homeScore"] = 0
        with self.assertRaisesRegex(ValueError, "Conflicting historical final"):
            history_refresh.refreshed(result, fetch=fetch, now=NOW)
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "history.json"
            history_refresh.write_atomic(target, history_refresh.refreshed(base, fetch=fetch, now=NOW))
            self.assertEqual(json.loads(target.read_text())["games"][0]["homeScore"], 21)

    def test_team_strength_grades_early_fallback_and_excludes_ties(self):
        games = [
            {"season": 2026, "id": "1", "week": 1, "date": "2026-09-10T00:00:00Z", "home": "H", "away": "A",
             "homeScore": 20, "awayScore": 10, "winner": "H"},
            {"season": 2026, "id": "2", "week": 1, "date": "2026-09-10T00:00:00Z", "home": "C", "away": "D",
             "homeScore": 17, "awayScore": 17, "winner": "TIE"},
            {"season": 2026, "id": "3", "week": 2, "date": "2026-09-17T00:00:00Z", "home": "A", "away": "C",
             "homeScore": 14, "awayScore": 28, "winner": "C"},
        ]
        output = team_strength.build({"season": 2026, "games": games})
        walk = output["walkForward"]
        self.assertEqual(walk["graded"], 2)
        self.assertEqual(walk["tiesExcluded"], 1)
        self.assertEqual(walk["earlySeasonFallback"], 2)
        self.assertEqual(walk["skipped"], 0)
        self.assertEqual(walk["coverage"], round(2 / 3, 4))
        self.assertIsNone(walk["accuracyExcludingEarlyFallback"])
        self.assertEqual(team_strength.build({"season": 2026, "games": games}), output)

    def test_model_evidence_exact_mcnemar_and_agreement(self):
        self.assertEqual(evidence.exact_mcnemar(0, 0), 1.0)
        self.assertEqual(evidence.exact_mcnemar(5, 0), 0.0625)
        self.assertAlmostEqual(evidence.exact_mcnemar(0, 1), 1.0)
        self.assertEqual(evidence.wilson(0, 0), None)
        rows = []
        # 2 prior games per team, then a target game where A picks home and B picks away.
        for i, (home, away, hs, aws) in enumerate([
            ("H", "X", 20, 10), ("H", "Y", 20, 10), ("A", "X", 10, 20), ("A", "Y", 10, 20),
        ]):
            rows.append({"season": 2026, "id": f"p{i}", "week": 1, "date": f"2026-09-0{i + 1}T00:00:00Z",
                         "home": home, "away": away, "homeScore": hs, "awayScore": aws,
                         "winner": home})
        rows.append({"season": 2026, "id": "target", "week": 2, "date": "2026-09-20T00:00:00Z",
                     "home": "A", "away": "H", "homeScore": 30, "awayScore": 10, "winner": "A"})
        result = evidence.evaluate(rows, 2026)
        self.assertEqual(result["graded"], 5)  # four early fallback games plus one target game
        self.assertIn("mcnemarExactTwoSidedP", result)
        self.assertIn("agreement", result)
        self.assertEqual(result["notComputable"]["brier"].startswith("Models publish"), True)

    def make_models(self):
        now = NOW
        kickoff = "2026-12-18T01:15:00Z"
        history = {"games": []}
        for i, (home, away, hs, aws) in enumerate([
            ("Home", "X", 24, 10), ("Home", "Y", 21, 14), ("Away", "X", 10, 20), ("Away", "Y", 17, 20),
        ]):
            history["games"].append({"season": 2026, "id": f"h{i}", "week": i % 2 + 1,
                                     "date": f"2026-11-0{i + 1}T00:00:00Z", "home": home, "away": away,
                                     "homeScore": hs, "awayScore": aws, "winner": home if hs > aws else away})
        draft = {"season": 2026, "week": 15, "generatedAt": "2026-12-16T15:30:00Z",
                 "games": [{"id": "g1", "date": kickoff, "home": "Home", "away": "Away",
                            "pick": "Away", "homeEdgePoints": -1.5, "verifiedAdjustments": []}]}
        shadow_doc = {"season": 2026, "week": 15, "generatedAt": "2026-12-16T15:31:00Z",
                      "status": "EXPERIMENTAL_SHADOW_ONLY",
                      "games": [{"id": "g1", "date": kickoff, "home": "Home", "away": "Away",
                                 "originalPick": "Away", "originalHomeEdgePoints": -1.5,
                                 "experimentalPick": "Away", "qbHomeEdgeAdjustment": 0.0,
                                 "qbAdjustments": {"home": {"status": "NO_ADJUSTMENT"},
                                                   "away": {"status": "NO_ADJUSTMENT"}}}]}
        return draft, shadow_doc, history

    def test_freeze_marks_variants_fallback_and_grading_stats(self):
        draft, shadow_doc, history = self.make_models()
        card = freeze(draft, shadow_doc, history, NOW)
        self.assertEqual(card["independentRuleCount"], 2)
        self.assertFalse(card["modelsAreIndependent"])
        self.assertEqual(card["modelIndependence"]["C"]["variantOf"], "A")
        row = card["games"][0]
        self.assertIn("pickMethod", row)
        self.assertEqual(row["fallbackHome"], {"A": False, "B": False})
        self.assertEqual(row["pickMethod"]["C"], "model_c_draft_no_adjustment")
        self.assertIn("samePickAs", row)
        picks_before = copy.deepcopy(row["picks"])
        history["games"].append({"season": 2026, "id": "g1", "week": 15, "date": "2026-12-18T01:15:00Z",
                                 "home": "Home", "away": "Away", "homeScore": 20, "awayScore": 10,
                                 "status": "FINAL", "winner": "Home"})
        graded = grade(copy.deepcopy(card), history)
        self.assertEqual(graded["games"][0]["picks"], picks_before)
        self.assertEqual(graded["status"], "GRADED")
        self.assertIn("A_vs_B", graded["statistics"])
        self.assertIn("mcnemarExactTwoSidedP", graded["statistics"]["A_vs_B"])

    def test_shadow_reports_variant_and_zero_independent_rules(self):
        draft = json.loads((ROOT / "data/model-c-automated-draft.json").read_text())
        # Use a fixture draft already in the future relative to its own dates? Build is pure.
        result = shadow.build(draft, [], {}, NOW)
        self.assertEqual(result["variantOf"], "C")
        self.assertFalse(result["isIndependentModel"])
        self.assertEqual(result["independentRuleCount"], 0)
        self.assertIn("equals Model C", result["independenceNote"])
        self.assertIn("picksDifferentFromModelC", result)


class MarketAndReportTests(unittest.TestCase):
    def test_market_feed_marks_local_clock_and_provider_time(self):
        draft = {"season": 2026, "week": 15,
                 "games": [{"id": "401", "date": "2026-12-20T18:00:00Z", "home": "Home", "away": "Away"}]}
        now = dt.datetime.now(dt.timezone.utc)
        recent = (now - dt.timedelta(minutes=5)).isoformat()
        old = (now - dt.timedelta(hours=2)).isoformat()

        def payload(odd):
            return io.StringIO(json.dumps({"events": [{"id": "401", "competitions": [
                {"odds": [odd]}]}]}))

        base_odd = {"overUnder": 44.5, "provider": {"name": "Fixture"}}
        with patch("nfl_market_totals_feed.urllib.request.urlopen", return_value=payload(base_odd)):
            quote = market_feed.collect(draft)["games"][0]
        self.assertEqual(quote["captureClock"], "local_client_clock")
        self.assertFalse(quote["quoteTimeVerified"])
        self.assertTrue(quote["staleRisk"])
        self.assertEqual(quote["quoteTimestampSource"], "local_clock")

        with patch("nfl_market_totals_feed.urllib.request.urlopen",
                   return_value=payload({**base_odd, "lastUpdated": recent})):
            quote = market_feed.collect(draft)["games"][0]
        self.assertTrue(quote["quoteTimeVerified"])
        self.assertFalse(quote["staleRisk"])
        self.assertEqual(quote["quoteTimestampSource"], "provider")

        with patch("nfl_market_totals_feed.urllib.request.urlopen",
                   return_value=payload({**base_odd, "lastUpdated": old})):
            quote = market_feed.collect(draft)["games"][0]
        self.assertTrue(quote["quoteTimeVerified"])
        self.assertTrue(quote["staleRisk"])

    def test_review_report_wager_policy_and_quote_label(self):
        from nfl_four_model_review_report import build, render
        card = {"season": 2026, "week": 15, "status": "REVIEW_ONLY", "frozenAt": "2026-12-16T15:40:00Z",
                "games": [{"id": "g1", "date": "2026-12-18T01:00:00Z", "home": "H", "away": "A",
                           "picks": {"A": "H", "B": "H", "C": "H", "C-QB": "H"}}]}
        research = {"season": 2026, "week": 15, "marketLinesAvailable": 1, "games": [
            {"id": "g1", "models": {m: {"marketTotal": 44.5, "marketSource": "https://example.invalid",
                                        "marketProvider": "Fixture", "marketCapturedAt": "2026-12-16T15:40:00Z",
                                        "marketQuoteTimeVerified": False, "projectedTotal": 45.0}
                                     for m in ("A", "B", "C", "C-QB")}}]}
        report = build(card, research)
        self.assertEqual(report["qualifiedWagers"], [])
        self.assertEqual(report["wagerPolicy"], "NO_BET_NO_CALIBRATED_EDGE")
        row = report["games"][0]["models"]["A"]
        self.assertEqual(row["wagerStatus"], "NO BET")
        self.assertFalse(row["marketQuoteTimeVerified"])
        page = render(report)
        self.assertIn("quote time unverified", page)
        self.assertIn("Qualified wagers: 0", page)
        self.assertIn("NO BET", page)

    def test_dashboard_rejects_non_no_bet_and_flags_stale(self):
        report = {"season": 2026, "week": 15, "status": "REVIEW_ONLY_INCOMPLETE",
                  "sourceGeneratedAt": "2026-12-16T15:40:00Z",
                  "games": [{"id": "g1", "date": "2026-12-18T01:00:00Z", "home": "H", "away": "A",
                             "models": {m: {"winner": "H", "confidence": "NOT AVAILABLE",
                                            "wagerStatus": "NO BET"} for m in ("A", "B", "C", "C-QB")}}]}
        fresh = dashboard.build_current_week(report, "abc", NOW)
        self.assertFalse(fresh["stale"])
        stale = dashboard.build_current_week(report, "abc", NOW + dt.timedelta(days=9))
        self.assertTrue(stale["stale"])
        with tempfile.TemporaryDirectory() as tmp:
            bad = copy.deepcopy(report)
            bad["games"][0]["models"]["A"]["wagerStatus"] = "EDGE"
            path = Path(tmp) / "report.json"
            path.write_text(json.dumps(bad))
            argv = ["nfl_publish_dashboard.py", "--report", str(path), "--data-dir", tmp]
            with patch.object(sys, "argv", argv), self.assertRaisesRegex(ValueError, "non NO BET"):
                dashboard.main()


class ArchiveAndAlertTests(unittest.TestCase):
    def setUp(self):
        self.fixture = delivery_fixture.WednesdayDelivery()
        self.fixture.setUp()
        self.blob = self.fixture.archive()

    def test_freeze_archive_is_append_only_and_keeps_picks(self):
        with tempfile.TemporaryDirectory() as tmp:
            from test_nfl_recovery_3 import rehearsal
            with patch.dict(os.environ, FORECASTEDGE_PREPARE="1"):
                self.blob = rehearsal(Path(tmp))
            record = freeze_archive.build_record(self.blob, "2026-12-16")
            self.assertEqual(record["archiveSHA256"], hashlib.sha256(self.blob).hexdigest())
            actual = freeze_archive.verify_archive(self.blob)["report"]["games"][0]["models"]
            self.assertEqual(record["games"][0]["picks"], {m:r["winner"] for m,r in actual.items()})
            self.assertEqual(record["games"][0]["wagerStatus"]["A"], "NO BET")
            self.assertTrue(freeze_archive.write_once(tmp, record))
            self.assertFalse(freeze_archive.write_once(tmp, record))
            conflicting = copy.deepcopy(record)
            conflicting["archiveSHA256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "Conflicting permanent record"):
                freeze_archive.write_once(tmp, conflicting)
            conflicting = copy.deepcopy(record)
            conflicting["games"][0]["picks"]["A"] = "Away"
            with self.assertRaisesRegex(ValueError, "Conflicting frozen picks"):
                freeze_archive.write_once(tmp, conflicting)

    def test_validate_archive_rejects_extra_member(self):
        source = tarfile.open(fileobj=io.BytesIO(self.blob), mode="r:gz")
        files = {m.name: source.extractfile(m).read() for m in source.getmembers()}
        source.close()
        files["extra.json"] = b"{}"
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        with self.assertRaisesRegex(ValueError, "do not match manifest"):
            delivery.validate_archive(out.getvalue(), self.fixture.times, self.fixture.times[7])

    def test_archive_degradations_are_read_and_reported(self):
        source = tarfile.open(fileobj=io.BytesIO(self.blob), mode="r:gz")
        files = {m.name: source.extractfile(m).read() for m in source.getmembers()}
        source.close()
        manifest = json.loads(files["manifest.json"])
        manifest["degradations"] = ["scripts/nfl_market_totals_feed.py"]
        files["manifest.json"] = json.dumps(manifest).encode()
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name, data in files.items():
                info = tarfile.TarInfo(name)
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
        self.assertEqual(delivery._archive_degradations(out.getvalue()),
                         ["scripts/nfl_market_totals_feed.py"])

    def test_notify_retries_and_requires_https(self):
        calls = []

        class Receiver(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(503 if len(calls) == 1 else 204)
                self.end_headers()

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Receiver)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        url = f"http://127.0.0.1:{server.server_port}/hook"
        payload = notify.build_payload({"WORKFLOW": "wf", "ALERT_STATUS": "failed", "RUN_URL": "https://run"})
        with self.assertRaisesRegex(ValueError, "https"):
            notify.send(url, payload, attempts=1)
        with patch.object(notify, "validate_webhook", lambda _: None):
            notify.send(url, payload, attempts=2, sleep=lambda _: None)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0]["event"], "forecastedge.failure")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(notify.main(), 0)

    def test_primary_timer_and_unit_files_present(self):
        files = sorted(p.name for p in (ROOT / "ops/nfl-backup").iterdir())
        self.assertIn("forecastedge-nfl-publication.service", files)
        self.assertIn("forecastedge-nfl-grade.timer", files)
        self.assertEqual(sum(name.endswith(".timer") for name in files), 7)
        self.assertEqual(sum(name.endswith(".service") for name in files), 8)


class DashboardAndDocsTests(unittest.TestCase):
    def test_stale_warning_and_archive_fallback_and_wager_policy_text(self):
        model_js = (ROOT / "model-c.js").read_text()
        self.assertIn("STALE DATA WARNING", model_js)
        self.assertIn("ageDays>8", model_js)
        four_js = (ROOT / "four-model-review.js").read_text()
        self.assertIn("data/four-model-head-to-head/2026-week-8.json", four_js)
        self.assertIn("ARCHIVED", four_js)
        self.assertIn("NO BET", four_js)
        index = (ROOT / "index.html").read_text()
        self.assertNotIn("Qualified wagering opportunities", index)
        self.assertIn("NO BET policy", index)
        self.assertIn("cannot show a qualified wager", index)
        readme = (ROOT / "README.md").read_text()
        self.assertIn("review-only", readme)
        self.assertNotIn("does not invent game probabilities", readme)
        self.assertIn("NO BET", readme)

    def test_systemd_and_shell_scripts_syntax(self):
        for path in (ROOT / "ops/nfl-backup").glob("*.sh"):
            subprocess.run(["bash", "-n", str(path)], check=True)
        for path in sorted((ROOT / "scripts").glob("*.py")):
            compile(path.read_text(), str(path), "exec")


if __name__ == "__main__":
    unittest.main(verbosity=2)
