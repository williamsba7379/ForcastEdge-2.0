"""Tests for the Research 2.6 runnable entry point, exact Select 2.4 rule, and pin."""
from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = Path(__file__).resolve().parents[1]
for rel in ("scripts", "research/independent-audit", "research/selective-cohort-2.1",
            "research/causal-factor-attribution-2.3", "research/bfo-engine-1.0"):
    sys.path.insert(0, str(ROOT / rel))
sys.path.insert(0, str(PKG))

import audit_spec  # noqa: E402
import run_wednesday_bfo  # noqa: E402
import verify_select_2_4  # noqa: E402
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


class Research26EntryPointTests(unittest.TestCase):
    def test_calibration_pin_verified(self):
        meta = run_wednesday_bfo.verify_calibration()
        self.assertTrue(meta["verified"])
        self.assertEqual(meta["pin_sha256"], "e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11")
        self.assertEqual(meta["fit_rows"], 0)
        self.assertIs(meta["outcome_data_used_for_calibration"], False)

    def test_exact_select_2_4_rule_sha256(self):
        meta = run_wednesday_bfo.select_2_4_metadata()
        self.assertEqual(meta["sha256"], "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394")
        self.assertTrue(meta["preserved_unchanged"])

    def test_entry_point_runs_engine_and_select_2_4(self):
        out = run_wednesday_bfo.run_document({"games": [wednesday_fixture()]}, "wednesday_1100_et")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["status"] if "status" in out else "RESEARCH_ONLY", "RESEARCH_ONLY")
        self.assertEqual(out["wager"], "NO BET")
        self.assertTrue(out["calibration"]["verified"])
        self.assertTrue(out["select_2_4"]["preserved_unchanged"])
        game = out["games"][0]
        self.assertEqual(game["status"], "RESEARCH_ONLY")
        self.assertEqual(game["selected_status"], "RESEARCH_ONLY")
        self.assertTrue(game["select_2_4_agrees_with_engine_preview"])
        self.assertEqual(game["selected_winner"], game["research_selector"]["pick"])
        self.assertEqual(len(game["factor_contributions"]), 13)
        self.assertEqual(len(game["factor_evidence_states"]), 13)
        self.assertEqual(game["select_2_4"]["bet"], "NO BET")

    def test_entry_point_cli_writes_output_and_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "snapshots.json"
            dst = Path(tmp) / "out.json"
            src.write_text(json.dumps({"games": [wednesday_fixture()]}), encoding="utf-8")
            rc = run_wednesday_bfo.main(["--snapshots", str(src), "--out", str(dst)])
            self.assertEqual(rc, 0)
            payload = json.loads(dst.read_text(encoding="utf-8"))
            self.assertEqual(payload["count"], 1)
            self.assertEqual(payload["games"][0]["selected_status"], "RESEARCH_ONLY")

    def test_exact_select_2_4_replays_578_of_894(self):
        replay = verify_select_2_4.replay()
        self.assertTrue(replay["all_checks_passed"])
        self.assertEqual(replay["graded"], 894)
        self.assertEqual(replay["baseline_correct"], 568)
        self.assertEqual(replay["rule_correct"], 578)
        self.assertEqual(replay["delta_correct"], 10)
        self.assertEqual(replay["disagreements"], 60)
        self.assertEqual(replay["blocked"], 0)
        self.assertEqual(replay["overrides_selected"], 40)

    def test_selector_blocks_wrong_freeze(self):
        bad = wednesday_fixture()
        bad["evidence_timestamps"]["wednesday_freeze_utc"] = "2024-09-11T16:00:00Z"
        bad["evidence_timestamps"]["history_cutoff_utc"] = "2024-09-11T16:00:00Z"
        with self.assertRaises(ValueError):
            run_wednesday_bfo.run_document({"games": [bad]}, "wednesday_1100_et")


if __name__ == "__main__":
    unittest.main()
