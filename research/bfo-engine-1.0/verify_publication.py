#!/usr/bin/env python3
"""Verify the published calibrated B-FO engine, calibration pin, and artifacts.

Research only. NO BET. This script performs read-only checks and prints a JSON
verification report. It does not modify production or frozen-pick state.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

SCRIPT_PATH = Path(__file__).resolve()
REPO_ROOT = SCRIPT_PATH.parents[2]
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "research" / "independent-audit"))

import audit_spec  # noqa: E402

ENGINE_FILES = [
    "scripts/model_b_research2.py",
    "scripts/model_b_research2_prepare.py",
    "scripts/model_b_research2_fetch.py",
    "scripts/model_b_research2_verify.py",
    "research/independent-audit/audit_core.py",
    "research/independent-audit/audit_spec.py",
    "research/independent-audit/audit_first_order.py",
    "research/independent-audit/audit_second_order.py",
    "research/independent-audit/audit_parents.py",
    "research/independent-audit/audit_predict.py",
    "research/independent-audit/audit_evidence.py",
    "research/independent-audit/audit_causal.py",
    "research/independent-audit/audit_fixture.py",
    "research/independent-audit/provenance/calibration.json",
    "research/selective-cohort-2.1/analyze_selective_cohort.py",
    "research/causal-factor-attribution-2.3/analyze_causal_attribution.py",
    "research/bfo-engine-1.0/live_predict.py",
    "research/bfo-engine-1.0/reproduce_bfo_select.py",
    "research/bfo-engine-1.0/prospective_rehearsal.py",
    "research/bfo-engine-1.0/verify_publication.py",
    "tests/test_model_b_research2.py",
    "tests/test_model_b_independent_predictor.py",
    "tests/test_bfo_engine_live.py",
]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=SCRIPT_PATH.parent / "engine_manifest.json")
    args = parser.parse_args(argv)
    errors: List[str] = []
    checks: Dict[str, Any] = {}

    calibration_path = REPO_ROOT / "research" / "independent-audit" / "provenance" / "calibration.json"
    artifact = audit_spec.load_calibration(calibration_path)
    checks["calibration_pin_sha256"] = audit_spec.CALIBRATION_PIN_SHA256
    checks["calibration_canonical_hash_matches"] = (
        audit_spec.canonical_calibration_hash(artifact) == audit_spec.CALIBRATION_PIN_SHA256
    )
    if not checks["calibration_canonical_hash_matches"]:
        errors.append("calibration canonical hash mismatch")
    code_checks = {}
    for rel, expected in (artifact.get("code_file_sha256") or {}).items():
        path = REPO_ROOT / rel
        actual = sha256_file(path) if path.exists() else None
        ok = actual == expected
        code_checks[rel] = {"expected": expected, "actual": actual, "match": ok}
        if not ok:
            errors.append(f"calibration code hash mismatch: {rel}")
    checks["calibration_code_file_hashes"] = code_checks

    engine_hashes = {}
    for rel in ENGINE_FILES:
        path = REPO_ROOT / rel
        if not path.exists():
            errors.append(f"missing engine file: {rel}")
            engine_hashes[rel] = None
        else:
            engine_hashes[rel] = sha256_file(path)
    checks["engine_files_present"] = all(v is not None for v in engine_hashes.values())
    checks["engine_file_sha256"] = engine_hashes

    if args.manifest.exists():
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        manifest_errors = []
        for entry in manifest.get("files", []):
            path = REPO_ROOT / entry["path"]
            actual = sha256_file(path) if path.exists() else None
            if actual != entry.get("sha256"):
                manifest_errors.append(entry["path"])
        checks["manifest_entries_checked"] = len(manifest.get("files", []))
        checks["manifest_hash_mismatches"] = manifest_errors
        if manifest_errors:
            errors.append(f"manifest hash mismatches: {manifest_errors}")
    else:
        errors.append(f"manifest missing: {args.manifest}")

    reproduction_path = SCRIPT_PATH.parent / "logs" / "reproduction_results.json"
    if reproduction_path.exists():
        rep = json.loads(reproduction_path.read_text(encoding="utf-8"))
        rep_ok = (
            rep.get("results", {}).get("graded") == 894
            and rep.get("results", {}).get("baseline_correct") == 568
            and rep.get("results", {}).get("rule_correct") == 578
            and rep.get("results", {}).get("delta_correct") == 10
            and rep.get("all_checks_passed") is True
        )
        checks["reproduction_578_of_894"] = rep_ok
        if not rep_ok:
            errors.append("reproduction result check failed")
    else:
        errors.append("reproduction_results.json missing")

    rehearsal_path = SCRIPT_PATH.parent / "rehearsal" / "summary_week15.json"
    if rehearsal_path.exists():
        reh = json.loads(rehearsal_path.read_text(encoding="utf-8"))
        reh_ok = (
            reh.get("game_count") == 16
            and reh.get("all_checks_passed") is True
            and reh.get("audits", {}).get("outcomes_read") is False
            and reh.get("audits", {}).get("all_games_unplayed_in_source_cache") is True
            and all(g.get("picks") for g in reh.get("games", []))
        )
        checks["prospective_rehearsal_week15"] = reh_ok
        if not reh_ok:
            errors.append("rehearsal summary check failed")
    else:
        errors.append("rehearsal summary_week15.json missing")

    result = {
        "verification": "OK" if not errors else "FAILED",
        "research_only": True,
        "wager": "NO BET",
        "checks": checks,
        "errors": errors,
    }
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
