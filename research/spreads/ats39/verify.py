"""End-to-end verification for ATS 3.9 package, evidence and preservation."""
import argparse
import ast
import csv
import hashlib
import json
from pathlib import Path

from .capture import verify_bundle
from .features import build_features, validate_feature_doc, verify_week16_features
from .historical import DEFAULT_FIXTURE, DEFAULT_RAW, grade_historical_fixture
from .model_runner import verify_week16_predictions
from .nflverse import check_feature_compatibility
from .pins import load_manifest, sha256_file, verify_pin_manifest
from .pressure import (validate_team_stats, verify_historical_pressure,
                       verify_week16_pressure)
from .protocol import CUTOFFS_UTC, MODELS, PATH_MODEL, STATUS_NO_BET, parse_utc
from .schema import schema_hashes, validate_frozen_output

PACKAGE = Path(__file__).resolve().parent
REPO = PACKAGE.parents[2]
PRESERVATION = PACKAGE / "data" / "preservation_manifest.json"

REQUIRED_DOCS = (
    "README.md",
    "PROTOCOL.md",
    "GAP_RESOLUTION.md",
    "FROZEN_OUTPUT_SCHEMA.md",
    "INDEPENDENT_REVIEW.md",
    "EVIDENCE.md",
    "FOOTBALL_DATA_QUALITY.md",
    "NFLVERSE_COLLECTION.md",
    "AVAILABILITY_AND_REHEARSAL.md",
    "GO_NO_GO.md",
)

TRAINING_MODULE_PREFIXES = ("ats2", "ats3", "ats31", "ats32", "ats33", "ats34", "ats36", "ats37", "ats38")


def _check_training_calls():
    findings = []
    for src in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(src.read_text(encoding="utf-8"), filename=str(src))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in TRAINING_MODULE_PREFIXES:
                        findings.append(f"{src.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.split(".")[0] in TRAINING_MODULE_PREFIXES:
                    findings.append(f"{src.name}: from {mod}")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and node.func.attr in ("fit", "fit_predict"):
                    findings.append(f"{src.name}: call .{node.func.attr}")
    return findings


def _scan_no_2027_seasons(doc, label):
    findings = []

    def walk(obj, path):
        if isinstance(obj, dict):
            if obj.get("season") == 2027:
                findings.append(label + ":" + path + ":season=2027")
            for k, v in obj.items():
                walk(v, path + "/" + str(k))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                walk(v, path + f"/{i}")
        elif isinstance(obj, str) and obj.startswith("2027_"):
            findings.append(label + ":" + path + ":" + obj)
    walk(doc, "")
    return findings


def run_verification():
    checks = {}
    details = {}
    pin = verify_pin_manifest()
    checks["pin_manifest_all_hashes_match"] = pin["all_ok"]
    details["pin_verification"] = pin
    pressure_hist = verify_historical_pressure(
        REPO / "audit" / "ats38_independent_football_audit" / "results" / "matched_games.csv",
        PACKAGE / "data" / "raw_stats",
    )
    checks["pressure_732_historical_exact"] = pressure_hist["all_exact"] and pressure_hist["rows_checked"] == 732
    details["pressure_historical_verification"] = pressure_hist
    pressure_w16 = verify_week16_pressure(
        PACKAGE / "data" / "raw_stats",
        PACKAGE / "data" / "week16_reference" / "week16_reviewed_feature_rows.json",
    )
    checks["pressure_week16_16_rows_exact"] = pressure_w16["all_exact"] and pressure_w16["rows_checked"] == 16
    details["pressure_week16_verification"] = pressure_w16
    hist = grade_historical_fixture(
        DEFAULT_FIXTURE, DEFAULT_RAW,
        REPO / "audit" / "ats38_independent_football_audit" / "results" / "matched_games.csv",
    )
    checks["historical_grading_640_rows_match_archive"] = (
        hist["all_recomputed_match_archive"] and hist["prediction_rows_checked"] == 640)
    checks["historical_grading_pressure_62_exact"] = bool(
        hist["pressure_check_vs_audit"] and hist["pressure_check_vs_audit"]["all_exact"])
    checks["historical_grading_matched_62"] = hist["combined"]["matched"]["counts"]["matched_games"] == 62
    details["historical_grading"] = {
        "status": hist["status"], "prediction_rows_checked": hist["prediction_rows_checked"],
        "archived_units_matches": hist["archived_units_matches"],
        "archived_result_matches": hist["archived_result_matches"],
        "archived_pass_rows_with_missing_p": hist["archived_pass_rows_with_missing_p"],
        "matched_counts": hist["combined"]["matched"]["counts"],
        "pressure_check_vs_audit": hist["pressure_check_vs_audit"],
        "no_2027": hist["no_2027"],
        "no_confirmatory_claims": hist["no_confirmatory_claims"],
        "path_separate": hist["path_separate"],
    }
    # ATS 3.9.1: exact Week 16 six-block features and frozen prediction reproduction.
    fixture16 = json.loads((PACKAGE / "data" / "week16_reference" / "week16_feature_inputs.json").read_text(encoding="utf-8"))
    feature16 = build_features(
        2026, 16, fixture16["schedule"], fixture16["markets"],
        PACKAGE / "data" / "raw_stats", fixture16["schedule_history"]["games"],
        parse_utc(fixture16["reference_cutoff_utc"]), synthetic_only=False,
        allow_historical_week16=True)
    validate_feature_doc(feature16, 2026, 16)
    feat16_check = verify_week16_features(
        feature16, PACKAGE / "data" / "week16_reference" / "week16_reviewed_feature_rows.json")
    checks["week16_features_all_six_blocks_exact"] = bool(
        feat16_check["all_exact"] and feat16_check["rows_checked"] == 16
        and feat16_check["blocks_checked"] == 96 and feat16_check["max_abs_diff"] == 0.0)
    details["week16_feature_verification"] = feat16_check
    pred16 = verify_week16_predictions(
        PACKAGE / "data" / "week16_reference" / "week16_feature_rows_391.json",
        PACKAGE / "data" / "week16_reference" / "week16_lock.json",
        PACKAGE / "data" / "week16_reference" / "week16_path_shadow.json")
    checks["week16_predictions_128_plus_32_exact"] = bool(
        pred16["all_exact"] and pred16["core_rows_checked"] == 128
        and pred16["path_rows_checked"] == 32 and pred16["max_abs_diff"] == 0.0)
    checks["model_runner_no_retrain_or_threshold_change"] = bool(
        pred16["no_retraining_or_threshold_change"]
        and pred16["training_policy"]["new_outcomes_used"] is False
        and pred16["training_policy"]["frozen_historical_rows_through"] == "2026 Week 14")
    details["week16_prediction_reproduction"] = pred16
    # Strict team/player data quality and nflverse compatibility.
    team_quality = validate_team_stats(PACKAGE / "data" / "raw_stats")
    checks["team_stats_strict_quality_zero_invalid"] = bool(
        team_quality.get("ok") and team_quality.get("invalid_row_count") == 0
        and team_quality.get("strict_no_missing_to_zero") is True)
    details["team_stats_quality"] = team_quality
    compat = check_feature_compatibility(PACKAGE / "data" / "raw_stats")
    checks["nflverse_compatible_with_original_features"] = bool(
        compat["compatible_with_original_football_features"])
    details["nflverse_compatibility"] = {
        "compatible_with_original_football_features": compat["compatible_with_original_football_features"],
        "team_quality_ok": compat["team_quality"].get("ok"),
        "week16_pressure_exact": (compat.get("week16_pressure") or {}).get("all_exact"),
        "historical_pressure_exact": (compat.get("historical_pressure") or {}).get("all_exact"),
        "week16_all_six_feature_blocks_exact": (compat.get("week16_all_six_feature_blocks") or {}).get("all_exact"),
    }
    # Research-only late-season pressure reversal observation.
    obs_path = PACKAGE / "results" / "pressure_reversal_observation.json"
    obs = json.loads(obs_path.read_text(encoding="utf-8")) if obs_path.is_file() else None
    obs_late = (obs or {}).get("windows", {}).get("weeks_17_18_late_season", {})
    obs_all = (obs or {}).get("windows", {}).get("all_matched_games", {})
    checks["pressure_reversal_observation_only_preserved"] = bool(
        obs is not None and obs.get("research_observation_only") is True
        and obs.get("used_for_model_training") is False
        and obs.get("used_for_threshold_change") is False
        and obs.get("used_for_feature_selection") is False
        and obs_late.get("games") == 62 and obs_late.get("unique_trenches_win_games") == 7
        and obs_late.get("other_games") == 55
        and abs(obs_late.get("mean_abs_pressure_difference_unique_minus_other", 0) + 0.14535358167139284) <= 1e-12
        and abs(obs_all.get("mean_abs_pressure_difference_unique_minus_other", 0) - 0.2770536559040099) <= 1e-12)
    details["pressure_reversal_observation"] = {
        "present": obs is not None,
        "research_observation_only": (obs or {}).get("research_observation_only"),
        "late_diff": obs_late.get("mean_abs_pressure_difference_unique_minus_other"),
        "all_diff": obs_all.get("mean_abs_pressure_difference_unique_minus_other"),
        "used_for_model_training": (obs or {}).get("used_for_model_training"),
        "used_for_threshold_change": (obs or {}).get("used_for_threshold_change"),
    }
    # Published evidence for free collection and live availability probe.
    coll_path = PACKAGE / "results" / "nflverse_collection.json"
    coll = json.loads(coll_path.read_text(encoding="utf-8")) if coll_path.is_file() else None
    checks["nflverse_free_collection_evidence_present"] = bool(
        coll is not None and coll.get("free_public_source") is True
        and coll.get("paid_service_used") is False and coll.get("auth_used") is False
        and coll.get("all_requested_ok") is True and coll.get("all_pinned_hashes_match") is True
        and coll.get("max_available_team_week", {}).get("2026") is not None)
    details["nflverse_collection"] = {
        "present": coll is not None,
        "all_requested_ok": (coll or {}).get("all_requested_ok"),
        "all_pinned_hashes_match": (coll or {}).get("all_pinned_hashes_match"),
        "max_available_team_week": (coll or {}).get("max_available_team_week"),
    }
    avail_path = PACKAGE / "results" / "availability_probe.json"
    avail = json.loads(avail_path.read_text(encoding="utf-8")) if avail_path.is_file() else None
    checks["availability_go_no_go_evidence_present"] = bool(
        avail is not None and avail.get("overall_go_no_go") in ("GO", "NO-GO")
        and set(avail.get("weeks", {})) == {"17", "18"}
        and avail.get("no_bet") == "NO BET"
        and all("go_no_go" in avail["weeks"][w] for w in ("17", "18"))
        and avail.get("no_missing_to_zero_pressure", True) is not False)
    details["availability_probe"] = {
        "present": avail is not None,
        "overall_go_no_go": (avail or {}).get("overall_go_no_go"),
        "weeks": {w: (avail.get("weeks", {}).get(w) or {}).get("go_no_go")
                  for w in ("17", "18")} if avail else None,
        "no_bet": (avail or {}).get("no_bet"),
        "probed_at_utc": (avail or {}).get("now_utc"),
    }
    rehearsal_path = PACKAGE / "rehearsal" / "artifacts" / "rehearsal_summary.json"
    rehearsal = json.loads(rehearsal_path.read_text(encoding="utf-8"))
    checks["rehearsal_pass"] = rehearsal.get("status") == "PASS" and rehearsal.get("checks_passed") == rehearsal.get("check_count")
    run_cmds = [" ".join(r.get("command", [])) for r in rehearsal.get("runs", [])]
    checks["rehearsal_complete_prediction_to_capture_to_grading"] = bool(
        any("ats39.features" in c for c in run_cmds)
        and any("ats39.model_runner predict" in c for c in run_cmds)
        and any("ats39.capture freeze" in c for c in run_cmds)
        and any("ats39.grade" in c for c in run_cmds)
        and all(r.get("returncode") == 0 for r in rehearsal.get("runs", [])))
    checks["rehearsal_synthetic_only"] = rehearsal.get("synthetic_only") is True
    checks["rehearsal_no_bet"] = rehearsal.get("no_bet") == STATUS_NO_BET
    checks["rehearsal_no_2027"] = rehearsal.get("no_2027") is True
    checks["rehearsal_path_separate"] = rehearsal.get("path_separate") is True
    details["rehearsal"] = {
        "status": rehearsal.get("status"), "checks_passed": rehearsal.get("checks_passed"),
        "check_count": rehearsal.get("check_count"), "checks": rehearsal.get("checks"),
        "week17_missing": rehearsal.get("week17_capture", {}).get("missing_counts"),
        "week18_missing": rehearsal.get("week18_capture", {}).get("missing_counts"),
        "grade_matched_counts": rehearsal.get("report", {}).get("combined", {}).get("matched", {}).get("counts"),
    }
    bundles_ok = []
    for week in (17, 18):
        bdir = PACKAGE / "rehearsal" / "artifacts" / f"week{week}_capture"
        v = verify_bundle(bdir)
        bundles_ok.append(v["all_ok"])
        details[f"bundle_week{week}_verification"] = v
        doc = json.loads((bdir / "frozen_output.json").read_text(encoding="utf-8"))
        validate_frozen_output(doc)
        details[f"bundle_week{week}_no_2027_scan"] = _scan_no_2027_seasons(doc, f"week{week}")
    checks["rehearsal_bundles_hash_and_schema_ok"] = all(bundles_ok)
    checks["no_2027_in_rehearsal_outputs"] = not (details["bundle_week17_no_2027_scan"] or details["bundle_week18_no_2027_scan"])
    # Captured schema/manifest hashes agree with current package.
    current_manifest_sha = sha256_file(PACKAGE / "pinned" / "manifest.json")
    current_schemas = schema_hashes()
    hash_ok = True
    for week in (17, 18):
        m = json.loads((PACKAGE / "rehearsal" / "artifacts" / f"week{week}_capture" / "capture_manifest.json").read_text())
        if m.get("implementation_manifest_sha256") != current_manifest_sha or m.get("schema_hashes") != current_schemas:
            hash_ok = False
    checks["capture_manifest_and_schema_hashes_current"] = hash_ok
    # Week 16 read-only reference copied from 28c007a: count and flags.
    lock = json.loads((PACKAGE / "data" / "week16_reference" / "week16_lock.json").read_text(encoding="utf-8"))
    path_shadow = json.loads((PACKAGE / "data" / "week16_reference" / "week16_path_shadow.json").read_text(encoding="utf-8"))
    checks["week16_reference_preserved_shape"] = (
        len(lock.get("games", [])) == 16 and len(lock.get("predictions", [])) == 128
        and len(path_shadow.get("predictions", [])) == 32
        and lock.get("status") == "NO BET" and path_shadow.get("status") == "NO BET"
        and lock.get("no_2027") is True and path_shadow.get("original_2027_protocol_preserved") is True
    )
    # Preservation of existing files and production schedules.
    pres = json.loads(PRESERVATION.read_text(encoding="utf-8"))
    protected_failures = []
    for rel, expected in pres["protected_files_sha256"].items():
        p = REPO / rel
        if not p.is_file() or sha256_file(p) != expected:
            protected_failures.append(rel)
    checks["existing_protected_files_unchanged"] = not protected_failures
    details["preservation_failures"] = protected_failures
    prod = json.loads((REPO / "data" / "nfl-schedule.json").read_text(encoding="utf-8"))
    checks["production_schedule_still_weeks15_16"] = [w["week"] for w in prod.get("weeks", [])] == [15, 16]
    checks["all_five_existing_schedules_unchanged"] = not any(
        p for p in protected_failures if p.startswith(".github/workflows/"))
    # No model training/imports.
    training = _check_training_calls()
    checks["no_upstream_model_import_or_fit_call"] = not training
    details["training_import_findings"] = training
    # Required documentation and exact capture command are present.
    docs_missing = [d for d in REQUIRED_DOCS if not (PACKAGE / d).is_file()]
    checks["required_docs_present"] = not docs_missing
    details["docs_missing"] = docs_missing
    command_ok = True
    if (PACKAGE / "README.md").is_file():
        text = (PACKAGE / "README.md").read_text(encoding="utf-8")
        command_ok = all(x in text for x in (
            "python -m ats39.capture freeze", "python -m ats39.grade",
            "python -m ats39.features", "python -m ats39.model_runner predict",
            "python -m ats39.nflverse collect", "python -m ats39.availability probe"))
    checks["exact_commands_documented"] = command_ok
    checks["cutoffs_fixed"] = CUTOFFS_UTC == {
        17: "2026-12-30T16:00:00.000Z", 18: "2027-01-06T16:00:00.000Z"}
    checks["models_exact"] = list(MODELS) == [
        "movement", "market_trenches", "market_disruption", "market_agreement_only"]
    checks["path_separate_config"] = PATH_MODEL == "path"
    checks["status_no_bet_everywhere"] = all(
        json.loads((PACKAGE / "rehearsal" / "artifacts" / f"week{w}_capture" / "frozen_output.json").read_text())["status"] == "NO BET"
        for w in (17, 18)
    ) and rehearsal.get("no_bet") == "NO BET"
    details["totals"] = {
        "checks": len(checks), "passed": sum(1 for v in checks.values() if v),
        "failed": [k for k, v in checks.items() if not v],
    }
    summary = {
        "version": "ats391-verification-1.1",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "research_only": True,
        "no_bet": "NO BET",
        "no_new_model_training_performed": True,
        "locked_implementation_executed_unchanged": True,
        "no_retraining_or_threshold_change": True,
        "no_2027_outcomes": True,
        "checks": checks,
        "details": details,
    }
    return summary


def main(argv=None):
    p = argparse.ArgumentParser(description="ATS 3.9 package verification (NO BET)")
    p.add_argument("--out", required=True)
    a = p.parse_args(argv)
    summary = run_verification()
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    # Save pressure and pin sub-results alongside verification.
    det = summary["details"]
    if "pressure_historical_verification" in det:
        (out.parent / "pressure_historical_verification.json").write_text(
            json.dumps(det["pressure_historical_verification"], indent=2, sort_keys=True) + "\n")
        (out.parent / "pressure_week16_verification.json").write_text(
            json.dumps(det["pressure_week16_verification"], indent=2, sort_keys=True) + "\n")
    if "pin_verification" in det:
        (out.parent / "pin_verification.json").write_text(
            json.dumps(det["pin_verification"], indent=2, sort_keys=True) + "\n")
    for key, filename in (
        ("week16_feature_verification", "week16_feature_verification.json"),
        ("week16_prediction_reproduction", "week16_prediction_reproduction.json"),
        ("nflverse_compatibility", "nflverse_compatibility.json"),
    ):
        if key in det:
            (out.parent / filename).write_text(
                json.dumps(det[key], indent=2, sort_keys=True) + "\n")
    print(json.dumps({
        "status": summary["status"],
        "checks": f'{det["totals"]["passed"]}/{det["totals"]["checks"]}',
        "failed": det["totals"]["failed"],
        "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
