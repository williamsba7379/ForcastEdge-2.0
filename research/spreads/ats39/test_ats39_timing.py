"""Timing regression tests for original ATS 3.1 market snapshot relationships.

Run from research/spreads:
  python3 -m unittest -v ats39.test_ats39_timing

Covers original Monday-to-early <36h, original 40-hour early snapshot window,
Monday/early/late cutoffs, feature/capture enforcement and exact manual market
collection commands for December 28, 29 and 30. Research only. NO BET.
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from .availability import probe_availability
from .capture import CaptureError, freeze, verify_bundle
from .features import FeatureError, build_features, validate_feature_doc
from .market import (
    MarketError,
    collection_plan,
    collect_market_snapshot,
    timing_windows,
    validate_market_sequence,
)
from .nflverse import check_prior_week_completeness, probe_free_alternatives
from .protocol import cutoff_utc, parse_utc
from . import rehearsal

PACKAGE = Path(__file__).resolve().parent
DATA = PACKAGE / "data"
INPUTS = PACKAGE / "rehearsal" / "inputs"
LIVE_SNAPSHOT = (
    PACKAGE / "results" / "raw_evidence" / "live_nfldata_snapshot"
    / "nfldata_games_live.csv"
)
LIVE_META = LIVE_SNAPSHOT.with_name("nfldata_games_live_meta.json")


def _schedule_games(week):
    doc = json.loads((DATA / "schedule_2026_weeks17_18.json").read_text())
    return [g for g in doc["games"] if g["week"] == week]


def _load_markets(week=17):
    return {
        role: json.loads(
            (INPUTS / f"week{week}_market_{role}_synthetic.json").read_text())
        for role in ("monday", "early", "late")
    }


def _set_doc_time(doc, ts):
    doc["captured_at_utc"] = ts
    for g in doc["games"]:
        g["captured_at_utc"] = ts
    return doc


class MarketTimingRegressionTests(unittest.TestCase):
    def test_original_windows_exact_for_weeks_17_and_18(self):
        w17 = timing_windows(2026, 17)
        self.assertEqual(w17["freeze_utc"], "2026-12-30T16:00:00.000Z")
        self.assertEqual(w17["monday_cutoff_utc"], "2026-12-28T16:00:00.000Z")
        self.assertEqual(w17["early_window_start_utc"], "2026-12-29T00:00:00.000Z")
        self.assertEqual(w17["early_cutoff_utc"], "2026-12-29T14:59:59.000Z")
        self.assertEqual(w17["late_cutoff_utc"], "2026-12-30T14:59:59.000Z")
        self.assertEqual(w17["early_window_hours"], 40)
        self.assertEqual(w17["monday_to_early_max_hours"], 36)
        self.assertTrue(w17["monday_to_early_strictly_less_than_max"])
        self.assertEqual(w17["early_cutoff_local"], "Tuesday 14:59:59 UTC")
        self.assertEqual(w17["late_cutoff_local"], "Wednesday 14:59:59 UTC")
        w18 = timing_windows(2026, 18)
        self.assertEqual(w18["freeze_utc"], "2027-01-06T16:00:00.000Z")
        self.assertEqual(w18["monday_cutoff_utc"], "2027-01-04T16:00:00.000Z")
        self.assertEqual(w18["early_window_start_utc"], "2027-01-05T00:00:00.000Z")
        self.assertEqual(w18["early_cutoff_utc"], "2027-01-05T14:59:59.000Z")
        self.assertEqual(w18["late_cutoff_utc"], "2027-01-06T14:59:59.000Z")
        # Planning start for Monday guarantees <36h for any early <= Tuesday cutoff.
        self.assertEqual(w18["monday_plan_start_utc"], "2027-01-04T02:59:59.000Z")

    def test_valid_sequence_passes_and_records_interval(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        result = validate_market_sequence(
            markets["monday"], markets["early"], markets["late"],
            2026, 17, games, cutoff_utc(2026, 17))
        timing = result["timing"]
        self.assertTrue(timing["all_checks_pass"])
        self.assertAlmostEqual(timing["monday_to_early_hours"], 23.0, places=9)
        self.assertTrue(timing["checks"]["monday_to_early_strictly_less_than_36_hours"])
        self.assertTrue(timing["checks"]["early_inside_original_40_hour_pre_freeze_window"])
        self.assertTrue(timing["checks"]["late_strictly_after_early"])
        self.assertEqual(set(result["roles"]), {"monday", "early", "late"})

    def test_monday_to_early_36_hours_exactly_rejected_and_one_second_less_passes(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        cutoff = cutoff_utc(2026, 17)
        # Early at Tuesday cutoff; Monday exactly 36 hours earlier.
        early_ts = "2026-12-29T14:59:59.000Z"
        exact_36h_monday = "2026-12-28T02:59:59.000Z"
        bad = copy.deepcopy(markets)
        _set_doc_time(bad["monday"], exact_36h_monday)
        _set_doc_time(bad["early"], early_ts)
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                bad["monday"], bad["early"], bad["late"],
                2026, 17, games, cutoff)
        self.assertIn("36 hours", str(cm.exception))
        # One second later Monday = 35h59m59s, which is strictly less than 36h.
        ok = copy.deepcopy(markets)
        _set_doc_time(ok["monday"], "2026-12-28T03:00:00.000Z")
        _set_doc_time(ok["early"], early_ts)
        result = validate_market_sequence(
            ok["monday"], ok["early"], ok["late"], 2026, 17, games, cutoff)
        self.assertTrue(result["timing"]["all_checks_pass"])
        self.assertLess(result["timing"]["monday_to_early_seconds"], 36 * 3600)

    def test_original_40_hour_early_window_start_enforced(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        bad = copy.deepcopy(markets)
        _set_doc_time(bad["early"], "2026-12-28T23:59:59.000Z")
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                bad["monday"], bad["early"], bad["late"],
                2026, 17, games, cutoff_utc(2026, 17))
        self.assertIn("40-hour", str(cm.exception))
        # Exact lower boundary (freeze - 40h) is allowed.
        ok = copy.deepcopy(markets)
        _set_doc_time(ok["early"], "2026-12-29T00:00:00.000Z")
        result = validate_market_sequence(
            ok["monday"], ok["early"], ok["late"],
            2026, 17, games, cutoff_utc(2026, 17))
        self.assertTrue(result["timing"]["checks"]["early_inside_original_40_hour_pre_freeze_window"])

    def test_early_after_tuesday_cutoff_rejected(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        bad = copy.deepcopy(markets)
        _set_doc_time(bad["early"], "2026-12-29T15:00:00.000Z")
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                bad["monday"], bad["early"], bad["late"],
                2026, 17, games, cutoff_utc(2026, 17))
        self.assertIn("Tuesday 14:59:59", str(cm.exception))

    def test_late_must_be_after_early_and_within_wednesday_cutoff(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        early = copy.deepcopy(markets)
        _set_doc_time(early["late"], early["early"]["captured_at_utc"])
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                early["monday"], early["early"], early["late"],
                2026, 17, games, cutoff_utc(2026, 17))
        self.assertIn("strictly after early", str(cm.exception))
        late = copy.deepcopy(markets)
        _set_doc_time(late["late"], "2026-12-30T15:00:00.000Z")
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                late["monday"], late["early"], late["late"],
                2026, 17, games, cutoff_utc(2026, 17))
        self.assertIn("Wednesday 14:59:59", str(cm.exception))

    def test_monday_after_monday_cutoff_rejected(self):
        markets = _load_markets(17)
        games = _schedule_games(17)
        bad = copy.deepcopy(markets)
        _set_doc_time(bad["monday"], "2026-12-28T16:00:01.000Z")
        with self.assertRaises(MarketError) as cm:
            validate_market_sequence(
                bad["monday"], bad["early"], bad["late"],
                2026, 17, games, cutoff_utc(2026, 17))
        self.assertIn("Monday 11:00 ET", str(cm.exception))

    def test_feature_builder_rejects_invalid_sequence_and_accepts_valid(self):
        markets = _load_markets(17)
        history = json.loads((INPUTS / "schedule_history_synthetic.json").read_text())
        games = _schedule_games(17)
        cutoff = cutoff_utc(2026, 17)
        doc = build_features(
            2026, 17, games, markets, INPUTS / "raw_stats_synthetic",
            history["games"], cutoff, synthetic_only=True,
            source_commit=rehearsal.SYNTHETIC_SOURCE_COMMIT)
        validate_feature_doc(doc, 2026, 17)
        self.assertTrue(doc["market_timing"]["all_checks_pass"])
        bad = copy.deepcopy(markets)
        _set_doc_time(bad["early"], "2026-12-28T23:59:59.000Z")
        with self.assertRaises(FeatureError) as cm:
            build_features(
                2026, 17, games, bad, INPUTS / "raw_stats_synthetic",
                history["games"], cutoff, synthetic_only=True,
                source_commit=rehearsal.SYNTHETIC_SOURCE_COMMIT)
        self.assertIn("40-hour", str(cm.exception))

    def test_capture_requires_sequence_for_real_and_rejects_bad_sequence(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # Real capture must supply all three role snapshots.
            with self.assertRaises(CaptureError) as cm:
                freeze(
                    2026, 17,
                    DATA / "schedule_2026_weeks17_18.json",
                    INPUTS / "week17_market_late_synthetic.json",
                    INPUTS / "week17_frozen_outputs_synthetic.json",
                    INPUTS / "raw_stats_synthetic",
                    rehearsal.SYNTHETIC_SOURCE_COMMIT, td / "real_missing_roles",
                    synthetic_only=False)
            self.assertIn("requires --monday and --early", str(cm.exception))
            self.assertFalse((td / "real_missing_roles").exists())
            # Valid synthetic sequence is validated and recorded.
            out = td / "valid"
            doc, manifest = freeze(
                2026, 17,
                DATA / "schedule_2026_weeks17_18.json",
                INPUTS / "week17_market_late_synthetic.json",
                INPUTS / "week17_frozen_outputs_synthetic.json",
                INPUTS / "raw_stats_synthetic",
                rehearsal.SYNTHETIC_SOURCE_COMMIT, out,
                captured_at_utc="2026-12-29T18:00:00.000Z",
                now_utc="2026-12-29T18:00:00.000Z", synthetic_only=True,
                monday_path=INPUTS / "week17_market_monday_synthetic.json",
                early_path=INPUTS / "week17_market_early_synthetic.json",
                command=["python", "-m", "ats39.capture", "freeze", "--synthetic"])
            self.assertTrue(manifest["market_sequence_validated"])
            self.assertTrue(doc["capture"]["market_sequence_validated"])
            self.assertTrue(doc["capture"]["market_timing"]["all_checks_pass"])
            self.assertTrue(verify_bundle(out)["all_ok"])
            roles = {s["role"] for s in doc["capture"]["input_sources"]}
            self.assertTrue({"market", "market_monday", "market_early"} <= roles)
            # Invalid 36h interval fails capture even in synthetic mode.
            markets = _load_markets(17)
            bad = copy.deepcopy(markets["monday"])
            _set_doc_time(bad, "2026-12-28T02:45:00.000Z")
            bad_path = td / "bad_monday.json"
            bad_path.write_text(json.dumps(bad))
            with self.assertRaises(CaptureError) as cm:
                freeze(
                    2026, 17,
                    DATA / "schedule_2026_weeks17_18.json",
                    INPUTS / "week17_market_late_synthetic.json",
                    INPUTS / "week17_frozen_outputs_synthetic.json",
                    INPUTS / "raw_stats_synthetic",
                    rehearsal.SYNTHETIC_SOURCE_COMMIT, td / "bad_sequence",
                    captured_at_utc="2026-12-29T18:00:00.000Z",
                    now_utc="2026-12-29T18:00:00.000Z", synthetic_only=True,
                    monday_path=bad_path,
                    early_path=INPUTS / "week17_market_early_synthetic.json",
                    command=["python", "-m", "ats39.capture", "freeze", "--synthetic"])
            self.assertIn("36 hours", str(cm.exception))

    def test_manual_collection_plan_dates_and_exact_commands(self):
        plan = collection_plan(2026, 17)
        self.assertEqual(plan["roles"]["monday"]["date_utc"], "2026-12-28")
        self.assertEqual(plan["roles"]["early"]["date_utc"], "2026-12-29")
        self.assertEqual(plan["roles"]["late"]["date_utc"], "2026-12-30")
        for role in ("monday", "early", "late"):
            cmd = plan["roles"][role]["shell_command"]
            self.assertIn("python3 -m ats39.market collect", cmd)
            self.assertNotIn("--synthetic", cmd)
            self.assertNotIn("--captured-at", cmd)
            self.assertNotIn("--offline-csv", cmd)
            self.assertIn(f"/{role}_market.json", cmd)
        self.assertIn("--monday", plan["roles"]["early"]["shell_command"])
        self.assertIn("--monday", plan["roles"]["late"]["shell_command"])
        self.assertIn("--early", plan["roles"]["late"]["shell_command"])
        self.assertEqual(plan["status"], "NO BET")
        self.assertTrue(plan["preconditions"]["does_not_generate_predictions"])
        self.assertTrue(plan["preconditions"]["does_not_authorize_capture"])
        self.assertTrue(plan["preconditions"]["no_autonomous_activation"])

    def test_manual_collection_commands_execute_offline_in_test_mode(self):
        self.assertTrue(LIVE_SNAPSHOT.is_file(), "committed live snapshot fixture required")
        meta = json.loads(LIVE_META.read_text())
        fixture_sha = meta["github_commit"]["sha"]
        plan = collection_plan(2026, 17)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            env = dict(os.environ)
            env["PYTHONPATH"] = str(PACKAGE.parent) + os.pathsep + env.get("PYTHONPATH", "")
            outputs = {}
            for role, ts in (
                ("monday", "2026-12-28T15:45:00.000Z"),
                ("early", "2026-12-29T14:45:00.000Z"),
                ("late", "2026-12-30T14:45:00.000Z"),
            ):
                out = td / f"{role}_market.json"
                raw_dir = td / "raw" / role
                cmd = [
                    sys.executable, "-m", "ats39.market", "collect",
                    "--season", "2026", "--week", "17", "--role", role,
                    "--schedule", "ats39/data/schedule_2026_weeks17_18.json",
                    "--out", str(out), "--raw-evidence-dir", str(raw_dir),
                    "--source", f"SYNTHETIC offline fixture test ({role})",
                    "--synthetic", "--captured-at", ts,
                    "--offline-csv", str(LIVE_SNAPSHOT),
                    "--source-commit", fixture_sha,
                ]
                if role == "early":
                    cmd += ["--monday", str(outputs["monday"])]
                elif role == "late":
                    cmd += ["--monday", str(outputs["monday"]),
                            "--early", str(outputs["early"])]
                proc = subprocess.run(
                    cmd, cwd=PACKAGE.parent, env=env, text=True,
                    capture_output=True)
                self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
                result = json.loads(proc.stdout)
                self.assertEqual(result["status"], "COLLECTED")
                self.assertTrue(result["synthetic_only"])
                self.assertEqual(len(result["timing"]["role_document_timestamps_utc"]), 3 if role == "late" else (2 if role == "early" else 1))
                outputs[role] = out
                self.assertTrue(out.is_file())
                self.assertTrue((raw_dir / f"{role}_nfldata_games_raw.csv").is_file())
                self.assertTrue((raw_dir / f"{role}_meta.json").is_file())
                doc = json.loads(out.read_text())
                self.assertTrue(doc["synthetic_only"])
                self.assertNotIn("predictions", doc)
                self.assertNotIn("path_predictions", doc)
            timing = json.loads(outputs["late"].read_text())["timing"]
            self.assertTrue(timing["all_checks_pass"])
            self.assertAlmostEqual(timing["monday_to_early_hours"], 23.0, places=9)
            # Wrong-day collection fails closed and writes no snapshot.
            wrong = td / "wrong_monday.json"
            proc = subprocess.run([
                sys.executable, "-m", "ats39.market", "collect",
                "--season", "2026", "--week", "17", "--role", "monday",
                "--schedule", "ats39/data/schedule_2026_weeks17_18.json",
                "--out", str(wrong), "--source", "TEST wrong day",
                "--synthetic", "--captured-at", "2026-12-29T15:00:00.000Z",
                "--offline-csv", str(LIVE_SNAPSHOT), "--source-commit", fixture_sha,
            ], cwd=PACKAGE.parent, env=env, text=True, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(wrong.exists())
        # Exact real plan still has no test-mode flags.
        for role in ("monday", "early", "late"):
            self.assertNotIn("--synthetic", plan["commands"][role])


class FreeDataCompletenessTests(unittest.TestCase):
    def test_prior_week_completeness_marks_week16_and_17_missing(self):
        rep = check_prior_week_completeness(
            DATA / "raw_stats", DATA / "schedule_2026_weeks17_18.json")
        self.assertFalse(rep["all_target_weeks_complete"])
        self.assertEqual(rep["team_stats"]["max_week_2026"], 15)
        self.assertEqual(rep["qb_stats"]["max_week_2026"], 15)
        self.assertTrue(rep["no_missing_to_zero_or_backfill"])
        for week, required in (("17", 16), ("18", 17)):
            w = rep["target_weeks"][week]
            self.assertEqual(w["required_prior_week"], required)
            self.assertFalse(w["complete"])
            self.assertFalse(w["team"]["complete"])
            self.assertFalse(w["qb"]["complete"])
            self.assertEqual(w["team"]["teams_required"], 32)
            self.assertEqual(w["team"]["teams_with_required_prior_week"], 0)
            self.assertTrue(w["team"]["all_have_at_least_16_prior_games"])
            self.assertEqual(w["qb"]["teams_with_required_prior_week"], 0)
            self.assertTrue(w["blockers"])

    def test_offline_free_alternatives_keep_only_explicit_missing_compatible(self):
        rep = probe_free_alternatives(live_download=False)
        self.assertFalse(rep["paid_service_used"])
        self.assertFalse(rep["auth_used"])
        names = rep["compatible_missing_data_alternatives"]
        self.assertEqual(names, ["explicit_missing_no_substitution"])
        compatible = [a for a in rep["alternatives"]
                      if a.get("compatible_with_frozen_pipeline")]
        self.assertEqual([a["name"] for a in compatible], ["explicit_missing_no_substitution"])
        self.assertFalse(compatible[0]["zero_fill_used"])
        self.assertFalse(compatible[0]["backfill_used"])

    def test_availability_still_no_go_with_prior_completeness(self):
        rep = probe_availability(
            DATA / "raw_stats", DATA / "schedule_2026_weeks17_18.json",
            now_utc="2026-12-24T00:00:00.000Z", live_download=False)
        self.assertEqual(rep["overall_go_no_go"], "NO-GO")
        self.assertFalse(rep["real_capture_allowed_now"])
        for week in ("17", "18"):
            r = rep["weeks"][week]
            self.assertEqual(r["go_no_go"], "NO-GO")
            self.assertIn("prior_week_completeness", r)
            self.assertFalse(r["prior_week_completeness"]["complete"])
        alts = rep["missing_data_alternatives"]
        self.assertTrue(alts["explicit_missing_no_substitution"]["compatible_with_frozen_pipeline"])
        self.assertFalse(alts["explicit_missing_no_substitution"]["zero_fill_used"])
        self.assertFalse(alts["pbp_event_derivation"]["compatible_with_frozen_pipeline"])
        self.assertFalse(alts["release_tag_swap"]["compatible_with_frozen_pipeline"])


if __name__ == "__main__":
    unittest.main()
