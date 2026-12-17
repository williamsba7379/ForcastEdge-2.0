"""Predictor, timestamp leakage, failure-closure, and causal tests."""
import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = ROOT / "research" / "independent-audit"
sys.path.insert(0, str(AUDIT_DIR))

from audit_causal import audit_causal_and_failclosed  # noqa: E402
from audit_core import mcnemar_exact, wilson_interval  # noqa: E402
from audit_evidence import (  # noqa: E402
    audit_pregame_leakage, audit_timestamps, find_forbidden_keys,
    verify_player_bucket_exclusivity,
)
from audit_fixture import synthetic_pregame  # noqa: E402
from audit_predict import predict_three_models  # noqa: E402


class PredictorAndAuditTests(unittest.TestCase):
    def test_predictor_baseline_and_causal_audit(self):
        out = predict_three_models(synthetic_pregame())
        self.assertEqual(out["status"], "PREDICTED")
        self.assertEqual(out["baseline"]["pick"], "H")
        self.assertEqual(out["baseline"]["predicted_margin"], 11.5)
        self.assertNotEqual(out["b_fo"]["predicted_margin"], out["baseline"]["predicted_margin"])
        self.assertEqual(out["causal_audit"]["violations"], [])
        self.assertEqual(out["adjustments"]["second_order"]["qb_x_opp_disruption"], 0.0)

    def test_future_weather_rejected(self):
        bad = synthetic_pregame()
        bad["evidence_timestamps"]["weather_available_at_utc"] = "2024-09-15T20:15:00Z"
        with self.assertRaises(ValueError):
            predict_three_models(bad)

    def test_unverified_injury_fails_closed(self):
        rec = synthetic_pregame()
        rec["inputs"]["sides"]["H"]["injury_evidence_timestamp_verified"] = False
        out = predict_three_models(rec)
        self.assertEqual(out["team_evidence"]["home"]["availability"]["qb_penalty"], 0.0)
        self.assertEqual(out["team_evidence"]["home"]["availability"]["oline_penalty"], 0.0)
        self.assertEqual(out["adjustments"]["first_order"]["qb_availability"], 0.0)

    def test_duplicate_player_not_double_counted(self):
        rec = synthetic_pregame()
        rec["inputs"]["sides"]["H"]["oline"] = [
            {"player_id": "qb1", "name": "QB H", "status": "Out", "status_source": "final_game_status"}
        ]
        out = predict_three_models(rec)
        self.assertLess(out["team_evidence"]["home"]["availability"]["qb_penalty"], 0.0)
        self.assertEqual(out["team_evidence"]["home"]["availability"]["oline_penalty"], 0.0)

    def test_leakage_scanner_and_missing(self):
        clean = synthetic_pregame()
        self.assertEqual(find_forbidden_keys(clean), [])
        dirty = copy.deepcopy(clean)
        dirty["inputs"]["hidden"] = {"home_score": 24}
        self.assertEqual(find_forbidden_keys(dirty), ["home_score"])
        self.assertEqual(audit_pregame_leakage([dirty])["forbidden_outcome_or_market_keys"], 1)

    def test_timestamp_audit_reports_errors(self):
        good = synthetic_pregame()
        audit = audit_timestamps([good])
        self.assertEqual(audit["timestamp_error_count"], 0)
        bad = copy.deepcopy(good)
        bad["evidence_timestamps"]["weather_available_at_utc"] = "2024-09-15T20:15:00Z"
        self.assertGreater(audit_timestamps([bad])["timestamp_error_count"], 0)

    def test_causal_audit_flags_forced_parent_violation(self):
        out = predict_three_models(synthetic_pregame())
        out["team_evidence"]["away"]["defensive_disruption_z"] = 0.0
        out["adjustments"]["second_order"]["qb_x_opp_disruption"] = 0.25
        report = audit_causal_and_failclosed([out])
        self.assertGreater(report["causal_parent_violation_count"], 0)

    def test_bucket_overlap_detected(self):
        rec = synthetic_pregame()
        rec["inputs"]["sides"]["H"]["oline"] = [{"player_id": "qb1", "name": "QB H"}]
        report = verify_player_bucket_exclusivity([rec])
        self.assertEqual(report["cross_bucket_overlaps"], 1)

    def test_wilson_and_mcnemar(self):
        ci = wilson_interval(50, 100)
        self.assertLess(ci[0], 50)
        self.assertGreater(ci[1], 50)
        self.assertEqual(mcnemar_exact(0, 0), 1.0)
        self.assertAlmostEqual(mcnemar_exact(1, 1), 1.0)
        self.assertLess(mcnemar_exact(10, 0), 0.01)


if __name__ == "__main__":
    unittest.main()
