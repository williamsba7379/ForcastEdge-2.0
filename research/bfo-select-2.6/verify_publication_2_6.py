#!/usr/bin/env python3
"""Read-only verification of the Research 2.6 published source package.

Research only. NO BET. Checks the calibration pin, unchanged exact Select 2.4
rule hashes, dependency manifest hashes, required entry points and logs, no new
compressed archive in this package, and exact selector replay.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
PKG = SCRIPT_PATH.parent
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))
sys.path.insert(0, str(PKG))
sys.path.insert(0, str(PKG / "tests"))

import audit_spec  # noqa: E402
import run_wednesday_bfo  # noqa: E402
import verify_select_2_4  # noqa: E402

EXPECTED_CALIBRATION_PIN = "e29c296c8073b8ed20264070b249a3cb2f8f7b82449589844ce46a38bb38ca11"
EXPECTED_SELECT_2_4_SHA256 = "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394"
EXPECTED_SELECT_2_4_FILES = {
    "research/bfo-select-2.4/select.mjs": "618e657e98978de15e7d82e63440547f15a8408c39e51c3b976ca8e087e63394",
    "research/bfo-select-2.4/SHADOW.md": "62f7c8119f90771fac374de110736dd8756c916fa0764e4f37cf2882bd3c50f4",
    "research/bfo-select-2.4/validation.json": "816331bf1ad332cc1cdfc37642c144cb36b58f7bab936dbbede5dd7a0cdd85e7",
}
REQUIRED_FILES = [
    "research/bfo-select-2.6/README.md",
    "research/bfo-select-2.6/run_wednesday_bfo.py",
    "research/bfo-select-2.6/select_bridge.mjs",
    "research/bfo-select-2.6/acquire_evidence.py",
    "research/bfo-select-2.6/verify_select_2_4.py",
    "research/bfo-select-2.6/verify_publication_2_6.py",
    "research/bfo-select-2.6/calibration_pin.json",
    "research/bfo-select-2.6/requirements.txt",
    "research/bfo-select-2.6/package.json",
    "research/bfo-select-2.6/dependencies.json",
    "research/bfo-select-2.6/tests/test_bfo_select_2_6.py",
]
REQUIRED_LOGS = [
    "research/bfo-select-2.6/logs/01_authentic_evidence_acquisition.log",
    "research/bfo-select-2.6/logs/02_week15_input_build.log",
    "research/bfo-select-2.6/logs/03_week15_entrypoint.log",
    "research/bfo-select-2.6/logs/04_select_2_4_replay.log",
    "research/bfo-select-2.6/logs/05_existing_unit_tests.log",
    "research/bfo-select-2.6/logs/06_r26_unit_tests.log",
    "research/bfo-select-2.6/logs/select_2_4_replay.json",
]
COMPRESSED_SUFFIXES = (".tar", ".tar.xz", ".xz", ".zip", ".gz", ".bz2", ".7z", ".b64")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-replay", action="store_true")
    args = parser.parse_args(argv)
    errors: List[str] = []
    checks: Dict[str, Any] = {}

    pin_doc = json.loads((PKG / "calibration_pin.json").read_text(encoding="utf-8"))
    artifact = audit_spec.load_calibration(REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json")
    canonical = audit_spec.canonical_calibration_hash(artifact)
    checks["calibration_pin_matches"] = (
        canonical == EXPECTED_CALIBRATION_PIN
        and pin_doc.get("pin_sha256") == EXPECTED_CALIBRATION_PIN
        and artifact.get("calibration_sha256") == EXPECTED_CALIBRATION_PIN
        and pin_doc.get("fit_rows") == 0
        and artifact.get("fit_rows") == 0
        and pin_doc.get("outcome_data_used_for_calibration") is False
        and artifact.get("outcome_data_used_for_calibration") is False
    )
    if not checks["calibration_pin_matches"]:
        errors.append("calibration pin mismatch")
    code_hashes = {}
    for rel, expected in (artifact.get("code_file_sha256") or {}).items():
        path = REPO_ROOT / rel
        actual = sha256_file(path) if path.exists() else None
        code_hashes[rel] = {"expected": expected, "actual": actual, "match": actual == expected}
        if actual != expected:
            errors.append(f"calibration code hash mismatch: {rel}")
    checks["calibration_code_file_hashes"] = code_hashes

    selector_hashes = {}
    for rel, expected in EXPECTED_SELECT_2_4_FILES.items():
        path = REPO_ROOT / rel
        actual = sha256_file(path) if path.exists() else None
        selector_hashes[rel] = {"expected": expected, "actual": actual, "match": actual == expected}
        if actual != expected:
            errors.append(f"exact Select 2.4 file hash mismatch: {rel}")
    checks["select_2_4_exact_files_unchanged"] = all(v["match"] for v in selector_hashes.values())
    checks["select_2_4_file_sha256"] = selector_hashes

    missing_required = [rel for rel in REQUIRED_FILES + REQUIRED_LOGS if not (REPO_ROOT / rel).exists()]
    checks["required_files_and_logs_present"] = not missing_required
    checks["missing_required"] = missing_required
    if missing_required:
        errors.append(f"missing required files: {missing_required}")

    deps_path = PKG / "dependencies.json"
    deps_checked = 0
    deps_mismatches: List[str] = []
    if deps_path.exists():
        deps = json.loads(deps_path.read_text(encoding="utf-8"))
        for entry in deps.get("files", []):
            path = REPO_ROOT / entry["path"]
            actual = sha256_file(path) if path.exists() else None
            if actual != entry.get("sha256"):
                deps_mismatches.append(entry["path"])
            deps_checked += 1
        checks["dependency_manifest_no_paid_services"] = (
            deps.get("paid_services_used") is False
            and deps.get("external_free_sources") is not None
        )
        if not checks["dependency_manifest_no_paid_services"]:
            errors.append("dependency manifest must state free public sources only")
    else:
        deps_mismatches.append("research/bfo-select-2.6/dependencies.json")
    checks["dependency_files_checked"] = deps_checked
    checks["dependency_hash_mismatches"] = deps_mismatches
    if deps_mismatches:
        errors.append(f"dependency manifest hash mismatches: {deps_mismatches}")

    compressed_in_pkg = [
        str(p.relative_to(REPO_ROOT))
        for p in PKG.rglob("*")
        if p.is_file() and p.name.lower().endswith(COMPRESSED_SUFFIXES)
    ]
    checks["no_new_compressed_archive_in_package"] = not compressed_in_pkg
    checks["compressed_files_in_package"] = compressed_in_pkg
    if compressed_in_pkg:
        errors.append(f"compressed files found in package: {compressed_in_pkg}")

    calibration_run = run_wednesday_bfo.verify_calibration()
    checks["entry_point_calibration_verify"] = calibration_run["verified"] and calibration_run["pin_sha256"] == EXPECTED_CALIBRATION_PIN
    checks["entry_point_select_rule_sha256"] = run_wednesday_bfo.select_2_4_metadata()["sha256"] == EXPECTED_SELECT_2_4_SHA256
    if not (checks["entry_point_calibration_verify"] and checks["entry_point_select_rule_sha256"]):
        errors.append("entry point calibration or selector hash check failed")

    replay = None
    if not args.skip_replay:
        replay = verify_select_2_4.replay()
        checks["select_2_4_replay_all_checks"] = replay["all_checks_passed"]
        checks["select_2_4_replay_baseline_correct"] = replay["baseline_correct"]
        checks["select_2_4_replay_rule_correct"] = replay["rule_correct"]
        checks["select_2_4_replay_disagreements"] = replay["disagreements"]
        checks["select_2_4_replay_overrides"] = replay["overrides_selected"]
        if not replay["all_checks_passed"]:
            errors.append("Select 2.4 replay failed")

    result = {
        "analysis": "Research 2.6 publication verification",
        "verification": "OK" if not errors else "FAILED",
        "research_only": True,
        "wager": "NO BET",
        "warning": "Research only. NO BET. Not for production, official picks, or stake changes.",
        "calibration_pin_sha256": EXPECTED_CALIBRATION_PIN,
        "select_2_4_sha256": EXPECTED_SELECT_2_4_SHA256,
        "checks": checks,
        "errors": errors,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
