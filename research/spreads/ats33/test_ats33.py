"""Regression, nested-validation, leakage and collector tests for ATS 3.33."""
import csv
import hashlib
import json
import math
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ats2.quotes import candidate
from ats3.models import quote, tilt
from ats3.report import grade, stats
from ats31.models import build as build_base
from ats32.build_features import mean_block, team_prior
from ats33 import build_features as bf
from ats33 import collector, models, report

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
    "ats32/features.csv": "f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889",
    "ats32/weather_raw.jsonl.gz": "ffe99cc29978a4791ca38d15378f659d0cc50bfd84b30a5a60e4b192b415dd65",
    "ats32/reference/airports.csv": "c12105094b040c7b1223a33f79bbe7a15947282da50e6d773a0733a56227c30e",
}


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_csv(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


class ATS33Tests(unittest.TestCase):
    def test_locked_benchmarks_and_preregistration(self):
        for rel, expected in LOCKED_SHA.items():
            self.assertEqual(sha(SPREADS / rel), expected, rel)
        manifest = json.loads((ROOT / "source_manifest.json").read_text())
        self.assertEqual(manifest["base_commit"],
                         "4a28ff251fceef3dfee47ac62ca179d25c5b2245")
        self.assertEqual(manifest["preregistration"]["sha256"],
                         sha(ROOT / "PREREGISTRATION.md"))
        self.assertEqual(manifest["features_sha256"], sha(ROOT / "features33.csv"))
        for rel, expected in manifest["locked_hashes"].items():
            if rel == "ats32/source_manifest.json":
                expected = sha(SPREADS / rel)
            self.assertEqual(sha(SPREADS / rel), expected, rel)
        self.assertEqual(manifest["locked_hashes"]["ats32/features.csv"],
                         LOCKED_SHA["ats32/features.csv"])
        self.assertGreaterEqual(len(manifest["nflverse_assets"]), 14)
        self.assertTrue(manifest["future_rows_excluded"])
        self.assertTrue(manifest["no_2027_outcomes_accessed"])
        self.assertFalse(manifest["evidence_validity"]["weather"]["used_by_ats33_models"])
        self.assertFalse(manifest["evidence_validity"]["injuries"]["used_by_ats33_models"])
        self.assertFalse(manifest["evidence_validity"]["team_weekly_stats"]["publication_time_verified"])
        self.assertTrue(manifest["evidence_validity"]["team_weekly_stats"]["event_time_valid"])
        self.assertFalse(manifest["evidence_validity"]["market"]["executable_quote_verified"])

    def test_features_rows_formulas_and_no_2027(self):
        rows = load_csv(ROOT / "features33.csv")
        self.assertEqual(len(rows), 1024)
        self.assertEqual(sum(1 for r in rows if int(r["season"]) >= 2024), 752)
        self.assertFalse(any(r["season"] == "2027" for r in rows))
        self.assertTrue(all(r["season"] in ("2023", "2024", "2025", "2026") for r in rows))
        self.assertEqual(sum(1 for r in rows if all(r[c] != "" for c in bf.T1_COLS)), 1024)
        self.assertEqual(sum(1 for r in rows if all(r[c] != "" for c in bf.T2_COLS)), 1019)
        self.assertEqual(sum(1 for r in rows if all(r[c] != "" for c in bf.T3_NEW_COLS)), 1022)
        inputs = {r["game"]: r for r in load_csv(SPREADS / "ats3/inputs.csv")}
        for r in rows:
            inp = inputs[r["game"]]
            freeze = datetime.fromisoformat(r["freeze_utc"].replace("Z", "+00:00"))
            kick = datetime.fromisoformat(r["kick_utc"].replace("Z", "+00:00"))
            self.assertLess(freeze, kick, r["game"])
            self.assertEqual(float(r["division"]), float(inp["division"]))
            q_now = quote(inp["line"], inp["hp"], inp["ap"])
            if q_now is not None:
                line = float(inp["line"])
                self.assertAlmostEqual(float(r["abs_line"]), abs(line) / 7.0)
                self.assertEqual(float(r["key3"]), float(abs(line) == 3))
                self.assertEqual(float(r["key7"]), float(abs(line) == 7))
                self.assertEqual(float(r["key10"]), float(abs(line) == 10))
                self.assertEqual(float(r["home_favorite"]), float(line > 0))
                self.assertEqual(float(r["home_underdog"]), float(line < 0))
                self.assertAlmostEqual(float(r["line_x_rest"]),
                                       (line / 7.0) * float(r["rest_diff"]))
                self.assertAlmostEqual(float(r["division_x_rest"]),
                                       float(inp["division"]) * float(r["rest_diff"]))
                self.assertAlmostEqual(float(r["away_short_x_travel"]),
                                       float(r["away_short"]) * float(r["away_travel_miles_1000"]))
            for c in bf.T1_COLS + bf.T2_COLS + bf.T3_NEW_COLS:
                if r[c] != "":
                    self.assertTrue(math.isfinite(float(r[c])), (r["game"], c))
        # T2 formula check on complete rows.
        for r in rows:
            if any(r[c] == "" for c in bf.T2_COLS):
                continue
            inp = inputs[r["game"]]
            now = quote(inp["line"], inp["hp"], inp["ap"])
            old = quote(inp["early"], inp["ehp"], inp["eap"])
            shift = now[0] - old[0]
            juice = tilt(now[1], now[2]) - tilt(old[1], old[2])
            trench = (float(r["ol_pass_epa_diff"]) + float(r["ol_rush_epa_diff"])
                      + float(r["def_epa_diff"])) / 3.0
            self.assertAlmostEqual(float(r["t2_move_trench"]), shift * trench, places=10)
            self.assertAlmostEqual(float(r["t2_move_qb"]),
                                   shift * float(r["qb_pass_epa_diff"]), places=10)
            self.assertAlmostEqual(float(r["t2_move_rest"]),
                                   shift * float(r["rest_diff"]), places=10)
            self.assertAlmostEqual(float(r["t2_juice_trench"]), juice * trench, places=10)
            self.assertAlmostEqual(float(r["t2_move_joint"]),
                                   shift * (trench + float(r["qb_pass_epa_diff"])
                                            + float(r["rest_diff"])) / 3.0, places=10)
        # T1 helper exact formula check.
        H = dict(def_pressure=0.20, off_sack_rate=0.05, def_sack=0.08,
                 off_sack_yards=0.4, def_tfl=0.07, off_rush_epa=-0.05,
                 def_epa=0.02, off_pass_epa=0.03)
        A = dict(def_pressure=0.10, off_sack_rate=0.08, def_sack=0.05,
                 off_sack_yards=0.6, def_tfl=0.04, off_rush_epa=-0.02,
                 def_epa=0.01, off_pass_epa=0.01)
        got = bf.t1_features(H, A)
        self.assertAlmostEqual(got["t1_pressure_sack"],
                               (0.20 * 0.08 - 0.10 * 0.05) * 100.0)
        self.assertAlmostEqual(got["t1_sack_yards"],
                               (0.08 * 0.6 - 0.05 * 0.4) * 100.0)
        self.assertAlmostEqual(got["t1_tfl_rush"],
                               (0.07 * 0.02 - 0.04 * 0.05) * 10.0)
        self.assertAlmostEqual(got["t1_def_pass"],
                               (0.02 * (-0.01) - 0.01 * (-0.03)) * 10.0)

    def test_leakage_event_time_and_frozen_outcomes(self):
        # Prior-game filter refuses target and future rows.
        v1 = dict(def_pressure=0.1)
        v2 = dict(def_pressure=0.2)
        v3 = dict(def_pressure=0.9)
        per = {"AAA": [(2023, 1, v1), (2023, 2, v2), (2023, 3, v3),
                       (2025, 1, v3)]}
        prior = team_prior(per, "AAA", 2023, 3)
        self.assertEqual([w for _, w, _ in prior], [1, 2])
        self.assertAlmostEqual(mean_block(prior, ("def_pressure",))["def_pressure"], 0.15)
        self.assertEqual(team_prior(per, "AAA", 2023, 1), [])
        # Outer-season outcomes cannot change nested chronological selections.
        data = build_base()
        before = models.nested_validate(data, 2024, "calibrated_movement", ("movement",))
        data_mut = build_base()
        for r in data_mut:
            if r["season"] >= 2024:
                r["cover"] = (r["cover"] or 0) - 17
                r["margin"] = (r["margin"] or 0) - 17
        after = models.nested_validate(data_mut, 2024, "calibrated_movement", ("movement",))
        for k in ("threshold_selected", "calibrator_selected", "inner_net_units",
                  "inner_brier_identity", "inner_brier_platt", "inner_brier_isotonic",
                  "inner_oof_rows", "inner_oof_decided"):
            self.assertEqual(before[k], after[k], k)
        # 2024 outer predictions fit only 2023 outcomes; mutating 2024+ outcomes
        # must not change 2024 probabilities for any model.
        dec1, _ = models.run_replay(data)
        dec2, _ = models.run_replay(data_mut)
        p1 = {(d["model"], d["mode"], d["game"]): d["p"] for d in dec1
              if d["game"].startswith("2024")}
        p2 = {(d["model"], d["mode"], d["game"]): d["p"] for d in dec2
              if d["game"].startswith("2024")}
        self.assertEqual(set(p1), set(p2))
        for k in p1:
            if p1[k] is None:
                self.assertIsNone(p2[k])
            else:
                assert abs(p1[k] - p2[k]) < 1e-12, k
        # Nested selection still only uses inner folds from training seasons.
        nested = load_csv(ROOT / "nested_selection.csv")
        by = {(int(r["outer_year"]), r["model"]): r for r in nested}
        self.assertEqual(by[2024, "calibrated_movement"]["inner_folds_used"], "1;2")
        self.assertEqual(by[2025, "calibrated_movement"]["inner_folds_used"], "0;1;2")
        self.assertEqual(by[2026, "calibrated_movement"]["inner_folds_used"], "0;1;2")
        for r in nested:
            self.assertIn(float(r["threshold_selected"]), models.THRESHOLDS)
            self.assertIn(r["calibrator_selected"], models.CALIBRATOR_ORDER)
            self.assertGreaterEqual(int(r["inner_oof_rows"]), int(r["inner_oof_decided"]))
            if r["model"] in models.CALIBRATED_MODELS:
                self.assertIn(r["calibrator_fallback"], ("True", "False"))
            else:
                self.assertEqual(r["calibrator_selected"], "identity")
                self.assertEqual(r["calibrator_fallback"], "True")

    def test_replay_counts_benchmark_and_artifacts(self):
        data = build_base()
        lookup = {r["game"]: r for r in data}
        decisions, nested = models.run_replay(data)
        self.assertEqual(len(decisions), 752 * len(models.MODELS) * 2)
        self.assertEqual(len(nested), 9)
        self.assertTrue(all(d["status"] == "NO BET" for d in decisions))
        by = {(d["model"], d["mode"], d["game"]): d for d in decisions}
        mf = stats([grade(by["movement", "full", g], lookup[g]) for g in lookup
                    if g[:4] in ("2024", "2025", "2026")])
        ms = stats([grade(by["movement", "select", g], lookup[g]) for g in lookup
                    if g[:4] in ("2024", "2025", "2026")])
        self.assertEqual((mf["picks"], mf["W"], mf["L"], mf["push"]), (749, 363, 370, 16))
        self.assertAlmostEqual(mf["units"], -41.678, places=3)
        self.assertAlmostEqual(mf["brier"], 0.248995, places=6)
        self.assertEqual((ms["picks"], ms["W"], ms["L"], ms["push"]), (123, 70, 52, 1))
        self.assertAlmostEqual(ms["units"], 10.885, places=3)
        self.assertAlmostEqual(ms["brier"], 0.243329, places=6)
        # Path benchmark is untouched and reproduced.
        path_rows = [grade(d, lookup[d["game"]])
                     for d in __import__("ats31.models", fromlist=["replay"]).replay(data)]
        ps = stats([r for r in path_rows if r["model"] == "path" and r["mode"] == "select"])
        self.assertEqual((ps["picks"], ps["W"], ps["L"], ps["push"]), (169, 104, 63, 2))
        self.assertAlmostEqual(ps["units"], 30.993, places=3)
        self.assertAlmostEqual(ps["brier"], 0.239482, places=6)
        checks = json.loads((ROOT / "benchmark_check.json").read_text())
        self.assertTrue(all(v["exact"] for v in checks.values()))
        self.assertEqual(len(load_csv(ROOT / "decisions.csv")), 12032)
        self.assertEqual(len(load_csv(ROOT / "metrics.csv")), 280)
        self.assertEqual(len(load_csv(ROOT / "paired.csv")), 56)
        self.assertEqual(len(load_csv(ROOT / "bootstrap.csv")), 14)
        self.assertEqual(len(load_csv(ROOT / "multiplicity.csv")), 16)
        self.assertEqual(len(load_csv(ROOT / "calibration.csv")), 16)

    def test_calibration_and_selective_threshold_rules(self):
        ps = [0.10, 0.20, 0.35, 0.55, 0.65, 0.80, 0.90, 0.95]
        ys = [0, 0, 1, 0, 1, 1, 1, 1]
        platt = models.fit_platt(ps, ys)
        self.assertIsNotNone(platt)
        pred = models.apply_calibrator("platt", platt, ps)
        self.assertTrue(all(0 < float(p) < 1 for p in pred))
        isot = models.fit_isotonic(ps, ys)
        self.assertIsNotNone(isot)
        pred_i = models.apply_calibrator("isotonic", isot, ps)
        ordered = [float(pred_i[i]) for i in sorted(range(len(ps)), key=lambda i: ps[i])]
        self.assertTrue(all(ordered[i] <= ordered[i + 1] + 1e-12
                            for i in range(len(ordered) - 1)))
        self.assertEqual(models.fit_calibrator("identity", ps, ys), ("identity", None))
        self.assertEqual(models.price_filter(0.60, -110, -110, 0.55), "HOME")
        self.assertEqual(models.price_filter(0.40, -110, -110, 0.55), "AWAY")
        self.assertEqual(models.price_filter(0.52, -110, -110, 0.55), "PASS")
        self.assertEqual(models.price_filter(0.54, -110, -110, 0.50), "HOME")
        # Threshold selection is deterministic, restricted to pre-registered grid,
        # and falls back to 0.55 on too few inner picks.
        q = (3.0, -110.0, -110.0)
        oof = [(dict(q=q, cover=1.0), 0.70),
               (dict(q=q, cover=-1.0), 0.40),
               (dict(q=q, cover=0.0), 0.56)]
        res = models.select_threshold(oof)
        self.assertIn(res["selected"], models.THRESHOLDS)
        self.assertEqual(res["selected"], 0.55)
        tiny = models.select_threshold(oof[:2])
        self.assertTrue(tiny["fallback"])
        self.assertEqual(tiny["selected"], 0.55)
        # Locked candidate equivalence at threshold 0.55.
        for p in (0.20, 0.45, 0.54, 0.55, 0.56, 0.80):
            for hp, ap in ((-110, -110), (-150, 130), (120, -140)):
                self.assertEqual(models.price_filter(p, hp, ap, 0.55),
                                 candidate(p, hp, ap), (p, hp, ap))
        # Push/win/loss grading.
        self.assertEqual(models.grade_pick("HOME", (3.0, -110.0, -110.0), 0.0),
                         (0.0, "push", False))
        u, res_, dec = models.grade_pick("HOME", (3.0, -110.0, -110.0), 1.0)
        self.assertTrue(dec and res_ == "win" and abs(u - 100 / 110) < 1e-12)
        u, res_, dec = models.grade_pick("AWAY", (3.0, -110.0, -110.0), 1.0)
        self.assertTrue(dec and res_ == "loss" and u == -1.0)

    def test_bootstrap_and_multiplicity_outputs(self):
        boot = load_csv(ROOT / "bootstrap.csv")
        self.assertEqual(len(boot), 14)
        self.assertEqual({r["seed"] for r in boot}, {"330"})
        self.assertEqual({r["draws"] for r in boot}, {"20000"})
        for r in boot:
            self.assertLessEqual(float(r["units_ci_low"]), float(r["units_ci_high"]))
            self.assertGreaterEqual(float(r["p_delta_units_le_0"]), 0.0)
            self.assertLessEqual(float(r["p_delta_units_le_0"]), 1.0)
            self.assertEqual(int(r["matched_games"]), 749)
        row = next(r for r in boot
                   if r["candidate"] == "market_disruption" and r["mode"] == "full")
        self.assertAlmostEqual(float(row["delta_units_observed"]), 13.817182, places=5)
        self.assertTrue(float(row["units_ci_low"]) < 0 < float(row["units_ci_high"]))
        mult = load_csv(ROOT / "multiplicity.csv")
        self.assertEqual(len(mult), 16)
        self.assertEqual(sum(1 for r in mult if r["family"] == "challenger"), 14)
        for r in mult:
            self.assertGreaterEqual(float(r["p_raw"]), 0.0)
            self.assertLessEqual(float(r["p_raw"]), 1.0)
            if r["family"] == "challenger":
                self.assertGreaterEqual(float(r["p_holm"]), float(r["p_raw"]) - 1e-9)
                self.assertGreaterEqual(float(r["p_bh"]), float(r["p_raw"]) - 1e-9)
        summary = json.loads((ROOT / "multiplicity_summary.json").read_text())
        self.assertEqual(summary["challenger_cells"], 14)
        self.assertEqual(summary["cells"], 16)
        self.assertEqual(summary["permutations"], 20000)
        self.assertEqual(summary["seed"], 330)
        self.assertGreaterEqual(summary["max_stat_challenger_p"], 0.0246)
        self.assertGreaterEqual(summary["holm_min"], 0.0246)
        self.assertGreaterEqual(summary["bh_min"], 0.0246)
        self.assertGreater(summary["max_stat_challenger_p"], 0.05)

    def test_collector_immutable_timestamps_hashes_and_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            store = collector.CaptureStore(td)
            t0 = datetime(2026, 12, 20, 3, 0, tzinfo=timezone.utc)
            def fake(url):
                return {"status": 200, "body": b"alpha",
                        "headers": {"ETag": '"abc"', "Content-Type": "text/plain",
                                    "Last-Modified": "Sat, 19 Dec 2026 17:00:00 GMT"},
                        "final_url": url}
            r1 = store.capture("open_meteo_forecast", fetcher=fake, retrieved_at=t0)
            self.assertEqual(r1["seq"], 1)
            self.assertEqual(r1["prev_record_sha256"], collector.ZERO_HASH)
            self.assertEqual(r1["sha256"], hashlib.sha256(b"alpha").hexdigest())
            self.assertEqual(r1["retrieved_at_utc"], "2026-12-20T03:00:00.000Z")
            self.assertEqual(r1["etag"], '"abc"')
            # Duplicate body for a new source is appended, snapshot is not overwritten.
            r2 = store.capture("nfldata_games_raw", url="https://example.test/x",
                               fetcher=fake, retrieved_at=t0 + timedelta(seconds=1))
            self.assertEqual(r2["seq"], 2)
            self.assertEqual(r2["prev_record_sha256"], r1["record_sha256"])
            self.assertEqual(r2["sha256"], r1["sha256"])
            self.assertEqual(len(list((Path(td) / "snapshots").iterdir())), 1)
            self.assertEqual(collector.verify_chain(td)["records"], 2)
            self.assertTrue(collector.verify_capture(td, r1,
                                                     cutoff="2026-12-20T03:00:00.000Z"))
            with self.assertRaises(ValueError):
                collector.verify_capture(td, r1, cutoff="2026-12-19T00:00:00.000Z")
            # Fail closed after cutoff, without writing a record or snapshot.
            with self.assertRaises(ValueError):
                store.capture("open_meteo_forecast", fetcher=fake,
                              retrieved_at=t0 + timedelta(days=1),
                              cutoff=t0 + timedelta(hours=1))
            self.assertEqual(len(collector.load_manifest(td)), 2)
            # Tampered manifest record fails chain verification.
            manifest = Path(td) / "captures.jsonl"
            original = manifest.read_text()
            bad = json.loads(original.splitlines()[0])
            bad["bytes"] = 999
            manifest.write_text(json.dumps(bad, sort_keys=True, separators=(",", ":")) + "\n"
                                + original.splitlines()[1] + "\n")
            with self.assertRaises(ValueError):
                collector.verify_chain(td)
            manifest.write_text(original)
            # Tampered snapshot fails chain verification.
            snap = Path(td) / r1["snapshot_path"]
            good = snap.read_bytes()
            snap.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                collector.verify_chain(td)
            snap.write_bytes(good)
            # Non-2xx capture is recorded but rejected by verify_capture.
            bad_resp = lambda url: {"status": 500, "body": b"err", "headers": {},
                                    "final_url": url}
            r3 = store.capture("nflverse_injuries_2026", fetcher=bad_resp,
                               retrieved_at=t0 + timedelta(minutes=1))
            with self.assertRaises(ValueError):
                collector.verify_capture(td, r3)

    def test_report_summary_and_source_hashes(self):
        summary = json.loads((ROOT / "report_summary.json").read_text())
        self.assertTrue(summary["benchmark_exact"])
        self.assertEqual(summary["decisions"], 12032)
        self.assertEqual(summary["bootstrap_rows"], 14)
        self.assertEqual(summary["multiplicity"]["max_stat_challenger_p"],
                         json.loads((ROOT / "multiplicity_summary.json").read_text())
                         ["max_stat_challenger_p"])
        assets = json.loads((ROOT / "source_assets.json").read_text())
        self.assertGreaterEqual(len(assets["assets"]), 14)
        for name, meta in assets["assets"].items():
            self.assertEqual(len(meta["sha256"]), 64)
            self.assertTrue(meta["url"].startswith("https://github.com/nflverse/"))
            self.assertIn("used_for", meta)
        self.assertTrue((ROOT / "PROSPECTIVE_DATA.md").exists())
        self.assertIn("REJECTED_SOURCES", vars(collector))


if __name__ == "__main__":
    unittest.main()
