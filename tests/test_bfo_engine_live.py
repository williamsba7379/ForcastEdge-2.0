"""Tests for the calibrated B-FO live interface, Wednesday validation, and artifacts."""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for rel in ("scripts", "research/independent-audit", "research/selective-cohort-2.1",
            "research/causal-factor-attribution-2.3", "research/bfo-engine-1.0"):
    sys.path.insert(0, str(ROOT / rel))

import analyze_causal_attribution as r23  # noqa: E402
import analyze_selective_cohort as r21  # noqa: E402
import audit_spec  # noqa: E402
import live_predict  # noqa: E402
from audit_core import parse_utc  # noqa: E402
from audit_fixture import synthetic_pregame  # noqa: E402


def wednesday_fixture():
    rec = synthetic_pregame()
    rec["evidence_timestamps"].update({
        "wednesday_freeze_utc": "2024-09-11T15:00:00Z",
        "history_cutoff_utc": "2024-09-11T15:00:00Z",
        "weather_available_at_utc": "2024-09-10T20:00:00Z",
        "weather_valid_at_utc": "2024-09-15T20:00:00Z",
        "weather_lead_time_hours": 120,
        "max_injury_available_at_utc": "2024-09-09T18:00:00Z",
        "all_evidence_before_cutoff": True,
    })
    return rec


class CalibrationAndEngineTests(unittest.TestCase):
    def test_calibration_pin_and_code_hashes(self):
        artifact = audit_spec.load_calibration()
        self.assertEqual(audit_spec.canonical_calibration_hash(artifact), audit_spec.CALIBRATION_PIN_SHA256)
        self.assertEqual(artifact["calibration_sha256"], audit_spec.CALIBRATION_PIN_SHA256)
        self.assertIs(artifact["outcome_data_used_for_calibration"], False)
        self.assertEqual(artifact["fit_rows"], 0)
        for rel, expected in artifact["code_file_sha256"].items():
            path = ROOT / rel
            self.assertTrue(path.exists(), rel)
            import hashlib
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), expected, rel)

    def test_wednesday_freeze_uses_eastern_time_and_dst(self):
        winter = r21.wednesday_freeze({"gameday": "2026-12-20"})
        self.assertEqual(winter.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-12-16T16:00:00Z")
        summer = r21.wednesday_freeze({"gameday": "2026-07-19"})
        self.assertEqual(summer.strftime("%Y-%m-%dT%H:%M:%SZ"), "2026-07-15T15:00:00Z")
        self.assertEqual(
            live_predict.wednesday_freeze_for_kickoff("2026-12-18T01:15:00Z").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "2026-12-16T16:00:00Z",
        )
        self.assertEqual(
            live_predict.wednesday_freeze_for_kickoff("2026-07-19T20:00:00Z").strftime("%Y-%m-%dT%H:%M:%SZ"),
            "2026-07-15T15:00:00Z",
        )


class LiveInterfaceTests(unittest.TestCase):
    def test_live_prediction_has_complete_required_fields(self):
        rec = wednesday_fixture()
        out = live_predict.predict_snapshot(rec, cutoff_mode="wednesday_1100_et")
        self.assertEqual(out["status"], "RESEARCH_ONLY")
        self.assertEqual(out["wager"], "NO BET")
        self.assertEqual(out["game_id"], rec["game_id"])
        self.assertEqual(set(out["signed_margins"]), {"model_b", "b_fo", "b_so"})
        self.assertEqual(len(out["factor_contributions"]), 13)
        self.assertEqual(len(out["factor_evidence_states"]), 13)
        self.assertEqual(len(out["factor_source_timestamps"]), 13)
        self.assertEqual([f["factor"] for f in out["factor_contributions"]],
                         [name for name, *_ in r23.FACTOR_CATALOG])
        self.assertTrue(out["evidence_timestamps"])
        self.assertEqual(out["research_selector"]["rule_id"], "matchup_rest_guard")
        self.assertEqual(out["research_selector"]["threshold_points"], 1.5)
        adj = out["adjustments"]
        self.assertAlmostEqual(
            out["signed_margins"]["b_fo"],
            out["signed_margins"]["model_b"] + adj["first_order_total"], places=4)
        self.assertAlmostEqual(
            out["signed_margins"]["b_so"],
            out["signed_margins"]["model_b"] + adj["total_adjustment_so"], places=4)
        self.assertAlmostEqual(
            sum(adj["first_order"].values()), adj["first_order_total"], places=4)
        self.assertEqual(out["picks"]["model_b"], "H")
        self.assertEqual(out["picks"]["b_fo"], "H" if out["signed_margins"]["b_fo"] >= 0 else "A")
        for state in out["factor_evidence_states"].values():
            self.assertIn(state["state"], ("nonzero", "verified_zero", "missing_fail_closed"))
        qb = next(f for f in out["factor_contributions"] if f["factor"] == "qb_availability")
        self.assertLess(qb["contribution_points"], 0)
        self.assertEqual(qb["evidence_state"], "nonzero")
        self.assertTrue(qb["enters_bf_margin"])
        self.assertFalse(qb["enters_bs_margin"] is False)
        weather = next(f for f in out["factor_contributions"] if f["factor"] == "weather_total_penalty")
        self.assertTrue(weather["enters_total"])
        self.assertFalse(weather["enters_bf_margin"])

    def test_wednesday_validation_rejects_wrong_freeze_and_late_evidence(self):
        bad_freeze = wednesday_fixture()
        bad_freeze["evidence_timestamps"]["wednesday_freeze_utc"] = "2024-09-11T16:00:00Z"
        bad_freeze["evidence_timestamps"]["history_cutoff_utc"] = "2024-09-11T16:00:00Z"
        with self.assertRaises(ValueError):
            live_predict.predict_snapshot(bad_freeze)
        late = wednesday_fixture()
        late["evidence_timestamps"]["weather_available_at_utc"] = "2024-09-12T20:00:00Z"
        with self.assertRaises(ValueError):
            live_predict.predict_snapshot(late)
        late_injury = wednesday_fixture()
        late_injury["evidence_timestamps"]["max_injury_available_at_utc"] = "2024-09-12T18:00:00Z"
        with self.assertRaises(ValueError):
            live_predict.predict_snapshot(late_injury)

    def test_live_interface_rejects_forbidden_outcome_keys(self):
        rec = wednesday_fixture()
        rec["inputs"]["hidden"] = {"home_score": 24}
        with self.assertRaises(ValueError):
            live_predict.predict_snapshot(rec)

    def test_standard_mode_still_works(self):
        out = live_predict.predict_snapshot(synthetic_pregame(), cutoff_mode="standard")
        self.assertEqual(out["status"], "RESEARCH_ONLY")
        self.assertEqual(out["cutoff_mode"], "standard")
        self.assertEqual(len(out["factor_contributions"]), 13)

    def test_unverified_injury_fails_closed_in_factor_states(self):
        rec = wednesday_fixture()
        rec["inputs"]["sides"]["H"]["injury_evidence_timestamp_verified"] = False
        out = live_predict.predict_snapshot(rec)
        for name in ("qb_availability", "oline_injuries", "receivers"):
            self.assertEqual(out["factor_evidence_states"][name]["state"], "missing_fail_closed")
            factor = next(f for f in out["factor_contributions"] if f["factor"] == name)
            self.assertEqual(factor["contribution_points"], 0.0)
        self.assertTrue(any("H:injury_timestamp_unavailable" in flag for flag in out["missing_flags"]))

    def test_live_cli_reads_snapshot_document_and_writes_output(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "snapshots.json"
            dst = Path(tmp) / "out.json"
            src.write_text(json.dumps({"games": [wednesday_fixture()]}), encoding="utf-8")
            rc = live_predict.main(["--snapshots", str(src), "--out", str(dst)])
            self.assertEqual(rc, 0)
            payload = json.loads(dst.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "RESEARCH_ONLY")
            self.assertEqual(payload["wager"], "NO BET")
            self.assertEqual(payload["count"], 1)
            self.assertEqual(len(payload["games"][0]["factor_contributions"]), 13)


class PinnedRuleTests(unittest.TestCase):
    def test_pinned_matchup_rest_guard_cases(self):
        # Agreement: pick unchanged.
        out = live_predict.pinned_matchup_rest_guard("H", "H", 2.0, 2.0, 1.8, 0.0)
        self.assertFalse(out["uses_b_fo"])
        self.assertEqual(out["pick"], "H")
        # Disagreement, matchup aligned >= 1.5, rest zero: use B-FO.
        out = live_predict.pinned_matchup_rest_guard("A", "H", -0.5, 1.3, 1.8, 0.0)
        self.assertTrue(out["uses_b_fo"])
        self.assertEqual(out["pick"], "H")
        # Disagreement, matchup aligned, rest aligned: use B-FO.
        out = live_predict.pinned_matchup_rest_guard("A", "H", -0.5, 1.3, 1.8, 0.5)
        self.assertTrue(out["uses_b_fo"])
        # Disagreement, matchup aligned, rest opposes: keep Model B.
        out = live_predict.pinned_matchup_rest_guard("A", "H", -0.5, 1.3, 1.8, -0.5)
        self.assertFalse(out["uses_b_fo"])
        self.assertEqual(out["pick"], "A")
        # Disagreement, matchup below threshold: keep Model B.
        out = live_predict.pinned_matchup_rest_guard("A", "H", -0.5, 1.3, 1.4, 0.0)
        self.assertFalse(out["uses_b_fo"])
        # Disagreement, matchup sign opposes override: keep Model B.
        out = live_predict.pinned_matchup_rest_guard("A", "H", -0.5, 1.3, -1.8, 0.0)
        self.assertFalse(out["uses_b_fo"])

    def test_reproduction_artifact_matches_578_of_894(self):
        path = ROOT / "research" / "bfo-engine-1.0" / "logs" / "reproduction_results.json"
        self.assertTrue(path.exists())
        rep = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(rep["results"]["graded"], 894)
        self.assertEqual(rep["results"]["baseline_correct"], 568)
        self.assertEqual(rep["results"]["rule_correct"], 578)
        self.assertEqual(rep["results"]["delta_correct"], 10)
        self.assertEqual(rep["results"]["disagreements"], 60)
        self.assertEqual(rep["results"]["overrides_selected"], 40)
        self.assertTrue(rep["all_checks_passed"])

    def test_rehearsal_artifact_is_research_only_and_unplayed(self):
        path = ROOT / "research" / "bfo-engine-1.0" / "rehearsal" / "summary_week15.json"
        self.assertTrue(path.exists())
        reh = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(reh["game_count"], 16)
        self.assertTrue(reh["all_checks_passed"])
        self.assertIs(reh["audits"]["outcomes_read"], False)
        self.assertTrue(reh["audits"]["all_games_unplayed_in_source_cache"])
        self.assertEqual(reh["audits"]["timestamp_errors"], 0)
        self.assertEqual(reh["audits"]["forbidden_outcome_or_market_keys"], 0)
        self.assertEqual(reh["audits"]["causal_violations"], 0)
        for game in reh["games"]:
            self.assertEqual(set(game["signed_margins"]), {"model_b", "b_fo", "b_so"})
            self.assertTrue(game["picks"])
        csv_path = path.parent / reh["outputs"]["predictions_csv"]["path"]
        self.assertTrue(csv_path.exists())
        import csv
        with csv_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 16)
        for row in rows:
            self.assertTrue(row["game_id"])
            self.assertTrue(row["model_b_margin"])
            self.assertTrue(row["b_fo_margin"])
            self.assertTrue(row["b_so_margin"])
            self.assertEqual(len(row["factor_states"].split("|")), 13)
            self.assertTrue(row["history_evidence_ts"])
            self.assertTrue(row["weather_available_ts"])
            self.assertEqual(row["all_evidence_before_freeze"], "true")


if __name__ == "__main__":
    unittest.main()
