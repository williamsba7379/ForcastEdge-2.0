import hashlib
import unittest

from .evidence import canonical_rows, load_feature_file, stress_verified, verified_signal
from .repairs import ROOT, correct_rest, evidence_status, read_dict, repair_qb


class RepairTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = read_dict(ROOT.parent / "ats3/inputs.csv", "game")
        cls.monday = read_dict(ROOT / "monday.csv", "game")
        cls.locked_hash = {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in ("manifest.csv", "monday.csv", "pregame.csv")
        }

    def test_rest_repair_counts_and_values(self):
        rows, summary = correct_rest(self.inputs)
        self.assertEqual(summary["changed_games"], 18)
        self.assertEqual(summary["changed_team_game_pairs"], 29)
        self.assertEqual(summary["changed_weeks"], ["2023_15", "2024_16", "2024_17", "2024_18"])
        by = {r["game"]: r for r in rows}
        self.assertEqual((by["2023_15_ATL_CAR"]["new_hr"], by["2023_15_ATL_CAR"]["new_ar"]), (7, 7))
        self.assertEqual((by["2024_16_CLE_CIN"]["new_hr"], by["2024_16_CLE_CIN"]["new_ar"]), (7, 7))

    def test_qb_repair(self):
        rows, summary = repair_qb(self.inputs, self.monday)
        self.assertEqual(summary["both_missing_games"], 31)
        self.assertEqual(summary["both_snapshots_missing_slots"], 62)
        self.assertEqual(summary["still_missing_slots"], 62)
        self.assertEqual(summary["monday_late_both_present_differ_slots"], 40)
        self.assertEqual(summary["monday_late_differ_games"], 39)
        self.assertEqual(summary["fallback_from_monday_slots"], 0)
        self.assertEqual(summary["continuity_changed_slots"], 5)
        self.assertEqual(summary["prior_blank_current_present_slots"], 62)
        self.assertEqual(len(rows), summary["continuity_changed_slots"])
        self.assertTrue(all(r["old_changed"] != r["repaired_changed"] for r in rows))

    def test_locked_files_untouched(self):
        for name, digest in self.locked_hash.items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)

    def test_evidence_status(self):
        status = evidence_status()
        for key in ("defensive_disruption", "offensive_line_availability", "historical_weather",
                    "true_market_open_close", "qb_official_availability"):
            self.assertIn(key, status["unavailable_or_unverified"])
        self.assertIn("verified_signal", status["fixed_team_list_pilots"])

    def test_evidence_file_cutoff_and_hash(self):
        import json
        import tempfile
        from pathlib import Path
        rows = [{"game": "2027_01_AAA_BBB", "feature": "home_advantage", "value": 1.0}]
        payload = {
            "provenance": {
                "captured_at": "2027-09-08T12:00:00Z",
                "source_uri": "https://example.invalid/synthetic",
                "content_sha256": hashlib.sha256(canonical_rows(rows)).hexdigest(),
            },
            "rows": rows,
        }
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "features.json"
            path.write_text(json.dumps(payload))
            self.assertEqual(verified_signal("2027_01_AAA_BBB", "home_advantage", "2027-09-10T15:00:00Z", [path]), 1.0)
            with self.assertRaises(ValueError):
                load_feature_file(path, "2027-09-08T11:59:59Z")
            bad = dict(payload, provenance=dict(payload["provenance"], content_sha256="0" * 64))
            path.write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                load_feature_file(path, "2027-09-10T15:00:00Z")
            self.assertIsNone(verified_signal("2027_01_AAA_BBB", "home_advantage", "2027-09-10T15:00:00Z", []))
            self.assertIsNone(stress_verified("2027_01_AAA_BBB", 0.55, "2027-09-10T15:00:00Z", []))
