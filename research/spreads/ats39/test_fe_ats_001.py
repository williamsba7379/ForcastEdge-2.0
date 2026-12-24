"""FE-ATS-001 regression tests for the 515-row breakdown and pin separation."""
import tempfile
import unittest
from pathlib import Path

from ats39.fe_ats_001 import analyze_player_515, verify_pin_separation

PACKAGE = Path(__file__).resolve().parent
RAW = PACKAGE / "data" / "raw_stats"


class FeAts001Tests(unittest.TestCase):
    def test_515_breakdown_and_required_qb_inputs(self):
        report = analyze_player_515(RAW)
        self.assertEqual(report["total_flagged_rows"], 515)
        self.assertEqual(report["by_field"],
                         {"missing_passing_epa": 132, "missing_rushing_epa": 383})
        self.assertEqual(report["by_action_status"],
                         {"action_row": 513, "no_action_row": 2})
        self.assertEqual(report["by_season"]["2022"]["rows"], 96)
        self.assertEqual(report["by_season"]["2023"]["rows"], 107)
        self.assertEqual(report["by_season"]["2024"]["rows"], 117)
        self.assertEqual(report["by_season"]["2025"]["rows"], 117)
        self.assertEqual(report["by_season"]["2026"]["rows"], 78)
        self.assertEqual(report["by_season"]["2026"]["teams"], 27)
        self.assertTrue(report["required_quarterback_inputs_affected"])
        self.assertTrue(report["season_2026"]["quarterback_rows_are_action_rows"])
        self.assertEqual(len(report["rows"]), 515)
        self.assertTrue(all("passing_epa" in r["fields"][0] or
                            "rushing_epa" in r["fields"][0]
                            for r in report["rows"]))

    def test_separate_staging_keeps_pins_valid(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = verify_pin_separation(tmp)
        self.assertTrue(report["fresh_dir_is_separate"])
        self.assertTrue(report["manifest_unchanged"])
        self.assertEqual(report["pin_verification_before"]["checked"], 36)
        self.assertEqual(report["pin_verification_after"]["checked"], 36)
        self.assertTrue(report["pin_verification_before"]["all_ok"])
        self.assertTrue(report["pin_verification_after"]["all_ok"])
        self.assertTrue(report["separate_staging_without_pin_invalidation"])


if __name__ == "__main__":
    unittest.main()
