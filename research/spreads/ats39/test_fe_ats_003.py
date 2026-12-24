"""FE-ATS-003 denominator-aware validation and gate-separation tests.

Run from research/spreads:
  python3 -m unittest -v ats39.test_fe_ats_003
Research only. NO BET.
"""
import csv
import gzip
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from .availability import probe_availability
from .features import (
    QB_REQUIRED_FIELDS,
    _strict_qb_mean,
    build_features,
    load_qb_rows_checked,
    load_qb_rows_checked_legacy_strict,
    load_qb_rows_original,
    validate_feature_doc,
    verify_week16_features,
)
from .fe_ats_003 import (
    _history_mismatches,
    analyze_separate_2026,
    market_gate_clarification,
    reproduce_515,
)
from .market import collection_plan
from .model_runner import verify_week16_predictions
from .pins import verify_pin_manifest
from .protocol import parse_utc

PACKAGE = Path(__file__).resolve().parent
DATA = PACKAGE / "data"
RAW = DATA / "raw_stats"
SCHEDULE = DATA / "schedule_2026_weeks17_18.json"
W16_INPUTS = DATA / "week16_reference" / "week16_feature_inputs.json"
W16_ROWS = DATA / "week16_reference" / "week16_reviewed_feature_rows.json"
W16_FEATURES = DATA / "week16_reference" / "week16_feature_rows_391.json"
W16_LOCK = DATA / "week16_reference" / "week16_lock.json"
W16_PATH = DATA / "week16_reference" / "week16_path_shadow.json"


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write_player_gz(path, rows):
    header = list(QB_REQUIRED_FIELDS) + [
        "season", "week", "team", "player_id", "position",
        "player_display_name",
    ]
    with gzip.open(path, "wt", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        for row in rows:
            full = {k: "" for k in header}
            full.update(row)
            writer.writerow(full)


class DenominatorAware515Tests(unittest.TestCase):
    def test_independent_515_zero_denominator_reproduction(self):
        rep = reproduce_515(RAW)
        self.assertEqual(rep["qb_rows_scanned"], 3272)
        self.assertEqual(rep["total_flagged_rows"], 515)
        self.assertEqual(rep["by_field"], {
            "missing_passing_epa": 132, "missing_rushing_epa": 383})
        self.assertEqual(rep["field_level_row_counts"], {
            "missing_passing_epa": 132, "missing_rushing_epa": 384})
        self.assertEqual(rep["by_action_status"], {
            "action_row": 513, "no_action_row": 2})
        self.assertEqual(rep["by_season"]["2022"]["rows"], 96)
        self.assertEqual(rep["by_season"]["2023"]["rows"], 107)
        self.assertEqual(rep["by_season"]["2024"]["rows"], 117)
        self.assertEqual(rep["by_season"]["2025"]["rows"], 117)
        self.assertEqual(rep["by_season"]["2026"]["rows"], 78)
        self.assertEqual(rep["by_season"]["2026"]["teams"], 27)
        self.assertEqual(rep["by_season"]["2026"]["players"], 50)
        self.assertTrue(all(v["action_rows"] == v["rows"]
                            for k, v in rep["by_season"].items() if k == "2026"))
        zero = rep["zero_denominator_finding"]
        self.assertEqual(zero["passing_denominator_classification"],
                         {"explicit_numeric_zero": 132})
        self.assertEqual(zero["rushing_denominator_classification"],
                         {"explicit_numeric_zero": 384})
        self.assertEqual(zero["both_missing_rows"], 1)
        self.assertEqual(zero["missing_passing_epa_rows"], 132)
        self.assertEqual(zero["missing_rushing_epa_rows"], 384)
        self.assertTrue(zero["all_missing_passing_epa_have_explicit_zero_attempts"])
        self.assertTrue(zero["all_missing_rushing_epa_have_explicit_zero_carries"])
        self.assertEqual(zero["missing_epa_with_positive_denominator_rows"], 0)
        self.assertEqual(
            zero["missing_epa_with_missing_invalid_or_negative_denominator_rows"], 0)
        self.assertEqual(zero["flagged_rows_with_missing_attempts"], 0)
        self.assertEqual(zero["flagged_rows_with_missing_carries"], 0)
        for row in rep["rows"]:
            if any("passing_epa" in f for f in row["fields"]):
                self.assertEqual(row["attempts_status"], "ok")
                self.assertEqual(row["attempts_value"], 0.0)
            if any("rushing_epa" in f for f in row["fields"]):
                self.assertEqual(row["carries_status"], "ok")
                self.assertEqual(row["carries_value"], 0.0)

        aware = rep["denominator_aware_validation"]
        self.assertEqual(aware["invalid_row_count_after_fix"], 0)
        self.assertEqual(aware["legacy_strict_invalid_row_count"], 515)
        self.assertEqual(aware["denominator_zero_missing_epa_row_count"], 515)
        self.assertEqual(aware["accepted_action_rows"], 3270)
        self.assertEqual(aware["skipped_no_action_rows"], 2)
        self.assertFalse(aware["raw_data_zero_fill_used"])
        self.assertFalse(aware["raw_rows_mutated"])
        self.assertTrue(aware["semantics_match_original_ats32_loader"])
        self.assertEqual(aware["original_loader_history_mismatches"], [])
        self.assertGreater(aware["legacy_strict_history_mismatch_player_count"], 0)
        self.assertEqual(aware["affected_action_rows_found_in_new_histories"], 513)
        self.assertEqual(aware["no_action_rows_absent_from_histories"], 2)
        self.assertTrue(all(f["sha256_unchanged_during_analysis"]
                            for f in rep["source_files"]))

    def test_all_affected_qb_histories_match_original_semantics(self):
        new, quality = load_qb_rows_checked(RAW)
        original, _ = load_qb_rows_original(RAW)
        legacy_strict, legacy_quality = load_qb_rows_checked_legacy_strict(RAW)
        self.assertEqual(legacy_quality["invalid_row_count"], 515)
        self.assertEqual(quality["invalid_row_count"], 0)
        self.assertTrue(quality["denominator_aware_validation"])
        self.assertEqual(_history_mismatches(new, original), [])
        self.assertGreater(len(_history_mismatches(new, legacy_strict)), 0)
        self.assertEqual(set(new), set(original))
        seasons = {s for rows in new.values() for s, _w, _v in rows}
        self.assertTrue({2022, 2023, 2024, 2025, 2026}.issubset(seasons))
        # Every prior-season row accepted by the original loader is present
        # with the same per-attempt/per-carry values in the new loader.
        for qb, rows in original.items():
            self.assertEqual(new[qb], rows)

    def test_genuine_missing_epa_and_denominator_rejection(self):
        with tempfile.TemporaryDirectory() as td:
            raw = Path(td)
            path = raw / "stats_player_week_2026.csv.gz"
            base = {
                "season": "2026", "week": "1", "team": "TST",
                "position": "QB", "player_display_name": "Test QB",
            }
            rows = [
                {**base, "player_id": "P1", "attempts": "10",
                 "sacks_suffered": "0", "carries": "2", "passing_epa": "",
                 "completions": "5", "passing_interceptions": "0",
                 "rushing_epa": "1.0"},
                {**base, "player_id": "P2", "attempts": "5",
                 "sacks_suffered": "0", "carries": "3", "passing_epa": "1.0",
                 "completions": "3", "passing_interceptions": "0",
                 "rushing_epa": ""},
                {**base, "player_id": "P3", "attempts": "",
                 "sacks_suffered": "0", "carries": "1", "passing_epa": "",
                 "completions": "0", "passing_interceptions": "0",
                 "rushing_epa": "0.5"},
                {**base, "player_id": "P4", "attempts": "-1",
                 "sacks_suffered": "0", "carries": "0", "passing_epa": "",
                 "completions": "0", "passing_interceptions": "0",
                 "rushing_epa": ""},
                {**base, "player_id": "P5", "attempts": "0",
                 "sacks_suffered": "0", "carries": "0", "passing_epa": "",
                 "completions": "0", "passing_interceptions": "0",
                 "rushing_epa": ""},
                {**base, "player_id": "P6", "attempts": "0",
                 "sacks_suffered": "0", "carries": "2", "passing_epa": "",
                 "completions": "0", "passing_interceptions": "0",
                 "rushing_epa": "1.0"},
                {**base, "player_id": "P7", "attempts": "4",
                 "sacks_suffered": "1", "carries": "0", "passing_epa": "2.0",
                 "completions": "2", "passing_interceptions": "0",
                 "rushing_epa": ""},
                {**base, "player_id": "P8", "attempts": "4",
                 "sacks_suffered": "0", "carries": "1", "passing_epa": "bad",
                 "completions": "2", "passing_interceptions": "0",
                 "rushing_epa": "0.5"},
            ]
            _write_player_gz(path, rows)
            before = _sha(path)
            per_qb, quality = load_qb_rows_checked(raw, years=(2026,))
            self.assertEqual(_sha(path), before)
            self.assertFalse(quality["raw_data_zero_fill_used"])
            invalid = {r["player_id"]: r["fields"] for r in quality["invalid_rows"]}
            self.assertEqual(set(invalid), {"P1", "P2", "P3", "P4", "P8"})
            self.assertIn("missing_passing_epa", invalid["P1"])
            self.assertIn("missing_rushing_epa", invalid["P2"])
            self.assertIn("missing_attempts", invalid["P3"])
            self.assertIn("negative_attempts", invalid["P4"])
            self.assertIn("invalid_passing_epa", invalid["P8"])
            self.assertNotIn("P5", per_qb)
            self.assertNotIn("P6", invalid)
            self.assertNotIn("P7", invalid)
            self.assertEqual(per_qb["P6"][0][2]["pass_epa"], 0.0)
            self.assertAlmostEqual(per_qb["P6"][0][2]["rush_epa"], 0.5, places=12)
            self.assertAlmostEqual(per_qb["P7"][0][2]["pass_epa"], 0.5, places=12)
            self.assertEqual(per_qb["P7"][0][2]["rush_epa"], 0.0)
            self.assertEqual(quality["denominator_zero_missing_epa_row_count"], 3)
            # A genuine invalid prior QB row still marks affected prior history missing.
            value, reason = _strict_qb_mean(per_qb, quality, "P1", 2026, 2, True)
            self.assertIsNone(value)
            self.assertTrue(reason.startswith("invalid_qb_required_stats:P1@"))
            value_ok, reason_ok = _strict_qb_mean(per_qb, quality, "P6", 2026, 2, True)
            self.assertIsNotNone(value_ok)
            self.assertIsNone(reason_ok)


class SeparateStagingAndGateTests(unittest.TestCase):
    def test_separate_staging_preserves_pins_and_denominator_loader(self):
        before = verify_pin_manifest()
        with tempfile.TemporaryDirectory() as td:
            fresh = Path(td) / "separate_2026_stage"
            shutil.copytree(RAW, fresh)
            rep = analyze_separate_2026(fresh)
        self.assertTrue(rep["fresh_dir_is_separate"])
        self.assertTrue(rep["manifest_unchanged"])
        self.assertTrue(rep["pin_verification_before"]["all_ok"])
        self.assertTrue(rep["pin_verification_after"]["all_ok"])
        self.assertEqual(rep["pin_verification_before"]["checked"], 36)
        self.assertEqual(rep["pin_verification_after"]["checked"], 36)
        self.assertTrue(rep["separate_staging_without_pin_invalidation"])
        self.assertTrue(rep["no_pinned_file_overwritten"])
        self.assertEqual(rep["fresh_team_2026"]["max_week"], 15)
        self.assertEqual(rep["fresh_player_2026"]["max_qb_week"], 15)
        self.assertTrue(rep["fresh_team_2026"]["matches_pinned"])
        self.assertTrue(rep["fresh_player_2026"]["matches_pinned"])
        self.assertEqual(rep["denominator_aware_qb_load"]["invalid_row_count"], 0)
        self.assertEqual(
            rep["denominator_aware_qb_load"]["denominator_zero_missing_epa_row_count"],
            515)
        self.assertFalse(rep["denominator_aware_qb_load"]["raw_data_zero_fill_used"])
        self.assertFalse(rep["genuine_fresh_2026_data"]["synthetic_data"])
        self.assertFalse(rep["genuine_fresh_2026_data"]["week17_prior_week_16_available"])
        self.assertTrue(rep["genuine_fresh_2026_data"]["blocker"])
        self.assertTrue(rep["fresh_files_unchanged_during_analysis"])
        after = verify_pin_manifest()
        self.assertEqual(before["manifest_sha256"], after["manifest_sha256"])
        self.assertTrue(after["all_ok"])

    def test_market_only_collection_gate_separate_from_prediction_gate(self):
        plan17 = collection_plan(2026, 17)
        plan18 = collection_plan(2026, 18)
        for plan in (plan17, plan18):
            self.assertTrue(
                plan["preconditions"]["market_only_collection_does_not_require_prediction_go"])
            gate = plan["gate_clarification"]
            self.assertTrue(gate["market_only_collection"]["allowed_without_prediction_go"])
            self.assertTrue(gate["market_only_collection"]["does_not_generate_predictions"])
            self.assertTrue(gate["market_only_collection"]["does_not_authorize_capture"])
            self.assertTrue(gate["market_only_collection"][
                "does_not_change_football_data_readiness_go_no_go"])
            self.assertTrue(gate["prediction_authorization"]["requires_prediction_readiness_go"])
            self.assertTrue(gate["prediction_authorization"][
                "requires_valid_prior_week_qb_stats_and_denominator_aware_history"])
        self.assertEqual(plan17["roles"]["monday"]["date_utc"], "2026-12-28")
        self.assertEqual(plan17["roles"]["early"]["date_utc"], "2026-12-29")
        self.assertEqual(plan17["roles"]["late"]["date_utc"], "2026-12-30")
        self.assertEqual(plan18["roles"]["monday"]["date_utc"], "2027-01-04")
        self.assertEqual(plan18["roles"]["early"]["date_utc"], "2027-01-05")
        self.assertEqual(plan18["roles"]["late"]["date_utc"], "2027-01-06")
        cl = market_gate_clarification(now_utc="2026-12-24T11:45:00Z")
        self.assertTrue(cl["market_only_collection_gate"]["allowed_without_prediction_go"])
        self.assertTrue(cl["market_only_collection_gate"]["no_backdating"])
        self.assertTrue(cl["prediction_authorization_gate"]["requires_prediction_readiness_go"])
        self.assertTrue(cl["clarification_of_FE_ATS_001_checklist"][
            "no_backdating_or_clock_override"])

    def test_prediction_authorization_remains_no_go_both_weeks(self):
        rep = probe_availability(
            RAW, SCHEDULE, now_utc="2026-12-24T11:45:00.000Z",
            live_download=False)
        self.assertEqual(rep["overall_go_no_go"], "NO-GO")
        self.assertFalse(rep["real_capture_allowed_now"])
        self.assertEqual(rep["qb_stats"]["strict_prospective_invalid_rows"], 0)
        self.assertTrue(rep["qb_stats"]["denominator_aware_validation"])
        self.assertEqual(rep["qb_stats"]["denominator_zero_missing_epa_row_count"], 515)
        for week, required in (("17", 16), ("18", 17)):
            w = rep["weeks"][week]
            self.assertEqual(w["go_no_go"], "NO-GO")
            self.assertEqual(w["required_prior_stats_week"], required)
            prior = w["prior_week_completeness"]
            self.assertEqual(prior["team"]["teams_with_required_prior_week"], 0)
            self.assertEqual(prior["qb"]["teams_with_required_prior_week"], 0)
            self.assertEqual(w["strict_pressure_status"]["ok"], 0)
            self.assertEqual(w["strict_pressure_status"]["missing"], 16)
            self.assertFalse(prior["complete"])
            self.assertEqual(prior["qb"]["invalid_required_rows"], 0)
            self.assertEqual(prior["qb"]["denominator_zero_missing_epa_rows_2026"], 78)

    def test_frozen_week16_features_and_predictions_remain_exact(self):
        fixture = json.loads(W16_INPUTS.read_text(encoding="utf-8"))
        doc = build_features(
            2026, 16, fixture["schedule"], fixture["markets"], RAW,
            fixture["schedule_history"]["games"],
            parse_utc(fixture["reference_cutoff_utc"]),
            synthetic_only=False, allow_historical_week16=True)
        validate_feature_doc(doc, 2026, 16)
        feat = verify_week16_features(doc, W16_ROWS)
        self.assertTrue(feat["all_exact"], feat["mismatches"][:3])
        self.assertEqual(feat["rows_checked"], 16)
        self.assertEqual(feat["blocks_checked"], 96)
        self.assertEqual(feat["max_abs_diff"], 0.0)
        pred = verify_week16_predictions(W16_FEATURES, W16_LOCK, W16_PATH)
        self.assertTrue(pred["all_exact"], pred["mismatches"][:3])
        self.assertEqual(pred["core_rows_checked"], 128)
        self.assertEqual(pred["path_rows_checked"], 32)
        self.assertEqual(pred["max_abs_diff"], 0.0)
        self.assertFalse(pred["training_policy"]["new_outcomes_used"])
        self.assertFalse(pred["training_policy"]["thresholds_changed"])


if __name__ == "__main__":
    unittest.main()
