"""Regression and safety tests for ATS 3.9 prospective football readiness.

Run from research/spreads:
  python -m unittest -v ats39.test_ats39
Research only. NO BET. No model training and no 2027 outcome access.
"""
import copy
import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from .capture import CaptureError, freeze, verify_bundle
from .grading import GradeError, _describe_matched, grade_bundles, pick_outcome, wilson_interval
from .historical import grade_historical_fixture
from .pins import (
    ALIAS_TO_CANONICAL,
    MODEL_SPECS,
    candidate,
    choose_side,
    load_manifest,
    sha256_file,
    verify_pin_manifest,
)
from .pressure import (
    build_pressure_for_games,
    compute_pressure,
    verify_historical_pressure,
    verify_week16_pressure,
)
from .protocol import (
    CUTOFFS_UTC,
    MODELS,
    MODES,
    PATH_MODEL,
    ProtocolError,
    SEASON,
    cutoff_utc,
    freeze_utc,
    parse_utc,
    validate_scope,
)
from .schema import (
    SchemaError,
    validate_frozen_input,
    validate_frozen_output,
)
from . import rehearsal
from .verify import _check_training_calls

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[2]
INPUTS = PACKAGE / "rehearsal" / "inputs"
ARTIFACTS = PACKAGE / "rehearsal" / "artifacts"
DATA = PACKAGE / "data"


class ProtocolTests(unittest.TestCase):
    def test_scope_and_cutoffs(self):
        self.assertEqual(SEASON, 2026)
        self.assertEqual(cutoff_utc(2026, 17), parse_utc("2026-12-30T16:00:00.000Z"))
        self.assertEqual(cutoff_utc(2026, 18), parse_utc("2027-01-06T16:00:00.000Z"))
        self.assertEqual(CUTOFFS_UTC, {
            17: "2026-12-30T16:00:00.000Z",
            18: "2027-01-06T16:00:00.000Z",
        })
        self.assertEqual(freeze_utc(2026, 17), parse_utc("2026-12-30T16:00:00Z"))
        self.assertEqual(freeze_utc(2026, 18), parse_utc("2027-01-06T16:00:00Z"))
        with self.assertRaises(ProtocolError):
            validate_scope(2027, 17)
        with self.assertRaises(ProtocolError):
            validate_scope(2026, 16)
        with self.assertRaises(ProtocolError):
            validate_scope(2026, 19)
        with self.assertRaises(ProtocolError):
            freeze_utc(2027, 17)

    def test_models_exact_and_path_separate(self):
        self.assertEqual(MODELS, (
            "movement", "market_trenches", "market_disruption", "market_agreement_only"))
        self.assertEqual(PATH_MODEL, "path")
        self.assertEqual(MODES, ("full", "select"))
        self.assertTrue(MODEL_SPECS["path"]["family"].endswith("separate research only)"))


class PinTests(unittest.TestCase):
    def test_pin_manifest_and_provenance_hashes(self):
        pin = verify_pin_manifest()
        self.assertTrue(pin["all_ok"], pin["failures"])
        self.assertEqual(pin["checked"], 24)
        self.assertEqual(pin["all_models"], list(MODELS) + [PATH_MODEL])
        manifest = load_manifest()
        self.assertEqual(manifest["source_commit"], "56172bc365918d6ad22f077d93dd3721d8e86c8e")
        self.assertEqual(manifest["week16_component_commit"],
                         "28c007ac5ae9c0fb5e901fb0074e9e961581b441")
        self.assertEqual(manifest["base_audit_commit"],
                         "dba4db99c1c19fc6b2156dbd0914697096928c11")
        prov = json.loads((DATA / "week16_reference" / "week16_feature_provenance.json").read_text())
        expected = prov["locked_pipeline_code_sha256"]
        entries = {e["source_path"]: e for e in manifest["upstream_entries"]}
        for rel, digest in expected.items():
            self.assertIn("research/spreads/" + rel, entries)
            self.assertEqual(entries["research/spreads/" + rel]["sha256"], digest)
        self.assertEqual(ALIAS_TO_CANONICAL["ats32_market_trenches"], "market_trenches")
        self.assertEqual(ALIAS_TO_CANONICAL["ats33_market_disruption"], "market_disruption")
        self.assertEqual(ALIAS_TO_CANONICAL["ats33_market_agreement_only"], "market_agreement_only")

    def test_locked_thresholds_and_archived_side_reproduction(self):
        self.assertEqual(choose_side(0.5, "full", (3.0, -110, -110)), "PASS")
        self.assertEqual(choose_side(0.500001, "full", (3.0, -110, -110)), "HOME")
        self.assertEqual(choose_side(0.499999, "full", (3.0, -110, -110)), "AWAY")
        self.assertEqual(candidate(0.55, -110, -110), "PASS")
        self.assertEqual(candidate(0.45, -110, -110), "PASS")
        self.assertEqual(candidate(0.56, -110, -110), "HOME")
        self.assertEqual(candidate(0.44, -110, -110), "AWAY")
        self.assertEqual(candidate(0.6, 150, -200), "HOME")
        self.assertEqual(candidate(0.6, -200, 150), "PASS")
        fixture = json.loads((DATA / "historical_week17_18_fixture.json").read_text())
        games = {g["game_id"]: g for g in fixture["games"]}
        checked = 0
        for row in fixture["predictions"] + fixture["path_predictions"]:
            g = games[row["game_id"]]
            q = (g["market_line"], g["home_price"], g["away_price"])
            expected = choose_side(row["p"], row["mode"], q)
            if row["p"] is None:
                expected = "PASS"
            self.assertEqual(row["side"], expected, (row["game_id"], row["model"], row["mode"]))
            checked += 1
        self.assertEqual(checked, 640)

    def test_no_upstream_model_import_or_fit_call(self):
        self.assertEqual(_check_training_calls(), [])


class PressureTests(unittest.TestCase):
    def test_historical_732_and_week16_16_exact(self):
        hist = verify_historical_pressure(
            REPO / "audit" / "ats38_independent_football_audit" / "results" / "matched_games.csv",
            DATA / "raw_stats",
        )
        self.assertTrue(hist["all_exact"], hist["mismatches"][:2])
        self.assertEqual(hist["rows_checked"], 732)
        self.assertEqual(hist["max_abs_diff"], 0.0)
        w16 = verify_week16_pressure(
            DATA / "raw_stats", DATA / "week16_reference" / "week16_reviewed_feature_rows.json")
        self.assertTrue(w16["all_exact"], w16["mismatches"][:2])
        self.assertEqual(w16["rows_checked"], 16)
        self.assertEqual(w16["max_abs_diff"], 0.0)

    def test_original_last_16_window_and_missing_rules(self):
        def rows(team, season, weeks):
            return [(season, w, {"def_pressure": 0.01 * w + (1.0 if team == "H" else 0.0)})
                    for w in weeks]
        per_team = {"H": rows("H", 2026, range(1, 21)), "A": rows("A", 2026, range(1, 21))}
        # For target week 21 (hypothetical helper test), last 16 values are weeks 5..20.
        val = compute_pressure(per_team, "H", "A", 2026, 21, prospective=False)
        self.assertEqual(val["status"], "ok")
        expected_h = sum(0.01 * w + 1.0 for w in range(5, 21)) / 16
        expected_a = sum(0.01 * w for w in range(5, 21)) / 16
        self.assertAlmostEqual(val["signed_pressure"], (expected_h - expected_a) * 10.0, places=12)
        self.assertTrue(val["window_complete"])
        # Prospective Week 17 requires 16 prior rows and latest prior Week 16.
        ok_rows = {"H": rows("H", 2026, range(1, 17)), "A": rows("A", 2026, range(1, 17))}
        ok = compute_pressure(ok_rows, "H", "A", 2026, 17, prospective=True)
        self.assertEqual(ok["status"], "ok")
        self.assertTrue(ok["window_complete"])
        short = {"H": rows("H", 2026, range(1, 16)), "A": rows("A", 2026, range(1, 16))}
        miss_short = compute_pressure(short, "H", "A", 2026, 17, prospective=True)
        self.assertEqual(miss_short["status"], "missing")
        self.assertIsNone(miss_short["abs_pressure"])
        self.assertIn("prior_window_incomplete", miss_short["missing_reason"])
        stale = {"H": rows("H", 2025, range(1, 17)), "A": rows("A", 2025, range(1, 17))}
        miss_stale = compute_pressure(stale, "H", "A", 2026, 17, prospective=True)
        self.assertEqual(miss_stale["status"], "missing")
        self.assertIn("latest_prior_week_missing", miss_stale["missing_reason"])
        none = compute_pressure({"H": [], "A": rows("A", 2026, range(1, 17))}, "H", "A", 2026, 17, prospective=True)
        self.assertEqual(none["status"], "missing")
        self.assertIsNone(none["abs_pressure"])
        # A row from the target week must not enter the prior window.
        with_target = {"H": ok_rows["H"] + [(2026, 17, {"def_pressure": 999.0})],
                       "A": ok_rows["A"] + [(2026, 17, {"def_pressure": 999.0})]}
        same = compute_pressure(with_target, "H", "A", 2026, 17, prospective=True)
        self.assertEqual(same["signed_pressure"], ok["signed_pressure"])

    def test_base_raw_stats_mark_week17_pressure_missing(self):
        schedule = json.loads((DATA / "schedule_2026_weeks17_18.json").read_text())
        games = [g for g in schedule["games"] if g["week"] == 17]
        pressure = build_pressure_for_games(DATA / "raw_stats", games, prospective=True)
        self.assertEqual(len(pressure), 16)
        self.assertTrue(all(v["status"] == "missing" for v in pressure.values()))
        self.assertTrue(all("latest_prior_week_missing" in v["missing_reason"] for v in pressure.values()))


class SchemaAndCaptureTests(unittest.TestCase):
    def setUp(self):
        self.bundle17 = json.loads(
            (ARTIFACTS / "week17_capture" / "frozen_output.json").read_text())
        self.bundle18 = json.loads(
            (ARTIFACTS / "week18_capture" / "frozen_output.json").read_text())

    def test_rehearsal_bundles_schema_and_hashes(self):
        for week, doc in ((17, self.bundle17), (18, self.bundle18)):
            validate_frozen_output(doc)
            self.assertEqual(doc["status"], "NO BET")
            self.assertTrue(doc["synthetic_only"])
            self.assertTrue(doc["no_2027"])
            self.assertTrue(doc["path_separate"])
            self.assertEqual(len(doc["games"]), 16)
            self.assertEqual(len(doc["predictions"]), 128)
            self.assertEqual(len(doc["path_predictions"]), 32)
            self.assertTrue(all(r["model"] != PATH_MODEL for r in doc["predictions"]))
            self.assertTrue(all(r["model"] == PATH_MODEL for r in doc["path_predictions"]))
            self.assertTrue(verify_bundle(ARTIFACTS / f"week{week}_capture")["all_ok"])
            self.assertFalse(any(g["game_id"].startswith("2027_") for g in doc["games"]))
            self.assertFalse(any(r["game_id"].startswith("2027_") for r in doc["predictions"]))
        self.assertEqual(self.bundle17["missing"]["counts"]["games_missing_pressure"], 0)
        self.assertEqual(self.bundle18["missing"]["counts"]["games_missing_pressure"], 2)
        self.assertEqual(self.bundle18["missing"]["counts"]["missing_prediction_rows"], 2)

    def test_week16_reference_preserved_and_alias_consistent(self):
        lock = json.loads((DATA / "week16_reference" / "week16_lock.json").read_text())
        shadow = json.loads((DATA / "week16_reference" / "week16_path_shadow.json").read_text())
        self.assertEqual(len(lock["games"]), 16)
        self.assertEqual(len(lock["predictions"]), 128)
        self.assertEqual(len(shadow["predictions"]), 32)
        self.assertEqual(lock["status"], "NO BET")
        self.assertEqual(shadow["status"], "NO BET")
        self.assertTrue(lock["no_2027"])
        self.assertTrue(shadow["original_2027_protocol_preserved"])
        self.assertNotIn("path", {p["model"] for p in lock["predictions"]})
        aliases = {p["model"] for p in lock["predictions"]}
        self.assertEqual(aliases, {
            "movement", "ats32_market_trenches", "ats33_market_disruption",
            "ats33_market_agreement_only"})
        for alias in aliases:
            self.assertIn(alias, ALIAS_TO_CANONICAL)
        manifest = load_manifest()
        refs = {e["id"]: e for e in manifest["week16_reference_entries"]}
        self.assertEqual(refs["week16_lock"]["sha256"],
                         sha256_file(DATA / "week16_reference" / "week16_lock.json"))
        self.assertEqual(refs["week16_path_shadow"]["sha256"],
                         sha256_file(DATA / "week16_reference" / "week16_path_shadow.json"))

    def test_schema_negative_cases(self):
        bad = copy.deepcopy(self.bundle17)
        bad["status"] = "BET"
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["season"] = 2027
        with self.assertRaises((SchemaError, ProtocolError)):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["cutoff_utc"] = "2026-12-31T16:00:00.000Z"
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["games"][0]["game_id"] = "2027_17_AAA_BBB"
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["predictions"] = bad["predictions"][:-1]
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        row = next(r for r in bad["predictions"] if r["p"] is not None and r["mode"] == "full")
        row["side"] = "AWAY" if row["side"] == "HOME" else "HOME"
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["predictions"][0]["model"] = "path"
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad["missing"]["counts"]["captured_games"] = 15
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)
        bad = copy.deepcopy(self.bundle17)
        bad.pop("predictions")
        with self.assertRaises(SchemaError):
            validate_frozen_output(bad)

    def test_frozen_input_schema_negative_cases(self):
        doc = json.loads((INPUTS / "week17_frozen_outputs_synthetic.json").read_text())
        validate_frozen_input(doc, 2026, 17)
        bad = copy.deepcopy(doc)
        bad["models"] = bad["models"][:-1]
        with self.assertRaises(SchemaError):
            validate_frozen_input(bad, 2026, 17)
        bad = copy.deepcopy(doc)
        bad["predictions"][0]["game_id"] = "2027_17_AAA_BBB"
        with self.assertRaises(SchemaError):
            validate_frozen_input(bad, 2026, 17)
        bad = copy.deepcopy(doc)
        bad["predictions"][0]["p"] = 1.2
        with self.assertRaises(SchemaError):
            validate_frozen_input(bad, 2026, 17)
        bad = copy.deepcopy(doc)
        bad["predictions"].append(copy.deepcopy(bad["predictions"][0]))
        with self.assertRaises(SchemaError):
            validate_frozen_input(bad, 2026, 17)
        bad = copy.deepcopy(doc)
        bad["week"] = 18
        with self.assertRaises(SchemaError):
            validate_frozen_input(bad, 2026, 17)

    def _freeze(self, out_dir, week=17, captured="2026-12-29T18:00:00.000Z",
                now="2026-12-29T18:00:00.000Z", synthetic=True,
                market=None, frozen_output=None, raw_stats=None, source_commit=None):
        return freeze(
            2026, week,
            DATA / "schedule_2026_weeks17_18.json",
            market or (INPUTS / f"week{week}_market_synthetic.json"),
            frozen_output or (INPUTS / f"week{week}_frozen_outputs_synthetic.json"),
            raw_stats or (INPUTS / "raw_stats_synthetic"),
            source_commit or rehearsal.SYNTHETIC_SOURCE_COMMIT,
            out_dir, captured_at_utc=captured, now_utc=now,
            synthetic_only=synthetic, command=["python", "-m", "ats39.capture", "freeze", "--test"],
        )

    def test_capture_cutoff_immutability_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            # At or after cutoff must fail closed.
            with self.assertRaises(CaptureError):
                self._freeze(td / "at_cutoff", captured="2026-12-30T16:00:00.000Z",
                             now="2026-12-30T16:00:00.000Z")
            with self.assertRaises(CaptureError):
                self._freeze(td / "after_cutoff", captured="2026-12-29T18:00:00.000Z",
                             now="2026-12-30T16:00:00.000Z")
            with self.assertRaises(CaptureError):
                self._freeze(td / "future_capture", captured="2026-12-29T18:00:00.000Z",
                             now="2026-12-29T17:00:00.000Z")
            # Clock override is not allowed on non-synthetic evidence.
            with self.assertRaises(CaptureError):
                self._freeze(td / "real_override", synthetic=False,
                             captured="2026-12-29T18:00:00.000Z",
                             now="2026-12-29T18:00:00.000Z")
            # Out-of-scope week.
            with self.assertRaises(ProtocolError):
                self._freeze(td / "week16", week=16)
            # A valid capture then a repeat to the same directory fails.
            out = td / "ok"
            doc, manifest = self._freeze(out)
            self.assertEqual(doc["status"], "NO BET")
            self.assertTrue(doc["synthetic_only"])
            self.assertEqual(manifest["frozen_output_sha256"],
                             sha256_file(out / "frozen_output.json"))
            self.assertTrue(verify_bundle(out)["all_ok"])
            with self.assertRaises(CaptureError):
                self._freeze(out)
            # Source commit mismatch fails.
            with self.assertRaises(CaptureError):
                self._freeze(td / "bad_commit", source_commit="0" * 40)
            # Input side mismatch fails rather than silently changing outputs.
            bad = json.loads((INPUTS / "week17_frozen_outputs_synthetic.json").read_text())
            row = next(r for r in bad["predictions"] if r["p"] is not None and r["mode"] == "full")
            row["side"] = "AWAY" if row["side"] == "HOME" else "HOME"
            bad_path = td / "bad_side.json"
            bad_path.write_text(json.dumps(bad))
            with self.assertRaises(CaptureError):
                self._freeze(td / "bad_side_out", frozen_output=bad_path)
            # Wrong frozen-input source commit in file fails.
            bad2 = json.loads((INPUTS / "week17_frozen_outputs_synthetic.json").read_text())
            bad2["source_commit"] = "f" * 40
            bad2_path = td / "bad_commit_input.json"
            bad2_path.write_text(json.dumps(bad2))
            with self.assertRaises(CaptureError):
                self._freeze(td / "bad_commit_out", frozen_output=bad2_path)

    def test_capture_missing_market_and_base_pressure_are_marked_not_backfilled(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            market = json.loads((INPUTS / "week17_market_synthetic.json").read_text())
            first = market["games"][0]
            first["market_line"] = None
            first["home_price"] = None
            first["away_price"] = None
            mpath = td / "market_missing.json"
            mpath.write_text(json.dumps(market))
            doc, manifest = self._freeze(
                td / "out", market=mpath, raw_stats=DATA / "raw_stats")
            validate_frozen_output(doc)
            self.assertEqual(doc["missing"]["counts"]["games_missing_market"], 1)
            self.assertEqual(doc["missing"]["counts"]["games_missing_pressure"], 16)
            self.assertTrue(doc["missing"]["games_missing_market"])
            self.assertTrue(all(
                g["pressure"]["status"] == "missing" and g["pressure"]["abs_pressure"] is None
                for g in doc["games"]))
            self.assertTrue(verify_bundle(td / "out")["all_ok"])


class GradingTests(unittest.TestCase):
    def test_pick_outcome_units_push_brier_and_missing(self):
        market = {"market_status": "ok", "home_price": -110, "away_price": 105}
        res, units, decided, conf, brier = pick_outcome("HOME", 0.6, market, 1.0)
        self.assertEqual(res, "win")
        self.assertAlmostEqual(units, 100.0 / 110.0)
        self.assertTrue(decided)
        self.assertAlmostEqual(conf, 0.6)
        self.assertAlmostEqual(brier, 0.16)
        res, units, decided, _, _ = pick_outcome("AWAY", 0.4, market, 1.0)
        self.assertEqual(res, "loss")
        self.assertEqual(units, -1.0)
        res, units, decided, _, _ = pick_outcome("HOME", 0.6, market, 0.0)
        self.assertEqual(res, "push")
        self.assertEqual(units, 0.0)
        self.assertFalse(decided)
        res, units, decided, _, _ = pick_outcome("PASS", 0.6, market, 1.0)
        self.assertEqual(res, "pass")
        self.assertFalse(decided)
        res, _, _, _, _ = pick_outcome("MISSING", None, market, 1.0)
        self.assertEqual(res, "missing_prediction")
        res, _, _, _, _ = pick_outcome("HOME", None, market, 1.0)
        self.assertEqual(res, "missing_prediction")
        res, _, _, _, _ = pick_outcome(
            "HOME", 0.6, {"market_status": "missing", "home_price": None, "away_price": None}, None)
        self.assertEqual(res, "missing_market")

    def test_wilson_and_empty_groups(self):
        self.assertIsNone(wilson_interval(0, 0))
        lo, hi = wilson_interval(5, 10)
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)
        self.assertGreaterEqual(lo, 0.0)
        self.assertLessEqual(hi, 1.0)
        empty = _describe_matched([], {"incomplete_full": 0, "push": 0, "market_missing": 0})
        self.assertFalse(empty["primary_observations"]["pressure_unique_trenches_vs_others"]["difference_defined"])
        self.assertFalse(empty["primary_observations"]["path_unique_win_rate_spread_le3_vs_gt3"]["difference_defined"])
        self.assertIsNone(empty["primary_observations"]["path_unique_win_rate_spread_le3_vs_gt3"]["le3_wilson_95"])

    def test_grade_rehearsal_and_missing_exclusion(self):
        finals = json.loads((INPUTS / "finals_week17_18_synthetic.json").read_text())
        doc, report = grade_bundles(
            [ARTIFACTS / "week17_capture" / "frozen_output.json",
             ARTIFACTS / "week18_capture" / "frozen_output.json"],
            finals, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        self.assertEqual(doc["status"], "NO BET")
        self.assertTrue(doc["synthetic_only"])
        self.assertTrue(doc["no_2027"])
        self.assertEqual(doc["weeks"], [17, 18])
        self.assertEqual(len(doc["records"]), 320)
        self.assertEqual(doc["combined"]["matched"]["counts"]["matched_games"], 31)
        self.assertEqual(doc["combined"]["matched"]["counts"]["excluded_incomplete_full"], 1)
        self.assertEqual(doc["combined"]["matched"]["counts"]["unique_path_wins"], 6)
        self.assertEqual(doc["combined"]["matched"]["primary_observations"]["no_confirmatory_claim"], True)
        self.assertFalse(doc["combined"]["matched"]["primary_observations"]["pressure_unique_trenches_vs_others"]["difference_defined"] is False)
        self.assertFalse(doc["combined"]["matched"]["primary_observations"]["path_unique_win_rate_spread_le3_vs_gt3"]["difference_defined"] is False)
        self.assertEqual(set(doc["combined"]["model_metrics"]), set(MODELS))
        self.assertIn("full", doc["combined"]["path_research_metrics"])
        self.assertEqual(len(report["weeks_detail"]), 2)
        self.assertNotIn("records", report)
        # Missing prediction game excluded; pressure missing games counted.
        obs = doc["combined"]["matched"]["primary_observations"]
        self.assertEqual(obs["pressure_unique_trenches_vs_others"]["matched_pressure_missing"], 2)
        self.assertEqual(len(obs["pressure_unique_trenches_vs_others"]["matched_pressure_missing_games"]), 2)

    def test_grade_fails_closed_on_early_incomplete_or_2027_finals(self):
        finals = json.loads((INPUTS / "finals_week17_18_synthetic.json").read_text())
        bundles = [ARTIFACTS / "week17_capture" / "frozen_output.json",
                   ARTIFACTS / "week18_capture" / "frozen_output.json"]
        early = copy.deepcopy(finals)
        early["weeks"]["17"]["captured_at_utc"] = "2027-01-04T00:00:00.000Z"
        with self.assertRaises(GradeError):
            grade_bundles(bundles, early, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        incomplete = copy.deepcopy(finals)
        incomplete["weeks"]["17"]["games"][0]["status"] = "scheduled"
        with self.assertRaises(GradeError):
            grade_bundles(bundles, incomplete, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        missing = copy.deepcopy(finals)
        missing["weeks"]["17"]["games"] = missing["weeks"]["17"]["games"][:-1]
        with self.assertRaises(GradeError):
            grade_bundles(bundles, missing, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        s2027 = copy.deepcopy(finals)
        s2027["season"] = 2027
        with self.assertRaises(GradeError):
            grade_bundles(bundles, s2027, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        bad_id = copy.deepcopy(finals)
        bad_id["weeks"]["17"]["games"][0]["game_id"] = "2027_17_AAA_BBB"
        with self.assertRaises(GradeError):
            grade_bundles(bundles, bad_id, rehearsal.GRADE_CLOCK, rehearsal.GRADE_CLOCK)
        with self.assertRaises(GradeError):
            grade_bundles(bundles, finals, "2027-01-11T11:00:00.000Z",
                          rehearsal.GRADE_CLOCK)


class HistoricalTests(unittest.TestCase):
    def test_historical_grading_640_rows_match_archive(self):
        result = grade_historical_fixture(
            DATA / "historical_week17_18_fixture.json", DATA / "raw_stats",
            REPO / "audit" / "ats38_independent_football_audit" / "results" / "matched_games.csv",
        )
        self.assertTrue(result["all_recomputed_match_archive"], result["mismatches"][:3])
        self.assertEqual(result["game_rows"], 64)
        self.assertEqual(result["prediction_rows_checked"], 640)
        self.assertEqual(result["archived_units_matches"], 640)
        self.assertEqual(result["archived_result_matches"], 640)
        self.assertEqual(result["archived_pass_rows_with_missing_p"], 10)
        self.assertEqual(result["combined"]["matched"]["counts"]["matched_games"], 62)
        self.assertEqual(result["combined"]["matched"]["counts"]["shared_losses"], 17)
        self.assertEqual(result["combined"]["matched"]["counts"]["all_wins"], 18)
        self.assertEqual(result["combined"]["matched"]["counts"]["unique_trenches_wins"], 7)
        self.assertEqual(result["combined"]["matched"]["counts"]["unique_path_wins"], 2)
        self.assertTrue(result["pressure_check_vs_audit"]["all_exact"])
        self.assertEqual(result["pressure_check_vs_audit"]["games_checked"], 62)
        self.assertTrue(result["no_2027"])
        self.assertTrue(result["path_separate"])
        self.assertEqual(set(result["combined"]["model_metrics"]), set(MODELS))
        self.assertNotIn("path", result["combined"]["model_metrics"])
        self.assertFalse(any("2027_" in r["game_id"] for r in
                             [{"game_id": g["game_id"]} for g in json.loads(
                                 (DATA / "historical_week17_18_fixture.json").read_text())["games"]]))
        self.assertEqual(result["status"], "NO BET")


class RehearsalAndPreservationTests(unittest.TestCase):
    def test_rehearsal_summary_and_artifacts(self):
        summary = json.loads((ARTIFACTS / "rehearsal_summary.json").read_text())
        self.assertEqual(summary["status"], "PASS")
        self.assertEqual(summary["checks_passed"], summary["check_count"])
        self.assertEqual(summary["check_count"], 15)
        self.assertTrue(summary["synthetic_only"])
        self.assertEqual(summary["no_bet"], "NO BET")
        self.assertTrue(summary["no_2027"])
        self.assertTrue(summary["path_separate"])
        self.assertEqual(summary["week17_capture"]["missing_counts"]["games_missing_pressure"], 0)
        self.assertEqual(summary["week18_capture"]["missing_counts"]["games_missing_pressure"], 2)
        self.assertEqual(summary["week18_capture"]["missing_counts"]["missing_prediction_rows"], 2)
        self.assertIn("2026_18_LV_KC", summary["week18_capture"]["missing_games_pressure"])
        self.assertIn("2026_18_SF_ARI", summary["week18_capture"]["missing_games_pressure"])
        self.assertTrue(all(r["returncode"] == 0 for r in summary["runs"]))
        cmds = [" ".join(r["command"]) for r in summary["runs"]]
        self.assertTrue(any("ats39.capture freeze" in c for c in cmds))
        self.assertTrue(any("ats39.grade" in c for c in cmds))
        # Captured manifest records exact capture command and synthetic marker.
        b17 = json.loads((ARTIFACTS / "week17_capture" / "frozen_output.json").read_text())
        self.assertIn("python -m ats39.capture freeze", " ".join(b17["capture"]["command"]))
        self.assertTrue(b17["capture"]["clock_overridden"])
        # No real result claim.
        self.assertTrue(summary["report"]["combined"]["no_confirmatory_claim"])

    def test_preservation_manifest_and_isolated_schedule(self):
        pres = json.loads((DATA / "preservation_manifest.json").read_text())
        for rel, digest in pres["protected_files_sha256"].items():
            self.assertEqual(sha256_file(REPO / rel), digest, rel)
        prod = json.loads((REPO / "data" / "nfl-schedule.json").read_text())
        self.assertEqual([w["week"] for w in prod["weeks"]], [15, 16])
        iso = json.loads((DATA / "schedule_2026_weeks17_18.json").read_text())
        self.assertEqual(iso["season"], 2026)
        self.assertEqual([w for w in iso["weeks"]], [17, 18])
        self.assertEqual(len(iso["games"]), 32)
        self.assertEqual(sum(1 for g in iso["games"] if g["week"] == 17), 16)
        self.assertEqual(sum(1 for g in iso["games"] if g["week"] == 18), 16)
        self.assertTrue(all(g["season"] == 2026 for g in iso["games"]))
        self.assertTrue(all(g["game_id"].startswith(("2026_17_", "2026_18_")) for g in iso["games"]))
        self.assertFalse(any(g["game_id"].startswith("2027_") for g in iso["games"]))
        # January 2027 kickoffs belong to 2026 Week 18, not season 2027.
        self.assertTrue(any(g["kickoff_utc"].startswith("2027-") for g in iso["games"] if g["week"] == 18))
        self.assertTrue(all("2027" not in g["game_id"] for g in iso["games"]))
        # Production schedule is not changed by isolated reference.
        self.assertNotIn("week17_18", json.dumps(prod))


if __name__ == "__main__":
    unittest.main()
