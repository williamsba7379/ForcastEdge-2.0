"""End-to-end verification for ATS 3.9 package, evidence and preservation."""
import argparse
import ast
import csv
import hashlib
import json
from pathlib import Path

from .capture import verify_bundle
from .historical import DEFAULT_FIXTURE, DEFAULT_RAW, grade_historical_fixture
from .pins import load_manifest, sha256_file, verify_pin_manifest
from .pressure import verify_historical_pressure, verify_week16_pressure
from .protocol import CUTOFFS_UTC, MODELS, PATH_MODEL, STATUS_NO_BET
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
    rehearsal_path = PACKAGE / "rehearsal" / "artifacts" / "rehearsal_summary.json"
    rehearsal = json.loads(rehearsal_path.read_text(encoding="utf-8"))
    checks["rehearsal_pass"] = rehearsal.get("status") == "PASS" and rehearsal.get("checks_passed") == rehearsal.get("check_count")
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
        command_ok = "python -m ats39.capture freeze" in text and "python -m ats39.grade" in text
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
        "version": "ats39-verification-1.0",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "research_only": True,
        "no_bet": "NO BET",
        "no_model_training_performed": True,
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
    print(json.dumps({
        "status": summary["status"],
        "checks": f'{det["totals"]["passed"]}/{det["totals"]["checks"]}',
        "failed": det["totals"]["failed"],
        "no_bet": "NO BET",
    }, indent=2, sort_keys=True))
    return 0 if summary["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
