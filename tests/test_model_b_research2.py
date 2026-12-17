#!/usr/bin/env python3
"""Regression tests for ForecastEdge Model B Research 2.0 (isolated research)."""
import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import model_b_research2 as m  # noqa: E402
import model_b_research2_prepare as prep  # noqa: E402


def prior_game(home, away, hs, aws, offset_hours=-100, season=2024, gid="p"):
    kick = dt.datetime(2024, 9, 1, tzinfo=dt.timezone.utc) + dt.timedelta(hours=offset_hours)
    return {"game_id": gid, "season": season, "week": 1,
            "date": kick.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "home": home, "away": away, "home_score": hs, "away_score": aws}


def base_pregame():
    priors = [
        prior_game("HOM", "X1", 24, 17, -100, 2024, "g1"),
        prior_game("HOM", "X2", 20, 17, -90, 2024, "g2"),
        prior_game("AWY", "X3", 17, 24, -80, 2024, "g3"),
        prior_game("AWY", "X4", 14, 17, -70, 2024, "g4"),
        prior_game("X1", "X2", 24, 20, -60, 2024, "g5"),
    ]
    return {
        "game_id": "2024_10_AWY_HOM", "season": 2024, "week": 10,
        "date": "2024-11-10T18:00:00Z", "home": "HOM", "away": "AWY", "roof": "outdoors",
        "prior_games": priors,
        "evidence_timestamps": {
            "target_kickoff_utc": "2024-11-10T18:00:00Z",
            "history_cutoff_utc": "2024-11-10T14:45:00Z",
            "latest_prior_kickoff_utc": "2024-11-08T18:00:00Z",
            "latest_prior_available_at_utc": "2024-11-08T21:15:00Z",
            "weather_valid_at_utc": "2024-11-10T18:00:00Z",
            "weather_available_at_utc": "2024-11-09T18:00:00Z",
            "weather_lead_time_hours": 24,
            "max_injury_available_at_utc": "2024-11-09T18:00:00Z",
            "all_evidence_before_cutoff": True,
        },
        "inputs": {
            "sides": {
                "HOM": {"qb_known": True, "qb": {"player_id": "qb1", "name": "Home QB", "status": None, "status_source": "final_game_status"},
                        "injury_report_present": True, "injury_evidence_timestamp_verified": True,
                        "injury_status_provisional": False,
                        "oline_known": True, "oline": [], "receivers_known": True, "receivers": [],
                        "def_disruption_z": 0.0},
                "AWY": {"qb_known": True, "qb": {"player_id": "qb2", "name": "Away QB", "status": None, "status_source": "final_game_status"},
                        "injury_report_present": True, "injury_evidence_timestamp_verified": True,
                        "injury_status_provisional": False,
                        "oline_known": True, "oline": [], "receivers_known": True, "receivers": [],
                        "def_disruption_z": 0.0},
            },
            "rest": {"home_days": 7, "away_days": 7},
            "weather": {"temp_f": 70, "wind_mph": 5, "precip_mm": 0},
            "matchup": {"home_pass_edge": 0.0, "home_rush_edge": 0.0},
        },
    }


class ModelBaselineAndCausalityTests(unittest.TestCase):
    def test_exact_model_b_control(self):
        pre = base_pregame()
        base = m.model_b_baseline(pre["prior_games"], "HOM", "AWY", pre["prior_games"])
        self.assertTrue(base["eligible"])
        self.assertAlmostEqual(base["home_metrics"]["pointDifferential"], 5.0)
        self.assertAlmostEqual(base["away_metrics"]["pointDifferential"], -5.0)
        self.assertAlmostEqual(base["home_edge"], 11.5)
        self.assertEqual(base["pick"], "HOM")

    def test_requires_two_prior_games_per_team(self):
        g = [prior_game("HOM", "X1", 24, 17), prior_game("HOM", "X2", 20, 17)]
        out = m.predict_research2({**base_pregame(), "prior_games": g})
        self.assertEqual(out["status"], "SKIPPED_INSUFFICIENT_HISTORY")

    def test_completion_buffer_excludes_in_progress(self):
        target = dt.datetime(2024, 11, 10, 18, 0, tzinfo=dt.timezone.utc)

        def with_date(gid, hours, season=2024):
            return {"game_id": gid, "season": season, "week": 10,
                    "date": (target + dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "home": "HOM", "away": gid, "home_score": 20, "away_score": 17}

        games = [with_date("safe", -30), with_date("inflight", -2), with_date("future", 1),
                 with_date("other_season", -100, 2023)]
        self.assertEqual(m.prior_game_ids(games, target, 2024), ["safe"])

    def test_b_fo_has_first_order_only_and_b_so_adds_increment(self):
        pre = base_pregame()
        pre["inputs"]["sides"]["HOM"]["qb"].update(status="Out", status_source="final_game_status")
        pre["inputs"]["sides"]["AWY"]["def_disruption_z"] = 1.0
        out = m.predict_research2(pre)
        # First-order: QB -3.0, defensive disruption -0.55. No second-order in B-FO.
        self.assertAlmostEqual(out["adjustments"]["first_order"]["qb_availability"], -3.0)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["defensive_disruption"], -0.55)
        self.assertAlmostEqual(out["adjustments"]["total_adjustment_fo"], -3.55)
        self.assertAlmostEqual(out["b_fo"]["predicted_margin"], 7.95)
        # B-SO adds a bounded fraction of the QB parent penalty: -3 * 0.12 * 1 = -0.36.
        self.assertAlmostEqual(out["adjustments"]["second_order"]["qb_x_opp_disruption"], -0.36)
        self.assertAlmostEqual(out["adjustments"]["second_order_total"], -0.36)
        self.assertAlmostEqual(out["adjustments"]["total_adjustment_so"], -3.91)
        self.assertAlmostEqual(out["b_so"]["predicted_margin"], 7.59)
        self.assertEqual(out["causal_audit"]["violations"], [])

    def test_second_order_is_zero_without_parents(self):
        out = m.predict_research2(base_pregame())
        self.assertEqual(out["adjustments"]["first_order_total"], 0.0)
        self.assertEqual(out["adjustments"]["second_order_total"], 0.0)
        self.assertEqual(out["b_fo"]["predicted_margin"], out["b_so"]["predicted_margin"])
        self.assertEqual(out["b_fo"]["pick"], out["b_so"]["pick"])

    def test_oline_pressure_interaction_is_fraction_of_parent(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["oline"] = [
            {"name": "OL1", "status": "Out", "status_source": "final_game_status"},
            {"name": "OL2", "status": "Out", "status_source": "final_game_status"},
        ]
        pre["inputs"]["sides"]["AWY"]["def_disruption_z"] = 1.0
        out = m.predict_research2(pre)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["oline_injuries"], -1.1)
        self.assertAlmostEqual(out["adjustments"]["second_order"]["oline_x_opp_disruption"], -0.495)
        self.assertAlmostEqual(out["adjustments"]["total_adjustment_fo"], -1.65)
        self.assertAlmostEqual(out["adjustments"]["total_adjustment_so"], -2.145)

    def test_receiver_backup_qb_interaction(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["qb"].update(status="Out", status_source="final_game_status")
        side["receivers"] = [{"name": "WR1", "status": "Out", "status_source": "final_game_status"}]
        out = m.predict_research2(pre)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["receivers"], -0.35)
        self.assertAlmostEqual(out["adjustments"]["second_order"]["receivers_x_qb"], -0.1995)

    def test_short_rest_oline_interaction(self):
        pre = base_pregame()
        pre["inputs"]["rest"] = {"home_days": 4, "away_days": 7}
        pre["inputs"]["sides"]["HOM"]["oline"] = [
            {"name": "OL1", "status": "Out", "status_source": "final_game_status"}]
        out = m.predict_research2(pre)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["oline_injuries"], -0.55)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["rest"], -0.66)
        self.assertAlmostEqual(out["adjustments"]["second_order"]["rest_x_oline"], -0.242)

    def test_identity_double_count_prevention(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["qb"].update(player_id="p1", name="Same Player", status="Out", status_source="final_game_status")
        side["oline"] = [{"player_id": "p1", "name": "Same Player", "status": "Out", "status_source": "final_game_status"}]
        side["receivers"] = [{"player_id": "p1", "name": "Same Player", "status": "Out", "status_source": "final_game_status"}]
        out = m.predict_research2(pre)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["qb_availability"], -3.0)
        self.assertEqual(out["adjustments"]["first_order"]["oline_injuries"], 0.0)
        self.assertEqual(out["adjustments"]["first_order"]["receivers"], 0.0)
        self.assertEqual(out["team_evidence"]["home"]["availability"]["oline_injured"], [])
        self.assertEqual(out["team_evidence"]["home"]["availability"]["receivers_out"], [])

    def test_unverified_injury_evidence_fails_closed(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["injury_evidence_timestamp_verified"] = False
        side["qb"].update(status="Out", status_source="final_game_status")
        side["oline"] = [{"name": "OL1", "status": "Out", "status_source": "final_game_status"}]
        out = m.predict_research2(pre)
        self.assertEqual(out["adjustments"]["first_order"]["qb_availability"], 0.0)
        self.assertEqual(out["adjustments"]["first_order"]["oline_injuries"], 0.0)
        self.assertIn("HOM:injury_timestamp_unavailable", out["missing"])
        # A listed-starter change is never admitted as timestamped evidence.
        self.assertEqual(m.availability_weight("Out", "listed_game_starter_change"), 0.0)

    def test_provisional_practice_weight(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["injury_status_provisional"] = True
        side["qb"].update(status="Did Not Participate In Practice", status_source="practice_report_provisional")
        side["oline"] = [{"name": f"OL{i}", "status": "Did Not Participate In Practice",
                          "status_source": "practice_report_provisional"} for i in range(5)]
        side["receivers"] = [{"name": f"WR{i}", "status": "Did Not Participate In Practice",
                              "status_source": "practice_report_provisional"} for i in range(5)]
        out = m.predict_research2(pre)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["qb_availability"], -1.5)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["oline_injuries"], -0.825)
        self.assertAlmostEqual(out["adjustments"]["first_order"]["receivers"], -0.525)
        self.assertIn("HOM:injury_final_status_pending_practice_used", out["missing"])

    def test_missing_data_zero_adjustment_and_flags(self):
        pre = base_pregame()
        pre["inputs"]["weather"] = None
        pre["inputs"]["rest"] = {"home_days": None, "away_days": None}
        pre["inputs"]["matchup"] = {"home_pass_edge": None, "home_rush_edge": None}
        pre["inputs"]["sides"]["HOM"]["def_disruption_z"] = None
        pre["inputs"]["sides"]["AWY"]["qb_known"] = False
        out = m.predict_research2(pre)
        self.assertEqual(out["adjustments"]["total_adjustment_fo"], 0.0)
        self.assertEqual(out["adjustments"]["total_adjustment_so"], 0.0)
        for flag in ("weather_forecast_missing", "rest_missing", "matchup_missing",
                     "HOM:defensive_disruption_missing", "AWY:qb_primary_unknown"):
            self.assertIn(flag, out["missing"])
        self.assertEqual(out["baseline"]["pick"], out["b_fo"]["pick"])

    def test_indoor_weather_controlled(self):
        pre = base_pregame()
        pre["roof"] = "dome"
        pre["inputs"]["weather"] = {"temp_f": 20, "wind_mph": 30, "precip_mm": 5}
        out = m.predict_research2(pre)
        self.assertEqual(out["b_fo"]["weather_total_penalty"], 0.0)
        self.assertNotIn("weather_forecast_missing", out["missing"])
        self.assertEqual(out["b_so"]["wind_mph"], 0.0)

    def test_weather_total_first_order_and_wind_pass_second_order(self):
        pre = base_pregame()
        pre["inputs"]["weather"] = {"temp_f": 30, "wind_mph": 20, "precip_mm": 2}
        pre["inputs"]["matchup"] = {"home_pass_edge": 0.5, "home_rush_edge": 0.0}
        out = m.predict_research2(pre)
        # 0.15*10 + 0.06*2 + 0.20*1.5 = 1.92
        self.assertAlmostEqual(out["b_fo"]["weather_total_penalty"], 1.92)
        self.assertAlmostEqual(out["baseline"]["predicted_total"] - out["b_fo"]["predicted_total"], 1.92)
        # pass matchup 1.0; wind factor 1 - 0.04*10 = 0.6; B-SO margin increment -0.4.
        self.assertAlmostEqual(out["adjustments"]["first_order"]["matchup"], 1.0)
        self.assertAlmostEqual(out["adjustments"]["second_order"]["weather_x_pass_matchup"], -0.4)
        self.assertAlmostEqual(out["b_so"]["predicted_margin"] - out["b_fo"]["predicted_margin"], -0.4)

    def test_caps(self):
        pre = base_pregame()
        side = pre["inputs"]["sides"]["HOM"]
        side["qb"].update(status="Out", status_source="final_game_status")
        side["oline"] = [{"name": f"OL{i}", "status": "Out", "status_source": "final_game_status"} for i in range(5)]
        side["receivers"] = [{"name": f"WR{i}", "status": "Out", "status_source": "final_game_status"} for i in range(5)]
        pre["inputs"]["sides"]["AWY"]["def_disruption_z"] = 2.0
        pre["inputs"]["matchup"] = {"home_pass_edge": -10.0, "home_rush_edge": -10.0}
        pre["inputs"]["rest"] = {"home_days": 2, "away_days": 14}
        out = m.predict_research2(pre)
        self.assertLessEqual(abs(out["adjustments"]["first_order_total"]), 7.0 + 1e-9)
        self.assertLessEqual(abs(out["adjustments"]["second_order_total"]), 1.5 + 1e-9)
        self.assertLessEqual(abs(out["adjustments"]["total_adjustment_so"]), 8.5 + 1e-9)
        self.assertAlmostEqual(abs(out["adjustments"]["first_order_total"]), 7.0)
        self.assertEqual(out["causal_audit"]["violations"], [])


class EvidenceAndProvenanceTests(unittest.TestCase):
    def test_evidence_validation_rejects_future_injury_or_weather(self):
        pre = base_pregame()
        mutated = copy.deepcopy(pre)
        mutated["evidence_timestamps"]["max_injury_available_at_utc"] = "2024-11-10T18:00:00Z"
        with self.assertRaises(ValueError):
            m.predict_research2(mutated)
        mutated = copy.deepcopy(pre)
        mutated["evidence_timestamps"]["weather_available_at_utc"] = "2024-11-10T18:00:00Z"
        with self.assertRaises(ValueError):
            m.predict_research2(mutated)
        mutated = copy.deepcopy(pre)
        mutated["evidence_timestamps"]["latest_prior_kickoff_utc"] = "2024-11-10T15:00:00Z"
        with self.assertRaises(ValueError):
            m.predict_research2(mutated)
        mutated = copy.deepcopy(pre)
        mutated["evidence_timestamps"]["all_evidence_before_cutoff"] = False
        with self.assertRaises(ValueError):
            m.predict_research2(mutated)

    def test_outcome_fields_do_not_change_prediction(self):
        pre = base_pregame()
        first = m.predict_research2(pre)
        mutated = copy.deepcopy(pre)
        mutated["home_score"] = 999
        mutated["away_score"] = -5
        mutated["winner"] = "AWY"
        mutated["inputs"]["outcome"] = {"home_score": 999, "away_score": -5}
        second = m.predict_research2(mutated)
        self.assertEqual(first, second)

    def test_timestamp_filter_for_injury_rows(self):
        kick = dt.datetime(2024, 11, 10, 18, 0, tzinfo=dt.timezone.utc)
        rows = [
            {"full_name": "Early", "date_modified": "2024-11-09T18:00:00Z"},
            {"full_name": "Late", "date_modified": "2024-11-10T18:00:00Z"},
            {"full_name": "Missing", "date_modified": ""},
        ]
        verified, missing, late = prep.split_timestamp_verified_injuries(rows, kick)
        self.assertEqual([r["full_name"] for r in verified], ["Early"])
        self.assertEqual(missing, 1)
        self.assertEqual(late, 1)

    def test_prepare_injury_matching(self):
        final_rows = [{"report_status": "Out", "practice_status": "Full Participation in Practice",
                       "gsis_id": "x", "full_name": "Test Player"}]
        self.assertEqual(prep._injury_mode(final_rows), "final")
        self.assertEqual(prep._status_for_player(final_rows, "x", "Test Player", "final")[0], "Out")
        practice_rows = [{"report_status": "", "practice_status": "Did Not Participate In Practice",
                          "gsis_id": "x", "full_name": "Test Player"}]
        self.assertEqual(prep._injury_mode(practice_rows), "provisional")
        status, source, _ = prep._status_for_player(practice_rows, "x", "Test Player", "provisional")
        self.assertEqual(status, "Did Not Participate In Practice")
        self.assertEqual(source, "practice_report_provisional")
        self.assertEqual(prep._injury_mode([]), None)
        self.assertEqual(prep.norm_name("D'Andre Swift"), "dandre swift")

    def test_calibration_pin_and_causal_graph(self):
        self.assertEqual(m.validate_causal_graph(), [])
        self.assertEqual(m.CALIBRATION_PIN_SHA256, m.calibration_sha256())
        self.assertEqual(m.CALIBRATION_ID, "forecastedge-model-b-research2-prespecified-v1")


class EvaluationTests(unittest.TestCase):
    def _records(self):
        outcomes = {
            "g1": {"home_score": 24, "away_score": 20, "spread_line": "3"},   # close? margin 4
            "g2": {"home_score": 21, "away_score": 20, "spread_line": "3"},   # close, home favorite wins
            "g3": {"home_score": 20, "away_score": 21, "spread_line": "3"},   # close, upset by away
            "g4": {"home_score": 31, "away_score": 10, "spread_line": "-3"},  # upset by home
            "g5": {"home_score": 14, "away_score": 14, "spread_line": "0"},   # tie excluded
        }
        records = [
            {"game_id": "g1", "season": 2024, "week": 1, "home": "H", "away": "A", "status": "PREDICTED",
             "baseline": {"pick": "H", "predicted_margin": 4, "predicted_home_score": 24, "predicted_away_score": 20},
             "b_fo": {"pick": "H", "predicted_margin": 2, "predicted_home_score": 24, "predicted_away_score": 22},
             "b_so": {"pick": "H", "predicted_margin": 3, "predicted_home_score": 24, "predicted_away_score": 21}},
            {"game_id": "g2", "season": 2024, "week": 2, "home": "H", "away": "A", "status": "PREDICTED",
             "baseline": {"pick": "A", "predicted_margin": -1, "predicted_home_score": 20, "predicted_away_score": 21},
             "b_fo": {"pick": "H", "predicted_margin": 1, "predicted_home_score": 21, "predicted_away_score": 20},
             "b_so": {"pick": "H", "predicted_margin": 1, "predicted_home_score": 21, "predicted_away_score": 20}},
            {"game_id": "g3", "season": 2024, "week": 3, "home": "H", "away": "A", "status": "PREDICTED",
             "baseline": {"pick": "A", "predicted_margin": -1, "predicted_home_score": 21, "predicted_away_score": 22},
             "b_fo": {"pick": "H", "predicted_margin": 2, "predicted_home_score": 22, "predicted_away_score": 20},
             "b_so": {"pick": "A", "predicted_margin": -2, "predicted_home_score": 20, "predicted_away_score": 22}},
            {"game_id": "g4", "season": 2025, "week": 4, "home": "H", "away": "A", "status": "PREDICTED",
             "baseline": {"pick": "A", "predicted_margin": -4, "predicted_home_score": 20, "predicted_away_score": 24},
             "b_fo": {"pick": "H", "predicted_margin": 2, "predicted_home_score": 22, "predicted_away_score": 20},
             "b_so": {"pick": "H", "predicted_margin": 2, "predicted_home_score": 22, "predicted_away_score": 20}},
            {"game_id": "g5", "season": 2025, "week": 5, "home": "H", "away": "A", "status": "PREDICTED",
             "baseline": {"pick": "H", "predicted_margin": 4, "predicted_home_score": 24, "predicted_away_score": 20},
             "b_fo": {"pick": "H", "predicted_margin": 4, "predicted_home_score": 24, "predicted_away_score": 20},
             "b_so": {"pick": "H", "predicted_margin": 4, "predicted_home_score": 24, "predicted_away_score": 20}},
        ]
        return records, outcomes

    def test_three_model_metrics_and_significance(self):
        records, outcomes = self._records()
        summary, rows = m.evaluate(records, outcomes)
        self.assertEqual(summary["sample_sizes"]["graded_games"], 4)
        self.assertEqual(summary["models"]["baseline"]["correct"], 2)
        self.assertEqual(summary["models"]["b_fo"]["correct"], 3)
        self.assertEqual(summary["models"]["b_so"]["correct"], 4)
        self.assertEqual(summary["close_games_primary_le_3"]["n"], 2)
        self.assertEqual(summary["close_games_primary_le_3"]["baseline"]["correct"], 1)
        self.assertEqual(summary["close_games_primary_le_3"]["b_fo"]["correct"], 1)
        self.assertEqual(summary["close_games_primary_le_3"]["b_so"]["correct"], 2)
        self.assertEqual(summary["upset_games_market_underdog_won"]["n"], 2)
        self.assertEqual(summary["upset_games_market_underdog_won"]["baseline"]["correct"], 1)
        self.assertEqual(summary["upset_games_market_underdog_won"]["b_so"]["correct"], 2)
        pair = summary["pairwise_comparisons"]["b_so_minus_baseline"]
        self.assertEqual(pair["disagreements"]["total"], 2)
        self.assertEqual(pair["disagreements"]["baseline"]["correct"], 0)
        self.assertEqual(pair["disagreements"]["b_so"]["correct"], 2)
        self.assertIsNotNone(pair["accuracy_diff_pp_bootstrap_ci95"])
        self.assertIsNotNone(pair["mcnemar_exact_p_two_sided"])
        self.assertIsNotNone(summary["models"]["baseline"]["accuracy_ci95_pct"])
        self.assertEqual(set(rows), {"baseline", "b_fo", "b_so"})
        self.assertEqual(len({len(v) for v in rows.values()}), 1)

    def test_mcnemar_and_wilson(self):
        self.assertAlmostEqual(m.mcnemar_exact(10, 2), 0.038574, places=6)
        self.assertEqual(m.mcnemar_exact(0, 0), 1.0)
        self.assertEqual(m.wilson_interval(0, 0), None)
        lo, hi = m.wilson_interval(50, 100)
        self.assertLess(lo, 50)
        self.assertGreater(hi, 50)


if __name__ == "__main__":
    unittest.main(verbosity=2)
