#!/usr/bin/env python3
"""Independent verification checks for the Research 2.0 audit package.

Does not fetch data or change files. Verifies:
- calibration hash pin, prespecified config, evidence policy, causal graph;
- manifest SHA-256/bytes for packaged files and repo source files;
- input manifest digest status and weather lead-time provenance;
- recomputation of model accuracy, error metrics, close cohort, and pairwise
  disagreement counts from results/graded_games_part*.csv.xz;
- timestamp audit and causal parent-violation counts;
- optional raw-cache file hashes when --cache-dir is supplied.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import lzma
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import model_b_research2 as m  # noqa: E402


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(condition: bool, name: str, errors: List[str], detail: Any = None) -> None:
    if not condition:
        errors.append(name if detail is None else f"{name}: {detail}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root", type=Path, required=True)
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    pkg = args.package_root.resolve()
    repo = (args.repo_root.resolve() if args.repo_root else pkg.parents[2])
    errors: List[str] = []
    checks: Dict[str, Any] = {}

    # 1. Calibration provenance and causal graph.
    calibration = json.loads((pkg / "provenance" / "calibration.json").read_text(encoding="utf-8"))
    graph_errors = m.validate_causal_graph()
    check(graph_errors == [], "causal_graph_valid", errors, graph_errors)
    check(m.calibration_sha256() == m.CALIBRATION_PIN_SHA256, "calibration_pin_matches_engine", errors)
    check(calibration.get("calibration_sha256") == m.CALIBRATION_PIN_SHA256, "calibration_artifact_hash_matches_pin", errors)
    check(calibration.get("config") == m.CONFIG, "calibration_config_matches_engine", errors)
    check(calibration.get("evidence_policy") == m.EVIDENCE_POLICY, "calibration_evidence_policy_matches_engine", errors)
    check(calibration.get("causal_graph") == m.CAUSAL_GRAPH, "calibration_causal_graph_matches_engine", errors)
    check(calibration.get("fit_rows") == 0, "calibration_fit_rows_zero", errors, calibration.get("fit_rows"))
    check(calibration.get("outcome_data_used_for_calibration") is False, "calibration_no_outcome_fit", errors)
    checks["calibration"] = {
        "calibration_id": calibration.get("calibration_id"),
        "sha256": calibration.get("calibration_sha256"),
        "fit_rows": calibration.get("fit_rows"),
    }

    # 2. Package manifest hashes and source hashes.
    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    file_count = 0
    for entry in manifest.get("files", []):
        rel = entry.get("package_path") or entry.get("repo_path")
        base = pkg if entry.get("package_path") else repo
        target = base / rel
        if not target.exists():
            errors.append(f"manifest_missing_file:{target}")
            continue
        ok_hash = sha256_file(target) == entry.get("sha256")
        ok_size = target.stat().st_size == entry.get("bytes")
        check(ok_hash, f"manifest_sha256:{rel}", errors)
        check(ok_size, f"manifest_bytes:{rel}", errors)
        file_count += 1
    check(file_count == len(manifest.get("files", [])), "manifest_all_files_checked", errors, file_count)
    checks["manifest_files_verified"] = file_count

    # 3. Input provenance metadata.
    input_manifest = json.loads((pkg / "provenance" / "input_manifest.json").read_text(encoding="utf-8"))
    bad_digest = [f["name"] for f in input_manifest.get("files", []) if f.get("digest_match") is False]
    bad_size = [f["name"] for f in input_manifest.get("files", []) if f.get("published_size_match") is False]
    check(not bad_digest, "input_no_failed_published_digest", errors, bad_digest)
    check(not bad_size, "input_no_failed_published_size", errors, bad_size)
    check(input_manifest.get("weather_games") == 1024, "weather_games_1024", errors, input_manifest.get("weather_games"))
    check(input_manifest.get("weather_lead_time_hours") == 24, "weather_lead_time_24h", errors)
    checks["input_files"] = len(input_manifest.get("files", []))
    checks["input_digest_matches"] = sum(1 for f in input_manifest.get("files", []) if f.get("digest_match") is True)
    checks["input_digest_not_published"] = sum(1 for f in input_manifest.get("files", []) if f.get("digest_match") is None)
    checks["weather_games"] = input_manifest.get("weather_games")

    if args.cache_dir:
        cache = args.cache_dir.resolve()
        raw_ok = 0
        for entry in input_manifest.get("files", []):
            p = cache / entry["name"]
            if p.exists() and sha256_file(p) == entry["sha256"] and p.stat().st_size == entry["bytes"]:
                raw_ok += 1
        check(raw_ok == len(input_manifest.get("files", [])), "raw_cache_files_match_manifest", errors, raw_ok)
        weather_path = cache / "weather_pregame.json"
        if weather_path.exists():
            wdoc = json.loads(weather_path.read_text(encoding="utf-8"))
            canonical = json.dumps(wdoc.get("games", {}), sort_keys=True, separators=(",", ":")).encode()
            check(hashlib.sha256(canonical).hexdigest() == input_manifest.get("weather_canonical_sha256"),
                  "raw_cache_weather_canonical_hash", errors)
        else:
            errors.append("raw_cache_weather_file_missing")
        checks["raw_cache_files_verified"] = raw_ok

    # 4. Summary internal consistency.
    summary_doc = json.loads((pkg / "results" / "backtest_summary.json").read_text(encoding="utf-8"))
    summary = summary_doc.get("summary", summary_doc)
    graded = summary["sample_sizes"]["graded_games"]
    check(graded == 894, "graded_games_894", errors, graded)
    for name in ("baseline", "b_fo", "b_so"):
        check(summary["models"][name]["n"] == graded, f"{name}_n_equals_graded", errors)
        check(summary["models"][name]["accuracy_ci95_pct"] is not None, f"{name}_has_wilson_ci", errors)
    check(summary["adjustment_diagnostics"]["causal_parent_violations"] == 0, "zero_causal_violations", errors)
    ta = summary["timestamp_audit"]
    check(ta["all_evidence_before_cutoff_games"] == ta["predicted_games"], "all_predicted_evidence_before_cutoff", errors)
    check(ta["weather_available_before_kickoff_games"] == ta["predicted_games"], "all_weather_before_kickoff", errors)
    check(summary["close_games_primary_le_3"]["n"] == 223, "close_le_3_n_223", errors)
    check(summary["close_games_primary_le_3"]["requested_prior_close_games_n"] == 228, "requested_close_n_recorded", errors)
    thresholds = summary["close_game_threshold_counts"]
    check(thresholds["margin_le_3"] == summary["close_games_primary_le_3"]["n"], "threshold_table_matches_close3", errors)
    check(thresholds["margin_le_7"] == summary["close_games_sensitivity_le_7"]["n"], "threshold_table_matches_close7", errors)
    checks["summary_graded_games"] = graded

    # 5. Recompute from the packaged graded game table (split parts).
    part_paths = sorted((pkg / "results").glob("graded_games_part*.csv.xz"))
    if not part_paths:
        part_paths = sorted((pkg / "results").glob("graded_games_part*.csv.gz"))
    if not part_paths:
        single = pkg / "results" / "graded_games.csv.xz"
        if not single.exists():
            single = pkg / "results" / "graded_games.csv.gz"
        part_paths = [single] if single.exists() else []
    rows = []
    for part_path in part_paths:
        opener = lzma.open if part_path.suffix == ".xz" else gzip.open
        with opener(part_path, "rt", encoding="utf-8", newline="") as handle:
            rows.extend(csv.DictReader(handle))
    checks["graded_csv_parts"] = len(part_paths)
    check(len(rows) == graded, "graded_csv_row_count", errors, len(rows))
    by_season: Dict[str, int] = {}
    for r in rows:
        by_season[str(r["season"])] = by_season.get(str(r["season"]), 0) + 1
    for season, s in summary["by_season"].items():
        check(by_season.get(season) == s["n"], f"season_rows:{season}", errors)

    def recompute(prefix: str):
        n = len(rows)
        correct = sum(1 for r in rows if r[f"{prefix}_correct"] == "1")
        margin_mae = sum(abs(float(r[f"{prefix}_margin"]) - float(r["actual_margin"])) for r in rows) / n
        score_errs = []
        for r in rows:
            score_errs.append(abs(float(r[f"{prefix}_home"]) - float(r["actual_home"])))
            score_errs.append(abs(float(r[f"{prefix}_away"]) - float(r["actual_away"])))
        score_mae = sum(score_errs) / len(score_errs)
        return round(100.0 * correct / n, 3), round(margin_mae, 3), round(score_mae, 3)

    for name, prefix in (("baseline", "baseline"), ("b_fo", "b_fo"), ("b_so", "b_so")):
        acc, mmae, smae = recompute(prefix)
        check(acc == summary["models"][name]["accuracy_pct"], f"recomputed_accuracy:{name}", errors, acc)
        check(mmae == summary["models"][name]["margin_mae"], f"recomputed_margin_mae:{name}", errors, mmae)
        check(smae == summary["models"][name]["score_mae"], f"recomputed_score_mae:{name}", errors, smae)
        close_rows = [r for r in rows if r["close_le_3"] == "1"]
        close_acc = round(100.0 * sum(1 for r in close_rows if r[f"{prefix}_correct"] == "1") / len(close_rows), 3)
        check(close_acc == summary["close_games_primary_le_3"][name]["accuracy_pct"],
              f"recomputed_close_le_3_accuracy:{name}", errors, close_acc)
        upset_rows = [r for r in rows if r["upset"] == "1"]
        upset_acc = round(100.0 * sum(1 for r in upset_rows if r[f"{prefix}_correct"] == "1") / len(upset_rows), 3)
        check(upset_acc == summary["upset_games_market_underdog_won"][name]["accuracy_pct"],
              f"recomputed_upset_accuracy:{name}", errors, upset_acc)

    for key, a, b in (("b_fo_minus_baseline", "baseline", "b_fo"), ("b_so_minus_baseline", "baseline", "b_so"),
                      ("b_so_minus_b_fo", "b_fo", "b_so")):
        dis = [r for r in rows if r[f"{a}_pick"] != r[f"{b}_pick"]]
        pair = summary["pairwise_comparisons"][key]
        check(len(dis) == pair["disagreements"]["total"], f"recomputed_disagreements_total:{key}", errors, len(dis))
        for model in (a, b):
            w = sum(1 for r in dis if r[f"{model}_correct"] == "1")
            check(w == pair["disagreements"][model]["correct"], f"recomputed_disagreements_{model}:{key}", errors, w)
    checks["graded_csv_rows"] = len(rows)
    checks["close_le_3_rows"] = sum(1 for r in rows if r["close_le_3"] == "1")
    checks["upset_rows"] = sum(1 for r in rows if r["upset"] == "1")

    result = {"verification": "OK" if not errors else "FAILED", "checks": checks, "errors": errors}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
