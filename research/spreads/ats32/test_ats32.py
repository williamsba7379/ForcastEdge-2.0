"""Regression tests for ATS 3.2 features, leak protection and replay."""
import csv
import gzip
import hashlib
import json
import math
import unittest
from pathlib import Path

from ats31.models import build as build_base
from ats3.report import grade, stats
from ats32 import build_features as bf
from ats32 import models
from ats32.fetch_sources import verify_file

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
LOCKED_SHA = {
    "ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
    "ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ATS32Tests(unittest.TestCase):
    def test_locked_ats31_unchanged(self):
        for rel, expected in LOCKED_SHA.items():
            self.assertEqual(sha(SPREADS / rel), expected, rel)
        manifest = json.loads((ROOT / "source_manifest.json").read_text())
        self.assertEqual(manifest["base_repair_commit"],
                         "6334a525d74846ee421fa4037ccc26ca4dcad85e")

    def test_features_cutoffs_and_coverage(self):
        with (ROOT / "features.csv").open(newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 1024)
        self.assertEqual(sum(1 for r in rows if int(r["season"]) >= 2024), 752)
        self.assertFalse(any(r["season"] == "2027" for r in rows))
        ok = [r for r in rows if r["weather_status"] == "ok"]
        self.assertEqual(len(ok), 732)
        self.assertTrue(all(int(r["season"]) >= 2024 for r in ok))
        self.assertTrue(all(r["location"] != "Neutral" for r in ok))
        self.assertEqual(sum(1 for r in rows if r["season"] != "2023" and r["location"] == "Neutral"),
                         20)
        from datetime import datetime
        for r in rows:
            freeze = datetime.fromisoformat(r["freeze_utc"].replace("Z", "+00:00"))
            kick = datetime.fromisoformat(r["kick_utc"].replace("Z", "+00:00"))
            self.assertLess(freeze, kick, r["game"])
            if r["weather_status"] == "ok":
                issue = datetime.fromisoformat(r["weather_issue_utc"].replace("Z", "+00:00"))
                lead = int(r["weather_lead"])
                self.assertTrue(1 <= lead <= 7, r["game"])
                self.assertLessEqual(issue, freeze, r["game"])
        diag = json.loads((ROOT / "injury_diagnostic.json").read_text())
        self.assertEqual(diag["date_modified_seasons"], [2023, 2024])
        self.assertEqual(diag["missing_timestamp_seasons"], [2025, 2026])

    def test_no_future_stats_leakage(self):
        v1 = dict(off_sack_rate=0.1)
        v2 = dict(off_sack_rate=0.2)
        per = {"AAA": [(2023, 1, v1), (2023, 2, v1), (2025, 3, v2)]}
        r = bf.team_prior(per, "AAA", 2023, 2)
        self.assertEqual(r, [(2023, 1, v1)])
        r = bf.team_prior(per, "AAA", 2025, 3)
        self.assertEqual([x[1] for x in r], [1, 2])
        qper = {"QB": [(2023, 1, dict(attempts=30, pass_epa=0.1, comp=0.6,
                                     sack_rate=0.05, int_rate=0.01, rush_epa=0.1)),
                       (2023, 2, dict(attempts=30, pass_epa=0.9, comp=0.9,
                                     sack_rate=0.5, int_rate=0.5, rush_epa=0.9)),
                       (2024, 1, dict(attempts=30, pass_epa=0.2, comp=0.6,
                                     sack_rate=0.05, int_rate=0.01, rush_epa=0.1))]}
        q = bf.qb_prior(qper, "QB", 2024, 1)
        self.assertAlmostEqual(q["pass_epa"], 0.5)
        self.assertEqual(q["games"], 2)
        q2 = bf.qb_prior(qper, "QB", 2023, 2)
        self.assertAlmostEqual(q2["pass_epa"], 0.1)
        self.assertEqual(q2["games"], 1)

    def test_weather_archive_rule(self):
        with gzip.open(ROOT / "weather_raw.jsonl.gz", "rt") as f:
            rows = [json.loads(x) for x in f if x.strip()]
        self.assertEqual(len(rows), 732)
        self.assertTrue(all(x["status"] == "ok" for x in rows))
        self.assertTrue(all(1 <= int(x["lead"]) <= 7 for x in rows))
        self.assertTrue(all("temperature_2m_previous_day" in x["url"] for x in rows))

    def test_replay_benchmark_and_counts(self):
        data = build_base()
        feats = models.load_features()
        decisions = list(models.replay(data, feats))
        self.assertEqual(len(decisions), 752 * len(models.MODELS) * 2)
        self.assertTrue(all(d["status"] == "NO BET" for d in decisions))
        by = {(d["model"], d["mode"], d["game"]): d for d in decisions}
        lookup = {r["game"]: r for r in data}
        movement_full = [grade(by["movement", "full", g], lookup[g]) for g in lookup
                         if g[:4] in ("2024", "2025", "2026")]
        movement_select = [grade(by["movement", "select", g], lookup[g]) for g in lookup
                           if g[:4] in ("2024", "2025", "2026")]
        sf = stats(movement_full)
        ss = stats(movement_select)
        self.assertEqual((sf["picks"], sf["W"], sf["L"], sf["push"]), (749, 363, 370, 16))
        self.assertAlmostEqual(sf["units"], -41.678, places=3)
        self.assertAlmostEqual(sf["brier"], 0.248995, places=6)
        self.assertEqual((ss["picks"], ss["W"], ss["L"], ss["push"]), (123, 70, 52, 1))
        self.assertAlmostEqual(ss["units"], 10.885, places=3)
        self.assertAlmostEqual(ss["brier"], 0.243329, places=6)
        # Weather models require verified forecasts; 2024 training has none. Neutral sites have no forecast.
        for model in ("market_weather", "market_verified_weather"):
            self.assertTrue(all(by[model, "full", g]["p"] is None for g in lookup if g.startswith("2024")))
        for g in lookup:
            if g[:4] in ("2024", "2025", "2026") and feats[g]["location"] == "Neutral":
                self.assertIsNone(by["market_weather", "full", g]["p"])
        self.assertTrue(all(d["side"] == "PASS" and d["p"] is None for d in decisions
                            if d["p"] is None))

    def test_source_manifest_hashes(self):
        manifest = json.loads((ROOT / "source_manifest.json").read_text())
        self.assertEqual(manifest["features_sha256"], sha(ROOT / "features.csv"))
        self.assertEqual(manifest["weather"]["raw_sha256"], sha(ROOT / "weather_raw.jsonl.gz"))
        self.assertEqual(manifest["reference"]["airports_sha256"],
                         sha(ROOT / "reference/airports.csv"))
        self.assertGreaterEqual(len(manifest["nflverse_assets"]), 14)
        for name, meta in manifest["nflverse_assets"].items():
            self.assertTrue(meta["url"].startswith("https://github.com/nflverse/"))
            self.assertEqual(len(meta["sha256"]), 64)
        verify_file(ROOT / "features.csv", manifest["features_sha256"])
        with self.assertRaises(ValueError):
            verify_file(ROOT / "features.csv", "0" * 64)


if __name__ == "__main__":
    unittest.main()
