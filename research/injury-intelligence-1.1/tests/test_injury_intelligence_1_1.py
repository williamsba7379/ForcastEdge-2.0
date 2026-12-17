#!/usr/bin/env python3
"""Offline regression tests for ForecastEdge NFL Injury Intelligence 1.1.

Research only. NO BET. Tests read only local committed files.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import sys
import unittest
from pathlib import Path

PKG = Path(__file__).resolve().parents[1]
REPO = PKG.parents[1]
SCRIPTS = PKG / "scripts"
sys.path.insert(0, str(SCRIPTS))

from injury_triage import assess, assess_team_qbs  # noqa: E402
from qb_adjustment import existing_cqb_adjustment  # noqa: E402

DATA = PKG / "data"
LOGS = PKG / "logs"
INPUTS = PKG / "inputs"
FREEZE = "2026-12-16T16:00:00Z"
GAME_ID = "2026_15_JAX_HOU"
PROTECTED_HASHES = {
    "data/model-c-qb-shadow.json": "0190ca82574b834efa0c10510f205c85b41d9393b99a0280b7dff6f7343e3061",
    "data/model-c-automated-draft.json": "eaebc0f868da2402025860be45eb1bc492a4706dd19415cd7792f7c7634a87bf",
    "data/four-model-head-to-head/2026-week-8.json": "c2c048593834e48a98435242400ccd51531bdb4f1582975e3d18e4d090653d5c",
    "data/model-c-week7-2026.json": "e76040b4fa2967a40f5541f67903c3852c75a487d09b717ffeae69960b2f1520",
    "data/original-forecastedge-week6-2026.json": "3e3af84025f6ce5b099a17e2ed54f0b68caac16fb8b32ae5b0ec743b2baf910f",
}
STAGING_SOURCE_HASH = "3276c3639a82cb50aa593e04ce368d210a101458359dc22bd9b3dfb08625651d"
BFO_SOURCE_HASH = "0c23e8caa0b72fd333d655eda254fd41501f279fccd48d62f2159a863d907156"
FORBIDDEN = {
    "home_score", "away_score", "scoreHome", "scoreAway", "homeScore", "awayScore",
    "spread_line", "total_line", "winner", "result", "actual_margin",
    "home_moneyline", "away_moneyline", "home_spread_odds", "away_spread_odds",
}


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def find_forbidden(obj):
    found = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key in FORBIDDEN:
                found.append(key)
            found.extend(find_forbidden(value))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(find_forbidden(item))
    return found


class DatasetAuthenticityTests(unittest.TestCase):
    def test_four_seasons_and_required_stat_families(self):
        qb = load_csv(DATA / "qb_game_level_2023_2026.csv")
        team = load_csv(DATA / "team_game_level_2023_2026.csv")
        seasons = {int(r["season"]) for r in qb}
        self.assertEqual(seasons, {2023, 2024, 2025, 2026})
        self.assertEqual(len({r["game_id"] for r in team}), 1024)
        self.assertEqual(len(team), 2048)
        for field in ("attempts", "passing_yards", "passing_tds", "passing_interceptions",
                      "passing_epa", "sacks_suffered", "sack_yards_lost", "carries",
                      "rushing_yards", "rushing_tds", "rushing_epa", "opponent"):
            self.assertIn(field, qb[0])
        for field in ("team_off_points_rel", "opp_def_points_rel", "opp_def_pass_epa_rel",
                      "starter_pass_epa_shrunk", "starter_rush_epa_shrunk",
                      "starter_sack_rate_shrunk", "starter_team_changed"):
            self.assertIn(field, team[0])
        self.assertFalse(any(r["season"] == "2026" and int(r["week"]) >= 15 for r in team))
        self.assertEqual(max(int(r["week"]) for r in team if r["season"] == "2026"), 14)

    def test_team_changes_and_scenario_players_present(self):
        changes = load_csv(DATA / "qb_team_changes_2023_2026.csv")
        ewers_changes = [r for r in changes if r["player_name"] == "Quinn Ewers" and r["season"] == "2026"]
        self.assertEqual(len(ewers_changes), 1)
        self.assertEqual(ewers_changes[0]["changed_team"], "1")
        self.assertEqual(ewers_changes[0]["prior_season_teams"], "MIA")
        self.assertEqual(ewers_changes[0]["current_season_teams"], "JAX")
        qb = load_csv(DATA / "qb_game_level_2023_2026.csv")
        law = [r for r in qb if r["player_id"] == "00-0036971"]
        ew = [r for r in qb if r["player_id"] == "00-0040234"]
        self.assertGreaterEqual(len(law), 50)
        self.assertEqual(sum(int(r["attempts"]) for r in ew), 86)
        self.assertEqual(sum(int(r["sacks_suffered"]) for r in ew), 8)
        self.assertEqual({r["team"] for r in ew}, {"MIA", "JAX"})

    def test_timestamped_starter_evidence_and_sources(self):
        evidence = load_csv(DATA / "starter_evidence_2023_2026.csv")
        types = {r["evidence_type"] for r in evidence}
        self.assertIn("NFLVERSE_DEPTH_CHART_SNAPSHOT", types)
        self.assertIn("NFLVERSE_INJURY_REPORT", types)
        self.assertIn("ACTUAL_GAME_STARTER", types)
        depth = [r for r in evidence if r["timestamp_utc"] == "2026-12-16T07:01:10Z"
                 and r["team"] in ("JAX", "HOU") and r["evidence_type"] == "NFLVERSE_DEPTH_CHART_SNAPSHOT"]
        self.assertEqual(len(depth), 4)
        self.assertTrue(any(r["team"] == "JAX" and r["player_name"] == "Quinn Ewers" and r["qb_depth_rank"] == "2" for r in depth))
        sources = json.loads((DATA / "sources_manifest.json").read_text())
        self.assertEqual(len(sources["sources"]), 17)
        for entry in sources["sources"]:
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertTrue(entry["source_url"].startswith("https://github.com/nflverse/"))


class EvidenceAndTriageTests(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((DATA / "week15_official_evidence.json").read_text())
        self.events = self.doc["events"]

    def test_official_article_pre_freeze_and_texans_post_freeze(self):
        fetches = {f["url"]: f for f in self.doc["source_fetches"]}
        jag = next(v for k, v in fetches.items() if "jaguars.com" in k)
        tex = next(v for k, v in fetches.items() if "houstontexans.com" in k)
        self.assertEqual(jag["published"], "2026-12-16T14:53:26.153Z")
        self.assertTrue(jag["pre_freeze"])
        self.assertEqual(tex["published"], "2026-12-16T23:13:38.486Z")
        self.assertFalse(tex["pre_freeze"])
        self.assertFalse(self.doc["verified_pre_freeze_starter_confirmation"])
        depth = self.doc["starter_evidence"]
        self.assertEqual(len(depth), 4)
        self.assertTrue(any(r["team"] == "JAX" and r["player"] == "Trevor Lawrence" and r["qb_depth_rank"] == 1 for r in depth))
        self.assertTrue(any(r["team"] == "JAX" and r["player"] == "Quinn Ewers" and r["qb_depth_rank"] == 2 for r in depth))

    def test_lawrence_and_ewers_fail_closed_triage(self):
        law = assess(self.events, {"game": GAME_ID, "team": "JAX", "player": "Trevor Lawrence"}, FREEZE)
        ew = assess(self.events, {"game": GAME_ID, "team": "JAX", "player": "Quinn Ewers"}, FREEZE)
        team = assess_team_qbs(self.events, GAME_ID, "JAX", ["Trevor Lawrence", "Quinn Ewers"], FREEZE)
        self.assertEqual(law["status"], "UNCERTAIN")
        self.assertEqual(law["starter_status"], "UNCONFIRMED")
        self.assertEqual(law["rejected_late_count"], 1)
        self.assertEqual(len(law["evidence"]), 1)
        self.assertIsNone(law["points"])
        self.assertEqual(law["bet"], "NO BET")
        self.assertEqual(ew["status"], "MISSING")
        self.assertEqual(ew["starter_status"], "CONDITIONAL_ONLY")
        self.assertFalse(ew["official_starter_confirmed"])
        self.assertIsNone(ew["points"])
        self.assertEqual(ew["bet"], "NO BET")
        self.assertEqual(team["team_status"], "UNCERTAIN")
        self.assertFalse(team["official_starter_confirmed"])
        self.assertIsNone(team["points"])
        self.assertEqual(team["wager"], "NO BET")

    def test_cutoff_exact_and_filtering(self):
        base = {
            "game": GAME_ID, "team": "JAX", "player": "Test QB", "status": "out",
            "official": True, "source": "https://www.jaguars.com/news/test",
        }
        scope = {"game": GAME_ID, "team": "JAX", "player": "Test QB"}
        exact = {**base, "published": FREEZE}
        res = assess([exact], scope, FREEZE)
        self.assertEqual(res["status"], "MISSING")
        self.assertEqual(res["rejected_evidence"][0]["reason"], "PUBLISHED_AT_OR_AFTER_CUTOFF")
        late = {**base, "published": "2026-12-16T16:00:01Z"}
        self.assertEqual(assess([late], scope, FREEZE)["rejected_late_count"], 1)
        unofficial = {**base, "published": "2026-12-16T15:00:00Z", "official": False}
        self.assertEqual(assess([unofficial], scope, FREEZE)["rejected_evidence"][0]["reason"], "NOT_OFFICIAL")
        wrong_http = {**base, "published": "2026-12-16T15:00:00Z", "source": "http://example.com/x"}
        self.assertEqual(assess([wrong_http], scope, FREEZE)["rejected_evidence"][0]["reason"], "INVALID_SOURCE")
        bad_time = {**base, "published": "not-a-time"}
        self.assertEqual(assess([bad_time], scope, FREEZE)["rejected_evidence"][0]["reason"], "INVALID_TIMESTAMP")
        wrong_game = {**base, "game": "other", "published": "2026-12-16T15:00:00Z"}
        self.assertEqual(assess([wrong_game], scope, FREEZE)["status"], "MISSING")
        cleared = [
            {**base, "status": "concussion_protocol", "published": "2026-12-15T15:00:00Z"},
            {**base, "status": "cleared", "published": "2026-12-16T15:00:00Z"},
        ]
        res = assess(cleared, scope, FREEZE)
        self.assertEqual(res["status"], "HEALTHY_VERIFIED")
        self.assertTrue(res["review"])  # starter is still unconfirmed
        confirmed = cleared + [{**base, "status": "confirmed_starter", "published": "2026-12-16T15:30:00Z"}]
        res = assess(confirmed, scope, FREEZE)
        self.assertEqual(res["starter_status"], "CONFIRMED")
        self.assertFalse(res["review"])
        injured = assess([{**base, "published": "2026-12-16T15:00:00Z"}], scope, FREEZE)
        self.assertEqual(injured["status"], "INJURED")
        self.assertEqual(injured["points"], None)


class RegressionAndScenarioTests(unittest.TestCase):
    def test_chronological_backtest_and_small_sample_protection(self):
        bt = json.loads((LOGS / "03_backtest_results.json").read_text())
        self.assertEqual(bt["status"], "CHRONOLOGICAL_WALK_FORWARD_COMPLETE")
        self.assertTrue(bt["research_only"])
        self.assertEqual(bt["wager"], "NO BET")
        self.assertEqual(bt["coverage"]["out_of_sample_team_games"], 1504)
        self.assertEqual(bt["coverage"]["qb_change_team_game_events"], 203)
        self.assertEqual(bt["coverage"]["new_model_eligible_events"], 173)
        self.assertEqual(bt["coverage"]["existing_c_qb_eligible_events"], 82)
        self.assertEqual(bt["coverage"]["common_eligible_events"], 82)
        all_ev = bt["metrics"]["all_qb_change_events"]
        self.assertLess(all_ev["new_cross_team_adjustment"]["mae"], all_ev["base_context"]["mae"])
        self.assertLess(all_ev["new_cross_team_adjustment"]["mae"], all_ev["existing_c_qb"]["mae"])
        common = bt["metrics"]["common_eligible_events"]
        self.assertLess(common["new_cross_team_adjustment"]["mae"], common["existing_c_qb"]["mae"])
        self.assertLess(common["new_cross_team_adjustment"]["rmse"], common["existing_c_qb"]["rmse"])
        for season in bt["by_season"]:
            self.assertIn(season["season"], (2024, 2025, 2026))

    def test_final_coefficients_and_leakage_controls(self):
        coeff = json.loads((LOGS / "04_regression_coefficients.json").read_text())
        self.assertEqual(coeff["training_rows"], 2048)
        self.assertEqual(coeff["freeze_utc"], FREEZE)
        terms = {c["term"]: c["coefficient"] for c in coeff["new_model"]["coefficients"]}
        self.assertGreater(terms["starter_pass_epa_shrunk"], 0.0)
        self.assertGreater(terms["opp_def_points_rel"], 0.0)
        self.assertGreater(terms["home"], 0.0)
        self.assertLess(terms["starter_team_changed"], 0.0)
        self.assertEqual(coeff["small_sample_protection"]["minimum_prior_dropbacks_for_adjustment"], 24.0)
        self.assertEqual(coeff["small_sample_protection"]["max_abs_team_points"], 3.0)
        self.assertGreaterEqual(len(coeff["leakage_controls"]), 4)

    def test_lawrence_ewers_scenarios(self):
        sc = json.loads((LOGS / "05_scenarios_lawrence_ewers.json").read_text())
        self.assertEqual(sc["game_id"], GAME_ID)
        self.assertTrue(sc["research_only"])
        self.assertEqual(sc["wager"], "NO BET")
        law = sc["profiles"]["Trevor Lawrence"]
        ew = sc["profiles"]["Quinn Ewers"]
        self.assertEqual(law["prior_dropbacks"], 1925.0)
        self.assertEqual(law["same_team_attempts"], 1811.0)
        self.assertEqual(ew["prior_dropbacks"], 94.0)
        self.assertEqual(ew["prior_attempts"], 86.0)
        self.assertEqual(ew["same_team_attempts"], 3.0)
        self.assertEqual(ew["prior_teams"], ["JAX", "MIA"])
        self.assertEqual(ew["team_changed"], 1)
        self.assertEqual(law["team_changed"], 0)
        adj = sc["model_prediction_team_points_JAX"]["new_cross_team_adjustment_points"]
        self.assertTrue(adj["eligible"])
        self.assertEqual(adj["points"], -2.39)
        self.assertFalse(adj["capped"])
        self.assertEqual(sc["existing_c_qb_formula"]["eligible"], False)
        self.assertEqual(sc["existing_c_qb_formula"]["points"], 0.0)
        self.assertIn("Fewer than 80", sc["existing_c_qb_formula"]["reason"])
        s0, s1 = sc["scenarios"]
        self.assertEqual(s0["name"], "LAWRENCE_CLEARED_AND_STARTS")
        self.assertEqual(s0["new_cross_team_adjustment_points"], 0.0)
        self.assertEqual(s0["injury_triage_status_pre_freeze"], "UNCERTAIN")
        self.assertEqual(s1["name"], "LAWRENCE_NOT_CLEARED_EWERS_STARTS")
        self.assertEqual(s1["new_cross_team_adjustment_points"], -2.39)
        self.assertEqual(s1["starter_status_pre_freeze"], "CONDITIONAL_ONLY")
        self.assertEqual(s1["health_status_pre_freeze"], "MISSING")
        self.assertEqual(s1["wager"], "NO BET")
        self.assertIn("Lawrence_scenario_JAX_points", sc["model_prediction_team_points_JAX"])
        self.assertEqual(sc["injury_triage"]["official_starter_confirmed"], False)
        self.assertEqual(sc["injury_triage"]["Lawrence"]["rejected_late_count"], 1)
        for key in ("official_model_b_changed", "frozen_predictions_changed", "killa_b_changed"):
            self.assertFalse(sc["preserved"][key])
        self.assertTrue(sc["preserved"]["no_bet_preserved"])
        self.assertFalse(sc["preserved"]["production_deployed"])

    def test_existing_cqb_formula_helper(self):
        eligible = existing_cqb_adjustment(7.0, 100, 6.0, 100)
        self.assertTrue(eligible["eligible"])
        self.assertEqual(eligible["points"], -0.35)
        blocked = existing_cqb_adjustment(7.0, 100, 2.0, 3)
        self.assertFalse(blocked["eligible"])
        self.assertEqual(blocked["points"], 0.0)


class IntegrationAndPreservationTests(unittest.TestCase):
    def test_staging_integration_preserves_original_fields(self):
        source = json.loads((INPUTS / "staging_week15_source.json").read_text())
        integrated = json.loads((REPO / "data" / "nfl-draft-picks.json").read_text())
        self.assertEqual(file_sha(INPUTS / "staging_week15_source.json"), STAGING_SOURCE_HASH)
        self.assertEqual(len(source["games"]), 16)
        self.assertEqual(len(integrated["games"]), 16)
        for key, value in source.items():
            if key == "games":
                continue
            if key == "injuryTriage":
                continue
            self.assertEqual(integrated.get(key), value)
        for old, new in zip(source["games"], integrated["games"]):
            for key, value in old.items():
                self.assertEqual(new.get(key), value)
            self.assertEqual(new["rating"], "NO BET")
        jax = [g for g in integrated["games"] if "Jacksonville Jaguars" in (g["away"], g["home"])]
        self.assertEqual(len(jax), 1)
        tri = jax[0]["injuryTriage"]
        self.assertEqual(tri["status"], "UNCERTAIN")
        self.assertFalse(tri["officialStarterConfirmed"])
        self.assertIsNone(tri["points"])
        self.assertEqual(tri["wager"], "NO BET")
        self.assertEqual(tri["players"]["Trevor Lawrence"]["status"], "UNCERTAIN")
        self.assertEqual(tri["players"]["Quinn Ewers"]["starterStatus"], "CONDITIONAL_ONLY")
        self.assertEqual(integrated["injuryTriage"]["cutoffUtc"], FREEZE)

    def test_bfo_integration_preserves_other_games_and_inputs(self):
        source = json.loads((INPUTS / "bfo_week15_source.json").read_text())
        integrated = json.loads((INPUTS / "bfo_week15_integrated.json").read_text())
        self.assertEqual(file_sha(INPUTS / "bfo_week15_source.json"), BFO_SOURCE_HASH)
        self.assertEqual(len(source["games"]), 16)
        self.assertEqual(len(integrated["games"]), 16)
        self.assertEqual(find_forbidden(integrated), [])
        for old, new in zip(source["games"], integrated["games"]):
            if old["game_id"] != GAME_ID:
                self.assertEqual(old, new)
        original = next(g for g in source["games"] if g["game_id"] == GAME_ID)
        enriched = next(g for g in integrated["games"] if g["game_id"] == GAME_ID)
        ev = enriched["evidence_timestamps"]
        self.assertEqual(ev["max_injury_available_at_utc"], "2026-12-16T14:53:26.153Z")
        self.assertLess(ev["max_injury_available_at_utc"], FREEZE)
        self.assertEqual(enriched["injury_triage"]["status"], "UNCERTAIN")
        self.assertFalse(enriched["injury_triage"]["officialStarterConfirmed"])
        self.assertEqual(enriched["injury_triage"]["wager"], "NO BET")
        side = enriched["inputs"]["sides"]["JAX"]
        self.assertTrue(side["injury_evidence_timestamp_verified"])
        self.assertTrue(side["injury_status_provisional"])
        self.assertEqual(side["injury_mode"], "provisional")
        self.assertEqual(side["injury_rows_total"], 8)
        self.assertEqual(side["injury_rows_timestamp_verified"], 1)
        self.assertEqual(side["injury_rows_timestamp_missing"], 7)
        self.assertEqual(side["injury_rows_timestamp_late"], 0)
        self.assertEqual(side["injury_triage_verified_rows"][0]["practice_status"],
                         "Concussion protocol (no final game status)")
        self.assertEqual(side["qb"]["status"], "Concussion protocol (no final game status)")
        self.assertEqual(side["qb"]["status_source"], "practice_report_provisional")
        self.assertEqual(enriched["home"], original["home"])
        self.assertEqual(enriched["away"], original["away"])
        self.assertEqual(enriched["date"], original["date"])
        self.assertEqual(enriched["inputs"]["sides"]["HOU"], original["inputs"]["sides"]["HOU"])
        self.assertEqual(enriched["inputs"]["matchup"], original["inputs"]["matchup"])
        self.assertEqual(enriched["inputs"]["rest"], original["inputs"]["rest"])
        self.assertEqual(enriched["inputs"]["weather"], original["inputs"]["weather"])

    def test_integration_log_and_bfo_compat_log(self):
        log = json.loads((LOGS / "08_integration.json").read_text())
        self.assertEqual(log["status"], "INJURY_TRIAGE_INTEGRATED_INTO_STAGING_AND_BFO_INPUTS")
        self.assertEqual(log["triage"]["evidence_count"] if "evidence_count" in log["triage"] else 1, 1)
        self.assertEqual(log["triage"]["lawrence"]["rejected_late_count"], 1)
        self.assertEqual(log["triage"]["ewers"]["starter_status"], "CONDITIONAL_ONLY")
        self.assertTrue(log["staging"]["old_fields_preserved"])
        self.assertTrue(log["bfo"]["other_games_unchanged"])
        self.assertEqual(log["bfo"]["forbidden_keys"], [])
        self.assertEqual(log["staging"]["source_sha256"], STAGING_SOURCE_HASH)
        self.assertEqual(log["bfo"]["source_sha256"], BFO_SOURCE_HASH)
        compat = json.loads((LOGS / "10_bfo_engine_compat.json").read_text())
        self.assertEqual(compat["status"], "BFO_ENGINE_COMPATIBILITY_VERIFIED")
        self.assertEqual(compat["engine_status"], "RESEARCH_ONLY")
        self.assertEqual(compat["wager"], "NO BET")
        self.assertEqual(compat["source_games"], 16)
        self.assertEqual(compat["integrated_games"], 16)
        self.assertEqual(compat["pick_margin_total_adjustment_diffs"], 0)
        self.assertEqual(compat["source_sha256"], BFO_SOURCE_HASH)

    def test_protected_files_unchanged(self):
        for rel, expected in PROTECTED_HASHES.items():
            self.assertEqual(file_sha(REPO / rel), expected, rel)


if __name__ == "__main__":
    unittest.main()
